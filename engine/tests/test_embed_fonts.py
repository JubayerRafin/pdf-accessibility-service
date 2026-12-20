"""Embedding same-width free fonts (pdf/embed_fonts.py) and the letter check that guards it."""

from __future__ import annotations

import os
from pathlib import Path

import pikepdf
import pytest

from a11y_engine.pdf import embed_fonts as ef
from a11y_engine.pdf.embed_fonts import (
    available_fonts,
    embed_fonts,
    embed_fonts_checked,
    font_uses,
    substitute_for,
)
from a11y_engine.pdf.integrity import compare
from a11y_engine.pdf.text import extract_text
from a11y_engine.structure.verify import drawing_equivalent, letter_check
from tests.conftest import make_text_pdf

TEXT = [[(72, 700, 12, "Hello world, quick brown fox."), (72, 670, 14, "Bold heading", True)]]


@pytest.fixture
def free_fonts() -> None:
    """The free fonts come from system packages; CI installs them and sets A11Y_REQUIRE_FONTS
    so that a missing package fails the run instead of skipping these tests."""
    if len(available_fonts()) < 20:
        if os.environ.get("A11Y_REQUIRE_FONTS"):
            pytest.fail(
                "free fonts missing: install fonts-liberation, fonts-crosextra-carlito/caladea"
            )
        pytest.skip("free fonts not installed")


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("/Helvetica", ("sans", 0)),
        ("/Helvetica-BoldOblique", ("sans", 3)),
        ("/ABCDEF+ArialMT", ("sans", 0)),
        ("/Arial-BoldMT", ("sans", 1)),
        ("/Arial,BoldItalic", ("sans", 3)),
        ("/ArialBold", ("sans", 1)),
        ("/Times-Roman", ("serif", 0)),
        ("/TimesNewRomanPS-BoldItalicMT", ("serif", 3)),
        ("/Times New Roman,Italic", ("serif", 2)),
        ("/CourierNewPSMT", ("mono", 0)),
        ("/Courier-Oblique", ("mono", 2)),
        ("/Calibri-Bold", ("calibri", 1)),
        ("/Cambria", ("cambria", 0)),
        ("/Georgia", ("georgia", 0)),
        ("/Georgia-BoldItalic", ("georgia", 3)),
        # other widths, or fonts without a same-width free font
        ("/ArialNarrow", None),
        ("/Arial-Black", None),
        ("/HelveticaNeue", None),
        ("/Times-Semibold", None),
        ("/Georgia-Narrow", None),
        ("/ZapfDingbats", None),
        ("/Symbol", None),
        ("/Cambria Math", None),
    ],
)
def test_names_map_to_same_width_fonts(name: str, expected: tuple[str, int] | None) -> None:
    assert substitute_for(name) == expected


def test_standard_fonts_are_embedded_without_moving_text(tmp_path: Path, free_fonts: None) -> None:
    src = make_text_pdf(tmp_path / "in.pdf", TEXT)
    out = tmp_path / "out.pdf"
    rep = embed_fonts_checked(src, out)
    assert sorted(d.embedded_as for d in rep.embedded) == ["LiberationSans", "LiberationSans-Bold"]
    assert rep.left == [] and rep.undone == []
    assert rep.check["failures"] == [] and rep.check["letters"] > 20
    with pikepdf.open(out) as pdf:
        for font in pdf.pages[0].obj.Resources.Font.values():
            assert font.Subtype == pikepdf.Name.TrueType
            assert "/FontFile2" in font.FontDescriptor
            assert str(font.BaseFont).split("+")[0][1:].isupper()  # subset tag
            assert len(font.Widths) == int(font.LastChar) - int(font.FirstChar) + 1
            # The file states the standard widths it was drawn with: "H" is 722 in Helvetica.
            if str(font.BaseFont).endswith("LiberationSans"):
                assert int(font.Widths[ord("H") - int(font.FirstChar)]) == 722
    assert drawing_equivalent(src, out) == []  # page operators untouched
    assert extract_text(src) == extract_text(out)
    assert compare(src, out, letter_fonts=rep.font_names())["ok"]
    assert compare(src, out)["ok"] is False  # pixels differ: only the letter check allows them


