"""Find every PDF a client's website links to, from one address (ADR 20).

Give it the site's address. It reads robots.txt and the sitemaps it names, then walks the site's
own pages from the home page, nearest first, and lists every PDF they link to, with the page that
links it. Pages are read one at a time, a second apart or slower if robots.txt asks; only GET is
sent, nothing is signed in to and no form is filled in. Links that might be documents but don't
end in ``.pdf`` (CivicPlus ``/DocumentCenter/View/123/Name``, agenda systems) are asked once
what they are and counted apart from pages, so they never use up the page budget.

The list feeds the existing flow: `write_list` (pdfs.txt for ``inventory --urls-file``, a CSV and
JSON), `download` and `write_zips` (ZIPs the upload page takes as a batch), or
`site_batch.add_to_batches` (a pilot client's batches on the server).
"""

from __future__ import annotations

import csv
import gzip
import heapq
import io
import json
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import parse_qsl, unquote, urldefrag, urlencode, urljoin, urlparse, urlunparse

import httpx

from a11y_engine.inventory import Fetcher, Opened, Refused, sitemap_urls

PAGE_TYPES = ("text/html", "application/xhtml+xml")
XML_TYPES = ("application/xml", "text/xml", "application/x-gzip", "application/gzip")
PDF_TYPES = ("application/pdf", "application/x-pdf", "application/acrobat")
OTHER_DOCS = {
    ".doc": "word",
    ".docx": "word",
    ".rtf": "word",
    ".odt": "word",
    ".xls": "spreadsheet",
    ".xlsx": "spreadsheet",
    ".ods": "spreadsheet",
    ".ppt": "slides",
    ".pptx": "slides",
    ".odp": "slides",
}
OTHER_DOC_TYPES = {
    "application/msword": "word",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "word",
    "application/rtf": "word",
    "application/vnd.ms-excel": "spreadsheet",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "spreadsheet",
    "application/vnd.ms-powerpoint": "slides",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "slides",
}
# never asked for: pictures, sound, video, code, fonts, archives and other files that hold no page
SKIP_EXT = frozenset(
    [
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".webp",
        ".svg",
        ".bmp",
        ".tif",
        ".tiff",
        ".ico",
        ".heic",
        ".avif",
        ".mp3",
        ".wav",
        ".m4a",
        ".ogg",
        ".mp4",
        ".mov",
        ".avi",
        ".wmv",
        ".webm",
        ".m4v",
        ".flv",
        ".css",
        ".js",
        ".mjs",
        ".json",
        ".map",
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".eot",
        ".zip",
        ".rar",
        ".7z",
        ".gz",
        ".tgz",
        ".exe",
        ".msi",
        ".dmg",
        ".apk",
        ".iso",
        ".ics",
        ".vcf",
        ".kml",
        ".kmz",
        ".shp",
        ".dwg",
        ".txt",
        ".csv",
        ".xml",
        ".rss",
        ".atom",
        ".eps",
        ".ai",
        ".psd",
        ".swf",
    ]
)
# document handlers of common local-government website systems: they serve a file, not a page
DOCUMENT_PATHS = re.compile(
    r"/(documentcenter/view|archivecenter/viewfile|agendacenter/viewfile|"
    r"formcenter/.*/download|downloadfile|download\.aspx|filedownload|view\.ashx|"
    r"metaviewer\.php|docview\.aspx|electronicfile\.aspx|showdocument|showpublisheddocument|"
    r"getattachment|filestorage|file\.ashx|getfile)",
    re.I,
)
# never read: pages for signing in or out, accounts, shopping, printing or sharing
NEVER = re.compile(
    r"(^|/)(log-?in|log-?out|sign-?in|sign-?out|sign-?up|register|my-?account|account|"
    r"admin|wp-admin|wp-login\.php|user/(login|register|password)|cart|checkout|basket|"
    r"cdn-cgi)(/|$|\?|\.)",
    re.I,
)
TRACKING = re.compile(r"^(utm_.*|fbclid|gclid|msclkid|mc_cid|mc_eid|_ga|sessionid|phpsessid|sid)$")
DOCUMENT_RANK = -1000  # links that may be documents are asked first: they cost no page
PROMISING = re.compile(
    r"agenda|minute|document|form|budget|archive|ordinance|resolution|meeting|council|"
    r"report|plan|notice|publication|permit|department|board|commission|library|download",
    re.I,
)


