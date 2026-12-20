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


@pytest.mark.parametrize(
    "name", ["1-tagged-report.pdf", "5-long-untagged-form.pdf", "4-scanned-report.pdf"]
)
def test_page_content_never_changes(samples: Path, tmp_path: Path, name: str) -> None:
    out = tmp_path / "o.pdf"
    apply_settings_fixes(samples / name, out, name)
    result = integrity.compare(samples / name, out)
    assert result["ok"], result
