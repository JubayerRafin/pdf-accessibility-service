"""Proof that tagging changed nothing a reader can see.

Two independent checks, both per page:
1. Drawing operators: with every marked-content operator (BMC, BDC, EMC) taken out, the
   tagged page's operators must be byte-for-byte the original's.
2. Pixels: both versions are rendered with PDFium and must be identical.

A page that got an invisible OCR text layer (ocr/layer.py) passes check 1 only if taking the
layer's own operators out leaves the original operators, byte for byte and in order.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pikepdf
import pypdfium2 as pdfium
from PIL import Image

from a11y_engine.ocr.layer import strip_layer

_MARKED = {"BMC", "BDC", "EMC"}


def _drawing_ops(page: pikepdf.Page) -> list[bytes]:
    items = [
        item
        for item in pikepdf.parse_content_stream(page)
        if isinstance(item, pikepdf.ContentStreamInlineImage) or str(item.operator) not in _MARKED
    ]
    own = strip_layer(items)
    return [pikepdf.unparse_content_stream([item]) for item in (items if own is None else own)]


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


# Letter check, for pages whose only change is a font program (pdf/embed_fonts.py). The same
# text drawn with two fonts of the same widths differs only in the outlines of the letters.
# Each letter drawn with a new font is cut out of both renders and measured at its own size:
# - ink: total ink after / before (a missing letter has none; a bolder font has more);
# - shape: the share of inked pixels in either cut with no ink within SHAPE_RADIUS of the
#   letter's height in the other (another letter or a slanted one scores high).
# Outside the letters the page must not change at all. A font fails on a page when one
# letter changes grossly (missing, added, another letter) or when its letters as a group
# are heavier, lighter or shaped differently. Thresholds are calibrated against deliberately
# wrong swaps in docs/decisions/0011-embed-free-fonts.md.
LETTER_SCALE = 3.0  # 216 dpi
SHAPE_RADIUS = 0.08  # of the letter's height
SHAPE_RADIUS_TIGHT = 0.04
SHAPE_TOLERANCE = 64  # grey levels (0-255)
OUTSIDE_PAD = 0.35  # of the letter's height, around each letter, for the outside check
CROP_PAD_X, CROP_PAD_Y = 0.06, 0.2  # of the letter's height: the cut-out measured per letter
LETTER_SAMPLES = 5  # instances measured per letter, font and page (time on long pages)
LETTER_INK_LIMIT = 2.0  # one letter: ink ratio beyond 1/2..2 means missing or added
CHAR_SHAPE_LIMIT = 0.5  # one character, mean over its cut-outs: half unexplained is another letter
GROUP_MIN_LETTERS = 5
GROUP_INK_LIMIT = 0.15  # median |ln(ink ratio)| of a font's letters on a page (about 16%)
GROUP_SHAPE_LIMIT = 0.06  # mean unexplained share at the tight radius, a font's letters on a page
GROUP_LEAN_LIMIT = 0.06  # share of a font's letters on a page that now lean


@dataclass
class Letter:
    page: int  # 1-based
    char: str
    font: str
    ink_ratio: float
    unexplained: float
    unexplained_tight: float = 0.0  # the same at SHAPE_RADIUS_TIGHT
    lean: int = 0  # 1 or -1 when the letter now leans (italic for upright, or back)

    def as_dict(self) -> dict[str, Any]:
        return {
            "page": self.page,
            "char": self.char,
            "font": self.font,
            "ink_ratio": round(self.ink_ratio, 3),
            "unexplained": round(self.unexplained, 3),
            "unexplained_tight": round(self.unexplained_tight, 3),
            "lean": self.lean,
        }


@dataclass
class LetterCheck:
    letters: list[Letter]
    outside: dict[int, int]  # page -> pixels changed outside the letters (0 expected)

    def failures(self) -> dict[tuple[int, str], str]:
        """(page, font) -> why the font looks different on that page."""
        out: dict[tuple[int, str], str] = {}
        groups: dict[tuple[int, str], list[Letter]] = {}
        chars: dict[tuple[int, str, str], list[Letter]] = {}
        for x in self.letters:
            groups.setdefault((x.page, x.font), []).append(x)
            chars.setdefault((x.page, x.font, x.char), []).append(x)
            if not (1 / LETTER_INK_LIMIT <= x.ink_ratio <= LETTER_INK_LIMIT):
                out.setdefault((x.page, x.font), f"letter '{x.char}' lost or gained ink")
        for (page, font, char), xs in chars.items():
            if sum(x.unexplained for x in xs) / len(xs) > CHAR_SHAPE_LIMIT:
                out.setdefault((page, font), f"letter '{char}' has another shape")
        for key, xs in groups.items():
            if key in out or len(xs) < GROUP_MIN_LETTERS:
                continue
            logs = sorted(abs(math.log(x.ink_ratio)) for x in xs)
            if logs[len(logs) // 2] > GROUP_INK_LIMIT:
                out[key] = "the letters are heavier or lighter"
            elif sum(x.unexplained_tight for x in xs) / len(xs) > GROUP_SHAPE_LIMIT:
                out[key] = "the letters have another shape"
            elif sum(1 for x in xs if x.lean) / len(xs) > GROUP_LEAN_LIMIT:
                out[key] = "the letters lean differently (italic or upright)"
        for page, pixels in self.outside.items():
            if pixels:
                for x in self.letters:
                    if x.page == page:
                        out.setdefault((page, x.font), "something outside the letters changed")
        return out

    def pages_failed(self) -> set[int]:
        """Pages with a font that looks different, or with any change outside the letters
        (also on a page without letters of the checked fonts)."""
        pages = {p for p, _ in self.failures()}
        return pages | {p for p, v in self.outside.items() if v}

    def summary(self) -> dict[str, Any]:
        fails = self.failures()
        return {
            "pages": sorted(self.outside),
            "letters": len(self.letters),
            "pages_changed_outside_letters": sorted(p for p, v in self.outside.items() if v),
            "failures": [
                {"page": p, "font": f, "reason": r} for (p, f), r in sorted(fails.items())
            ],
        }


def _letters(
    page: Any, fonts: set[str]
) -> list[tuple[str, str, tuple[float, float, float, float]]]:
    """(char, font, loose box in PDF units) for every letter drawn with one of `fonts`."""
    import ctypes

    import pypdfium2.raw as raw

    out = []
    tp = page.get_textpage()
    try:
        buf = ctypes.create_string_buffer(256)
        flags = ctypes.c_int()
        rect = raw.FS_RECTF()
        for i in range(tp.count_chars()):
            raw.FPDFText_GetFontInfo(tp.raw, i, buf, 256, ctypes.byref(flags))
            name = buf.value.decode("latin-1", "replace")
            if name not in fonts:
                continue
            char = chr(raw.FPDFText_GetUnicode(tp.raw, i))
            if raw.FPDFText_IsGenerated(tp.raw, i) or not char.strip():
                continue
            if not raw.FPDFText_GetLooseCharBox(tp.raw, i, ctypes.byref(rect)):
                continue
            out.append((char, name, (rect.left, rect.bottom, rect.right, rect.top)))
    finally:
        tp.close()
    return out


def _background(img: Any) -> int:
    hist = img.histogram()
    return max(range(256), key=lambda v: hist[v])


def _ink(img: Any, background: int) -> tuple[float, Any]:
    """Total ink (difference from the background) and a mask of inked pixels."""
    from PIL import ImageChops

    diff = ImageChops.difference(img, Image.new("L", img.size, background))
    hist = diff.histogram()
    mask = diff.point(lambda v: 255 if v > SHAPE_TOLERANCE else 0)
    return float(sum(v * n for v, n in enumerate(hist))), mask


LEAN = 0.2  # shear tried for the lean test (about 11 degrees)


def _centroid(mask: Any) -> tuple[float, float] | None:
    """Mean (x, y) of the inked pixels, or None without ink."""
    w, h = mask.size
    f = mask.convert("F")
    cols = list(f.resize((w, 1), Image.Resampling.BOX).get_flattened_data())
    rows = list(f.resize((1, h), Image.Resampling.BOX).get_flattened_data())
    total = float(sum(cols))
    if total <= 0:
        return None
    return (
        sum(i * v for i, v in enumerate(cols)) / total,
        sum(i * v for i, v in enumerate(rows)) / float(sum(rows)),
    )


def _lean(a: Any, b: Any, radius: int) -> int:
    """-1, 0 or 1: whether `b` matches `a` best as it is, or leaned left or right by LEAN.
    `a` is moved onto `b`'s centre first, so only the shape counts. An italic swapped for an
    upright letter (or back) leans; outline differences between same-style fonts do not."""
    ca, cb = _centroid(a), _centroid(b)
    if ca is None or cb is None:
        return 0
    w, h = a.size
    dx = cb[0] - ca[0]
    scores: dict[int, float] = {}
    for k in (-1, 0, 1):
        s = k * LEAN
        # output (x, y) takes input (x - dx + s * (y - cy), y): leaned right going up
        moved = a.transform(
            (w, h),
            Image.Transform.AFFINE,
            (1, s, -dx - s * ca[1], 0, 1, 0),
            Image.Resampling.NEAREST,
        )
        scores[k] = _unexplained_share(moved, b, radius)
    best = min(scores, key=lambda k: scores[k])
    # A lean only counts when it explains clearly more of the letter than no lean.
    return best if best and scores[best] < 0.6 * scores[0] - 0.02 else 0


def _unexplained_share(a: Any, b: Any, radius: int) -> float:
    """Share of inked pixels in either mask with no ink near them in the other."""
    from PIL import ImageChops, ImageFilter

    size = 2 * radius + 1
    lone = (
        ImageChops.subtract(a, b.filter(ImageFilter.MaxFilter(size))).histogram()[255]
        + ImageChops.subtract(b, a.filter(ImageFilter.MaxFilter(size))).histogram()[255]
    )
    total = a.histogram()[255] + b.histogram()[255]
    return lone / total if total else 0.0


def _pixel_box(
    rect: tuple[float, float, float, float],
    pad_x: float,
    pad_y: float,
    page_height: float,
    size: tuple[int, int],
) -> tuple[int, int, int, int]:
    """A box in PDF units (y up), padded, as pixels of a render at LETTER_SCALE (y down)."""
    x0, y0, x1, y1 = rect
    return (
        max(0, int((x0 - pad_x) * LETTER_SCALE)),
        max(0, int((page_height - y1 - pad_y) * LETTER_SCALE)),
        min(size[0], int((x1 + pad_x) * LETTER_SCALE) + 1),
        min(size[1], int((page_height - y0 + pad_y) * LETTER_SCALE) + 1),
    )


def letter_check(before: Path, after: Path, pages: list[int], fonts: set[str]) -> LetterCheck:
    """Measure every letter drawn with `fonts` (names as PDFium reports them in `after`) on
    the given 1-based pages, and count pixels that changed outside those letters."""
    from PIL import ImageChops, ImageDraw

    letters: list[Letter] = []
    outside: dict[int, int] = {}
    da = pdfium.PdfDocument(str(before))
    db = pdfium.PdfDocument(str(after))
    try:
        for number in pages:
            if not (1 <= number <= min(len(da), len(db))):
                continue
            pa, pb = da[number - 1], db[number - 1]
            try:
                found = _letters(pb, fonts)
                a = pa.render(scale=LETTER_SCALE, may_draw_forms=True, grayscale=True)
                b = pb.render(scale=LETTER_SCALE, may_draw_forms=True, grayscale=True)
                ia, ib = a.to_pil().convert("L"), b.to_pil().convert("L")
                height = pb.get_height()
            finally:
                pa.close()
                pb.close()
            if ia.size != ib.size:
                outside[number] = ia.size[0] * ia.size[1]
                continue
            mask = Image.new("L", ia.size, 0)
            draw = ImageDraw.Draw(mask)
            seen: dict[tuple[str, str], int] = {}

            for char, font, (x0, y0, x1, y1) in found:
                h = max(y1 - y0, 1.0)
                rect = (x0, y0, x1, y1)
                outer = _pixel_box(rect, OUTSIDE_PAD * h, OUTSIDE_PAD * h, height, ia.size)
                if outer[2] <= outer[0] or outer[3] <= outer[1]:
                    continue
                draw.rectangle(outer, fill=255)  # every letter is excluded from the outside check
                n = seen.get((font, char), 0)
                if n >= LETTER_SAMPLES:
                    continue
                seen[(font, char)] = n + 1
                box = _pixel_box(rect, CROP_PAD_X * h, CROP_PAD_Y * h, height, ia.size)
                ca, cb = ia.crop(box), ib.crop(box)
                bg = _background(ca)
                ink_a, mask_a = _ink(ca, bg)
                ink_b, mask_b = _ink(cb, bg)
                radius = max(1, round(SHAPE_RADIUS * h * LETTER_SCALE))
                tight = max(1, round(SHAPE_RADIUS_TIGHT * h * LETTER_SCALE))
                letters.append(
                    Letter(
                        number,
                        char,
                        font,
                        (ink_b + 255.0) / (ink_a + 255.0),
                        _unexplained_share(mask_a, mask_b, radius),
                        _unexplained_share(mask_a, mask_b, tight),
                        _lean(mask_a, mask_b, tight),
                    )
                )
            diff = ImageChops.difference(ia, ib)
            diff.paste(0, mask=mask)
            outside[number] = sum(diff.point(lambda v: 1 if v > 8 else 0).histogram()[1:])
    finally:
        da.close()
        db.close()
    return LetterCheck(letters, outside)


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


def render_png_in_child(path: str, page_index: int, out: str, scale: float = 1.5) -> dict[str, int]:
    """`render_png` inside the sandbox; the picture goes to `out`. A page built to need gigabytes
    at this scale stops the child, not the API."""
    data = render_png(Path(path), page_index, scale)
    Path(out).write_bytes(data)
    return {"bytes": len(data)}
