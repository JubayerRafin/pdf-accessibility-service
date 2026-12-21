"""An inventory of a town's PDFs: what is on its website, what kind each file is, and how far
each is from being usable with a screen reader (pilot review #10, competitors.md).

A clerk can't decide what to fix before knowing what there is. This reads a sitemap, a few
pages, or a list of links, downloads each PDF (one at a time, politely, within limits), looks
at it without changing it, and writes a CSV, a JSON file and an accessible HTML page.

Safety: only http and https; robots.txt is respected; addresses that resolve to private,
loopback or link-local networks are refused (the command may run on the server); downloads
stop at a size limit; each file is read in a limited child process (ADR 17). Requests name
no person, only a generic client.
"""

from __future__ import annotations

import csv
import html
import ipaddress
import json
import re
import shutil
import socket
import tempfile
import time
import urllib.robotparser
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urljoin, urlparse

import httpx

USER_AGENT = "pdf-accessibility-inventory/1.0"
KINDS = (
    ("agenda", ("agenda",)),
    ("minutes", ("minutes",)),
    ("ordinance", ("ordinance", "ord-", "ord_")),
    ("resolution", ("resolution", "reso")),
    ("staff report", ("staff-report", "staff report", "staffreport")),
    ("notice", ("notice", "hearing")),
    ("form", ("form", "application", "permit", "registration")),
    ("budget", ("budget", "financial", "audit", "cafr", "acfr")),
    ("map", ("map", "zoning")),
    ("plan", ("plan", "study", "report")),
    ("newsletter", ("newsletter", "bulletin")),
)


class Refused(Exception):
    """An address this tool will not fetch."""


@dataclass
class Limits:
    max_files: int = 500
    max_pages_crawled: int = 100  # HTML pages read to find links
    max_mb: int = 50
    delay_s: float = 1.0
    timeout_s: float = 30.0
    check_wall_s: int = 60
    check_memory_mb: int = 1200


@dataclass
class FileFacts:
    url: str
    name: str
    kind: str = "other"
    status: str = (
        "checked"  # checked | too large | not a pdf | password | damaged | error | refused
    )
    pages: int | None = None
    bytes: int | None = None
    tagged: bool = False
    title: bool = False
    language: str = ""
    scanned_pages: int = 0  # pages that are pictures of paper with no text
    text_layer_pages: int = 0  # scans with hidden text from text recognition
    form_fields: bool = False
    created: str = ""  # ISO date from the file
    modified: str = ""  # ISO date from the file or the server
    before_compliance_date: bool | None = None
    verdict: str = ""
    problems: list[str] = field(default_factory=list)


# ------------------------------------------------------------------------ fetching


def _public(host: str) -> None:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise Refused(f"{host} could not be found") from exc
    for info in infos:
        addr = ipaddress.ip_address(info[4][0])
        if not addr.is_global:
            raise Refused(f"{host} is not on the public internet")


