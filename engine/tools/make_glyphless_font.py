"""Build glyphless.ttf: the font of the invisible OCR text layer.

The font has one glyph, 500/1000 em wide, that every character code maps to. Its outline is a
single line from corner to corner, closed on itself: it encloses no area, so even a viewer
that ignored text render mode 3 would paint nothing, yet it gives the glyph a full-height box,
which PDF viewers use to select, highlight and find the text (with an empty glyph, PDFium
finds no text at all on a turned page). The PDF side maps each code back to its Unicode
character (ToUnicode).
Our own work (MIT, like the repository). Run from the engine folder:

    uv run --with fonttools python tools/make_glyphless_font.py
"""

from pathlib import Path

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

OUT = Path(__file__).resolve().parents[1] / "src" / "a11y_engine" / "ocr" / "glyphless.ttf"


def main() -> None:
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder([".notdef", "glyph"])
    fb.setupCharacterMap({0x20: "glyph"})
    empty = TTGlyphPen(None).glyph()
    pen = TTGlyphPen(None)
    pen.moveTo((0, 0))
    pen.lineTo((500, 1000))
    pen.closePath()
    fb.setupGlyf({".notdef": empty, "glyph": pen.glyph()})
    fb.setupHorizontalMetrics({".notdef": (500, 0), "glyph": (500, 0)})
    fb.setupHorizontalHeader(ascent=1000, descent=0)
    fb.setupNameTable({"familyName": "GlyphLessFont", "styleName": "Regular"})
    fb.setupOS2(sTypoAscender=1000, sTypoDescender=0, usWinAscent=1000, usWinDescent=0)
    fb.setupPost()
    fb.save(str(OUT))
    print(OUT, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
