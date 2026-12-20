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


def _form_ops(
    resources: Any, depth: int = 0, seen: set[tuple[int, int]] | None = None
) -> list[Any]:
    """Drawing operators of the form XObjects a page uses, by name, nested forms included.

    The repair of existing tags may add marked content inside a form, so forms get the same
    check as the page itself.
    """
    out: list[Any] = []
    if depth > 8 or not isinstance(resources, pikepdf.Dictionary):
        return out
    seen = set() if seen is None else seen
    xobjects = resources.get("/XObject")
    if not isinstance(xobjects, pikepdf.Dictionary):
        return out
    for name in sorted(xobjects.keys()):
        xo = xobjects[name]
        if not isinstance(xo, pikepdf.Stream) or str(xo.get("/Subtype", "")) != "/Form":
            continue
        if xo.is_indirect:
            if xo.objgen in seen:
                continue
            seen.add(xo.objgen)
        try:
            ops = [
                pikepdf.unparse_content_stream([item])
                for item in pikepdf.parse_content_stream(xo)
                if isinstance(item, pikepdf.ContentStreamInlineImage)
                or str(item.operator) not in _MARKED
            ]
        except Exception:
            ops = [xo.read_raw_bytes()]
        out.append((name, ops, _form_ops(xo.get("/Resources"), depth + 1, seen)))
    return out


def drawing_equivalent(before: Path, after: Path) -> list[int]:
    """1-based page numbers whose drawing operators (page or forms it uses) differ."""
    changed: list[int] = []
    with pikepdf.open(before) as a, pikepdf.open(after) as b:
        if len(a.pages) != len(b.pages):
            return list(range(1, max(len(a.pages), len(b.pages)) + 1))
        for i, (pa, pb) in enumerate(zip(a.pages, b.pages, strict=True)):
            if _drawing_ops(pa) != _drawing_ops(pb) or _form_ops(
                pa.obj.get("/Resources")
            ) != _form_ops(pb.obj.get("/Resources")):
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