def test_subset_holds_only_the_letters_used(tmp_path: Path, free_fonts: None) -> None:
    src = make_text_pdf(tmp_path / "in.pdf", [[(72, 700, 12, "abc")]])
    out = tmp_path / "out.pdf"
    embed_fonts(src, out)
    from io import BytesIO

    from fontTools.ttLib import TTFont

    with pikepdf.open(out) as pdf:
        data = pdf.pages[0].obj.Resources.Font.F1.FontDescriptor.FontFile2.read_bytes()
    cmap = TTFont(BytesIO(data)).getBestCmap()
    assert set(cmap) == {ord("a"), ord("b"), ord("c")}


def test_width_mismatch_leaves_the_font_alone(tmp_path: Path, free_fonts: None) -> None:
    src = make_text_pdf(tmp_path / "in.pdf", [[(72, 700, 12, "Hello")]])
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        font = pdf.pages[0].obj.Resources.Font.F1
        font.FirstChar, font.LastChar = 72, 72
        font.Widths = pikepdf.Array([700])  # "H" is 722 in Arial, Helvetica and Liberation Sans
        pdf.save(src)
    rep = embed_fonts(src, tmp_path / "out.pdf")
    assert rep.embedded == []
    assert "'H' is 700 wide in the file and 722" in rep.left[0].reason


def test_rare_and_symbol_fonts_are_left_with_a_reason(tmp_path: Path, free_fonts: None) -> None:
    src = make_text_pdf(tmp_path / "in.pdf", TEXT)
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        fonts = pdf.pages[0].obj.Resources.Font
        fonts.F1.BaseFont = pikepdf.Name("/Garamond")
        fonts.F2.BaseFont = pikepdf.Name("/ZapfDingbats")
        pdf.save(src)
    rep = embed_fonts(src, tmp_path / "out.pdf")
    assert rep.embedded == []
    assert {d.font for d in rep.left} == {"Garamond", "ZapfDingbats"}
    assert all("no free font" in d.reason for d in rep.left)
    notes = rep.open_items()
    assert any("Font Garamond (page 1) is not embedded" in n and "7.21.4.1-1" in n for n in notes)


def test_word_style_truetype_font_with_widths(tmp_path: Path, free_fonts: None) -> None:
    """Calibri as Word writes it when fonts are not embedded: TrueType, WinAnsi, widths."""
    src = make_text_pdf(tmp_path / "in.pdf", [[(72, 700, 12, "Calibri text")]])
    prog = ef._program(available_fonts()["Carlito-Regular"])
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        font = pdf.pages[0].obj.Resources.Font.F1
        font.Subtype = pikepdf.Name.TrueType
        font.BaseFont = pikepdf.Name("/Calibri")
        font.FirstChar, font.LastChar = 32, 126
        font.Widths = pikepdf.Array([round(prog.width(prog.cmap[c])) for c in range(32, 127)])
        font.FontDescriptor = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.FontDescriptor,
                FontName=pikepdf.Name("/Calibri"),
                Flags=32,
                FontBBox=[-503, -250, 1240, 750],
                ItalicAngle=0,
                Ascent=750,
                Descent=-250,
                CapHeight=632,
                StemV=80,
            )
        )
        pdf.save(src)
    out = tmp_path / "out.pdf"
    rep = embed_fonts_checked(src, out)
    assert [d.embedded_as for d in rep.embedded] == ["Carlito-Regular"]
    assert rep.check["failures"] == []
    with pikepdf.open(out) as pdf:
        fd = pdf.pages[0].obj.Resources.Font.F1.FontDescriptor
        assert int(fd.Ascent) == 750  # the file's own metrics are kept
        assert int(fd.Flags) & 32 and not int(fd.Flags) & 4


def test_font_restored_by_Q_is_counted(tmp_path: Path, free_fonts: None) -> None:
    """The font is part of the graphics state: after Q the earlier font draws again. Missing
    this once dropped a letter from the subset (found by the letter check)."""
    src = make_text_pdf(tmp_path / "in.pdf", [[(72, 700, 12, "x")]])
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        page.obj.Contents = pdf.make_stream(
            b"BT /F1 12 Tf 72 700 Td (ab) Tj ET q BT /F2 12 Tf 72 680 Td (cd) Tj ET Q "
            b"BT 72 660 Td (P) Tj ET"
        )
        pdf.save(src)
    with pikepdf.open(src) as pdf:
        uses = font_uses(pdf)
        f1 = pdf.pages[0].obj.Resources.Font.F1.objgen
        f2 = pdf.pages[0].obj.Resources.Font.F2.objgen
        assert uses[f1].codes == set(b"abP")
        assert uses[f2].codes == set(b"cd")
    out = tmp_path / "out.pdf"
    assert embed_fonts_checked(src, out).check["failures"] == []


