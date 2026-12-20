"""Which pages are scans that need OCR.

A page needs OCR when it shows almost no real text (fewer than `max_chars` visible letters or
digits) and one or more pictures cover at least half of it: the page is a picture of text.
A page that already carries an invisible text layer (a scanner's own OCR) keeps it. A page
with a big picture and only a little real text (a scan with a stamped page number, or a poster)
is not read, because new text could repeat what is there; it is listed for the reviewer.

Everything here reads the file with PDFium and never changes it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

INVISIBLE = 3  # text render mode: neither filled nor stroked
CLIP_ONLY = 7


@dataclass
class PageScan:
    index: int
    visible_chars: int = 0
    invisible_chars: int = 0
    image_cover: float = 0.0  # share of the page covered by pictures (0..1)
    kind: str = "text"  # text | scan | scan_with_layer | partly_scanned | empty
    text_boxes: list[tuple[float, float, float, float]] = field(default_factory=list)

    @property
    def needs_ocr(self) -> bool:
        return self.kind == "scan"


def _cover(boxes: list[tuple[float, float, float, float]], w: float, h: float) -> float:
    """Share of the page under the union of the boxes, on a 64 x 64 grid."""
    if not boxes or w <= 0 or h <= 0:
        return 0.0
    n = 64
    grid = [[False] * n for _ in range(n)]
    for x0, y0, x1, y1 in boxes:
        c0, c1 = max(0, int(x0 / w * n)), min(n, int(x1 / w * n + 0.999))
        r0, r1 = max(0, int(y0 / h * n)), min(n, int(y1 / h * n + 0.999))
        for r in range(r0, r1):
            row = grid[r]
            for c in range(c0, c1):
                row[c] = True
    return sum(sum(row) for row in grid) / (n * n)


def scan_page(page: pdfium.PdfPage, index: int, max_chars: int = 20) -> PageScan:
    w, h = page.get_width(), page.get_height()
    left, bottom, _, _ = page.get_bbox()
    out = PageScan(index)
    images: list[tuple[float, float, float, float]] = []
    for obj in page.get_objects(max_depth=8):
        if obj.type == pdfium_c.FPDF_PAGEOBJ_IMAGE:
            x0, y0, x1, y1 = obj.get_bounds()
            images.append((x0 - left, y0 - bottom, x1 - left, y1 - bottom))
    textpage = page.get_textpage()
    try:
        for i in range(textpage.count_chars()):
            ch = pdfium_c.FPDFText_GetUnicode(textpage.raw, i)
            if not chr(ch).isalnum():
                continue
            obj = pdfium_c.FPDFText_GetTextObject(textpage.raw, i)
            mode = pdfium_c.FPDFTextObj_GetTextRenderMode(obj) if obj else 0
            if mode in (INVISIBLE, CLIP_ONLY):
                out.invisible_chars += 1
            else:
                out.visible_chars += 1
                box = textpage.get_charbox(i)
                out.text_boxes.append(box)
    finally:
        textpage.close()
    # /Rotate swaps width and height in PDFium's page size but not in object bounds
    pw, ph = (h, w) if page.get_rotation() in (90, 270) else (w, h)
    out.image_cover = round(_cover(images, pw, ph), 3)
    if out.visible_chars < max_chars and out.image_cover >= 0.5:
        out.kind = "scan_with_layer" if out.invisible_chars >= max_chars else "scan"
    elif out.image_cover >= 0.5 and out.visible_chars < 10 * max_chars:
        out.kind = "partly_scanned"
    elif out.visible_chars == 0 and out.invisible_chars == 0:
        out.kind = "empty"
    return out


def scan_file(path: Path, max_pages: int = 1000) -> list[PageScan]:
    doc = pdfium.PdfDocument(str(path))
    try:
        out = []
        for i in range(min(len(doc), max_pages)):
            page = doc[i]
            try:
                out.append(scan_page(page, i))
            finally:
                page.close()
        return out
    finally:
        doc.close()
