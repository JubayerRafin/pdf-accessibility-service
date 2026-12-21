"""Find the same picture again, so a reviewer describes it once (ADR 19).

A town's files repeat the same pictures: the city seal on every agenda, a department logo
on every notice, the same map in a staff report and its resolution. Without this, the
reviewer writes the same description again for each copy. Here each picture gets a small
fingerprint taken from how it looks on the page, and two pictures match only when their
shape, their light and dark pattern and their colours all agree.

Fingerprints come from the original file, rendered with pdfium, so they work the same for
embedded images, drawn figures and scans, and for a picture placed at another size. A
picture that is almost one flat colour gets no fingerprint: blank boxes, rules and
backgrounds look alike without being the same picture.

The fingerprint holds no picture: 64 bits of light and dark, 16 average colours and the
shape, which cannot be turned back into the image.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium

VERSION = "p1"
# Two pictures are "the same" when all three agree (tuned on eval/scripts/same_picture_eval.py)
MAX_HASH_BITS = 6  # of 64 light/dark comparisons
MAX_COLOUR_DIFF = 16.0  # mean difference of the 4x4 average colours, 0-255
MAX_SHAPE_DIFF = 0.08  # relative difference of width / height
MIN_CONTRAST = 6.0  # grey standard deviation below which a picture counts as flat
MIN_SIDE_PT = 8.0  # smaller pictures (bullets, dots) are not fingerprinted
RENDER_TARGET_PX = 160  # the longer side of the picture as rendered for the fingerprint


@dataclass(frozen=True)
class Fingerprint:
    shape: float  # width / height
    dhash: int  # 64 bits
    colours: tuple[int, ...]  # 4 x 4 x RGB averages

    def encode(self) -> str:
        colours = bytes(self.colours).hex()
        return f"{VERSION}:{self.shape:.4f}:{self.dhash:016x}:{colours}"

    @staticmethod
    def decode(text: str) -> Fingerprint | None:
        try:
            version, shape, dhash, colours = text.split(":")
            if version != VERSION:
                return None
            return Fingerprint(float(shape), int(dhash, 16), tuple(bytes.fromhex(colours)))
        except ValueError:
            return None


def same_picture(a: Fingerprint, b: Fingerprint) -> bool:
    if abs(a.shape - b.shape) / max(a.shape, b.shape) > MAX_SHAPE_DIFF:
        return False
    if (a.dhash ^ b.dhash).bit_count() > MAX_HASH_BITS:
        return False
    diff = sum(abs(x - y) for x, y in zip(a.colours, b.colours, strict=True))
    return diff / len(a.colours) <= MAX_COLOUR_DIFF


def fingerprint_image(image: Any) -> Fingerprint | None:
    """Fingerprint a PIL image of one picture; None for a flat or tiny one."""
    from PIL import Image, ImageStat

    if image.width < 4 or image.height < 4:
        return None
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        white = Image.new("RGBA", image.size, (255, 255, 255, 255))
        image = Image.alpha_composite(white, image)
    rgb = image.convert("RGB")
    grey = rgb.convert("L")
    if ImageStat.Stat(grey).stddev[0] < MIN_CONTRAST:
        return None
    small = grey.resize((9, 8), Image.Resampling.LANCZOS)
    px = list(small.tobytes())
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | int(px[row * 9 + col] > px[row * 9 + col + 1])
    colours = tuple(rgb.resize((4, 4), Image.Resampling.BOX).tobytes())
    return Fingerprint(round(image.width / image.height, 4), bits, colours)


Region = tuple[int, tuple[float, float, float, float], float | None]  # page, bbox, page height


def fingerprint_regions(path: Path, regions: Sequence[Region]) -> list[str]:
    """One encoded fingerprint per region ("" where there is none), rendering each page once.

    A bbox is in PDF coordinates with y up, as in the structure plan and `crop_png`; a page
    height of None means the page's own height, as the repair step uses.
    """
    out = [""] * len(regions)
    by_page: dict[int, list[int]] = {}
    for i, (page, bbox, _h) in enumerate(regions):
        x0, y0, x1, y1 = bbox
        if min(x1 - x0, y1 - y0) >= MIN_SIDE_PT:
            by_page.setdefault(page, []).append(i)
    if not by_page:
        return out
    doc = pdfium.PdfDocument(str(path))
    try:
        for page_index, idx in sorted(by_page.items()):
            if not 0 <= page_index < len(doc):
                continue
            longest = max(
                max(regions[i][1][2] - regions[i][1][0], regions[i][1][3] - regions[i][1][1])
                for i in idx
            )
            # Small pictures get more pixels, big ones fewer; within limits a CPU renders fast.
            scale = min(max(RENDER_TARGET_PX / max(longest, 1.0), 0.5), 4.0)
            page = doc[page_index]
            try:
                image: Any = page.render(scale=scale, may_draw_forms=True).to_pil()
            finally:
                page.close()
            own_height = float(doc[page_index].get_height())
            for i in idx:
                _, (x0, y0, x1, y1), given = regions[i]
                height = own_height if given is None else given
                box = (
                    max(0, round(x0 * scale)),
                    max(0, round((height - y1) * scale)),
                    min(image.width, round(x1 * scale)),
                    min(image.height, round((height - y0) * scale)),
                )
                if box[2] - box[0] < 4 or box[3] - box[1] < 4:
                    continue
                fp = fingerprint_image(image.crop(box))
                out[i] = fp.encode() if fp else ""
    finally:
        doc.close()
    return out


def groups(prints: Iterable[tuple[str, str]]) -> dict[str, list[str]]:
    """For each key, the other keys whose picture is the same (keys with no match are left out).

    `prints` holds (key, encoded fingerprint). Matching is not transitive, so each key lists
    only the pictures it matches itself.
    """
    decoded = [(k, f) for k, text in prints if text and (f := Fingerprint.decode(text))]
    out: dict[str, list[str]] = {}
    for i, (ka, fa) in enumerate(decoded):
        for kb, fb in decoded[i + 1 :]:
            if same_picture(fa, fb):
                out.setdefault(ka, []).append(kb)
                out.setdefault(kb, []).append(ka)
    return out


# ----------------------------------------------------------------- pictures in a job's plans


@dataclass
class Picture:
    """One picture in a file under review, as the console and the copy step see it."""

    id: str  # block id (structure plan) or item id (repair)
    kind: str  # "plan" or "repair"
    page: int
    bbox: tuple[float, float, float, float]
    height: float | None  # page height for the crop; None: the page's own
    text: str = ""  # text drawn inside the picture, when the plan holds it
    alt: str = ""
    alt_long: str = ""
    decorative: bool = False
    described: bool = False  # a person wrote or confirmed its description
    print: str = ""


def plan_pictures(plan: Any, repair: Any) -> list[Picture]:
    """The figures of a structure plan and the picture items of a repair, with their state."""
    out: list[Picture] = []
    if plan is not None:
        for page in plan.pages:
            for b in page.blocks:
                if b.role != "figure":
                    continue
                decorative = "decorative" in b.flags
                person = b.alt_source == "reviewer" or b.confirmed
                has_text = decorative or (b.alt_source != "placeholder" and bool(b.alt.strip()))
                out.append(
                    Picture(
                        id=b.id,
                        kind="plan",
                        page=page.index,
                        bbox=b.bbox,
                        height=page.height,
                        text=b.text,
                        alt="" if b.alt_source == "placeholder" else b.alt,
                        alt_long=b.alt_long,
                        decorative=decorative,
                        described=person and has_text,
                    )
                )
    if repair is not None:
        for item in repair.items:
            if item.kind not in ("figure_alt", "new_figure") or item.page is None:
                continue
            if item.bbox is None:
                continue
            reviewed = repair.reviewed_alts.get(item.id, "").strip()
            out.append(
                Picture(
                    id=item.id,
                    kind="repair",
                    page=item.page,
                    bbox=item.bbox,
                    height=None,
                    alt=reviewed or ("" if item.alt_source == "placeholder" else item.alt),
                    described=bool(reviewed),
                )
            )
    return out


def _words(text: str) -> set[str]:
    return {w for w in "".join(c.lower() if c.isalnum() else " " for c in text).split() if w}


def same(a: Picture, b: Picture) -> bool:
    """Same picture: the fingerprints agree, and any text drawn inside both pictures agrees.

    Letterheads and title banners look alike from afar but name different people; when the
    plan holds the words inside both pictures, those words must match too.
    """
    fa, fb = Fingerprint.decode(a.print), Fingerprint.decode(b.print)
    if fa is None or fb is None or not same_picture(fa, fb):
        return False
    wa, wb = _words(a.text), _words(b.text)
    if wa and wb:
        return len(wa & wb) / len(wa | wb) >= 0.8
    return True


def crop(path: Path, pic: Picture, scale: float = 1.5) -> bytes:
    """The picture as PNG, as the reviewer sees it next to its copies."""
    from a11y_engine.structure.verify import crop_png

    height = pic.height
    if height is None:
        doc = pdfium.PdfDocument(str(path))
        try:
            height = float(doc[pic.page].get_height())
        finally:
            doc.close()
    return crop_png(path, pic.page, pic.bbox, height, scale=scale, pad=2.0)


def fingerprints_in_child(path: str, regions: list[list[Any]]) -> list[str]:
    """`fingerprint_regions` inside the sandbox (regions as JSON lists)."""
    return fingerprint_regions(
        Path(path),
        [(int(p), (float(b[0]), float(b[1]), float(b[2]), float(b[3])), h) for p, b, h in regions],
    )


def crop_in_child(
    path: str, page: int, bbox: list[float], height: float | None, out: str
) -> dict[str, int]:
    """`crop` inside the sandbox; the picture goes to `out`."""
    pic = Picture(
        id="",
        kind="",
        page=page,
        bbox=(bbox[0], bbox[1], bbox[2], bbox[3]),
        height=height,
    )
    data = crop(Path(path), pic)
    Path(out).write_bytes(data)
    return {"bytes": len(data)}
