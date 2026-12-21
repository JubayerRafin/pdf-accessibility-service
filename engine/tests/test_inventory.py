"""The inventory of a website's PDFs: found politely, looked at safely, reported plainly."""

from __future__ import annotations

import json
import threading
from datetime import date
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from a11y_engine import cli
from a11y_engine import inventory as inv


@pytest.fixture
def site(tmp_path: Path, samples: Path, untagged_pdf: Path):
    root = tmp_path / "site"
    (root / "docs").mkdir(parents=True)
    (root / "private").mkdir()
    (root / "docs" / "2024-06-agenda.pdf").write_bytes(untagged_pdf.read_bytes())
    (root / "docs" / "annual-report.pdf").write_bytes(
        (samples / "1-tagged-report.pdf").read_bytes()
    )
    (root / "docs" / "ordinance-scan.pdf").write_bytes(
        (samples / "4-scanned-report.pdf").read_bytes()
    )
    (root / "docs" / "locked-form.pdf").write_bytes(
        (samples / "6-password-protected.pdf").read_bytes()
    )
    (root / "docs" / "minutes.pdf").write_text("<!doctype html><html>Not found</html>")
    (root / "private" / "secret.pdf").write_bytes(untagged_pdf.read_bytes())
    (root / "robots.txt").write_text("User-agent: *\nDisallow: /private/\n")
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(root))
    )
    base = f"http://127.0.0.1:{server.server_address[1]}"
    (root / "meetings.html").write_text(
        """<html><body>
        <a href="/docs/2024-06-agenda.pdf">Agenda</a>
        <a href="docs/minutes.pdf">Minutes</a>
        <a href="/private/secret.pdf">Secret</a>
        <a href="https://elsewhere.example/other.pdf">Another site</a>
        <a href="/docs/2024-06-agenda.pdf#page=2">Same file again</a>
        </body></html>"""
    )
    (root / "sitemap.xml").write_text(
        f"""<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
        <url><loc>{base}/meetings.html</loc></url>
        <url><loc>{base}/docs/annual-report.pdf</loc></url>
        <url><loc>{base}/docs/ordinance-scan.pdf</loc></url>
        <url><loc>{base}/docs/locked-form.pdf</loc></url>
        </urlset>"""
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield base
    server.shutdown()


def fetcher(**kw) -> inv.Fetcher:
    return inv.Fetcher(inv.Limits(delay_s=0, **kw), allow_private=True)


def test_finds_pdfs_on_the_site_only_once(site: str) -> None:
    f = fetcher()
    found = inv.find_pdfs(f, sitemaps=[f"{site}/sitemap.xml"], log=lambda m: None)
    f.close()
    names = [u.rsplit("/", 1)[1] for u in found]
    assert sorted(names) == sorted(
        [
            "annual-report.pdf",
            "ordinance-scan.pdf",
            "locked-form.pdf",
            "2024-06-agenda.pdf",
            "minutes.pdf",
            "secret.pdf",
        ]
    )
    assert not any("elsewhere.example" in u for u in found)  # stays on the town's site


def test_private_addresses_and_odd_schemes_are_refused() -> None:
    f = inv.Fetcher(inv.Limits(delay_s=0))
    with pytest.raises(inv.Refused, match="not on the public internet"):
        f.text("http://127.0.0.1:1/x.pdf")
    with pytest.raises(inv.Refused, match="only web addresses"):
        f.text("file:///etc/passwd")
    f.close()


def test_inventory_of_a_small_site(site: str, tmp_path: Path) -> None:
    f = fetcher()
    found = inv.find_pdfs(f, sitemaps=[f"{site}/sitemap.xml"], log=lambda m: None)
    files = inv.inventory(found, f, date(2027, 4, 26), log=lambda m: None)
    f.close()
    by = {x.name: x for x in files}
    assert by["annual-report.pdf"].tagged and by["annual-report.pdf"].status == "checked"
    assert by["2024-06-agenda.pdf"].verdict == "Needs a full fix"
    assert by["2024-06-agenda.pdf"].kind == "agenda"
    assert any("no tags" in p for p in by["2024-06-agenda.pdf"].problems)
    scan = by["ordinance-scan.pdf"]
    assert scan.kind == "ordinance" and scan.scanned_pages >= 1
    assert any("scan" in p or "pictures" in p for p in scan.problems)
    assert by["locked-form.pdf"].status == "password"
    assert by["minutes.pdf"].status == "not a pdf"
    secret = by["secret.pdf"]
    assert secret.status == "refused" and "robots.txt" in secret.problems[0]
    assert by["2024-06-agenda.pdf"].before_compliance_date is True  # dated by the server today
    paths = inv.write_reports(files, tmp_path / "out", "Riverside", date(2027, 4, 26))
    page = paths["html"].read_text()
    assert '<html lang="en">' in page and "<caption>" in page and 'scope="col"' in page
    assert "compliant" not in page.lower()
    data = json.loads(paths["json"].read_text())
    assert data["summary"]["files"] == 6 and data["summary"]["untagged"] >= 1
    assert paths["csv"].read_text().startswith("name,kind,verdict")


def test_size_limit_stops_a_download(site: str) -> None:
    f = fetcher(max_mb=0)
    files = inv.inventory(
        [f"{site}/docs/annual-report.pdf"], f, date(2027, 4, 26), log=lambda m: None
    )
    f.close()
    assert files[0].status == "too large" and files[0].verdict == "Too large to check here"


def test_command_line(site: str, tmp_path: Path) -> None:
    out = tmp_path / "report"
    code = cli.main(
        [
            "inventory",
            "--page",
            f"{site}/meetings.html",
            "--out",
            str(out),
            "--delay",
            "0",
            "--allow-private",
        ]
    )
    assert code == 0 and (out / "inventory.html").exists()
    data = json.loads((out / "inventory.json").read_text())
    assert {x["name"] for x in data["files"]} == {"2024-06-agenda.pdf", "minutes.pdf", "secret.pdf"}


def test_kind_of_and_dates() -> None:
    assert inv.kind_of("Planning-Commission-Staff-Report-11.23.2021.pdf") == "staff report"
    assert inv.kind_of("x.pdf", "Notice of public hearing") == "notice"
    assert inv.kind_of("2026-08.pdf") == "other"
    assert inv._pdf_date("D:20210514093000-07'00'") == "2021-05-14"
    assert inv._pdf_date("junk") == ""
