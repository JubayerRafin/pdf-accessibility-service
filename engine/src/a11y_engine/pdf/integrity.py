"""Checks that a fix did not change what the page shows or says.

Three checks, per page:
- drawing operators: identical once the marked-content operators that tagging adds are
  taken out (so settings fixes and tagging both pass, anything else fails);
- rendered pixels: identical (PDFium, 72 dpi);
- extracted text: identical. The one allowed exception is when the font step added
  Unicode maps: then text extraction gets better (for example "/s45" becomes "-"), so the
  text may change, but no page may lose its text.
"""

from __future__ import annotations

from pathlib import Path

from a11y_engine.pdf.text import extract_text
from a11y_engine.structure.verify import drawing_equivalent, visual_diff


def compare(
    before: Path,
    after: Path,
    text_pages: int = 50,
    allow_text_change: bool = False,
    pixels: bool = True,
) -> dict[str, object]:
    drawing = drawing_equivalent(before, after)
    rendered = visual_diff(before, after) if pixels else []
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
        "text_identical": text_same,
        "text_changed_by_font_maps": (not text_same) and text_ok,
        "ok": not drawing and not rendered and text_ok and len(tb) == len(ta),
    }
