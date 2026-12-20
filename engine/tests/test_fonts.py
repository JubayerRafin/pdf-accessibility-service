from pathlib import Path

import pikepdf

from a11y_engine.pdf.fonts import fix_fonts, glyph_names, tex_unicode
from a11y_engine.pdf.integrity import compare
from tests.conftest import make_text_pdf


def _font_pdf(tmp_path: Path, differences: list | None, base: str = "/Helvetica") -> Path:
    src = make_text_pdf(tmp_path / "f.pdf", [[(72, 700, 12, "Hello world")]])
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        font = pdf.pages[0].obj.Resources.Font.F1
        font.BaseFont = pikepdf.Name(base)
        if differences is None:
            del font["/Encoding"]
        else:
            font.Encoding = pikepdf.Dictionary(
                Type=pikepdf.Name.Encoding,
                BaseEncoding=pikepdf.Name.WinAnsiEncoding,
                Differences=pikepdf.Array(differences),
            )
        pdf.save(src)
    return src


def test_tounicode_from_stated_encoding(tmp_path: Path) -> None:
    src = _font_pdf(tmp_path, [1, pikepdf.Name("/summationdisplay"), pikepdf.Name("/fi")])
    out = tmp_path / "o.pdf"
    rep = fix_fonts(src, out)
    assert "/Helvetica" in rep.tounicode_added
    with pikepdf.open(out) as pdf:
        cmap = pdf.pages[0].obj.Resources.Font.F1.ToUnicode.read_bytes().decode()
    assert "<01> <2211>" in cmap  # TeX name, via our table
    assert "<02> <FB01>" in cmap  # Adobe Glyph List
    assert "<48> <0048>" in cmap  # WinAnsi "H"
    assert compare(src, out, allow_text_change=True)["ok"]


def test_symbolic_font_without_encoding_is_skipped(tmp_path: Path) -> None:
    src = _font_pdf(tmp_path, None, base="/SomeSymbolFont")
    rep = fix_fonts(src, tmp_path / "o.pdf")
    assert "/SomeSymbolFont" not in rep.tounicode_added
    assert {"font": "/SomeSymbolFont", "reason": "no stated encoding"} in rep.tounicode_skipped


def test_existing_map_only_gets_gaps_filled(tmp_path: Path) -> None:
    src = _font_pdf(tmp_path, [1, pikepdf.Name("/parenleftbigg")])
    once = tmp_path / "a.pdf"
    fix_fonts(src, once)
    rep = fix_fonts(once, tmp_path / "b.pdf")
    assert rep.tounicode_added == []  # nothing missing the second time


def test_cid_fixes(tmp_path: Path) -> None:
    src = make_text_pdf(tmp_path / "c.pdf", [[(72, 700, 12, "x")]])
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        fd = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.FontDescriptor,
                FontFile2=pdf.make_stream(b"x"),
                CIDSet=pdf.make_stream(b"\xff"),
            )
        )
        desc = pikepdf.Dictionary(
            Type=pikepdf.Name.Font, Subtype=pikepdf.Name.CIDFontType2, FontDescriptor=fd
        )
        t0 = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Font,
                Subtype=pikepdf.Name.Type0,
                BaseFont=pikepdf.Name("/X"),
                DescendantFonts=pikepdf.Array([desc]),
            )
        )
        pdf.pages[0].obj.Resources.Font.F3 = t0
        pdf.save(src)
    out = tmp_path / "o.pdf"
    rep = fix_fonts(src, out)
    assert rep.cidtogid_added == ["/X"] and rep.cidset_removed == ["/X"]


def test_glyph_name_helpers() -> None:
    assert tex_unicode("integraldisplay") == "\u222b"
    assert tex_unicode("braceleftBigg") == "{"
    assert tex_unicode("notaname") is None
    d = pikepdf.Dictionary(Encoding=pikepdf.Dictionary(Differences=[5, pikepdf.Name("/a")]))
    assert glyph_names(d) == {5: "a"}


def test_text_change_needs_permission(tmp_path: Path) -> None:
    a = make_text_pdf(tmp_path / "a.pdf", [[(72, 700, 12, "One")]])
    b = make_text_pdf(tmp_path / "b.pdf", [[(72, 700, 12, "Two")]])
    assert not compare(a, b)["ok"]