class Fetcher:
    """Polite HTTP: robots.txt (RFC 9309, with its Crawl-delay), one request at a time with a
    delay per site, a pause when the site says it is busy, public addresses only, only GET."""

    def __init__(
        self, limits: Limits, allow_private: bool = False, user_agent: str = USER_AGENT
    ) -> None:
        self.limits = limits
        self.allow_private = allow_private
        self.user_agent = user_agent
        self.client = httpx.Client(
            headers={"User-Agent": user_agent},
            timeout=limits.timeout_s,
            follow_redirects=False,
        )
        self._robots: dict[str, urllib.robotparser.RobotFileParser] = {}
        self._last: dict[str, float] = {}
        self.requests = 0  # every request sent, robots.txt included
        self.sleep: Callable[[float], None] = time.sleep  # tests replace it

    def close(self) -> None:
        self.client.close()

    def robots(self, origin: str) -> urllib.robotparser.RobotFileParser:
        """The site's rules. RFC 9309: a 4xx answer means no rules; a 5xx answer or no answer
        means the site can't say, so nothing is read there."""
        if origin not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self._get(f"{origin}/robots.txt", check=False)
                if 200 <= r.status_code < 300:
                    rp.parse(r.text[:500_000].splitlines())
                elif 400 <= r.status_code < 500:
                    rp.parse([])
                else:
                    rp.parse(["User-agent: *", "Disallow: /"])
            except Refused:
                rp.parse([])  # the page itself is refused for the same reason
            except httpx.HTTPError:
                rp.parse(["User-agent: *", "Disallow: /"])
            self._robots[origin] = rp
        return self._robots[origin]

    def delay(self, origin: str) -> float:
        """Seconds between requests to one site: ours, or the site's Crawl-delay if longer."""
        asked = self._robots[origin].crawl_delay(self.user_agent) if origin in self._robots else 0
        try:
            return max(self.limits.delay_s, float(asked or 0))
        except (TypeError, ValueError):
            return self.limits.delay_s

    def _check(self, url: str) -> None:
        u = urlparse(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise Refused(f"only web addresses are read: {url}")
        if not self.allow_private:
            _public(u.hostname)
        rp = self.robots(f"{u.scheme}://{u.netloc}")
        if not rp.can_fetch(self.user_agent, url):
            raise Refused(f"the site's robots.txt asks tools not to read {u.path}")

    def _wait(self, url: str) -> None:
        u = urlparse(url)
        origin = f"{u.scheme}://{u.netloc}"
        gap = self.delay(origin) - (time.monotonic() - self._last.get(origin, -1e9))
        if gap > 0:
            self.sleep(gap)
        self._last[origin] = time.monotonic()
        self.requests += 1

    def _busy_pause(self, r: httpx.Response) -> float | None:
        """How long to wait when the site says it is busy (429 or 503), at most two minutes."""
        if r.status_code not in (429, 503):
            return None
        value = r.headers.get("retry-after", "").strip()
        if value.isdigit():
            return min(float(value), 120.0)
        when = _http_date_time(value)
        if when is not None:
            return min(max((when - datetime.now(UTC)).total_seconds(), 0.0), 120.0)
        return 30.0

    def _get(self, url: str, check: bool = True) -> httpx.Response:
        paused = False
        for _ in range(6):  # follow redirects ourselves, checking each address
            if check:
                self._check(url)
            elif not self.allow_private:
                _public(urlparse(url).hostname or "")
            self._wait(url)
            r = self.client.get(url)
            if r.is_redirect and "location" in r.headers:
                url = urljoin(url, r.headers["location"])
                continue
            pause = self._busy_pause(r)
            if pause is not None and not paused:
                paused = True
                self.sleep(pause)
                continue
            return r
        raise Refused(f"too many redirects: {url}")

    def text(self, url: str) -> str:
        r = self._get(url)
        r.raise_for_status()
        return r.text[:5_000_000]

    def open(
        self,
        url: str,
        read_text: Callable[[str], bool],
        max_bytes: int = 5_000_000,
        known: Callable[[str], bool] | None = None,
    ) -> Opened:
        """One GET. The body is read only when `read_text(content type)` says so (a page or a
        sitemap), up to `max_bytes`; for anything else only its first kilobyte is read, which
        is enough to tell a PDF, and the connection is closed. A redirect to an address that
        `known` says was already read is not followed (status 0)."""
        paused = False
        for _ in range(6):
            self._check(url)
            self._wait(url)
            with self.client.stream("GET", url) as r:
                if r.is_redirect and "location" in r.headers:
                    url = urljoin(url, r.headers["location"])
                    if known is not None and known(url):
                        return Opened(url=url, status=0, content_type="")
                    continue
                pause = self._busy_pause(r)
                if pause is not None and not paused:
                    paused = True
                    self.sleep(pause)
                    continue
                ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
                length = r.headers.get("content-length", "")
                out = Opened(
                    url=url,
                    status=r.status_code,
                    content_type=ctype,
                    length=int(length) if length.isdigit() else None,
                    file_name=_disposition_name(r.headers.get("content-disposition", "")),
                    last_modified=_http_date(r.headers.get("last-modified", "")),
                )
                if r.status_code >= 400:
                    return out
                body = bytearray()
                cap = max_bytes if read_text(ctype) else 1024
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) >= cap:
                        break
                out.head = bytes(body[:1024])
                if read_text(ctype):
                    out.body = bytes(body[:max_bytes])
                    out.text = bytes(body[:max_bytes]).decode(r.encoding or "utf-8", "replace")
                return out
        raise Refused(f"too many redirects: {url}")

    def download(self, url: str, dest: Path) -> tuple[int, str]:
        """Save a file, stopping at the size limit. Returns (bytes, Last-Modified date)."""
        size, modified, _ = self.download_named(url, dest)
        return size, modified

    def download_named(self, url: str, dest: Path) -> tuple[int, str, str]:
        """Like `download`, also returning the file name the server gives, if any."""
        cap = self.limits.max_mb * 1024 * 1024
        paused = False
        for _ in range(6):
            self._check(url)
            self._wait(url)
            with self.client.stream("GET", url) as r:
                if r.is_redirect and "location" in r.headers:
                    url = urljoin(url, r.headers["location"])
                    continue
                pause = self._busy_pause(r)
                if pause is not None and not paused:
                    paused = True
                    self.sleep(pause)
                    continue
                r.raise_for_status()
                size = 0
                with dest.open("wb") as fh:
                    for chunk in r.iter_bytes():
                        size += len(chunk)
                        if size > cap:
                            raise Refused(f"larger than {self.limits.max_mb} MB")
                        fh.write(chunk)
                return (
                    size,
                    _http_date(r.headers.get("last-modified", "")),
                    _disposition_name(r.headers.get("content-disposition", "")),
                )
        raise Refused(f"too many redirects: {url}")


