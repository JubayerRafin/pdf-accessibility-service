"""Evaluate the site crawler on synthetic town websites with a known answer (ADR 20).

Real town websites can't be reached from the build machine, so this builds towns the way the
common local-government website systems lay them out, serves each on 127.0.0.1 and compares what
each method finds with the answer key (every PDF a visitor can reach by links or the sitemap,
minus what robots.txt closes):

- department pages, news, a meetings archive several clicks deep;
- PDFs linked as ``.pdf``, as CivicPlus-style ``/DocumentCenter/View/<id>/<Name>`` (no
  extension, ``application/pdf``), and agenda handlers answering ``application/octet-stream``;
- PDFs only in the sitemap, pages only in the sitemap, a web page saved with a ``.pdf`` name;
- traps: a calendar with "next month" forever and a filtered list with endless page numbers;
- agendas on a vendor's host and other agencies' forms on their own sites;
- a ``/staff/`` area closed by robots.txt.

Methods: the inventory's earlier finder (sitemap plus the home page), the crawler with links that
end in ``.pdf`` only (how page-budget crawlers miss CivicPlus files), and the crawler as built.
Each runs with no delay; the request count gives the time at one request a second.

    engine/.venv/bin/python eval/scripts/crawl_eval.py   # writes eval/results/crawl.json
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine" / "src"))

from a11y_engine import crawler  # noqa: E402
from a11y_engine import inventory as inv  # noqa: E402

PDF = b"%PDF-1.4\n%synthetic\n"
DEPTS = [
    "Clerk", "Finance", "Planning", "Public Works", "Police", "Fire", "Parks", "Library",
    "Utilities", "Human Resources", "Building", "Council", "Courts", "Health",
]  # fmt: skip
KINDS = ["agenda", "minutes", "ordinance", "budget", "form", "report", "map", "notice", "plan"]


class Town:
    """One synthetic town: routes, the answer key, and a server."""

    def __init__(self, seed: int, size: str) -> None:
        self.rng = random.Random(seed)  # noqa: S311 (test data, not secrets)
        self.routes: dict[str, tuple[str, bytes]] = {}  # path -> (content type, body)
        self.key: set[str] = set()  # paths of PDFs a visitor can reach
        self.html_named_pdf: set[str] = set()
        self.elsewhere = 0
        self.doc_id = 1000
        scale = {"small": 1, "medium": 3, "large": 8}[size]
        self.sitemap: list[str] = []
        self._build(scale)

    # building ---------------------------------------------------------

    def _doc(self, dept: str, n: int, style: str) -> tuple[str, str]:
        kind = self.rng.choice(KINDS)
        title = f"{dept} {kind} {n}"
        slug = title.replace(" ", "-")
        self.doc_id += 1
        if style == "civicplus":
            path = f"/DocumentCenter/View/{self.doc_id}/{slug}"
            self.routes[path] = ("application/pdf", PDF + path.encode())
        elif style == "agenda":
            path = f"/AgendaCenter/ViewFile/Agenda/_0{self.doc_id}"
            self.routes[path] = ("application/octet-stream", PDF + path.encode())
        else:
            path = f"/files/{dept.lower().replace(' ', '-')}/{slug}.pdf"
            self.routes[path] = ("application/pdf", PDF + path.encode())
        self.key.add(path)
        return path, title

    def _style(self) -> str:
        r = self.rng.random()
        return "civicplus" if r < 0.35 else "agenda" if r < 0.45 else "plain"

    def _page(self, path: str, links: list[tuple[str, str]], nav: str) -> None:
        body = nav + "".join(f'<p><a href="{h}">{t}</a></p>' for h, t in links)
        html = f"<!doctype html><html><body><main>{body}</main></body></html>"
        self.routes[path] = ("text/html", html.encode())

    def _build(self, scale: int) -> None:
        rng = self.rng
        dept_paths = [f"/{d.lower().replace(' ', '-')}" for d in DEPTS]
        nav = "<nav>" + "".join(
            f'<a href="{p}">{d}</a>' for p, d in zip(dept_paths, DEPTS, strict=True)
        )
        nav += '<a href="/calendar">Calendar</a><a href="/news">News</a>'
        nav += '<a href="/login">Sign in</a><a href="/staff">Staff</a></nav>'
        home_links = [("/meetings", "Meetings archive"), ("/documents", "Document Center")]
        self._page("/", home_links, nav)
        all_pages = ["/"]
        for dept, dp in zip(DEPTS, dept_paths, strict=True):
            sub = []
            for s in range(rng.randint(3, 6) * scale):
                sp = f"{dp}/page-{s}"
                links = []
                for _ in range(rng.randint(0, 4)):
                    links.append(self._doc(dept, len(self.key), self._style()))
                if rng.random() < 0.15:  # an agency's form on its own site
                    links.append((f"https://forms.state.invalid/{dept}-{s}.pdf", "State form"))
                    self.elsewhere += 1
                if rng.random() < 0.1:  # agendas on a vendor's host
                    links.append((f"https://town.agendavendor.invalid/{dept}-{s}.pdf", "Agenda"))
                    self.elsewhere += 1
                if rng.random() < 0.05:
                    bad = f"{dp}/missing-{s}.pdf"
                    self.routes[bad] = ("text/html", b"<html>Page not found</html>")
                    self.html_named_pdf.add(bad)
                    links.append((bad, "Old document"))
                if links and rng.random() < 0.3:
                    links.append(links[0])  # the same file linked twice
                self._page(sp, links, nav)
                sub.append((sp, f"{dept} page {s}"))
                all_pages.append(sp)
            self._page(dp, sub, nav)
            all_pages.append(dp)
        # a meetings archive: year -> month -> meeting -> agenda and minutes (4 clicks deep)
        years = []
        for y in range(2015, 2015 + 2 * scale):
            months = []
            for m in range(1, 13):
                meetings = []
                for k in range(rng.randint(1, 2)):
                    mp = f"/meetings/{y}/{m:02d}/meeting-{k}"
                    docs = [self._doc("Council", len(self.key), rng.choice(["agenda", "plain"]))
                            for _ in range(2)]  # fmt: skip
                    self._page(mp, docs, nav)
                    meetings.append((mp, f"Meeting {k}"))
                    all_pages.append(mp)
                months.append((f"/meetings/{y}/{m:02d}", f"{y}-{m:02d}"))
                self._page(f"/meetings/{y}/{m:02d}", meetings, nav)
            self._page(f"/meetings/{y}", months, nav)
            years.append((f"/meetings/{y}", str(y)))
        self._page("/meetings", years, nav)
        # a document center with a filtered list and endless page numbers
        docs = [self._doc("Clerk", len(self.key), "civicplus") for _ in range(20 * scale)]
        per = 10
        for i in range(0, 400):
            chunk = docs[i * per : (i + 1) * per]
            links = [*chunk, (f"/documents?page={i + 1}&sort=date", "Next page")]
            self._page(f"/documents?page={i}&sort=date" if i else "/documents", links, nav)
        # news pages
        for n in range(30 * scale):
            links = [self._doc("News", len(self.key), self._style())] if rng.random() < 0.3 else []
            self._page(f"/news/item-{n}", links, nav)
        self._page("/news", [(f"/news/item-{n}", f"News {n}") for n in range(30 * scale)], nav)
        # pages and PDFs only the sitemap lists
        for n in range(5 * scale):
            op = f"/archive/old-{n}"
            self._page(op, [self._doc("Archive", len(self.key), "plain")], nav)
            self.sitemap.append(op)
        for _ in range(5 * scale):
            path, _t = self._doc("Archive", len(self.key), "plain")
            self.sitemap.append(path)
        self.sitemap += all_pages[: len(all_pages) // 2]  # sitemaps are rarely complete
        # closed by robots.txt
        self._page("/staff", [self._doc("Staff", len(self.key), "plain")], nav)
        self.key -= {p for p in self.key if p.startswith("/files/staff/")}
        self.routes["/robots.txt"] = ("text/plain", b"User-agent: *\nDisallow: /staff\n")

    # serving ---------------------------------------------------------

    def serve(self) -> str:
        town = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def do_GET(self) -> None:
                path = self.path
                if path.startswith("/calendar"):
                    n = int(path.split("month=")[-1]) if "month=" in path else 0
                    body = f'<a href="/calendar?month={n + 1}">Next month</a>'.encode()
                    ctype = "text/html"
                elif path == "/sitemap.xml":
                    locs = "".join(f"<url><loc>{town.base}{p}</loc></url>" for p in town.sitemap)
                    body = f'<?xml version="1.0"?><urlset>{locs}</urlset>'.encode()
                    ctype = "application/xml"
                elif path in town.routes:
                    ctype, body = town.routes[path]
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self.base


def fetcher() -> inv.Fetcher:
    f = inv.Fetcher(inv.Limits(delay_s=0, max_files=100_000), allow_private=True)
    f.sleep = lambda s: None
    return f


def score(found: list[str], town: Town, base: str) -> dict[str, Any]:
    paths = {u[len(base) :] if u.startswith(base) else u for u in found}
    on_site = {p for p in paths if p.startswith("/")}
    right = on_site & town.key
    return {
        "found_on_site": len(on_site),
        "right": len(right),
        "missed": len(town.key - on_site),
        "recall": round(len(right) / len(town.key), 3),
        "web_pages_with_pdf_names": len(on_site & town.html_named_pdf),
        "other_wrong": len(on_site - town.key - town.html_named_pdf),
    }


def run(town: Town, base: str, max_pages: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    # 1. the earlier finder: sitemap and the home page
    f = fetcher()
    t = time.perf_counter()
    found = inv.find_pdfs(
        f, sitemaps=[f"{base}/sitemap.xml"], pages=[f"{base}/"], log=lambda m: None
    )
    out["sitemap and home page"] = {
        **score(found, town, base), "requests": f.requests,
        "seconds": round(time.perf_counter() - t, 2),
    }  # fmt: skip
    f.close()
    limits = crawler.CrawlLimits(max_pages=max_pages, max_documents=100_000, max_probes=100_000)
    # 2. the crawler with links ending in .pdf only
    f = fetcher()
    t = time.perf_counter()
    with (
        mock.patch.object(crawler, "looks_like_document", lambda u: False),
        mock.patch.object(crawler, "_what", lambda o: "page" if o.text is not None else "other"),
    ):
        res = crawler.SiteCrawler(f, limits, log=lambda m: None).crawl(base)
    out[".pdf links only"] = _row(res, town, base, t, f)
    f.close()
    # 3. the crawler as built
    f = fetcher()
    t = time.perf_counter()
    res = crawler.SiteCrawler(f, limits, log=lambda m: None).crawl(base)
    out["crawler"] = _row(res, town, base, t, f)
    out["crawler"]["left_out_elsewhere"] = sum(not p.on_site for p in res.pdfs)
    f.close()
    return out


def _row(
    res: crawler.CrawlResult, town: Town, base: str, t: float, f: inv.Fetcher
) -> dict[str, Any]:
    return {
        **score([p.url for p in res.pdfs if p.on_site], town, base),
        "pages_read": res.pages_read,
        "probes": res.probes,
        "requests": f.requests,
        "minutes_at_1_request_a_second": round(f.requests / 60, 1),
        "seconds": round(time.perf_counter() - t, 2),
        "stopped": res.stopped,
        "not_read": res.not_read,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "eval" / "results" / "crawl.json"))
    args = ap.parse_args()
    results: dict[str, Any] = {"made": time.strftime("%Y-%m-%d"), "towns": {}}
    for name, seed, size, max_pages in [
        ("small town", 1, "small", 2000),
        ("medium town", 2, "medium", 2000),
        ("large town", 3, "large", 2000),
        ("medium town, 300-page budget", 2, "medium", 300),
    ]:
        town = Town(seed, size)
        base = town.serve()
        pages = sum(1 for c, _ in town.routes.values() if c == "text/html")
        print(f"{name}: {pages} pages, {len(town.key)} PDFs in the key", flush=True)
        row = {"pages": pages, "pdfs_in_key": len(town.key), "elsewhere_links": town.elsewhere}
        row["methods"] = run(town, base, max_pages)
        for method, r in row["methods"].items():
            print(f"  {method:24} recall {r['recall']:.3f}  requests {r['requests']}", flush=True)
        results["towns"][name] = row
        town.server.shutdown()
    Path(args.out).write_text(json.dumps(results, indent=1) + "\n")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
