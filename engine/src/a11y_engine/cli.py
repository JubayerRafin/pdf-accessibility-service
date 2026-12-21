"""Command line: run the pipeline on a local file, purge expired files, manage pilot access links,
fetch model files (tables and OCR)."""

from __future__ import annotations

import argparse
import json
import shutil
import smtplib
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from a11y_engine.client_api import bundle_key, client_report_key
from a11y_engine.clients import hash_token, new_token
from a11y_engine.config import Settings, get_settings
from a11y_engine.jobqueue import rq_enqueue, rq_waiting
from a11y_engine.jobs import JobStore
from a11y_engine.notices import notify_once, smtp_send, test_message, valid_address
from a11y_engine.pipeline import JobContext, run_pipeline
from a11y_engine.storage import LocalStorage, Storage
from a11y_engine.worker import (
    docx_output_key,
    forms_key,
    ocr_key,
    pictures_key,
    plan_key,
    repair_key,
    word_key,
    word_source_key,
)

if TYPE_CHECKING:  # the crawler needs httpx, which only the inventory and crawl commands use
    from a11y_engine.crawler import CrawlLimits, CrawlResult


def cmd_run(args: argparse.Namespace) -> int:
    settings = get_settings()
    src = Path(args.pdf)
    work = Path(tempfile.mkdtemp(prefix="cli-"))
    try:
        ctx = JobContext("cli", src.name, src, work, settings)
        results = run_pipeline(ctx)
        if args.out and "output_path" in ctx.facts:
            shutil.copyfile(ctx.facts["output_path"], args.out)
            if "docx_output_path" in ctx.facts:
                # a Word file: the fixed .docx goes next to the tagged PDF
                shutil.copyfile(ctx.facts["docx_output_path"], Path(args.out).with_suffix(".docx"))
        if args.plan_out and "plan_path" in ctx.facts:
            shutil.copyfile(ctx.facts["plan_path"], args.plan_out)
        elif args.plan_out and "repair_path" in ctx.facts:
            shutil.copyfile(ctx.facts["repair_path"], args.plan_out)
        print(json.dumps([asdict(r) for r in results], default=str, indent=2))
        return 1 if any(r.status.value == "failed" for r in results) else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


def purge_once(settings: Settings, store: JobStore, storage: Storage) -> dict[str, int]:
    """Delete every file past its deletion date and say what was deleted (no file names)."""
    now = datetime.now(UTC)
    legacy_cutoff = now - timedelta(days=settings.output_retention_days)
    waiting = ("queued", "approved", "rejected", "awaiting_review", "failed")
    jobs = store.past_expiry(now, waiting) + store.older_than(
        legacy_cutoff, ("approved", "rejected", "awaiting_review", "failed")
    )
    log_lines: list[str] = []
    for job in jobs:
        keys = (
            job.upload_key,
            job.output_key,
            job.report_key,
            plan_key(job.id),
            repair_key(job.id),
            forms_key(job.id),
            client_report_key(job.id),
            ocr_key(job.id),
            pictures_key(job.id),
            docx_output_key(job.id),
            word_key(job.id),
            word_source_key(job.id),
        )
        removed = 0
        for key in keys:
            if key and storage.exists(key):
                storage.delete(key)
                removed += 1
        store.update(job.id, status="expired")
        log_lines.append(
            json.dumps(
                {
                    "at": now.isoformat(),
                    "what": "job",
                    "job": job.id,
                    "batch": job.batch_id,
                    "client": job.client_id,
                    "files_deleted": removed,
                }
            )
        )
    batches = store.expired_batches(now)
    for batch in batches:
        storage.delete(bundle_key(batch.id))
        store.mark_batch_deleted(batch.id)
        log_lines.append(
            json.dumps(
                {
                    "at": now.isoformat(),
                    "what": "batch",
                    "batch": batch.id,
                    "client": batch.client_id,
                }
            )
        )
    # upload links that were never finished: gone once the link has long expired
    stale = store.stale_slots(now - timedelta(seconds=settings.upload_url_ttl_s + 3600))
    for key in stale:
        storage.delete(key)
        store.drop_slot(key)
    if stale:
        log_lines.append(
            json.dumps({"at": now.isoformat(), "what": "unfinished_uploads", "count": len(stale)})
        )
    if log_lines:
        with (settings.data_dir / "deletion-log.jsonl").open("a") as fh:
            fh.write("\n".join(log_lines) + "\n")
    return {"jobs": len(jobs), "batches": len(batches), "unfinished_uploads": len(stale)}