@dataclass
class Opened:
    """What one GET answered: where it ended, what it is, and the page text if one was read."""

    url: str
    status: int
    content_type: str
    length: int | None = None
    file_name: str = ""
    last_modified: str = ""
    head: bytes = b""
    body: bytes = b""  # what was read, when the text was asked for
    text: str | None = None


def _disposition_name(value: str) -> str:
    """The file name in a Content-Disposition header (filename* first), or ""."""
    m = re.search(r"filename\*\s*=\s*[^']*'[^']*'([^;]+)", value, re.I)
    if m:
        from urllib.parse import unquote

        return unquote(m.group(1).strip().strip('"'))
    m = re.search(r'filename\s*=\s*"([^"]*)"', value, re.I) or re.search(
        r"filename\s*=\s*([^;]+)", value, re.I
    )
    return m.group(1).strip() if m else ""


def _http_date_time(value: str) -> datetime | None:
    from email.utils import parsedate_to_datetime

    try:
        when = parsedate_to_datetime(value) if value else None
    except (TypeError, ValueError):
        return None
    if when is not None and when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return when


def _http_date(value: str) -> str:
    from email.utils import parsedate_to_datetime

    try:
        return parsedate_to_datetime(value).date().isoformat() if value else ""
    except (TypeError, ValueError):
        return ""


# ------------------------------------------------------------------------ finding PDFs


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)


def _is_pdf(url: str) -> bool:
    path = urlparse(url).path.lower()
    return path.endswith(".pdf") or "/pdf/" in path or ".pdf?" in url.lower()


def links_in(page_html: str, base: str) -> list[str]:
    p = _Links()
    p.feed(page_html)
    return [urldefrag(urljoin(base, h))[0] for h in p.links]


def sitemap_urls(xml_text: str) -> tuple[list[str], list[str]]:
    """(page addresses, child sitemap addresses) from a sitemap or sitemap index."""
    try:
        root = ET.fromstring(xml_text.encode()[:5_000_000])  # noqa: S314 (no entities expanded)
    except ET.ParseError:
        return [], []
    locs = [e.text.strip() for e in root.iter() if e.tag.endswith("loc") and e.text]
    if root.tag.endswith("sitemapindex"):
        return [], locs
    return locs, []


