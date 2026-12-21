"""Word (.docx) files (ADR 22): safe opening, the checks, the fixes, reviewer edits, the tagged
PDF from LibreOffice and the online flow."""

from __future__ import annotations

import io
import json
import os
import shutil
import zipfile
from pathlib import Path

import pikepdf
import pytest
from lxml import etree

from a11y_engine.config import Settings
from a11y_engine.pipeline import JobContext, run_pipeline
from a11y_engine.word import RULES, WordRejected, check_word, open_word, run_word
from a11y_engine.word.check import contrast_ratio, open_items_of
from a11y_engine.word.convert import find_soffice
from a11y_engine.word.edit import WordEditError, WordEdits, apply_word_edits
from a11y_engine.word.fix import fix_word
from a11y_engine.word.model import read_doc
from a11y_engine.word.package import NS, sniff_word

from .word_docs import LOREM, link, make_docx, messy_docx, p, picture, table

# In CI LibreOffice is installed and these tests must run (A11Y_REQUIRE_LIBREOFFICE=1).
needs_lo = pytest.mark.skipif(
    find_soffice() is None and not os.environ.get("A11Y_REQUIRE_LIBREOFFICE"),
    reason="LibreOffice is not installed",
)


def texts(path: Path) -> list[str]:
    root = etree.fromstring(zipfile.ZipFile(path).read("word/document.xml"))
    return [t.text or "" for t in root.iter(f"{{{NS['w']}}}t")]


def rules(path: Path) -> dict[str, int]:
    return check_word(path).by_rule()


# --- opening safely ----------------------------------------------------------------------