def recover_once(
    settings: Settings,
    store: JobStore,
    storage: Storage,
    enqueue: Callable[[str, str], None],
    waiting: Callable[[str], bool],
) -> dict[str, int]:
    """Jobs a dead worker left behind, and jobs Redis forgot, go back in line (or fail plainly).

    - running, untouched for `stuck_after_s`, and RQ has no live worker on it: the worker died
      (restart, power, the container's own memory limit). Tried again up to `job_attempts` times,
      then failed.
    - queued in the database for `lost_after_s` (10 minutes) but unknown to Redis: back in line.
    """
    now = datetime.now(UTC)
    requeued = failed = relined = 0
    stuck_cutoff = now - timedelta(seconds=settings.stuck_after_s)
    for job in store.untouched_since("running", stuck_cutoff):
        if waiting(job.runner or job.id):
            continue  # RQ still has it started: the worker is alive, the job just slow
        if (job.attempts or 1) < settings.job_attempts and storage.exists(job.upload_key):
            if store.requeue(job.id):
                enqueue(job.id, job.file_name or "document.pdf")
                requeued += 1
            continue
        store.update(
            job.id,
            status="failed",
            error_code="interrupted",
            stages=[
                *job.stages,
                {
                    "stage": "limits",
                    "status": "failed",
                    "summary": "The engine stopped on this file more than once.",
                    "seconds": 0,
                },
            ],
        )
        storage.delete(job.upload_key)
        failed += 1
    for job in store.untouched_since("queued", now - timedelta(seconds=settings.lost_after_s)):
        if storage.exists(job.upload_key) and not waiting(job.id):
            enqueue(job.id, job.file_name or "document.pdf")
            store.update(job.id)  # touch, so it isn't put in line again straight away
            relined += 1
    return {"requeued": requeued, "failed": failed, "relined": relined}


_TEMP_PREFIXES = ("job-", "zip-", "report-", "bundle-", "review-", "sandbox-", "render-")


def sweep_once(settings: Settings, store: JobStore, storage: Storage) -> dict[str, int]:
    """Files nothing points at any more, and work folders a killed process left behind.

    An object is removed only when no job, batch or upload slot names it and it is older than the
    retention period plus a day, so nothing in use can be caught. Work folders go after a day.
    """
    now = time.time()
    keep = store.all_keys()
    job_hexes = {k.rsplit("/", 1)[-1].split(".")[0].split("-")[0] for k in keep}
    old = now - (settings.output_retention_days + 1) * 86400
    objects = 0
    root = settings.data_dir / "objects"
    if root.is_dir():
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            key = path.relative_to(root).as_posix()
            if key.startswith("bundles/") or key in keep:
                continue  # bundles go with their batch (purge_once)
            stem = path.name.split(".")[0].split("-")[0]
            if key.startswith(("plans/", "reports/")) and stem in job_hexes:
                continue
            try:
                if path.stat().st_mtime < old:
                    path.unlink(missing_ok=True)
                    objects += 1
            except OSError:
                continue
    folders = 0
    for path in settings.data_dir.iterdir() if settings.data_dir.is_dir() else []:
        if path.is_dir() and path.name.startswith(_TEMP_PREFIXES):
            try:
                if path.stat().st_mtime < now - 86400:
                    shutil.rmtree(path, ignore_errors=True)
                    folders += 1
            except OSError:
                continue
    if objects or folders:
        with (settings.data_dir / "deletion-log.jsonl").open("a") as fh:
            fh.write(
                json.dumps(
                    {
                        "at": datetime.now(UTC).isoformat(),
                        "what": "orphans",
                        "files_deleted": objects,
                        "work_folders": folders,
                    }
                )
                + "\n"
            )
    return {"orphans": objects, "work_folders": folders}


