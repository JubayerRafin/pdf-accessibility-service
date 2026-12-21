"""The site crawler: one address in, every PDF the site links to out, read politely and safely,
then fetched as ZIPs or a pilot client's batches."""

from __future__ import annotations

import gzip
import threading
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from a11y_engine import cli, crawler, site_batch
from a11y_engine import inventory as inv
from a11y_engine.config import Settings
from a11y_engine.jobs import JobStore
from a11y_engine.storage import LocalStorage

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


class Site:
    """A small town website on 127.0.0.1 with the awkward parts real ones have."""

    def __init__(self, pdf_bytes: bytes) -> None:
        self.pdf = pdf_bytes
        self.requests: list[tuple[str, str]] = []  # (method, path)
        self.busy_once = True
        self.routes: dict[str, tuple[int, dict[str, str], bytes]] = {}
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def page(self, path: str, body: str) -> None:
        html = f"<!doctype html><html><head><title>{path}</title></head><body>{body}</body></html>"
        self.routes[path] = (200, {"Content-Type": "text/html; charset=utf-8"}, html.encode())

    def file(self, path: str, data: bytes, ctype: str, **headers: str) -> None:
        self.routes[path] = (200, {"Content-Type": ctype, **headers}, data)

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        site = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def do_POST(self) -> None:  # the crawler must never send one
                site.requests.append(("POST", self.path))
                self.send_response(405)
                self.end_headers()

            def do_GET(self) -> None:
                site.requests.append(("GET", self.path))
                path = self.path
                if path == "/busy" and site.busy_once:
                    site.busy_once = False
                    self.send_response(429)
                    self.send_header("Retry-After", "0")
                    self.end_headers()
                    return
                if path.startswith("/calendar"):
                    # a calendar with a "next month" link forever
                    n = int(path.split("month=")[-1]) if "month=" in path else 0
                    body = f'<a href="/calendar?month={n + 1}">Next month</a>'.encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if path.startswith("/deep/"):
                    n = int(path.rsplit("/", 1)[-1])
                    body = f'<a href="/deep/{n + 1}">deeper</a>'
                    if n == 30:
                        body += '<a href="/docs/too-deep.pdf">Deep PDF</a>'
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    self.wfile.write(body.encode())
                    return
                route = site.routes.get(path)
                if route is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                status, headers, data = route
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        return H

    def got(self, path: str) -> int:
        return sum(1 for m, p in self.requests if p == path and m == "GET")


@pytest.fixture
def town(untagged_pdf: Path) -> Iterator[Site]:
    s = Site(untagged_pdf.read_bytes())
    b = s.base
    s.routes["/robots.txt"] = (
        200,
        {"Content-Type": "text/plain"},
        (
            f"User-agent: *\nDisallow: /private/\nCrawl-delay: 2\nSitemap: {b}/sitemap.xml.gz\n"
        ).encode(),
    )
    sm = (
        '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"<url><loc>{b}/orphan</loc></url>"
        f"<url><loc>{b}/docs/in-sitemap-only.pdf</loc></url></urlset>"
    )
    s.file("/sitemap.xml.gz", gzip.compress(sm.encode()), "application/gzip")
    s.page(
        "/",
        '<a href="/government">Government</a> <a href="/calendar">Calendar</a>'
        '<a href="/deep/1">A long chain</a> <a href="/login?next=/">Sign in</a>'
        '<a href="/busy">Busy page</a> <a href="mailto:clerk@example.gov">Clerk</a>'
        '<a href="/logo.png">Logo</a> <a href="/broken">Broken</a>'
        '<form method="post" action="/search"><input name="q"><button>Search</button></form>',
    )
    s.page(
        "/government",
        '<base href="/government/">'
        '<a href="../docs/2024-06-agenda.pdf">June agenda</a>'
        '<a href="/DocumentCenter/View/123/Budget-2025">Budget 2025</a>'
        '<a href="/AgendaCenter/ViewFile/Agenda/_06102024-55">Council agenda</a>'
        '<a href="/docs/fake.pdf">Minutes (a web page with a .pdf name)</a>'
        '<a href="/private/secret.pdf">Private</a>'
        '<a href="https://agendas.vendor.invalid/town/item-9.pdf">Hosted agenda</a>'
        '<a href="https://www.irs.invalid/pub/w9.pdf">IRS form</a>'
        '<a href="/files/permit.docx">Permit (Word)</a>'
        '<a href="/viewer">Annual report</a>'
        '<a href="/docs/2024-06-agenda.pdf?utm_source=news#page=2">Same agenda again</a>'
        '<a href="/old-page">Old page</a>',
    )
    s.page("/viewer", '<iframe src="/docs/annual-report.pdf" title="Annual report"></iframe>')
    s.page("/orphan", '<a href="/docs/orphan.pdf">Orphan</a>')
    s.page("/busy", '<a href="/docs/after-busy.pdf">After a pause</a>')
    s.routes["/old-page"] = (301, {"Location": "/government"}, b"")
    s.routes["/broken"] = (500, {"Content-Type": "text/html"}, b"oops")
    for name in (
        "2024-06-agenda.pdf",
        "in-sitemap-only.pdf",
        "orphan.pdf",
        "annual-report.pdf",
        "after-busy.pdf",
        "too-deep.pdf",
    ):
        s.file(f"/docs/{name}", s.pdf + name.encode(), "application/pdf")
    s.file("/private/secret.pdf", s.pdf, "application/pdf")
    s.file("/docs/fake.pdf", b"<html>Not found</html>", "text/html")
    s.file(
        "/DocumentCenter/View/123/Budget-2025",
        s.pdf + b"budget",
        "application/pdf",
        **{"Content-Disposition": 'inline; filename="Budget 2025.pdf"'},
    )
    s.file(
        "/AgendaCenter/ViewFile/Agenda/_06102024-55", s.pdf + b"agenda", "application/octet-stream"
    )
    t = threading.Thread(target=s.server.serve_forever, daemon=True)
    t.start()
    yield s
    s.server.shutdown()


