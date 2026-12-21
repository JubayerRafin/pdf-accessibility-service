"""Word's joined letters in Calibri get their real letters ("ti", not "Ɵ")."""

from __future__ import annotations

from pathlib import Path

import pikepdf
import pypdfium2 as pdfium

from a11y_engine.pdf.fonts import CALIBRI_LIGATURES, fix_fonts

AGENDA = (
    Path(__file__).parents[2] / "docs" / "showcase" / "before" / "CDTF-agenda-December-3-2026.pdf"
)


def first_page_text(path: Path) -> str:
    doc = pdfium.PdfDocument(str(path))
    try:
        return doc[0].get_textpage().get_text_range()
    finally:
        doc.close()


def test_word_ti_ligature_is_read_as_ti(tmp_path: Path) -> None:
    assert "LegislaƟve" in first_page_text(AGENDA)
    out = tmp_path / "out.pdf"
    report = fix_fonts(AGENDA, out)
    assert sorted(report.ligatures_mapped) == ["MEFILH+Calibri-Bold: ti", "MEFIOI+Calibri: ti"]
    assert report.text_maps_changed and report.as_dict()["ligatures_mapped"]
    text = first_page_text(out)
    assert "Legislative Branch Organizational Updates" in text and "Ɵ" not in text
    # the font's own entries (ff, ffi) are kept as they were
    with pikepdf.open(out) as pdf:
        tu = pdf.pages[0].Resources.Font["/TT3"].ToUnicode.read_bytes()
    assert b"<012B> <FB00>" in tu and b"<0138> <FB03>" in tu and b"<019F> <00740069>" in tu
    # running it again changes nothing more
    again = fix_fonts(out, tmp_path / "again.pdf")
    assert again.ligatures_mapped == []


def test_a_glyph_whose_width_does_not_fit_the_letters_is_left_alone(tmp_path: Path) -> None:
    src = tmp_path / "odd-width.pdf"
    with pikepdf.open(AGENDA) as pdf:
        fonts = [
            o
            for o in pdf.objects
            if isinstance(o, pikepdf.Dictionary) and o.get("/Subtype") == pikepdf.Name.Type0
        ]
        for font in fonts:
            desc = font.DescendantFonts[0]
            w = list(desc.W)
            for i, x in enumerate(w):
                if isinstance(x, pikepdf.Array):
                    start = int(w[i - 1])
                    desc.W[i] = pikepdf.Array(
                        [900 if start + k == 0x19F else v for k, v in enumerate(x)]
                    )
        pdf.save(src)
    report = fix_fonts(src, tmp_path / "out.pdf")
    assert report.ligatures_mapped == []
    assert "LegislaƟve" in first_page_text(tmp_path / "out.pdf")


def test_table_is_only_ligatures() -> None:
    assert all(2 <= len(t) <= 3 and set(t) <= set("filt") for t in CALIBRI_LIGATURES.values())