def cmd_purge(args: argparse.Namespace) -> int:
    """Delete by date every `--every` seconds; check the queue for lost or stuck files every
    `--recover-every` seconds in between (a dead worker shouldn't keep a client waiting an hour)."""
    s = get_settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    store = JobStore(s.database_url)
    storage = LocalStorage(s.data_dir, s.signing_secret, s.public_base_url)
    last_purge = 0.0
    while True:
        if time.monotonic() - last_purge >= args.every or not last_purge:
            n = purge_once(s, store, storage)
            print(
                f"expired {n['jobs']} job(s), {n['batches']} batch(es), "
                f"{n['unfinished_uploads']} unfinished upload(s)",
                flush=True,
            )
            w = sweep_once(s, store, storage)
            if w["orphans"] or w["work_folders"]:
                print(f"removed {w['orphans']} orphan file(s), {w['work_folders']} work folder(s)")
            last_purge = time.monotonic()
        try:
            r = recover_once(s, store, storage, rq_enqueue(s), rq_waiting(s))
            if any(r.values()):
                print(
                    f"put back in line {r['requeued'] + r['relined']} file(s), "
                    f"stopped {r['failed']} the engine stopped on twice",
                    flush=True,
                )
        except Exception as exc:
            print(f"queue check skipped ({type(exc).__name__})", flush=True)
        n = notify_once(s, store)
        if any(n.values()):
            print(f"told {n['sent']} client(s) their batch is done; {n['failed']} not sent")
        if not args.every:
            return 0
        time.sleep(max(1, min(args.recover_every, args.every)))


def cmd_pilot(args: argparse.Namespace) -> int:
    s = get_settings()
    store = JobStore(s.database_url)
    if args.action == "add":
        token = new_token()
        days = args.days if args.days is not None else s.access_link_days
        expires = datetime.now(UTC) + timedelta(days=days) if days > 0 else None
        email = (args.email or "").strip() or None
        if email and not valid_address(email):
            print("That email address doesn't look right.", file=sys.stderr)
            return 1
        client = store.create_client(
            args.name, hash_token(token), expires, args.files_per_day, email=email
        )
        link = f"{s.site_url.rstrip('/')}/upload#access={token}"
        print(f"Pilot client: {client.name} ({client.id})")
        print(f"Access link (shown once, send it privately): {link}")
        print(f"Access code: {token}")
        print(f"Works until: {expires.date().isoformat() if expires else 'revoked'}")
        if email:
            print(f"Messages when a batch is done go to {email}")
        return 0
    if args.action == "list":
        for c in store.clients():
            state = "revoked" if c.revoked else "active"
            until = c.expires_at.date().isoformat() if c.expires_at else "-"
            print(f"{c.id}  {state:8}  until {until}  {c.name}  {c.email or ''}".rstrip())
        return 0
    if args.action == "email":
        address = args.address.strip()
        if address.lower() == "none":
            address = ""
        elif not valid_address(address):
            print("That email address doesn't look right.", file=sys.stderr)
            return 1
        if not store.update_client(args.id, email=address or None):
            print("No such client", file=sys.stderr)
            return 1
        print(f"Messages go to {address}." if address else "No more messages to this client.")
        return 0
    if args.action == "revoke":
        if not store.update_client(args.id, revoked=True):
            print("No such client", file=sys.stderr)
            return 1
        print("Revoked. The access link stops working at once.")
        return 0
    return 2


