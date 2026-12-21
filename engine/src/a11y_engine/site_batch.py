"""From a list of PDF addresses to the existing upload, check and fix flow (ADR 20).

`download` fetches each listed file politely (the crawler's `Fetcher`: robots.txt, a delay,
public addresses only, a size limit), keeps only real PDFs, and drops a file that is the same as
one already kept (towns often link one file from several pages). Then either:

- `write_zips` packs them into ZIPs within the upload page's limits (files per batch, ZIP size),
  one ZIP per batch, for the client or the owner to send through the upload page; or
- `add_to_batches` puts them straight into a pilot client's batches on the server, as the upload
  page would (same storage keys, same jobs, same queue), within the client's daily limits.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import shutil
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote, urlparse

import httpx

from a11y_engine.config import Settings
from a11y_engine.inventory import Fetcher, Refused
from a11y_engine.jobs import JobStore
from a11y_engine.storage import Storage
from a11y_engine.uploads import display_name

Enqueue = Callable[[str, str], None]


@dataclass
class Fetched:
    url: str
    name: str  # the file's name in the batch
    path: Path | None = None
    size: int = 0
    status: str = "ok"  # ok | not a pdf | too large | refused | error | same file
    note: str = ""


def name_for(url: str, server_name: str = "") -> str:
    """A readable file name: the server's own, else the address's last part, ending in .pdf.
    CivicPlus addresses (/DocumentCenter/View/123/Budget-2025) give "Budget-2025.pdf"."""
    if server_name and server_name.lower().endswith(".pdf"):
        name = server_name
    else:
        parts = [unquote(p) for p in urlparse(url).path.split("/") if p]
        name = parts[-1] if parts else ""
        if re.fullmatch(r"\d+", name) and len(parts) > 1 and not parts[-2].isdigit():
            name = f"{parts[-2]}-{name}"
        name = re.sub(r"\.(aspx?|ashx|php|cfm|jsp)$", "", name, flags=re.I)
    name = display_name(name.replace("+", " "), fallback="document.pdf", max_len=120)
    if not name.lower().endswith(".pdf"):
        name = f"{name}.pdf"
    return name


def _unique(name: str, taken: set[str]) -> str:
    stem, ext = name[:-4], name[-4:]
    candidate, n = name, 2
    while candidate.lower() in taken:
        candidate = f"{stem} ({n}){ext}"
        n += 1
    taken.add(candidate.lower())
    return candidate


def download(
    urls: Sequence[str],
    fetcher: Fetcher,
    work_dir: Path,
    log: Callable[[str], None] = print,
) -> list[Fetched]:
    """Every listed address, in order: saved in `work_dir` when it is a PDF not seen before."""
    work_dir.mkdir(parents=True, exist_ok=True)
    taken: set[str] = set()
    by_hash: dict[str, str] = {}
    out: list[Fetched] = []
    for n, url in enumerate(urls, 1):
        dest = work_dir / f"{n:05d}.pdf"
        item = Fetched(url=url, name="")
        try:
            item.size, _, server_name = fetcher.download_named(url, dest)
            item.name = name_for(url, server_name)
        except Refused as exc:
            item.status = "too large" if "larger than" in str(exc) else "refused"
            item.note = str(exc)
        except httpx.HTTPError as exc:
            item.status, item.note = "error", type(exc).__name__
        if item.status == "ok":
            with dest.open("rb") as fh:
                head = fh.read(1024)
            if b"%PDF-" not in head:
                item.status = "not a pdf"
                item.note = "the address gives a web page or another kind of file"
        if item.status == "ok":
            digest = _sha256(dest)
            if digest in by_hash:
                item.status, item.note = "same file", f"the same file as {by_hash[digest]}"
            else:
                item.name = _unique(item.name, taken)
                by_hash[digest] = item.name
                item.path = dest
        if item.status != "ok":
            dest.unlink(missing_ok=True)
            item.name = item.name or name_for(url)
        log(f"[{n}/{len(urls)}] {item.name}: {item.status}")
        out.append(item)
    return out


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def groups(files: Sequence[Fetched], max_files: int, max_bytes: int) -> list[list[Fetched]]:
    """The kept files in order, cut into groups that each fit one batch."""
    out: list[list[Fetched]] = []
    cur: list[Fetched] = []
    size = 0
    for f in files:
        if f.status != "ok" or f.path is None:
            continue
        if cur and (len(cur) >= max_files or size + f.size > max_bytes):
            out.append(cur)
            cur, size = [], 0
        cur.append(f)
        size += f.size
    if cur:
        out.append(cur)
    return out


def write_zips(
    files: Sequence[Fetched], out_dir: Path, settings: Settings, prefix: str = "batch"
) -> list[Path]:
    """One ZIP per batch the upload page takes (files per batch, ZIP size, entries)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    per_zip = min(settings.max_files_per_batch, settings.max_zip_entries)
    # leave room for the ZIP's own headers
    cap = min(settings.max_zip_bytes, settings.max_zip_uncompressed_bytes) * 95 // 100
    paths = []
    for n, group in enumerate(groups(files, per_zip, cap), 1):
        z = out_dir / f"{prefix}-{n:02d}.zip"
        with zipfile.ZipFile(z, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for f in group:
                assert f.path is not None
                zf.write(f.path, arcname=f.name)
        paths.append(z)
    return paths


@dataclass
class Added:
    batches: list[str]
    files: int
    left_over: list[Fetched]  # kept files the client's limits had no room for today


def add_to_batches(
    files: Sequence[Fetched],
    client_id: str,
    settings: Settings,
    store: JobStore,
    storage: Storage,
    enqueue: Enqueue,
    now: datetime | None = None,
) -> Added:
    """Put the kept files into new batches for a pilot client, as the upload page would."""
    now = now or datetime.now(UTC)
    client = store.client(client_id)
    if client is None:
        raise ValueError("No such client")
    if client.revoked or (client.expires_at is not None and client.expires_at < now):
        raise ValueError("This client's access has ended")
    day = timedelta(days=1)
    room = (client.files_per_day or settings.files_per_day) - store.files_since(
        client.id, now - day
    )
    batches_left = settings.batches_per_day - store.batches_since(client.id, now - day)
    kept = [f for f in files if f.status == "ok" and f.path is not None]
    fit, left = kept[: max(room, 0)], kept[max(room, 0) :]
    made: list[str] = []
    added = 0
    all_groups = groups(fit, settings.max_files_per_batch, 1 << 62)
    use = all_groups[: max(batches_left, 0)]
    left = [f for g in all_groups[len(use) :] for f in g] + left
    for group in use:
        batch = store.create_batch(client.id, now + timedelta(days=settings.output_retention_days))
        made.append(batch.id)
        for f in group:
            assert f.path is not None
            key = f"uploads/{secrets.token_urlsafe(18)}.pdf"
            storage.put_file(key, f.path)
            job = store.create(
                key,
                client_id=client.id,
                batch_id=batch.id,
                file_name=f.name,
                expires_at=batch.expires_at,
            )
            enqueue(job.id, f.name)
            added += 1
    return Added(batches=made, files=added, left_over=left)


def cleanup(work_dir: Path) -> None:
    shutil.rmtree(work_dir, ignore_errors=True)
