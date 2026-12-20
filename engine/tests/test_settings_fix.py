from pathlib import Path

import pikepdf
import pytest

from a11y_engine.pdf import integrity
from a11y_engine.pdf.settings_fix import (
    apply_settings_fixes,
    looks_like_file_name,
    title_from_file_name,
    title_from_text,
)


def rules(report):
    return {c.rule: c for c in report.changes}


def test_file_name_detection() -> None:
    assert looks_like_file_name("Leave_policy_v3_final.docx")
    assert looks_like_file_name("scan_0042.pdf")
    assert not looks_like_file_name("Annual Report 2026")
    # titles an office program wrote by itself are not real titles either
    assert looks_like_file_name("Microsoft Word - Ord 6 _6-4_ Sewer Service Rate 2012")
    assert looks_like_file_name("Microsoft PowerPoint - budget.pptx")
    assert looks_like_file_name("Document1")
    assert not looks_like_file_name("Microsoft Word training for staff")


def test_title_helpers() -> None:
    assert (
        title_from_text(["  \n12/03\nCity Budget Summary 2026\nmore"]) == "City Budget Summary 2026"
    )
    assert title_from_text(["http://x.y\nPage 1"]) is None
    assert title_from_file_name("Leave_policy_v3_final.docx") == "Leave policy"


def test_untagged_report(untagged_pdf: Path, tmp_path: Path) -> None:
    out = tmp_path / "out.pdf"
    report = apply_settings_fixes(untagged_pdf, out, "report.pdf")
    changed = rules(report)
    assert changed["display_doc_title"].after == "true"
    assert "mark_info" in {s["rule"] for s in report.skipped}  # never claim tags that don't exist
    with pikepdf.open(out) as pdf:
        assert bool(pdf.Root.ViewerPreferences.DisplayDocTitle)
        assert "/MarkInfo" not in pdf.Root or not bool(pdf.Root.MarkInfo.get("/Marked", False))
        with pdf.open_metadata() as meta:
            assert meta.get("dc:title")
    assert integrity.compare(untagged_pdf, out)["ok"]


def test_long_form_gets_title_lang_and_tabs(samples: Path, tmp_path: Path) -> None:
    out = tmp_path / "out.pdf"
    report = apply_settings_fixes(
        samples / "5-long-untagged-form.pdf", out, "Leave_policy_v3_final.pdf"
    )
    changed = rules(report)
    assert changed["title"].source in {"first_line", "file_name"}
    assert changed["title"].needs_review is True
    assert changed["lang"].after == "en"
    assert changed["tab_order"].after.startswith("S on")
    with pikepdf.open(out) as pdf:
        assert str(pdf.Root.Lang) == "en"
        assert str(pdf.docinfo.Title) == changed["title"].after
        for page in pdf.pages:
            if len(page.obj.get("/Annots", [])) > 0:
                assert page.obj.Tabs == pikepdf.Name.S


def test_tagged_file_is_left_alone(samples: Path, tmp_path: Path) -> None:
    report = apply_settings_fixes(samples / "1-tagged-report.pdf", tmp_path / "o.pdf", "x.pdf")
    assert report.changes == []


def test_idempotent(samples: Path, tmp_path: Path) -> None:
    first, second = tmp_path / "a.pdf", tmp_path / "b.pdf"
    apply_settings_fixes(samples / "5-long-untagged-form.pdf", first, "form.pdf")
    again = apply_settings_fixes(first, second, "form.pdf")
    assert again.changes == []


def test_scanned_file_skips_language(samples: Path, tmp_path: Path) -> None:
    report = apply_settings_fixes(samples / "4-scanned-report.pdf", tmp_path / "o.pdf", "scan.pdf")
    assert "lang" in {s["rule"] for s in report.skipped}
    assert "lang" not in rules(report)


def test_no_language_means_no_new_xmp_title(samples: Path, tmp_path: Path) -> None:
    """An XMP title with no document language breaks PDF/UA rule 7.2-33, which made image-only
    files fail the run. With the language unknown, only the Info title is written."""
    src, out = tmp_path / "scan.pdf", tmp_path / "o.pdf"
    with pikepdf.open(samples / "4-scanned-report.pdf") as pdf:
        if "/Metadata" in pdf.Root:
            del pdf.Root["/Metadata"]
        if "/Title" in pdf.docinfo:
            del pdf.docinfo["/Title"]
        pdf.save(src)
    report = apply_settings_fixes(src, out, "Notice_of_Determination.pdf")
    assert rules(report)["title"].needs_review is True
    with pikepdf.open(out) as pdf:
        assert "/Lang" not in pdf.Root
        assert str(pdf.docinfo.Title) == rules(report)["title"].after
        # no XMP stream is created either: an empty one exposes rule 7.1-9
        assert "/Metadata" not in pdf.Root
    # once the reviewer gives the language, the XMP title is written too
    fixed = apply_settings_fixes(out, tmp_path / "r.pdf", "x.pdf", lang="en-US")
    assert rules(fixed)["lang"].after == "en-US"
    with pikepdf.open(tmp_path / "r.pdf") as pdf, pdf.open_metadata() as meta:
        assert meta.get("dc:title") == rules(report)["title"].after


def test_office_title_is_replaced_by_the_first_line(untagged_pdf: Path, tmp_path: Path) -> None:
    src = tmp_path / "word.pdf"
    word_title = "Microsoft Word - Ord 6 _6-4_ Sewer Service Rate 2012"
    with pikepdf.open(untagged_pdf) as pdf:
        pdf.docinfo["/Title"] = word_title
        with pdf.open_metadata() as meta:
            meta["dc:title"] = word_title
        pdf.save(src)
    report = apply_settings_fixes(src, tmp_path / "o.pdf", "ord.pdf")
    change = rules(report)["title"]
    assert change.before.startswith("Microsoft Word")
    assert not change.after.startswith("Microsoft Word")
    assert change.source == "first_line" and change.needs_review is True


@pytest.mark.parametrize(
    "name", ["1-tagged-report.pdf", "5-long-untagged-form.pdf", "4-scanned-report.pdf"]
)
def test_page_content_never_changes(samples: Path, tmp_path: Path, name: str) -> None:
    out = tmp_path / "o.pdf"
    apply_settings_fixes(samples / name, out, name)
    result = integrity.compare(samples / name, out)
    assert result["ok"], result
