"""Bullets from Word's Symbol and Wingdings fonts get real characters, not private-use ones."""

from __future__ import annotations

from pathlib import Path

import pikepdf
from pikepdf import Array, Dictionary, Name

from a11y_engine.pdf.fonts import SYMBOL_CHARS, WINGDINGS_CHARS, _read_tounicode, fix_fonts

PILOT_BULLET = "\uf0b7"


def _map(pdf: pikepdf.Pdf, pairs: dict[int, str], width: int) -> pikepdf.Stream:
    body = "".join(
        f"<{code:0{width}X}> <{''.join(f'{b:02X}' for b in text.encode('utf-16-be'))}>\n"
        for code, text in pairs.items()
    )
    space = "<0000> <FFFF>" if width == 4 else "<00> <FF>"
    return pdf.make_stream(
        (
            "/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
            "/CMapName /Adobe-Identity-UCS def /CMapType 2 def\n"
            f"1 begincodespacerange {space} endcodespacerange\n"
            f"{len(pairs)} beginbfchar\n{body}endbfchar\n"
            "endcmap CMapName currentdict /CMap defineresource pop end end\n"
        ).encode("ascii")
    )


def _type0(pdf: pikepdf.Pdf, name: str, pairs: dict[int, str]) -> Dictionary:
    desc = Dictionary(
        Type=Name.Font,
        Subtype=Name.CIDFontType2,
        BaseFont=Name("/" + name),
        CIDSystemInfo=Dictionary(Registry="Adobe", Ordering="Identity", Supplement=0),
        FontDescriptor=Dictionary(Type=Name.FontDescriptor, FontName=Name("/" + name), Flags=4),
    )
    return pdf.make_indirect(
        Dictionary(
            Type=Name.Font,
            Subtype=Name.Type0,
            BaseFont=Name("/" + name),
            Encoding=Name("/Identity-H"),
            DescendantFonts=Array([pdf.make_indirect(desc)]),
            ToUnicode=_map(pdf, pairs, 4),
        )
    )


def test_symbol_and_wingdings_bullets_are_mapped(tmp_path: Path) -> None:
    pdf = pikepdf.new()
    page = pdf.add_blank_page()
    fonts = {
        # Microsoft Print to PDF hides the name; here it is the subset name
        "/F1": _type0(pdf, "ABCDEF+Symbol", {0x78: PILOT_BULLET, 0x10: "A"}),
        "/F2": pdf.make_indirect(
            Dictionary(
                Type=Name.Font,
                Subtype=Name.TrueType,
                BaseFont=Name.Wingdings,
                FirstChar=167,
                LastChar=216,
                ToUnicode=_map(pdf, {0xA7: "\uf0a7", 0xD8: "\uf0d8"}, 2),
            )
        ),
        "/F3": _type0(pdf, "Corporate-Icons", {0x05: PILOT_BULLET}),  # unknown: left alone
    }
    page.obj.Resources = Dictionary(Font=Dictionary(fonts))
    src = tmp_path / "in.pdf"
    pdf.save(src)

    out = tmp_path / "out.pdf"
    report = fix_fonts(src, out)
    assert sorted(report.symbols_mapped) == ["ABCDEF+Symbol: •", "Wingdings: ▪ ➢"]
    assert report.text_maps_changed
    with pikepdf.open(out) as done:
        f = done.pages[0].Resources.Font
        assert _read_tounicode(f["/F1"].ToUnicode) == {0x78: "•", 0x10: "A"}
        assert _read_tounicode(f["/F2"].ToUnicode) == {0xA7: "▪", 0xD8: "➢"}
        assert _read_tounicode(f["/F3"].ToUnicode) == {0x05: PILOT_BULLET}
    assert fix_fonts(out, tmp_path / "again.pdf").symbols_mapped == []


def test_tables_hold_real_characters() -> None:
    assert SYMBOL_CHARS[0xB7] == "•" and SYMBOL_CHARS[0x61] == "α" and SYMBOL_CHARS[0xAE] == "→"
    assert WINGDINGS_CHARS[0xFC] == "✓"
    for ch in [*SYMBOL_CHARS.values(), *WINGDINGS_CHARS.values()]:
        assert not 0xE000 <= ord(ch) <= 0xF8FF