def test_form_uses_the_callers_font(tmp_path: Path, free_fonts: None) -> None:
    src = make_text_pdf(tmp_path / "in.pdf", [[(72, 700, 12, "x")]])
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        form = pdf.make_stream(b"BT 72 600 Td (inside) Tj ET")
        form.Type, form.Subtype = pikepdf.Name.XObject, pikepdf.Name.Form
        form.BBox = [0, 0, 612, 792]
        page.obj.Resources.XObject.Fm1 = form
        page.obj.Contents = pdf.make_stream(b"BT /F1 12 Tf ET /Fm1 Do")
        pdf.save(src)
    with pikepdf.open(src) as pdf:
        f1 = pdf.pages[0].obj.Resources.Font.F1.objgen
        assert font_uses(pdf)[f1].codes == set(b"inside")


def test_composite_font_is_left_alone(tmp_path: Path, free_fonts: None) -> None:
    src = make_text_pdf(tmp_path / "in.pdf", [[(72, 700, 12, "x")]])
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        kid = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Font,
                Subtype=pikepdf.Name.CIDFontType2,
                BaseFont=pikepdf.Name("/ArialMT"),
                CIDSystemInfo=pikepdf.Dictionary(
                    Registry=pikepdf.String("Adobe"),
                    Ordering=pikepdf.String("Identity"),
                    Supplement=0,
                ),
            )
        )
        pdf.pages[0].obj.Resources.Font.F1 = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Font,
                Subtype=pikepdf.Name.Type0,
                BaseFont=pikepdf.Name("/ArialMT"),
                Encoding=pikepdf.Name("/Identity-H"),
                DescendantFonts=[kid],
            )
        )
        pdf.save(src)
    rep = embed_fonts(src, tmp_path / "out.pdf")
    assert rep.embedded == [] and "composite" in rep.left[0].reason