@dataclass
class CrawlLimits:
    max_pages: int = 2000  # HTML pages read
    max_documents: int = 2000  # PDFs listed
    max_probes: int = 4000  # links asked what they are (document handlers, odd addresses)
    max_depth: int = 20  # clicks from the home page
    max_minutes: float = 60.0
    max_same_path: int = 25  # pages with one path and different queries (calendars, filters)
    max_url_length: int = 2000
    max_page_mb: int = 5
    max_errors_in_a_row: int = 25


@dataclass
class FoundPDF:
    url: str
    found_on: str  # the first page that links it, or "sitemap"
    link_text: str = ""
    on_site: bool = True  # False: the site links it but another site holds it (not counted)
    how: str = "link ends in .pdf"  # or "server says PDF", "file starts like a PDF", "sitemap"
    size_bytes: int | None = None  # when the server said
    file_name: str = ""  # when the server named it
    linked_from: int = 1  # how many pages link it


@dataclass
class OtherDocument:
    url: str
    kind: str  # word | spreadsheet | slides
    found_on: str
    link_text: str = ""


@dataclass
class CrawlResult:
    start: str
    hosts: list[str]
    pdfs: list[FoundPDF] = field(default_factory=list)
    other_documents: list[OtherDocument] = field(default_factory=list)
    sitemaps: list[str] = field(default_factory=list)
    pages_read: int = 0
    probes: int = 0
    requests: int = 0
    seconds: float = 0.0
    stopped: str = "finished"  # or: page limit, PDF limit, time limit, site stopped answering
    not_read: dict[str, int] = field(default_factory=dict)  # reason -> count
    errors: list[dict[str, str]] = field(default_factory=list)  # first 50
    delay_s: float = 0.0  # seconds between requests the site got

    def summary(self) -> dict[str, Any]:
        return {
            "start": self.start,
            "pdfs": len(self.pdfs),
            "pdfs_on_site": sum(p.on_site for p in self.pdfs),
            "pdfs_elsewhere": sum(not p.on_site for p in self.pdfs),
            "other_documents": len(self.other_documents),
            "pages_read": self.pages_read,
            "probes": self.probes,
            "requests": self.requests,
            "minutes": round(self.seconds / 60, 1),
            "stopped": self.stopped,
            "not_read": self.not_read,
            "elsewhere_by_host": self.elsewhere_by_host(),
        }

    def elsewhere_by_host(self) -> dict[str, int]:
        """Other sites holding PDFs this site links to, most first (an agenda system may be the
        town's own: name it with --pdfs-from to count its files)."""
        by: dict[str, int] = {}
        for p in self.pdfs:
            if not p.on_site:
                h = urlparse(p.url).hostname or ""
                by[h] = by.get(h, 0) + 1
        return dict(sorted(by.items(), key=lambda kv: -kv[1]))


# ------------------------------------------------------------------------ addresses


def normalize(url: str) -> str:
    """One spelling per address: no fragment, lower-case scheme and host, no default port, no
    tracking parameters, "/" for an empty path."""
    url, _ = urldefrag(url.strip())
    u = urlparse(url)
    scheme = u.scheme.lower()
    host = (u.hostname or "").lower().rstrip(".")
    port = u.port if u.port and (scheme, u.port) not in (("http", 80), ("https", 443)) else None
    netloc = f"{host}:{port}" if port else host
    path = re.sub(r";jsessionid=[^/?]*", "", u.path, flags=re.I) or "/"
    query = urlencode(
        [
            (k, v)
            for k, v in parse_qsl(u.query, keep_blank_values=True)
            if not TRACKING.match(k.lower())
        ]
    )
    return urlunparse((scheme, netloc, path, "", query, ""))


def key_of(url: str) -> str:
    """The same page over http and https is one page."""
    return url.split("://", 1)[-1]