def find_pdfs(
    fetcher: Fetcher,
    sitemaps: Iterable[str] = (),
    pages: Iterable[str] = (),
    urls: Iterable[str] = (),
    log: Callable[[str], None] = print,
) -> list[str]:
    """PDF addresses on the same sites as the starting points, in the order found, once each."""
    limits = fetcher.limits
    found: dict[str, None] = {}
    hosts: set[str] = set()

    def add(u: str) -> None:
        if len(found) < limits.max_files:
            found.setdefault(u, None)

    for u in urls:
        add(u.strip())
    todo_maps = list(sitemaps)
    seen_maps: set[str] = set()
    todo_pages = list(pages)
    for start in [*todo_maps, *todo_pages]:
        hosts.add(urlparse(start).netloc)
    while todo_maps and len(seen_maps) < 50:
        sm = todo_maps.pop(0)
        if sm in seen_maps:
            continue
        seen_maps.add(sm)
        try:
            locs, children = sitemap_urls(fetcher.text(sm))
        except (httpx.HTTPError, Refused) as exc:
            log(f"sitemap skipped: {sm} ({exc})")
            continue
        todo_maps += children
        for loc in locs:
            if _is_pdf(loc):
                add(loc)
            elif len(todo_pages) < limits.max_pages_crawled:
                todo_pages.append(loc)
    read = 0
    seen_pages: set[str] = set()
    while todo_pages and read < limits.max_pages_crawled and len(found) < limits.max_files:
        page = todo_pages.pop(0)
        if page in seen_pages:
            continue
        seen_pages.add(page)
        read += 1
        try:
            body = fetcher.text(page)
        except (httpx.HTTPError, Refused) as exc:
            log(f"page skipped: {page} ({exc})")
            continue
        for link in links_in(body, page):
            if urlparse(link).netloc not in hosts:
                continue  # stay on the town's own site
            if _is_pdf(link):
                add(link)
    return list(found)


# ------------------------------------------------------------------------ looking at a PDF


def kind_of(name: str, title: str = "") -> str:
    text = f"{name} {title}".lower().replace("_", "-")
    for kind, words in KINDS:
        if any(w in text for w in words):
            return kind
    return "other"


def _pdf_date(value: Any) -> str:
    m = re.match(r"D:(\d{4})(\d{2})?(\d{2})?", str(value or ""))
    if not m:
        return ""
    try:
        return date(int(m.group(1)), int(m.group(2) or 1), int(m.group(3) or 1)).isoformat()
    except ValueError:
        return ""


def check_file(path: str) -> dict[str, Any]:
    """Facts about one PDF, without changing it (run in a limited child)."""
    import pikepdf

    from a11y_engine.ocr.detect import scan_file

    out: dict[str, Any] = {}
    try:
        pdf = pikepdf.open(path)
    except pikepdf.PasswordError:
        return {"status": "password"}
    except Exception:
        return {"status": "damaged"}
    with pdf:
        root = pdf.Root
        mark = root.get("/MarkInfo")
        out["pages"] = len(pdf.pages)
        out["tagged"] = "/StructTreeRoot" in root and bool(
            isinstance(mark, pikepdf.Dictionary) and mark.get("/Marked", False)
        )
        info = pdf.docinfo
        title = str(info.get("/Title", "")).strip()
        out["title_text"] = title
        out["title"] = bool(title) and not re.match(
            r"^(microsoft word - |untitled|document\d*$)", title.lower()
        )
        out["language"] = str(root.get("/Lang", "")).strip()
        out["form_fields"] = bool(root.get("/AcroForm") and root.AcroForm.get("/Fields"))
        out["created"] = _pdf_date(info.get("/CreationDate"))
        out["modified"] = _pdf_date(info.get("/ModDate"))
    scans = scan_file(Path(path), max_pages=200)
    out["scanned_pages"] = sum(1 for s in scans if s.kind == "scan")
    out["text_layer_pages"] = sum(1 for s in scans if s.kind == "scan_with_layer")
    out["status"] = "checked"
    return out


