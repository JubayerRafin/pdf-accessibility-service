"""Proof that tagging changed nothing a reader can see.

Two independent checks, both per page:
1. Drawing operators: with every marked-content operator (BMC, BDC, EMC) taken out, the
   tagged page's operators must be byte-for-byte the original's.
2. Pixels: both versions are rendered with PDFium and must be identical.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pikepdf
import pypdfium2 as pdfium

_MARKED = {"BMC", "BDC", "EMC"}


def _drawing_ops(page: pikepdf.Page) -> list[bytes]:
    out: list[bytes] = []
    for item in pikepdf.parse_content_stream(page):
        if isinstance(item, pikepdf.ContentStreamInlineImage):
            out.append(pikepdf.unparse_content_stream([item]))
            continue
        if str(item.operator) in _MARKED:
            continue
        out.append(pikepdf.unparse_content_stream([item]))
    return out


def drawing_equivalent(before: Path, after: Path) -> list[int]:
    """1-based page numbers whose drawing operators differ."""
    changed: list[int] = []
    with pikepdf.open(before) as a, pikepdf.open(after) as b:
        if len(a.pages) != len(b.pages):
            return list(range(1, max(len(a.pages), len(b.pages)) + 1))
        for i, (pa, pb) in enumerate(zip(a.pages, b.pages, strict=True)):
            if _drawing_ops(pa) != _drawing_ops(pb):
                changed.append(i + 1)
    return changed


def page_pixel_hashes(path: Path, scale: float = 1.0, max_pages: int = 500) -> list[str]:
    doc = pdfium.PdfDocument(str(path))
    try:
        out: list[str] = []
        for i in range(min(len(doc), max_pages)):
            page = doc[i]
            bitmap = page.render(scale=scale, may_draw_forms=True)
            out.append(hashlib.sha256(bytes(bitmap.buffer)).hexdigest())
            bitmap.close()
            page.close()
        return out
    finally:
        doc.close()


def visual_diff(before: Path, after: Path, scale: float = 1.0) -> list[int]:
    """1-based page numbers that render differently."""
    a = page_pixel_hashes(before, scale)
    b = page_pixel_hashes(after, scale)
    if len(a) != len(b):
        return list(range(1, max(len(a), len(b)) + 1))
    return [i + 1 for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]


def render_png(path: Path, page_index: int, scale: float = 1.5) -> bytes:
    """A page as PNG, for the review console and the alt text step."""
    import io

    doc = pdfium.PdfDocument(str(path))
    try:
        page = doc[page_index]
        image: Any = page.render(scale=scale, may_draw_forms=True).to_pil()
        buf = io.BytesIO()
        image.save(buf, format="PNG", optimize=True)
        page.close()
        return buf.getvalue()
    finally:
        doc.close()


def crop_png(
    path: Path,
    page_index: int,
    bbox: tuple[float, float, float, float],
    page_height: float,
    scale: float = 2.0,
    pad: float = 6.0,
) -> bytes:
    """A region of a page (PDF coordinates, y up) as PNG."""
    import io

    doc = pdfium.PdfDocument(str(path))
    try:
        page = doc[page_index]
        image: Any = page.render(scale=scale, may_draw_forms=True).to_pil()
        x0, y0, x1, y1 = bbox
        left = max(0, int((x0 - pad) * scale))
        top = max(0, int((page_height - y1 - pad) * scale))
        right = min(image.width, int((x1 + pad) * scale))
        bottom = min(image.height, int((page_height - y0 + pad) * scale))
        buf = io.BytesIO()
        image.crop((left, top, max(right, left + 1), max(bottom, top + 1))).save(buf, "PNG")
        page.close()
        return buf.getvalue()
    finally:
        doc.close()