def fetcher(sleeps: list[float] | None = None, **kw: Any) -> inv.Fetcher:
    f = inv.Fetcher(inv.Limits(delay_s=0, **kw), allow_private=True)
    f.sleep = (lambda s: sleeps.append(s)) if sleeps is not None else (lambda s: None)
    return f


def crawl(town: Site, sleeps: list[float] | None = None, **kw: Any) -> crawler.CrawlResult:
    limits = crawler.CrawlLimits(**{"max_depth": 10, "max_same_path": 5, **kw})
    f = fetcher(sleeps)
    try:
        return crawler.SiteCrawler(
            f, limits, pdf_hosts=["vendor.invalid"], log=lambda m: None
        ).crawl(town.base)
    finally:
        f.close()


def names(res: crawler.CrawlResult, on_site: bool = True) -> set[str]:
    return {p.url.split("/", 3)[-1] for p in res.pdfs if p.on_site is on_site}


def test_finds_every_pdf_the_site_links_to(town: Site) -> None:
    res = crawl(town)
    assert names(res) == {
        "docs/2024-06-agenda.pdf",
        "docs/in-sitemap-only.pdf",  # only in the sitemap
        "docs/orphan.pdf",  # on a page only the sitemap lists
        "docs/annual-report.pdf",  # shown in an iframe
        "docs/after-busy.pdf",  # behind a "busy, try again" answer
        "DocumentCenter/View/123/Budget-2025",  # no .pdf: the server says it is one
        "AgendaCenter/ViewFile/Agenda/_06102024-55",  # octet-stream that starts like a PDF
        "docs/fake.pdf",  # listed; the fetch finds it is a web page
        "town/item-9.pdf",  # on the agenda host named with pdf_hosts
    }
    assert names(res, on_site=False) == {"pub/w9.pdf"}  # another site's form: listed, left out
    assert res.summary()["elsewhere_by_host"] == {"www.irs.invalid": 1}
    budget = next(p for p in res.pdfs if "Budget" in p.url)
    assert (budget.how, budget.file_name, budget.link_text) == (
        "server says PDF",
        "Budget 2025.pdf",
        "Budget 2025",
    )
    agenda = next(p for p in res.pdfs if p.url.endswith("2024-06-agenda.pdf"))
    assert agenda.linked_from == 2  # the second link, with tracking and a fragment, is the same
    assert [d.kind for d in res.other_documents] == ["word"]
    assert res.stopped == "finished"