def test_letter_check_puts_back_a_bolder_font(
    tmp_path: Path, free_fonts: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deliberately wrong swap (bold for regular, widths ignored) must be caught and undone."""
    sans = ef.SUBSTITUTES["sans"]
    monkeypatch.setitem(ef.SUBSTITUTES, "sans", (sans[1], sans[0], sans[3], sans[2]))
    monkeypatch.setattr(ef, "ALTERNATES", {})  # no second choice to fall back to
    monkeypatch.setattr(ef, "WIDTH_TOLERANCE", 1e9)
    src = make_text_pdf(
        tmp_path / "in.pdf", [[(72, 700, 12, "The quick brown fox jumps over the lazy dog")]]
    )
    out = tmp_path / "out.pdf"
    rep = embed_fonts_checked(src, out)
    assert rep.embedded == []
    assert [d.font for d in rep.undone] == ["Helvetica"]
    assert "heavier or lighter" in rep.undone[0].reason


def test_letter_check_catches_a_missing_letter(
    tmp_path: Path, free_fonts: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = ef._subset

    def without_e(plan: ef._Plan) -> bytes:
        plan.unicodes = {c: u for c, u in plan.unicodes.items() if u != ord("e")}
        return real(plan)

    monkeypatch.setattr(ef, "_subset", without_e)
    src = make_text_pdf(tmp_path / "in.pdf", [[(72, 700, 12, "One letter here")]])
    rep = embed_fonts_checked(src, tmp_path / "out.pdf")
    assert rep.embedded == []
    assert "letter 'e'" in rep.undone[0].reason


def test_letter_check_sees_changes_outside_letters(tmp_path: Path) -> None:
    a = make_text_pdf(tmp_path / "a.pdf", [[(72, 700, 12, "Same")]])
    b = make_text_pdf(tmp_path / "b.pdf", [[(72, 700, 12, "Same"), (300, 300, 30, "New")]])
    check = letter_check(a, b, [1], {"NoSuchFont"})
    assert check.outside[1] > 0 and check.pages_failed() == {1}


def test_pipeline_embeds_and_notes_what_is_left(tmp_path: Path, settings, free_fonts: None) -> None:
    from a11y_engine.pipeline import JobContext, run_pipeline

    src = make_text_pdf(tmp_path / "in.pdf", TEXT)
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        pdf.pages[0].obj.Resources.Font.F2.BaseFont = pikepdf.Name("/Garamond-Bold")
        pdf.save(src)
    work = tmp_path / "w"
    work.mkdir()
    ctx = JobContext("j", src.name, src, work, settings)
    by = {r.stage: r for r in run_pipeline(ctx)}
    st = by["settings"]
    assert "1 font(s) embedded" in st.summary and "1 font(s) still not embedded" in st.summary
    integ = by["validate"].data["integrity"]
    assert integ["ok"] and integ["pages_rendering_differently"] == []
    assert integ["pages_with_new_letter_outlines"] == [1]
    notes = by["review"].data["notes"]
    assert len(notes) == 1 and notes[0].startswith("Font Garamond-Bold (page 1) is not embedded")


def test_embedding_can_be_turned_off(tmp_path: Path, settings, free_fonts: None) -> None:
    from a11y_engine.pipeline import JobContext, run_pipeline

    settings.embed_fonts = False
    src = make_text_pdf(tmp_path / "in.pdf", TEXT)
    work = tmp_path / "w"
    work.mkdir()
    ctx = JobContext("j", src.name, src, work, settings)
    by = {r.stage: r for r in run_pipeline(ctx)}
    assert "embedded_fonts" not in by["settings"].data
    assert by["validate"].data["integrity"]["pages_with_new_letter_outlines"] == []


def _field_pdf(path: Path, shared_with_dr: bool) -> None:
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(300, 200))
    page = pdf.pages[0]
    ap = pdf.make_stream(b"/Tx BMC q BT 0 0 0 rg /Helvetica 12 Tf 2 5 Td <> Tj ET Q EMC")
    ap.Type = pikepdf.Name.XObject
    ap.Subtype = pikepdf.Name.Form
    ap.BBox = [0, 0, 200, 20]
    helv = pikepdf.Dictionary(
        Type=pikepdf.Name.Font,
        Subtype=pikepdf.Name.Type1,
        BaseFont=pikepdf.Name.Helvetica,
        Encoding=pikepdf.Name.WinAnsiEncoding,
    )
    if shared_with_dr:
        helv = pdf.make_indirect(helv)
    ap.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(Helvetica=helv))
    field = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Annot,
            Subtype=pikepdf.Name.Widget,
            FT=pikepdf.Name.Tx,
            T=pikepdf.String("name"),
            Rect=[50, 100, 250, 120],
            AP=pikepdf.Dictionary(N=ap),
            P=page.obj,
        )
    )
    page.obj.Annots = pdf.make_indirect(pikepdf.Array([field]))
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array([field]))
    if shared_with_dr:
        pdf.Root.AcroForm.DR = pikepdf.Dictionary(Font=pikepdf.Dictionary(Helv=helv))
        pdf.Root.AcroForm.DA = pikepdf.String("/Helv 0 Tf 0 g")
    pdf.save(path)


@pytest.mark.parametrize("shared_with_dr", [False, True])
def test_empty_form_field_font_is_embedded(
    tmp_path: Path, free_fonts: None, shared_with_dr: bool
) -> None:
    """An empty text field's appearance selects Helvetica and shows an empty string; veraPDF
    still asks for the font to be embedded. The form's default font, which viewers use for
    what a person types, stays as it was."""
    src = tmp_path / "field.pdf"
    _field_pdf(src, shared_with_dr)
    with pikepdf.open(src) as pdf:
        ap_bytes = pdf.pages[0].obj.Annots[0].AP.N.read_bytes()
        dr_before = pdf.Root.AcroForm.DR.Font.Helv.unparse(resolved=True) if shared_with_dr else b""

    out = tmp_path / "out.pdf"
    report = embed_fonts_checked(src, out)
    assert [d.font for d in report.embedded] == ["Helvetica"]
    assert report.embedded[0].letters == 0
    with pikepdf.open(out) as done:
        stream = done.pages[0].obj.Annots[0].AP.N
        font = stream.Resources.Font.Helvetica
        assert font.is_indirect
        assert "/FontFile2" in font.FontDescriptor
        assert stream.read_bytes() == ap_bytes
        assert done.Root.AcroForm.Fields[0].T == "name"
        if shared_with_dr:
            assert done.Root.AcroForm.DR.Font.Helv.unparse(resolved=True) == dr_before
            assert "/FontDescriptor" not in done.Root.AcroForm.DR.Font.Helv
    assert not compare(src, out)["pages_rendering_differently"]