def test_refuses_what_it_should_not_open(tmp_path: Path) -> None:
    def refused(data: bytes, name: str = "x.docx") -> str:
        f = tmp_path / name
        f.write_bytes(data)
        with pytest.raises(WordRejected) as exc:
            open_word(f)
        return exc.value.code

    assert refused(b"") == "empty"
    assert refused(b"%PDF-1.7 hello") == "not_word"
    ole = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600
    assert refused(ole) == "old_word_format"
    assert refused(ole + "EncryptedPackage".encode("utf-16-le")) == "password"
    odt = io.BytesIO()
    with zipfile.ZipFile(odt, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        z.writestr("content.xml", "<x/>")
    assert refused(odt.getvalue()) == "odt"


def test_refuses_macros_and_entities(tmp_path: Path) -> None:
    macro = make_docx(
        tmp_path / "macro.docx",
        p("Hello"),
        content_types_extra='<Override PartName="/word/vbaProject.bin" '
        'ContentType="application/vnd.ms-office.vbaProject"/>',
        extra_parts={"word/vbaProject.bin": b"\0" * 10},
    )
    with pytest.raises(WordRejected) as exc:
        open_word(macro)
    assert exc.value.code == "macros"
    bomb = make_docx(tmp_path / "bomb.docx", p("Hi"))
    data = {n: zipfile.ZipFile(bomb).read(n) for n in zipfile.ZipFile(bomb).namelist()}
    data["word/styles.xml"] = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'
    with zipfile.ZipFile(bomb, "w") as z:
        for n, d in data.items():
            z.writestr(n, d)
    with pytest.raises(WordRejected) as exc:
        open_word(bomb)
    assert exc.value.code == "damaged"


def test_sniffs_by_content(tmp_path: Path) -> None:
    good = make_docx(tmp_path / "a.pdf", p("Named .pdf but a Word file"))
    assert sniff_word(good) == "docx"
    other = tmp_path / "b.docx"
    with zipfile.ZipFile(other, "w") as z:
        z.writestr("a.txt", "hello")
    assert sniff_word(other) == ""


# --- the checks ----------------------------------------------------------------------------


def test_checks_find_each_problem(tmp_path: Path) -> None:
    found = rules(messy_docx(tmp_path / "messy.docx"))
    for rule in (
        "missing_alt",
        "no_title",
        "no_language",
        "table_no_header",
        "fake_heading",
        "skipped_heading",
        "unclear_link",
        "low_contrast",
    ):
        assert rule in found, rule
    assert found["fake_heading"] == 2
    assert set(found) <= set(RULES)


def test_a_clean_file_has_no_errors(tmp_path: Path) -> None:
    body = "".join(
        [
            p("Annual Report 2026", style="Heading1"),
            p(LOREM),
            p("Budget", style="Heading2"),
            p(LOREM),
            picture(alt="Bar chart of spending by year, rising from 2022 to 2026"),
            table([["Item", "Cost"], ["Books", "1200"]], header=True),
            link("the 2026 budget"),
        ]
    )
    res = check_word(make_docx(tmp_path / "clean.docx", body, title="Annual Report 2026"))
    assert res.count("error") == 0 and res.count("warning") == 0, res.by_rule()


def test_decorative_pictures_and_layout_tables_need_nothing(tmp_path: Path) -> None:
    body = picture(decorative=True) + table([["Logo", "Address"]]) + p(LOREM)
    found = rules(make_docx(tmp_path / "d.docx", body, title="T"))
    assert "missing_alt" not in found and "table_no_header" not in found


def test_contrast_ratio_matches_wcag() -> None:
    assert round(contrast_ratio("000000", "FFFFFF"), 1) == 21.0
    assert round(contrast_ratio("767676", "FFFFFF"), 1) == 4.5
    assert contrast_ratio("FFFFFF", "FFFFFF") == 1.0


def test_bold_labels_in_a_form_are_not_headings(tmp_path: Path) -> None:
    body = "".join(p(x, bold=True) + p(y) for x, y in (("Name", "Jane"), ("Date", "May 1")))
    assert "fake_heading" not in rules(make_docx(tmp_path / "f.docx", body, title="F"))


# --- the fixes -----------------------------------------------------------------------------


def test_fixes_keep_every_word_and_untouched_part(tmp_path: Path) -> None:
    src = messy_docx(tmp_path / "Annual-report_2026.docx")
    pkg = open_word(src)
    rep = fix_word(pkg, src.name)
    out = tmp_path / "fixed.docx"
    pkg.save(out)
    assert texts(out) == texts(src)
    a, b = zipfile.ZipFile(src), zipfile.ZipFile(out)
    assert a.namelist() == b.namelist()
    for name in a.namelist():
        if name not in pkg.changed:
            assert a.read(name) == b.read(name), name
    assert rep.title == "Annual Report 2026" and rep.title_source == "the first heading"
    assert rep.language == "en"
    assert rep.headings_marked == 2 and rep.tables_headed == 1
    after = rep.after.by_rule()
    for gone in ("no_title", "no_language", "table_no_header", "fake_heading", "skipped_heading"):
        assert gone not in after, gone
    assert "missing_alt" in after  # no drafter: left for a person
    # the fixed file opens again, and headings keep their look (an outline level, no style)
    doc = read_doc(open_word(out))
    heads = [(x.text, x.level, x.style) for x in doc.paras if x.level]
    assert heads[:2] == [("Annual Report 2026", 1, "Normal"), ("Budget Overview", 2, "Normal")]
    assert heads[2] == ("Details", 3, "Heading3")


def test_outline_level_goes_in_schema_order(tmp_path: Path) -> None:
    body = (
        '<w:p><w:pPr><w:jc w:val="center"/><w:rPr><w:b/></w:rPr></w:pPr>'
        '<w:r><w:rPr><w:b/><w:sz w:val="36"/></w:rPr><w:t>Big Title Here</w:t></w:r></w:p>'
        + p(LOREM)
    )
    src = make_docx(tmp_path / "o.docx", body, title="T")
    pkg = open_word(src)
    fix_word(pkg)
    ppr = pkg.xml("word/document.xml").find(".//w:p/w:pPr", NS)
    names = [etree.QName(c).localname for c in ppr]
    assert names == ["jc", "outlineLvl", "rPr"]


def test_skipped_levels_are_closed_keeping_the_outline(tmp_path: Path) -> None:
    body = "".join(
        p(t, style=s) + p(LOREM)
        for t, s in (("A", "Heading1"), ("B", "Heading3"), ("C", "Heading3"), ("D", "Heading1"))
    )
    pkg = open_word(make_docx(tmp_path / "s.docx", body, title="T"))
    rep = fix_word(pkg)
    assert rep.headings_relevelled == 2
    assert [x.level for x in read_doc(pkg).paras if x.level] == [1, 2, 2, 1]


def test_header_rows_only_where_the_first_row_reads_as_one(tmp_path: Path) -> None:
    body = (
        table([["Name", "Phone"], ["Ann", "555"]])  # short labels: marked, for review
        + table([["12", "15"], ["13", "16"]])  # numbers: left alone
        + table([["Item", "Cost"], ["Pens", "3"]], bold_first=True)  # bold: marked, sure
    )
    pkg = open_word(make_docx(tmp_path / "t.docx", body, title="T"))
    rep = fix_word(pkg)
    assert [t.header for t in read_doc(pkg).tables] == [True, False, True]
    found = {f.where: f for f in rep.before.findings if f.rule == "table_no_header"}
    assert found["table 1"].fixed and found["table 1"].needs_review
    assert not found["table 2"].fixed
    assert found["table 3"].fixed and not found["table 3"].needs_review


def test_drafted_descriptions_go_into_the_picture(tmp_path: Path) -> None:
    body = p(LOREM) + picture(n=1) + picture(rid="rIdImg2", n=2)
    pkg = open_word(make_docx(tmp_path / "p.docx", body, title="T", images=2))
    seen: list[str] = []

    def drafter(data: bytes, context: str) -> tuple[str, bool, bool]:
        seen.append(context)
        return ("", True, False) if len(seen) == 2 else ("A red banner", False, True)

    rep = fix_word(pkg, drafter=drafter)
    assert rep.alt_drafted == 1 and rep.marked_decorative == 1
    doc = read_doc(pkg)
    assert doc.drawings[0].alt == "A red banner" and doc.drawings[1].decorative
    assert "council met" in seen[0]
    items = rep.open_items()
    assert any("A red banner" in i and "unsure" in i for i in items)


# --- reviewer edits ------------------------------------------------------------------------


def test_reviewer_edits_and_confirmations(tmp_path: Path) -> None:
    src = messy_docx(tmp_path / "m.docx")
    pkg = open_word(src)
    data = fix_word(pkg, "m.docx").as_dict()
    assert open_items_of(data)
    with pytest.raises(WordEditError):
        apply_word_edits(pkg, data, WordEdits(pictures=[{"index": 9, "alt": "x"}]))
    with pytest.raises(WordEditError):
        apply_word_edits(pkg, data, WordEdits(language="not a code!"))
    with pytest.raises(WordEditError):
        apply_word_edits(pkg, data, WordEdits(confirm=["nope"]))
    left = [d["id"] for d in data["before"] if not d["fixed"] or d["needs_review"]]
    edits = WordEdits(
        title="Annual report 2026",
        language="en-US",
        pictures=[{"index": 1, "alt": "City hall at night"}],
        confirm=left,
    )
    data = apply_word_edits(pkg, data, edits)
    assert open_items_of(data) == []
    doc = read_doc(pkg)
    assert doc.title == "Annual report 2026" and doc.styles.default_lang == "en-US"
    assert doc.drawings[0].alt == "City hall at night"
    assert data["counts_after"]["error"] == 0
    assert data["pictures"][0]["alt"] == "City hall at night"


def test_unknown_rules_in_a_stored_report_are_refused() -> None:
    with pytest.raises(ValueError):
        open_items_of({"before": [{"rule": "nope", "where": "x"}]})


# --- LibreOffice and the whole pipeline ----------------------------------------------------


def tags(pdf: Path) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []

    def walk(node: pikepdf.Object) -> None:
        k = node.get("/K")
        for kid in k if isinstance(k, pikepdf.Array) else [k] if k is not None else []:
            if isinstance(kid, pikepdf.Dictionary) and "/S" in kid:
                out.append((str(kid.S), str(kid.get("/Alt", ""))))
                walk(kid)

    with pikepdf.open(pdf) as doc:
        walk(doc.Root.StructTreeRoot)
    return out


@needs_lo
def test_tagged_pdf_from_the_fixed_file(tmp_path: Path) -> None:
    src = messy_docx(tmp_path / "m.docx")
    res = run_word(
        src, tmp_path / "w", "m.docx", drafter=lambda d, c: ("A red banner", False, False)
    )
    found = tags(res.pdf)
    names = [s for s, _ in found]
    assert "/H1" in names and "/H2" in names and "/H3" in names and "/TH" in names
    assert ("/Figure", "A red banner") in found
    with pikepdf.open(res.pdf) as pdf:
        assert str(pdf.Root.Lang).startswith("en")
        assert str(pdf.docinfo.Title) == "Annual Report 2026"
        assert pdf.Root.ViewerPreferences.DisplayDocTitle


@needs_lo
def test_pipeline_runs_on_a_word_file(tmp_path: Path, settings: Settings) -> None:
    src = messy_docx(tmp_path / "input.pdf")  # the worker names every input .pdf
    ctx = JobContext("j1", "Budget.docx", src, tmp_path / "work", settings)
    ctx.work_dir.mkdir()
    results = run_pipeline(ctx)
    by = {r.stage: r for r in results}
    assert by["intake"].status.value == "done", by["intake"].summary
    assert by["intake"].summary.startswith("Word file:")
    assert by["intake"].data["source"] == "docx"
    assert by["deliver"].status.value == "done"
    assert ctx.facts["docx_output_path"].is_file()
    word = json.loads(ctx.facts["word_path"].read_text())
    assert word["counts_before"]["error"] > word["counts_after"]["error"]
    items = by["review"].data["open_items"]
    assert any(i.startswith("Word: Picture") for i in items)


@needs_lo
def test_conversion_failure_is_reported(tmp_path: Path, settings: Settings) -> None:
    bad = settings.model_copy(update={"soffice_cmd": shutil.which("false") or "/bin/false"})
    ctx = JobContext("j", "a.docx", messy_docx(tmp_path / "a.docx"), tmp_path, bad)
    results = run_pipeline(ctx)
    assert results[0].status.value == "failed"
    assert results[0].data["code"] == "convert_failed"


@needs_lo
def test_online_flow_for_a_word_file(settings: Settings, tmp_path: Path) -> None:
    """Upload a .docx, review it in the Word step, approve, download both files."""
    from .test_client_api import Env, H, rel

    live = Env(settings, inline=True)
    auth = live.pilot()
    batch = live.batch(auth)
    data = messy_docx(tmp_path / "Budget 2026.docx").read_bytes()
    r = live.send(auth, batch, data, "Budget 2026.docx")
    assert r.status_code == 201, r.text
    f = r.json()["files"][0]
    assert f["name"] == "Budget 2026.docx" and f["status"] == "in_review", f
    jid = f["id"]

    review = live.http.get(f"/v1/review/jobs/{jid}", headers=H).json()
    word = review["word"]
    assert word and word["counts_before"]["error"] >= 3
    assert any(i.startswith("Word: Picture") for i in review["open_items"])
    img = live.http.get(f"/v1/review/jobs/{jid}/word/pictures/1", headers=H)
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    # approval waits for the Word items
    r = live.http.post(
        f"/v1/jobs/{jid}/review", json={"approved": True, "reviewer": "J"}, headers=H
    )
    assert r.status_code == 409
    # a description goes into the Word file and the PDF is made again from it
    bad = live.http.put(
        f"/v1/review/jobs/{jid}/word", json={"pictures": [{"index": 7, "alt": "x"}]}, headers=H
    )
    assert bad.status_code == 422
    r = live.http.put(
        f"/v1/review/jobs/{jid}/word",
        json={"pictures": [{"index": 1, "alt": "City hall at night"}]},
        headers=H,
    )
    assert r.status_code == 200, r.text
    review = r.json()
    assert review["word"]["pictures"][0]["alt"] == "City hall at night"
    assert not any("picture r" in i for i in review["open_items"])  # the PDF has it too
    left = [x["id"] for x in review["word"]["before"] if not x["confirmed"]]
    r = live.http.put(f"/v1/review/jobs/{jid}/word", json={"confirm": left}, headers=H)
    review = r.json()
    if review["repair"]:
        r = live.http.put(f"/v1/review/jobs/{jid}/repair", json={"confirm_all": True}, headers=H)
        review = r.json()
    assert review["open_items"] == [], review["open_items"]
    r = live.http.post(
        f"/v1/jobs/{jid}/review", json={"approved": True, "reviewer": "J"}, headers=H
    )
    assert r.json()["status"] == "approved"

    detail = live.http.get(f"/v1/client/batches/{batch}", headers=auth).json()
    f = detail["files"][0]
    assert f["word"] is True and f["report"]["word"]["after"]["error"] == 0
    link = live.http.get(f"/v1/client/files/{jid}/download?format=docx", headers=auth).json()
    got = live.http.get(rel(link["url"]))
    assert got.status_code == 200 and got.content.startswith(b"PK")
    assert "wordprocessingml" in got.headers["content-type"]
    assert "Budget 2026-accessible.docx" in got.headers["content-disposition"].replace("%20", " ")
    fixed = tmp_path / "fixed.docx"
    fixed.write_bytes(got.content)
    assert read_doc(open_word(fixed)).drawings[0].alt == "City hall at night"
    pdf = live.http.get(
        rel(live.http.get(f"/v1/client/files/{jid}/download", headers=auth).json()["url"])
    )
    assert pdf.content.startswith(b"%PDF")
    page = live.http.get(
        rel(live.http.get(f"/v1/client/files/{jid}/report", headers=auth).json()["url"])
    )
    assert "Your Word file" in page.text and "compliant" not in page.text.lower()
    link = live.http.get(f"/v1/client/batches/{batch}/archive", headers=auth).json()
    names = sorted(zipfile.ZipFile(io.BytesIO(live.http.get(rel(link["url"])).content)).namelist())
    assert "Budget 2026-accessible.docx" in names and "Budget 2026-accessible.pdf" in names
    # the PDF made for the console is never served, even with a signed link
    url, _ = live.storage.signed_url(f"outputs/{jid.replace('-', '')}-source.pdf", "GET", 60)
    assert live.http.get(rel(url)).status_code == 403


def test_title_on_a_file_without_properties(tmp_path: Path) -> None:
    src = make_docx(tmp_path / "Parks plan.docx", p(LOREM), title="x")
    data = {n: zipfile.ZipFile(src).read(n) for n in zipfile.ZipFile(src).namelist()}
    del data["docProps/core.xml"]
    data["_rels/.rels"] = data["_rels/.rels"].replace(
        b'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/'
        b'relationships/metadata/core-properties" Target="docProps/core.xml"/>',
        b"",
    )
    with zipfile.ZipFile(src, "w") as z:
        for n, d in data.items():
            z.writestr(n, d)
    pkg = open_word(src)
    rep = fix_word(pkg, src.name)
    assert "no_title" not in rep.after.by_rule()
    out = tmp_path / "out.docx"
    pkg.save(out)
    assert read_doc(open_word(out)).title == "Parks plan"
    assert b"docProps/core.xml" in zipfile.ZipFile(out).read("_rels/.rels")