def test_politeness_and_safety(town: Site) -> None:
    sleeps: list[float] = []
    res = crawl(town, sleeps=sleeps)
    gets = [p for m, p in town.requests]
    assert all(m == "GET" for m, _ in town.requests)  # no form is ever sent
    assert not any(p.startswith("/private/") for p in gets)  # robots.txt
    assert not any(p.startswith("/login") for p in gets)  # no sign-in pages
    assert "/logo.png" not in gets
    assert town.got("/docs/2024-06-agenda.pdf") == 0  # .pdf links are listed, not downloaded
    assert town.got("/government") == 1  # the redirect to it doesn't read it twice
    assert not any("vendor.invalid" in p or "irs.invalid" in p for p in gets)
    assert res.delay_s == 2  # the site's Crawl-delay is longer than ours
    assert sleeps and max(sleeps) <= 2.0 and len(sleeps) >= res.requests - 3
    assert 0.0 in sleeps  # the 429's Retry-After: 0 pause
    assert res.not_read["robots.txt asks tools not to"] == 1
    assert res.not_read["sign-in, account or shopping page"] == 1
    assert res.not_read["too many versions of one page (calendar or filter)"] == 1
    assert res.not_read["deeper than the click limit"] == 1
    assert {"url": f"{town.base}/broken", "reason": "HTTP 500"} in res.errors


def test_limits_stop_the_walk(town: Site) -> None:
    res = crawl(town, max_pages=3)
    assert res.pages_read == 3 and res.stopped == "page limit"
    # document links don't use up the page budget
    assert any("DocumentCenter" in p.url for p in res.pdfs) or res.probes == 0
    res = crawl(town, max_documents=2)
    assert len(res.pdfs) == 2 and res.stopped == "PDF limit"
    t = iter(range(0, 10_000, 1000))
    f = fetcher()
    res = crawler.SiteCrawler(
        f, crawler.CrawlLimits(max_minutes=1), log=lambda m: None, clock=lambda: next(t)
    ).crawl(town.base)
    f.close()
    assert res.stopped == "time limit"


def test_robots_closing_the_site_or_failing(town: Site) -> None:
    town.routes["/robots.txt"] = (
        200,
        {"Content-Type": "text/plain"},
        b"User-agent: *\nDisallow: /\n",
    )
    res = crawl(town)
    assert res.pdfs == [] and "robots.txt" in res.stopped
    # RFC 9309: a server error for robots.txt means "don't read the site"
    town.routes["/robots.txt"] = (503, {}, b"")
    assert crawl(town).pdfs == []
    # a missing robots.txt means no rules
    del town.routes["/robots.txt"]
    assert crawl(town).pages_read > 3


def test_private_addresses_are_refused() -> None:
    f = inv.Fetcher(inv.Limits(delay_s=0))
    res = crawler.SiteCrawler(f, log=lambda m: None).crawl("http://127.0.0.1:9/")
    f.close()
    assert res.pdfs == [] and "public internet" in res.stopped


def test_addresses_and_links() -> None:
    n = crawler.normalize
    assert n("HTTPS://WWW.Town.GOV:443/a?utm_source=x&id=3#top") == "https://www.town.gov/a?id=3"
    assert n("http://town.gov") == "http://town.gov/"
    assert crawler.start_address("town.gov") == "https://town.gov/"
    assert crawler.key_of("http://t.gov/a") == crawler.key_of("https://t.gov/a")
    assert crawler.is_pdf_address("https://t.gov/file.ashx?name=Report.PDF")
    assert crawler.looks_like_document("https://t.gov/DocumentCenter/View/9/Plan")
    assert crawler._trap("https://t.gov/a/b/a/b/a/b")
    links = crawler.page_links(
        '<a href="x.pdf">One <b>file</b></a><a href="javascript:void(0)">no</a>'
        '<embed src="/e.pdf"><object data="o.pdf"></object>'
        '<meta http-equiv="refresh" content="0; url=/new">',
        "https://t.gov/dir/page",
    )
    assert links == [
        ("https://t.gov/dir/x.pdf", "One file"),
        ("https://t.gov/e.pdf", ""),
        ("https://t.gov/dir/o.pdf", ""),
        ("https://t.gov/new", ""),
    ]


def test_file_names() -> None:
    assert site_batch.name_for("https://t.gov/DocumentCenter/View/123/Budget-2025") == (
        "Budget-2025.pdf"
    )
    assert site_batch.name_for("https://t.gov/DocumentCenter/View/123") == "View-123.pdf"
    assert site_batch.name_for("https://t.gov/x", "Council Minutes.pdf") == "Council Minutes.pdf"
    assert site_batch.name_for("https://t.gov/docs/Annual%20Report.pdf") == "Annual Report.pdf"
    assert site_batch.name_for("https://t.gov/getfile.aspx?id=4") == "getfile.pdf"


