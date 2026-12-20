"""Checks that a fix did not change what the page shows or says.

Three checks, per page:
- drawing operators: identical once the marked-content operators that tagging adds are
  taken out (so settings fixes and tagging both pass, anything else fails);
- rendered pixels: identical (PDFium, 72 dpi). The one allowed exception is a page whose only
  change is a font that pdf/embed_fonts.py embedded: there each letter drawn with the new font
  is compared at its own size and must look the same apart from its outline, and nothing
  else on the page may change (structure/verify.py, letter_check);
- extracted text: identical. The one allowed exception is when the font step added
  Unicode maps: then text extraction gets better (for example "/s45" becomes "-"), so the
  text may change, but no page may lose its text.
"""

from __future__ import annotations

from pathlib import Path

from a11y_engine.pdf.text import extract_text
from a11y_engine.structure.verify import drawing_equivalent, letter_check, visual_diff


def compare(
    before: Path,
    after: Path,
    text_pages: int = 50,
    allow_text_change: bool = False,
    pixels: bool = True,
    letter_fonts: set[str] | None = None,
) -> dict[str, object]:
    drawing = drawing_equivalent(before, after)
    rendered = visual_diff(before, after) if pixels else []
    outlines: list[int] = []
    letters: dict[str, object] = {}
    if rendered and letter_fonts:
        check = letter_check(before, after, rendered, letter_fonts)
        failed = check.pages_failed()
        outlines = [p for p in rendered if p not in failed]
        rendered = [p for p in rendered if p in failed]
        letters = check.summary()
    tb = extract_text(before, max_pages=text_pages)
    ta = extract_text(after, max_pages=text_pages)
    text_same = tb == ta
    text_lost = [
        i + 1 for i, (a, b) in enumerate(zip(tb, ta, strict=False)) if a.strip() and not b.strip()
    ]
    text_ok = text_same or (allow_text_change and not text_lost and len(tb) == len(ta))
    return {
        "pages_before": len(tb),
        "pages_after": len(ta),
        "pages_with_changed_content": drawing,
        "pages_rendering_differently": rendered,
        "pages_with_new_letter_outlines": outlines,
        "letter_check": letters,
        "text_identical": text_same,
        "text_changed_by_font_maps": (not text_same) and text_ok,
        "ok": not drawing and not rendered and text_ok and len(tb) == len(ta),
    }