def start_address(site: str) -> str:
    site = site.strip()
    if "://" not in site:
        site = f"https://{site}"
    return normalize(site)


def twin(host: str) -> str:
    """example.gov <-> www.example.gov"""
    return host[4:] if host.startswith("www.") else f"www.{host}"


def extension(url: str) -> str:
    return PurePosixPath(unquote(urlparse(url).path)).suffix.lower()


def is_pdf_address(url: str) -> bool:
    u = urlparse(url)
    return (
        u.path.lower().endswith(".pdf")
        or ".pdf?" in url.lower()
        or (
            # /file.ashx?name=report.pdf and the like
            any(v.lower().endswith(".pdf") for _, v in parse_qsl(u.query))
        )
    )


def looks_like_document(url: str) -> bool:
    return bool(DOCUMENT_PATHS.search(urlparse(url).path))


def _trap(url: str) -> bool:
    """Paths that repeat themselves (/a/b/a/b/a/b): a relative link pointing into itself."""
    parts = [p for p in urlparse(url).path.split("/") if p]
    if len(parts) > 15:
        return True
    return any(parts.count(p) >= 3 for p in set(parts))


# ------------------------------------------------------------------------ reading a page


class _Links(HTMLParser):
    """Links a person can follow or a page shows: <a>, <area>, frames, embedded files, a
    <link> to a PDF and a meta refresh, with the words of each <a>."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.base = ""
        self.found: list[tuple[str, str]] = []  # (address, words)
        self._open: int | None = None  # index of the <a> whose words are being read

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: (v or "") for k, v in attrs}
        if tag == "base" and a.get("href") and not self.base:
            self.base = a["href"]
        elif tag in ("a", "area") and a.get("href"):
            words = a.get("aria-label") or a.get("title") or a.get("alt") or ""
            self.found.append((a["href"], words))
            if tag == "a":
                self._open = len(self.found) - 1
        elif tag in ("iframe", "frame", "embed") and a.get("src"):
            self.found.append((a["src"], a.get("title", "")))
        elif tag == "object" and a.get("data"):
            self.found.append((a["data"], a.get("title", "")))
        elif tag == "link" and a.get("href") and "pdf" in a.get("type", "").lower():
            self.found.append((a["href"], a.get("title", "")))
        elif tag == "meta" and a.get("http-equiv", "").lower() == "refresh":
            m = re.search(r"url\s*=\s*['\"]?([^'\";]+)", a.get("content", ""), re.I)
            if m:
                self.found.append((m.group(1), ""))

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self._open = None

    def handle_data(self, data: str) -> None:
        if self._open is not None:
            href, words = self.found[self._open]
            if len(words) < 200:
                self.found[self._open] = (href, (words + " " + data).strip()[:200])


def page_links(html_text: str, page_url: str) -> list[tuple[str, str]]:
    """(absolute normalized address, link words) for every web link on a page."""
    p = _Links()
    try:
        p.feed(html_text)
        p.close()
    except Exception:  # noqa: S110 (a broken page gives what was read before it broke)
        pass
    base = urljoin(page_url, p.base) if p.base else page_url
    out = []
    for href, words in p.found:
        href = href.strip()
        if not href or href.lower().startswith(("mailto:", "tel:", "javascript:", "data:", "#")):
            continue
        absolute = urljoin(base, href)
        if urlparse(absolute).scheme in ("http", "https"):
            out.append((normalize(absolute), re.sub(r"\s+", " ", words).strip()))
    return out


# ------------------------------------------------------------------------ the crawl


class SiteCrawler:
    def __init__(
        self,
        fetcher: Fetcher,
        limits: CrawlLimits | None = None,
        extra_hosts: Iterable[str] = (),
        subdomains: bool = False,
        pdf_hosts: Iterable[str] = (),
        log: Callable[[str], None] = print,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.f = fetcher
        self.limits = limits or CrawlLimits()
        self.hosts: set[str] = {h.lower() for h in extra_hosts}
        self.subdomains = subdomains
        self.pdf_hosts = {h.lower().strip(".") for h in pdf_hosts if h.strip(".")}
        self.log = log
        self.clock = clock
        self._base = ""

    # scope -------------------------------------------------------------

    def on_site(self, url: str) -> bool:
        host = (urlparse(url).hostname or "").lower()
        if host in self.hosts:
            return True
        return self.subdomains and bool(self._base) and host.endswith("." + self._base)

    def counts(self, url: str) -> bool:
        """A PDF the client answers for: on the site, or on a host named for its PDFs (an
        agenda system the town pays for). Other sites' PDFs are listed but left out."""
        host = (urlparse(url).hostname or "").lower()
        return self.on_site(url) or any(host == h or host.endswith("." + h) for h in self.pdf_hosts)

    def robots_allow(self, url: str) -> bool:
        u = urlparse(url)
        try:
            rp = self.f.robots(f"{u.scheme}://{u.netloc}")
        except Refused:
            return False
        return rp.can_fetch(self.f.user_agent, url)

    def _add_host(self, host: str) -> None:
        host = host.lower()
        self.hosts |= {host, twin(host)}
        if not self._base:
            self._base = host[4:] if host.startswith("www.") else host

    # the walk ----------------------------------------------------------

    def crawl(self, site: str) -> CrawlResult:
        start = start_address(site)
        self._add_host(urlparse(start).hostname or "")
        res = CrawlResult(start=start, hosts=[])
        lim = self.limits
        began = self.clock()
        requests_before = self.f.requests
        pdfs: dict[str, FoundPDF] = {}
        others: dict[str, OtherDocument] = {}
        seen: set[str] = set()  # addresses queued or asked
        per_path: dict[str, int] = {}
        queue: list[tuple[int, int, str, int, str, str]] = []  # (rank, n, url, depth, from, words)
        n = 0
        errors_in_a_row = 0

        def not_read(reason: str) -> None:
            res.not_read[reason] = res.not_read.get(reason, 0) + 1

        def error(url: str, reason: str) -> None:
            if len(res.errors) < 50:
                res.errors.append({"url": url, "reason": reason})

        def add_pdf(url: str, found_on: str, words: str, how: str, o: Opened | None = None) -> None:
            k = key_of(url)
            if k in pdfs:
                pdfs[k].linked_from += 1
                return
            if len(pdfs) >= lim.max_documents:
                return
            pdfs[k] = FoundPDF(
                url=url,
                found_on=found_on,
                link_text=words,
                on_site=self.counts(url),
                how=how,
                size_bytes=o.length if o else None,
                file_name=o.file_name if o else "",
            )

        def add_other(url: str, kind: str, found_on: str, words: str) -> None:
            others.setdefault(key_of(url), OtherDocument(url, kind, found_on, words))

        def offer(url: str, depth: int, found_on: str, words: str) -> None:
            """Decide what to do with one link without asking the site, if possible."""
            nonlocal n
            k = key_of(url)
            if k in seen or k in pdfs:
                if k in pdfs:
                    pdfs[k].linked_from += 1
                return
            if len(url) > lim.max_url_length:
                not_read("address too long")
                return
            ext = extension(url)
            if self.on_site(url) and not self.robots_allow(url):
                seen.add(k)
                not_read("robots.txt asks tools not to")
                return
            if is_pdf_address(url):
                seen.add(k)
                add_pdf(url, found_on, words, "link ends in .pdf")
                return
            if ext in OTHER_DOCS:
                seen.add(k)
                add_other(url, OTHER_DOCS[ext], found_on, words)
                return
            if ext in SKIP_EXT:
                return
            document = looks_like_document(url)
            if not document and not self.on_site(url):
                return  # other sites' pages are not walked
            if NEVER.search(urlparse(url).path):
                seen.add(k)
                not_read("sign-in, account or shopping page")
                return
            if not document:
                if depth > lim.max_depth:
                    seen.add(k)
                    not_read("deeper than the click limit")
                    return
                if _trap(url):
                    seen.add(k)
                    not_read("address repeats itself")
                    return
                u = urlparse(url)
                if u.query:
                    path_key = f"{u.hostname}{u.path}"
                    per_path[path_key] = per_path.get(path_key, 0) + 1
                    if per_path[path_key] > lim.max_same_path:
                        seen.add(k)
                        not_read("too many versions of one page (calendar or filter)")
                        return
            seen.add(k)
            n += 1
            # documents first (they cost no page), then nearest pages, promising ones a bit sooner
            rank = (
                DOCUMENT_RANK
                if document
                else depth * 2 - (1 if PROMISING.search(url + " " + words) else 0)
            )
            heapq.heappush(queue, (rank, n, url, depth, found_on, words))

        # robots.txt and sitemaps ---------------------------------------
        origin = f"{urlparse(start).scheme}://{urlparse(start).netloc}"
        try:
            self.f._check(start)  # a private address, or robots.txt closes the whole site
        except Refused as exc:
            res.stopped = str(exc)
            res.hosts = sorted(self.hosts)
            return res
        maps = list(self.f.robots(origin).site_maps() or [])
        if not maps:
            maps = [f"{origin}/sitemap.xml"]
        offer(start, 0, "", "")
        todo_maps = [normalize(m) for m in maps]
        done_maps: set[str] = set()
        while todo_maps and len(done_maps) < 50 and self.clock() - began < lim.max_minutes * 60:
            sm = todo_maps.pop(0)
            if sm in done_maps:
                continue
            done_maps.add(sm)
            try:
                o = self.f.open(sm, lambda t: True, max_bytes=50_000_000)
            except (httpx.HTTPError, Refused) as exc:
                self.log(f"sitemap skipped: {sm} ({exc})")
                continue
            if o.status >= 400 or o.text is None:
                continue
            text = o.text
            if o.body[:2] == b"\x1f\x8b":
                text = _gunzip(o.body, sm, self.log)
            locs, children = sitemap_urls(text)
            if locs or children:
                res.sitemaps.append(sm)
            todo_maps += [normalize(c) for c in children if self.on_site(normalize(c))]
            for loc in locs:
                loc = normalize(loc)
                if is_pdf_address(loc) or looks_like_document(loc):
                    if is_pdf_address(loc):
                        k = key_of(loc)
                        seen.add(k)
                        add_pdf(loc, "sitemap", "", "sitemap")
                    else:
                        offer(loc, 1, "sitemap", "")
                elif self.on_site(loc):
                    offer(loc, 1, "sitemap", "")

        # pages ---------------------------------------------------------
        visited: set[str] = set()  # pages read, by where they ended after redirects
        over_page_limit = False
        while queue:
            if self.clock() - began >= lim.max_minutes * 60:
                res.stopped = "time limit"
                break
            if len(pdfs) >= lim.max_documents:
                res.stopped = "PDF limit"
                break
            if errors_in_a_row >= lim.max_errors_in_a_row:
                res.stopped = "site stopped answering"
                break
            rank, _, url, depth, found_on, words = heapq.heappop(queue)
            document = rank == DOCUMENT_RANK
            if document and res.probes >= lim.max_probes:
                not_read("over the limit of links to ask about")
                continue
            if not document and res.pages_read >= lim.max_pages:
                over_page_limit = True
                not_read("over the page limit")
                continue
            try:
                o = self.f.open(
                    url,
                    lambda t: t in PAGE_TYPES,
                    max_bytes=lim.max_page_mb * 1024 * 1024,
                    known=lambda u: key_of(normalize(u)) in visited or key_of(normalize(u)) in pdfs,
                )
            except Refused as exc:
                not_read("robots.txt asks tools not to" if "robots" in str(exc) else "refused")
                continue
            except httpx.HTTPError as exc:
                errors_in_a_row += 1
                error(url, type(exc).__name__)
                continue
            if document:
                res.probes += 1
            if o.status == 0:  # moved to a page or file already read
                if key_of(normalize(o.url)) in pdfs:
                    pdfs[key_of(normalize(o.url))].linked_from += 1
                continue
            if o.status >= 400:
                errors_in_a_row += 1 if o.status >= 500 or o.status == 429 else 0
                error(url, f"HTTP {o.status}")
                continue
            errors_in_a_row = 0
            if url == start and not res.pages_read:
                # the home page may move: example.gov -> www.example.gov/home
                self._add_host(urlparse(o.url).hostname or "")
            final = normalize(o.url)
            kind = _what(o)
            if kind == "pdf":
                how = "server says PDF" if o.content_type in PDF_TYPES else "file starts like a PDF"
                if key_of(final) in pdfs and final != url:
                    pdfs[key_of(final)].linked_from += 1
                else:
                    add_pdf(final, found_on, words, how, o)
            elif kind in ("word", "spreadsheet", "slides"):
                add_other(final, kind, found_on, words)
            elif kind == "page" and o.text is not None:
                if not self.on_site(final) or key_of(final) in visited:
                    continue  # moved to another site, or a page already read
                visited.add(key_of(final))
                seen.add(key_of(final))
                res.pages_read += 1
                for link, link_words in page_links(o.text, o.url):
                    offer(link, depth + 1, final, link_words)
        if res.stopped == "finished" and over_page_limit:
            res.stopped = "page limit"

        res.pdfs = list(pdfs.values())
        res.other_documents = list(others.values())
        res.requests = self.f.requests - requests_before
        res.seconds = self.clock() - began
        res.hosts = sorted(self.hosts)
        res.delay_s = self.f.delay(origin)
        return res