def test_list_zips_and_client_batches(town: Site, tmp_path: Path) -> None:
    res = crawl(town)
    paths = crawler.write_list(res, tmp_path / "out")
    urls = paths["txt"].read_text().split()
    assert len(urls) == 9 and not any("irs.invalid" in u for u in urls)
    town.file("/docs/copy-of-agenda.pdf", town.pdf + b"2024-06-agenda.pdf", "application/pdf")
    urls = [u for u in urls if "vendor.invalid" not in u] + [f"{town.base}/docs/copy-of-agenda.pdf"]
    f = fetcher(max_mb=1)
    files = site_batch.download(urls, f, tmp_path / "work", log=lambda m: None)
    f.close()
    status = {fl.name: fl.status for fl in files}
    assert status["fake.pdf"] == "not a pdf"
    assert status["Budget 2025.pdf"] == "ok"
    assert status["copy-of-agenda.pdf"] == "same file"  # same bytes as the June agenda
    kept = [fl for fl in files if fl.status == "ok"]
    assert len(kept) == 7

    settings = Settings(max_files_per_batch=4, data_dir=tmp_path / "var")
    zips = site_batch.write_zips(files, tmp_path / "zips", settings)
    assert len(zips) == 2
    with zipfile.ZipFile(zips[0]) as z:
        assert len(z.namelist()) == 4 and all(n.endswith(".pdf") for n in z.namelist())

    store = JobStore(f"sqlite:///{tmp_path / 'jobs.db'}")
    storage = LocalStorage(tmp_path / "var", "test-secret", "http://localhost")
    client = store.create_client("Example Town", "hash", None, 5)
    queued: list[tuple[str, str]] = []
    added = site_batch.add_to_batches(
        files, client.id, settings, store, storage, lambda j, n: queued.append((j, n))
    )
    assert added.files == 5 and len(added.batches) == 2  # 5 a day for this client: 4 + 1
    assert len(added.left_over) == 2 and len(queued) == 5
    jobs = store.in_batch(added.batches[0])
    assert len(jobs) == 4 and all(storage.exists(j.upload_key) for j in jobs)
    assert jobs[0].status == "queued" and jobs[0].client_id == client.id
    store.update_client(client.id, revoked=True)
    with pytest.raises(ValueError, match="ended"):
        site_batch.add_to_batches(files, client.id, settings, store, storage, lambda j, n: None)


def test_command_line(town: Site, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    status, headers, robots = town.routes["/robots.txt"]
    town.routes["/robots.txt"] = (status, headers, robots.replace(b"Crawl-delay: 2\n", b""))
    out = tmp_path / "crawl"
    code = cli.main(
        ["crawl", town.base, "--out", str(out), "--delay", "0", "--max-depth", "10",
         "--pdfs-from", "vendor.invalid", "--allow-private"]
    )  # fmt: skip
    assert code == 0
    words = capsys.readouterr().out
    assert "9 PDF files on the site" in words and "www.irs.invalid (1)" in words
    assert (out / "pdfs.txt").exists() and (out / "crawl.json").exists()
    lines = (out / "pdfs.txt").read_text().split()
    (out / "local.txt").write_text("\n".join(u for u in lines if "invalid" not in u))
    code = cli.main(
        ["batch-from-list", str(out / "local.txt"), "--out", str(out), "--zip", "--delay", "0",
         "--allow-private"]
    )  # fmt: skip
    assert code == 0
    assert "7 PDF files fetched of 8 listed" in capsys.readouterr().out
    assert list((out / "zips").glob("*.zip"))
    inv_out = tmp_path / "inventory"
    code = cli.main(
        ["inventory", "--crawl", town.base, "--out", str(inv_out), "--delay", "0",
         "--allow-private", "--no-sandbox"]
    )  # fmt: skip
    assert code == 0
    assert "PDF files on the site" in capsys.readouterr().out
    assert (inv_out / "inventory.html").exists()


def test_busy_pause_reads_retry_after() -> None:
    f = fetcher()

    class R:
        def __init__(self, status: int, value: str) -> None:
            self.status_code = status
            self.headers = {"retry-after": value}

    later = (datetime.now(UTC) + timedelta(seconds=30)).strftime("%a, %d %b %Y %H:%M:%S GMT")
    assert f._busy_pause(R(200, "5")) is None  # type: ignore[arg-type]
    assert f._busy_pause(R(429, "5")) == 5  # type: ignore[arg-type]
    assert f._busy_pause(R(503, "9999")) == 120  # type: ignore[arg-type]
    assert 20 < (f._busy_pause(R(429, later)) or 0) <= 30  # type: ignore[arg-type]
    assert f._busy_pause(R(429, "soon")) == 30  # type: ignore[arg-type]
    f.close()