def verdict(f: FileFacts) -> tuple[str, list[str]]:
    """A plain verdict and what is wrong, from the facts; never "compliant"."""
    if f.status != "checked":
        return {
            "password": "Locked with a password",
            "damaged": "Can't be opened",
            "too large": "Too large to check here",
            "not a pdf": "Not a PDF",
            "refused": "Not read",
        }.get(f.status, "Not checked"), []
    problems = []
    if f.pages and f.scanned_pages == f.pages:
        problems.append("a scan with no text: a screen reader finds nothing to read")
    elif f.scanned_pages:
        problems.append(f"{f.scanned_pages} page(s) are pictures with no text")
    if not f.tagged:
        problems.append("no tags: no headings, lists or reading order for a screen reader")
    if not f.title:
        problems.append("no real title")
    if not f.language:
        problems.append("no language set")
    if f.form_fields:
        problems.append("has form fields to label")
    if not problems:
        return "Tagged; still needs a person's check", []
    if f.scanned_pages or not f.tagged:
        return "Needs a full fix", problems
    return "Needs small fixes", problems


# ------------------------------------------------------------------------ the whole run


def inventory(
    pdf_urls: list[str],
    fetcher: Fetcher,
    compliance_date: date,
    sandboxed: bool = True,
    log: Callable[[str], None] = print,
) -> list[FileFacts]:
    from a11y_engine import sandbox

    work = Path(tempfile.mkdtemp(prefix="inventory-"))
    out: list[FileFacts] = []
    try:
        for n, url in enumerate(pdf_urls, 1):
            name = Path(urlparse(url).path).name or url
            f = FileFacts(url=url, name=name, kind=kind_of(name))
            log(f"[{n}/{len(pdf_urls)}] {name}")
            dest = work / "file.pdf"
            server_date = ""
            try:
                f.bytes, server_date = fetcher.download(url, dest)
            except Refused as exc:
                f.status = "too large" if "larger than" in str(exc) else "refused"
                f.problems = [str(exc)]
            except httpx.HTTPError as exc:
                f.status, f.problems = "error", [type(exc).__name__]
            if f.status == "checked":
                with dest.open("rb") as fh:
                    head = fh.read(1024)
                if b"%PDF-" not in head:
                    f.status = "not a pdf"
            if f.status == "checked":
                if sandboxed:
                    box = work / "box"
                    box.mkdir(exist_ok=True)
                    res = sandbox.run(
                        "a11y_engine.inventory:check_file",
                        {"path": str(dest)},
                        sandbox.Limits(
                            wall_s=fetcher.limits.check_wall_s,
                            memory_mb=fetcher.limits.check_memory_mb,
                        ),
                        box,
                    )
                    facts = res.value if res.ok else {"status": "damaged"}
                else:
                    facts = check_file(str(dest))
                title = str(facts.pop("title_text", ""))
                for k, v in facts.items():
                    setattr(f, k, v)
                f.kind = kind_of(name, title)
            f.modified = f.modified or server_date
            when = f.modified or f.created
            if when:
                f.before_compliance_date = date.fromisoformat(when) < compliance_date
            f.verdict, more = verdict(f)
            f.problems = f.problems or more
            out.append(f)
            dest.unlink(missing_ok=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return out


def summary(files: list[FileFacts]) -> dict[str, Any]:
    checked = [f for f in files if f.status == "checked"]
    by_verdict: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    for f in files:
        by_verdict[f.verdict] = by_verdict.get(f.verdict, 0) + 1
        by_kind[f.kind] = by_kind.get(f.kind, 0) + 1
    return {
        "files": len(files),
        "checked": len(checked),
        "pages": sum(f.pages or 0 for f in checked),
        "untagged": sum(1 for f in checked if not f.tagged),
        "scans": sum(1 for f in checked if f.scanned_pages),
        "older_than_compliance_date": sum(1 for f in files if f.before_compliance_date),
        "by_verdict": dict(sorted(by_verdict.items(), key=lambda kv: -kv[1])),
        "by_kind": dict(sorted(by_kind.items(), key=lambda kv: -kv[1])),
    }


def write_reports(
    files: list[FileFacts], out_dir: Path, site: str, compliance_date: date
) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    s = summary(files)
    paths = {
        "json": out_dir / "inventory.json",
        "csv": out_dir / "inventory.csv",
        "html": out_dir / "inventory.html",
    }
    made = datetime.now(UTC).date().isoformat()
    paths["json"].write_text(
        json.dumps(
            {
                "site": site,
                "made": made,
                "compliance_date": compliance_date.isoformat(),
                "summary": s,
                "files": [asdict(f) for f in files],
            },
            indent=1,
        )
    )
    cols = [
        "name", "kind", "verdict", "pages", "tagged", "title", "language", "scanned_pages",
        "form_fields", "modified", "before_compliance_date", "problems", "url",
    ]  # fmt: skip
    with paths["csv"].open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for f in files:
            row = asdict(f)
            row["problems"] = "; ".join(f.problems)
            w.writerow([row[c] for c in cols])
    paths["html"].write_text(_html(files, s, site, made, compliance_date))
    return paths


def _html(files: list[FileFacts], s: dict[str, Any], site: str, made: str, cdate: date) -> str:
    e = html.escape

    def yes(v: bool) -> str:
        return "Yes" if v else "No"

    rows = "\n".join(
        "<tr>"
        f'<th scope="row"><a href="{e(f.url)}">{e(f.name)}</a></th>'
        f"<td>{e(f.kind)}</td><td>{e(f.verdict)}</td><td>{f.pages or ''}</td>"
        f"<td>{yes(f.tagged)}</td><td>{e(f.modified or f.created)}</td>"
        f"<td>{'; '.join(e(p) for p in f.problems)}</td>"
        "</tr>"
        for f in files
    )
    verdicts = "".join(f"<li>{e(k)}: {v}</li>" for k, v in s["by_verdict"].items())
    kinds = "".join(f"<li>{e(k)}: {v}</li>" for k, v in s["by_kind"].items())
    style = (
        "body{font-family:system-ui,sans-serif;margin:2rem;line-height:1.5;color:#111}"
        "table{border-collapse:collapse;width:100%}"
        "th,td{border:1px solid #888;padding:.35rem .5rem;text-align:left;vertical-align:top}"
        "caption{text-align:left;font-weight:600;padding:.5rem 0}a{color:#0645ad}"
    )
    head = "".join(
        f'<th scope="col">{c}</th>'
        for c in ("File", "Kind", "Verdict", "Pages", "Tagged", "Date", "What is wrong")
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PDF inventory: {e(site)}</title><style>{style}</style></head>
<body><main>
<h1>PDF inventory: {e(site)}</h1>
<p>Made {e(made)}. {s["files"]} PDF files found, {s["checked"]} opened and looked at
({s["pages"]} pages). These are quick machine checks of each file, not a full accessibility
test, and no file was changed.</p>
<h2>What stands out</h2>
<ul><li>{s["untagged"]} files have no tags, so a screen reader reads them with no headings,
lists or reading order.</li>
<li>{s["scans"]} files hold scanned pages; pages with no text can't be read aloud at all.</li>
<li>{s["older_than_compliance_date"]} files are dated before {e(cdate.isoformat())}. Under the
ADA Title II rule, older files kept only for reference, unchanged, in an area marked as archived
may not need fixing; each needs a person's decision.</li></ul>
<h2>By verdict</h2><ul>{verdicts}</ul>
<h2>By kind of document</h2><ul>{kinds}</ul>
<h2>Every file</h2>
<table><caption>Files found on {e(site)}</caption>
<thead><tr>{head}</tr></thead>
<tbody>
{rows}
</tbody></table>
</main></body></html>
"""