def _what(o: Opened) -> str:
    """pdf, word, spreadsheet, slides, page or other, from the answer's type and first bytes."""
    if o.content_type in PDF_TYPES or o.head.lstrip()[:5] == b"%PDF-" or b"%PDF-" in o.head[:1024]:
        return "pdf"
    if o.content_type in OTHER_DOC_TYPES:
        return OTHER_DOC_TYPES[o.content_type]
    name_ext = PurePosixPath(o.file_name).suffix.lower()
    if name_ext == ".pdf" and o.content_type in (
        "application/octet-stream",
        "binary/octet-stream",
        "",
    ):
        return "pdf"
    if name_ext in OTHER_DOCS:
        return OTHER_DOCS[name_ext]
    if o.content_type in PAGE_TYPES:
        return "page"
    return "other"


def _gunzip(raw: bytes, url: str, log: Callable[[str], None]) -> str:
    """A gzipped sitemap, unpacked to at most 50 MB."""
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
            return gz.read(50_000_000).decode("utf-8", "replace")
    except (OSError, EOFError) as exc:
        log(f"sitemap skipped: {url} ({exc})")
        return ""


# ------------------------------------------------------------------------ the list


def write_list(res: CrawlResult, out_dir: Path, include_elsewhere: bool = False) -> dict[str, Path]:
    """pdfs.txt (one address a line, for `inventory --urls-file` and `batch-from-list`),
    pdfs.csv, other-documents.csv and crawl.json."""
    out_dir.mkdir(parents=True, exist_ok=True)
    chosen = [p for p in res.pdfs if p.on_site or include_elsewhere]
    paths = {
        "txt": out_dir / "pdfs.txt",
        "csv": out_dir / "pdfs.csv",
        "others": out_dir / "other-documents.csv",
        "json": out_dir / "crawl.json",
    }
    paths["txt"].write_text("".join(f"{p.url}\n" for p in chosen))
    cols = [
        "url",
        "found_on",
        "link_text",
        "on_site",
        "how",
        "size_bytes",
        "file_name",
        "linked_from",
    ]
    with paths["csv"].open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for p in res.pdfs:
            row = asdict(p)
            w.writerow([row[c] for c in cols])
    with paths["others"].open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["url", "kind", "found_on", "link_text"])
        for d in res.other_documents:
            w.writerow([d.url, d.kind, d.found_on, d.link_text])
    paths["json"].write_text(
        json.dumps(
            {
                "summary": res.summary(),
                "hosts": res.hosts,
                "sitemaps": res.sitemaps,
                "delay_s": res.delay_s,
                "errors": res.errors,
                "pdfs": [asdict(p) for p in res.pdfs],
                "other_documents": [asdict(d) for d in res.other_documents],
            },
            indent=1,
        )
    )
    return paths