def cmd_notice_test(args: argparse.Namespace) -> int:
    s = get_settings()
    if not s.notices_on:
        print("Set A11Y_SMTP_HOST and A11Y_SMTP_FROM first.", file=sys.stderr)
        return 1
    if not valid_address(args.address):
        print("That email address doesn't look right.", file=sys.stderr)
        return 1
    try:
        smtp_send(s, test_message(s, args.address))
    except (OSError, smtplib.SMTPException) as exc:
        print(f"Not sent: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"Sent to {args.address}.")
    return 0


def cmd_fetch_table_models(args: argparse.Namespace) -> int:
    from a11y_engine.tables.docling_reader import fetch_models

    print(fetch_models(Path(args.dir)))
    return 0


def cmd_fetch_ocr_models(args: argparse.Namespace) -> int:
    from a11y_engine.ocr.engines import fetch_models

    print(fetch_models(Path(args.dir)))
    return 0


def cmd_inventory(args: argparse.Namespace) -> int:
    """List a site's PDFs and how far each is from being usable with a screen reader."""
    from datetime import date

    from a11y_engine import inventory as inv

    limits = inv.Limits(max_files=args.max_files, delay_s=args.delay, max_mb=args.max_mb)
    fetcher = inv.Fetcher(limits, allow_private=args.allow_private)
    urls: list[str] = []
    if args.urls_file:
        urls = [u.strip() for u in Path(args.urls_file).read_text().splitlines() if u.strip()]
    try:
        if args.crawl:
            from a11y_engine import crawler

            res = crawler.SiteCrawler(fetcher, _crawl_limits(args), log=_quiet).crawl(args.crawl)
            print(_crawl_words(res))
            urls += [p.url for p in res.pdfs if p.on_site]
        found = inv.find_pdfs(fetcher, args.sitemap, args.page, urls)
        print(f"{len(found)} PDF files found")
        cdate = date.fromisoformat(args.compliance_date)
        files = inv.inventory(found, fetcher, cdate, sandboxed=not args.no_sandbox)
    finally:
        fetcher.close()
    starts = [*([args.crawl] if args.crawl else []), *args.sitemap, *args.page, *urls]
    site = args.site or next((urlparse(u).netloc or u for u in starts), "")
    paths = inv.write_reports(files, Path(args.out), site, cdate)
    s = inv.summary(files)
    print(
        f"{s['checked']} files looked at, {s['untagged']} with no tags, {s['scans']} with scans; "
        f"report: {paths['html']}"
    )
    return 0


def _quiet(message: str) -> None:
    pass


def _crawl_limits(args: argparse.Namespace) -> CrawlLimits:
    from a11y_engine.crawler import CrawlLimits

    return CrawlLimits(
        max_pages=getattr(args, "max_pages", 2000),
        max_documents=getattr(args, "max_pdfs", None) or getattr(args, "max_files", 2000),
        max_depth=getattr(args, "max_depth", 20),
        max_minutes=getattr(args, "max_minutes", 60.0),
    )


def _user_agent(contact: str | None) -> str:
    from a11y_engine.inventory import USER_AGENT

    return f"{USER_AGENT} (+{contact.strip()})" if contact and contact.strip() else USER_AGENT


def _crawl_words(res: CrawlResult) -> str:
    s = res.summary()
    words = (
        f"{s['pdfs_on_site']} PDF files on the site, from {s['pages_read']} pages "
        f"({s['requests']} requests, {s['minutes']} min, stopped: {s['stopped']})"
    )
    if s["pdfs_elsewhere"]:
        hosts = ", ".join(f"{h} ({n})" for h, n in list(s["elsewhere_by_host"].items())[:5])
        words += f"; {s['pdfs_elsewhere']} linked on other sites, left out: {hosts}"
    return words


def cmd_crawl(args: argparse.Namespace) -> int:
    """Find every PDF a website links to; optionally fetch them as ZIPs or a client's batches."""
    from a11y_engine import crawler
    from a11y_engine import inventory as inv

    limits = inv.Limits(delay_s=args.delay, max_mb=args.max_mb)
    fetcher = inv.Fetcher(
        limits, allow_private=args.allow_private, user_agent=_user_agent(args.contact)
    )
    try:
        c = crawler.SiteCrawler(
            fetcher,
            _crawl_limits(args),
            extra_hosts=args.also_host,
            subdomains=args.subdomains,
            pdf_hosts=args.pdfs_from,
            log=print if args.verbose else _quiet,
        )
        res = c.crawl(args.site)
        out = Path(args.out)
        paths = crawler.write_list(res, out)
        print(_crawl_words(res))
        print(f"List: {paths['txt']} (details in {paths['csv'].name} and {paths['json'].name})")
        if res.other_documents:
            print(f"{len(res.other_documents)} Word, Excel or PowerPoint files listed apart")
        urls = [p.url for p in res.pdfs if p.on_site]
        if args.zip or args.client:
            return _to_batches(args, urls, fetcher, out)
        print(
            f"Next: a11y-engine batch-from-list {paths['txt']} --out {out} --zip (or --client ID)"
        )
        return 0
    finally:
        fetcher.close()


def cmd_batch_from_list(args: argparse.Namespace) -> int:
    """Fetch the PDFs in a list (one address a line) as ZIPs or a client's batches."""
    from a11y_engine import inventory as inv

    urls = [u.strip() for u in Path(args.list).read_text().splitlines() if u.strip()]
    urls = [u for u in urls if not u.startswith("#")]
    if not args.zip and not args.client:
        print("Say where the files go: --zip, --client ID, or both.", file=sys.stderr)
        return 2
    fetcher = inv.Fetcher(
        inv.Limits(delay_s=args.delay, max_mb=args.max_mb),
        allow_private=args.allow_private,
        user_agent=_user_agent(args.contact),
    )
    try:
        return _to_batches(args, urls, fetcher, Path(args.out))
    finally:
        fetcher.close()


def _to_batches(args: argparse.Namespace, urls: list[str], fetcher: object, out: Path) -> int:
    from a11y_engine import site_batch
    from a11y_engine.inventory import Fetcher

    assert isinstance(fetcher, Fetcher)
    s = get_settings()
    work = Path(tempfile.mkdtemp(prefix="site-batch-"))
    try:
        files = site_batch.download(urls, fetcher, work, log=print if args.verbose else _quiet)
        kept = [f for f in files if f.status == "ok"]
        counts: dict[str, int] = {}
        for f in files:
            counts[f.status] = counts.get(f.status, 0) + 1
        out.mkdir(parents=True, exist_ok=True)
        with (out / "fetched.csv").open("w", newline="") as fh:
            import csv

            w = csv.writer(fh)
            w.writerow(["name", "status", "bytes", "note", "url"])
            for f in files:
                w.writerow([f.name, f.status, f.size, f.note, f.url])
        print(
            f"{len(kept)} PDF files fetched of {len(files)} listed"
            + "".join(f"; {n} {k}" for k, n in counts.items() if k != "ok")
            + f" (each file: {out / 'fetched.csv'})"
        )
        if args.zip:
            zips = site_batch.write_zips(files, out / "zips", s)
            print(
                f"{len(zips)} ZIP file(s) in {out / 'zips'}, each one batch on the upload page "
                f"(at most {s.max_files_per_batch} files)"
            )
        if args.client:
            store = JobStore(s.database_url)
            storage = LocalStorage(s.data_dir, s.signing_secret, s.public_base_url)
            try:
                added = site_batch.add_to_batches(
                    files, args.client, s, store, storage, rq_enqueue(s)
                )
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 1
            print(f"{added.files} files added to {len(added.batches)} new batch(es) for the client")
            if added.left_over:
                left = out / "left-over.txt"
                left.write_text("".join(f"{f.url}\n" for f in added.left_over))
                print(
                    f"{len(added.left_over)} files did not fit the client's limits for today; "
                    f"their addresses are in {left} for another day"
                )
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _fetch_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--delay", type=float, default=1.0, help="seconds between requests (at least)")
    p.add_argument("--max-mb", type=int, default=50, help="largest file to download")
    p.add_argument("--zip", action="store_true", help="fetch the PDFs into ZIPs, one per batch")
    p.add_argument("--client", help="fetch the PDFs into new batches for this pilot client id")
    p.add_argument("--contact", help="a web address or email for site owners, sent with requests")
    p.add_argument("--verbose", action="store_true", help="say each step")
    p.add_argument("--allow-private", action="store_true", help=argparse.SUPPRESS)  # tests only


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="a11y-engine")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run the pipeline on one PDF or Word (.docx) file")
    r.add_argument("pdf")
    r.add_argument("--out", help="where to write the fixed PDF")
    r.add_argument(
        "--plan-out",
        help="where to write the structure plan, or the repair report for a tagged file (JSON)",
    )
    r.set_defaults(fn=cmd_run)
    pu = sub.add_parser("purge", help="delete files past the retention period")
    pu.add_argument(
        "--every", type=int, default=0, help="keep running and purge every this many seconds"
    )
    pu.add_argument(
        "--recover-every",
        type=int,
        default=60,
        help="with --every: check for lost or stuck files this often (seconds)",
    )
    pu.set_defaults(fn=cmd_purge)
    pi = sub.add_parser("pilot", help="pilot clients: add (prints an access link), list, revoke")
    pisub = pi.add_subparsers(dest="action", required=True)
    pa = pisub.add_parser("add")
    pa.add_argument("name")
    pa.add_argument("--days", type=int, help="how long the link works (0: until revoked)")
    pa.add_argument("--files-per-day", type=int, help="this client's daily file limit")
    pa.add_argument("--email", help="where to say a batch is done (needs A11Y_SMTP_*)")
    pisub.add_parser("list")
    pe = pisub.add_parser("email", help="set or clear (none) a client's email address")
    pe.add_argument("id")
    pe.add_argument("address")
    pr = pisub.add_parser("revoke")
    pr.add_argument("id")
    pi.set_defaults(fn=cmd_pilot)
    nt = sub.add_parser("notice-test", help="send a test message with the A11Y_SMTP_* settings")
    nt.add_argument("address")
    nt.set_defaults(fn=cmd_notice_test)
    fm = sub.add_parser(
        "fetch-table-models",
        help="download Docling's table models into a folder (then set A11Y_TABLE_MODELS_DIR)",
    )
    fm.add_argument("dir")
    fm.set_defaults(fn=cmd_fetch_table_models)
    fo = sub.add_parser(
        "fetch-ocr-models",
        help="download the OCR models (Tesseract and PaddleOCR) into a folder "
        "(then set A11Y_OCR_MODELS_DIR)",
    )
    fo.add_argument("dir")
    fo.set_defaults(fn=cmd_fetch_ocr_models)
    iv = sub.add_parser(
        "inventory",
        help="list a website's PDFs and how far each is from being usable with a screen reader",
    )
    iv.add_argument(
        "--crawl", help="a website's address: find its PDFs by walking the site (ADR 20)"
    )
    iv.add_argument("--sitemap", action="append", default=[], help="a sitemap.xml address")
    iv.add_argument("--page", action="append", default=[], help="a page that links to PDFs")
    iv.add_argument("--urls-file", help="a text file with one PDF address per line")
    iv.add_argument("--out", required=True, help="folder for inventory.html, .csv and .json")
    iv.add_argument(
        "--site", help="the name shown in the report (default: the first address's host)"
    )
    iv.add_argument(
        "--compliance-date",
        default="2027-04-26",
        help="the town's ADA Title II date; files dated earlier are marked as possible archive "
        "exceptions (check the current date for the town's size)",
    )
    iv.add_argument("--max-files", type=int, default=500)
    iv.add_argument("--max-mb", type=int, default=50, help="largest file to download")
    iv.add_argument("--delay", type=float, default=1.0, help="seconds between requests")
    iv.add_argument("--allow-private", action="store_true", help=argparse.SUPPRESS)  # tests only
    iv.add_argument("--no-sandbox", action="store_true", help=argparse.SUPPRESS)  # tests only
    iv.set_defaults(fn=cmd_inventory)
    cr = sub.add_parser(
        "crawl",
        help="find every PDF a website links to, as a list, ZIPs or a client's batches",
    )
    cr.add_argument("site", help="the website's address, e.g. www.example-town.gov")
    cr.add_argument("--out", required=True, help="folder for pdfs.txt, pdfs.csv, crawl.json")
    cr.add_argument("--max-pages", type=int, default=2000, help="pages read at most")
    cr.add_argument("--max-pdfs", type=int, default=2000, help="PDF files listed at most")
    cr.add_argument("--max-depth", type=int, default=20, help="clicks from the home page")
    cr.add_argument("--max-minutes", type=float, default=60.0)
    cr.add_argument(
        "--also-host", action="append", default=[], help="another host that is the same site"
    )
    cr.add_argument("--subdomains", action="store_true", help="walk the site's subdomains too")
    cr.add_argument(
        "--pdfs-from",
        action="append",
        default=[],
        help="another host whose PDFs the client answers for (an agenda system); "
        "its pages are not walked",
    )
    _fetch_args(cr)
    cr.set_defaults(fn=cmd_crawl)
    bl = sub.add_parser(
        "batch-from-list", help="fetch the PDFs in a list as ZIPs or a pilot client's batches"
    )
    bl.add_argument("list", help="a text file with one PDF address a line (crawl's pdfs.txt)")
    bl.add_argument("--out", required=True, help="folder for fetched.csv and zips/")
    _fetch_args(bl)
    bl.set_defaults(fn=cmd_batch_from_list)
    args = p.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
