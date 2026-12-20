"""Render the pages that can hold tables and run a detector on them.

Between finding a region and reading its grid, the region is checked against the page's
own text: a region that is only a caption ("Table 1. ...") is dropped, a table the model
split into two regions is joined, and a header line just above the region (grouped column
headers are often left out) is added.

Results are in PDF points with y growing upwards and the media box's lower-left corner at
0,0: the same space the layout step reads characters in (pdfminer.six).
"""

from __future__ import annotations

import itertools
import logging
import re
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2 as pdfium

from a11y_engine.structure.content import Char, PageContent
from a11y_engine.tables.base import Box, DetectedCell, DetectedTable, TableDetector

log = logging.getLogger(__name__)

RENDER_SCALE = 2.0  # 144 dpi: what the models were measured at
MIN_CHARS = 20  # pages with less text than this hold no table worth reading
MERGE_GAP = 25.0  # points between two regions that are one table split in two
CAPTION = re.compile(r"^(table|tab\.|figure|fig\.|exhibit)\s*[\dIVX]+\b", re.I)

_detectors: dict[tuple[str, int], TableDetector] = {}


@dataclass
class PageTables:
    tables: list[DetectedTable] = field(default_factory=list)
    seconds: float = 0.0


@dataclass
class FoundTables:
    detector: str = ""
    pages: dict[int, PageTables] = field(default_factory=dict)
    unavailable: str = ""  # why no detector ran (model missing, Python version...)

    def count(self) -> int:
        return sum(len(p.tables) for p in self.pages.values())


def get_detector(name: str = "slanet-plus", threads: int = 4) -> TableDetector:
    key = (name, threads)
    if key not in _detectors:
        if name != "slanet-plus":
            raise ValueError(f"unknown table detector {name!r}")
        from a11y_engine.tables.slanet import SlanetDetector

        _detectors[key] = SlanetDetector(threads=threads)
    return _detectors[key]


@dataclass
class _Frame:
    """Maps rendered pixels to the layout step's PDF points and back."""

    off_x: float
    top: float

    def to_pdf(self, box: Box) -> Box:
        x0, y0, x1, y1 = box
        s = RENDER_SCALE
        return (self.off_x + x0 / s, self.top - y1 / s, self.off_x + x1 / s, self.top - y0 / s)

    def to_px(self, box: Box) -> Box:
        x0, y0, x1, y1 = box
        s = RENDER_SCALE
        return (
            (x0 - self.off_x) * s,
            (self.top - y1) * s,
            (x1 - self.off_x) * s,
            (self.top - y0) * s,
        )


def _lines(chars: list[Char]) -> list[list[Char]]:
    out: list[list[Char]] = []
    for c in sorted(chars, key=lambda c: -(c.y0 + c.y1) / 2):
        mid = (c.y0 + c.y1) / 2
        if out and abs((out[-1][0].y0 + out[-1][0].y1) / 2 - mid) < max(c.size, 1) * 0.5:
            out[-1].append(c)
        else:
            out.append([c])
    for ln in out:
        ln.sort(key=lambda c: c.x0)
    return out


def _text(line: list[Char]) -> str:
    return "".join(c.text for c in line).strip()


def _in(c: Char, box: Box, pad: float = 1.0) -> bool:
    cx, cy = (c.x0 + c.x1) / 2, (c.y0 + c.y1) / 2
    return box[0] - pad <= cx <= box[2] + pad and box[1] - pad <= cy <= box[3] + pad


def _only_caption(box: Box, chars: list[Char]) -> bool:
    lines = _lines([c for c in chars if _in(c, box) and c.text.strip()])
    return bool(lines) and len(lines) <= 4 and bool(CAPTION.match(_text(lines[0])))


def _share_inside(inner: Box, outer: Box) -> float:
    w = min(inner[2], outer[2]) - max(inner[0], outer[0])
    h = min(inner[3], outer[3]) - max(inner[1], outer[1])
    area = (inner[2] - inner[0]) * (inner[3] - inner[1])
    return max(w, 0) * max(h, 0) / area if area > 0 else 0.0


def _dedupe(regions: list[tuple[float, Box]]) -> list[tuple[float, Box]]:
    """Two tables side by side are sometimes also found as one region around both: keep
    the two. Of two regions that are nearly the same, keep the surer one."""
    out = []
    for i, (s, b) in enumerate(regions):
        others = [o for j, (_, o) in enumerate(regions) if j != i]
        if sum(1 for o in others if _share_inside(o, b) >= 0.8) >= 2:
            continue
        twin = [
            (so, o)
            for j, (so, o) in enumerate(regions)
            if j != i and _share_inside(o, b) >= 0.8 and _share_inside(b, o) >= 0.8
        ]
        if any(so > s or (so == s and o < b) for so, o in twin):
            continue
        out.append((s, b))
    return out


def _merge(regions: list[tuple[float, Box]]) -> list[tuple[float, Box]]:
    out: list[tuple[float, Box]] = []
    for s, b in sorted(regions, key=lambda r: -r[1][3]):  # top first (y up)
        if out:
            ps, pb = out[-1]
            overlap = min(pb[2], b[2]) - max(pb[0], b[0])
            narrow = min(pb[2] - pb[0], b[2] - b[0])
            wide = max(pb[2] - pb[0], b[2] - b[0])
            if (
                narrow > 0
                and overlap >= 0.9 * narrow
                and narrow >= 0.85 * wide
                and -MERGE_GAP < pb[1] - b[3] < MERGE_GAP
            ):
                out[-1] = (max(s, ps), (min(pb[0], b[0]), b[1], max(pb[2], b[2]), pb[3]))
                continue
        out.append((s, b))
    return out


def _groups(line: list[Char]) -> int:
    size = statistics.median(c.size for c in line) or 8.0
    return 1 + sum(1 for a, b in itertools.pairwise(line) if b.x0 - a.x1 > 2 * size)


def _clip_caption(box: Box, chars: list[Char]) -> Box:
    """Move the region's top below a caption the detector took in ("Table 1. ..." and the
    lines of the same sentence under it)."""
    near = [c for c in chars if c.text.strip() and box[0] - 2 <= (c.x0 + c.x1) / 2 <= box[2] + 2]
    lines = [ln for ln in _lines(near) if (ln[0].y0 + ln[0].y1) / 2 > box[1]]
    # the caption may start just above the region and run on into it
    start = next((i for i, ln in enumerate(lines) if CAPTION.match(_text(ln))), None)
    if start is None:
        return box
    if min(c.y0 for c in lines[start]) > box[3] + 3 * (lines[start][0].size or 8):
        return box  # a caption far above: nothing of it is inside
    end = start
    while end + 1 < len(lines):
        cur, nxt = lines[end], lines[end + 1]
        size = statistics.median(c.size for c in cur) or 8.0
        if min(c.y0 for c in cur) - max(c.y1 for c in nxt) > 0.8 * size or _groups(nxt) > 1:
            break
        end += 1
    bottom = min(c.y0 for c in lines[end])
    if bottom >= box[3] or bottom <= box[1]:
        return box
    return (box[0], box[1], box[2], bottom - 0.5)


def _grow_up(box: Box, chars: list[Char], others: list[Box]) -> Box:
    """Add up to two header lines just above the region: lines inside its width, close above
    it, made of separate labels (a grouped column header), and not a caption."""
    for _ in range(2):
        above = [
            c
            for c in chars
            if c.text.strip()
            and box[0] - 2 <= (c.x0 + c.x1) / 2 <= box[2] + 2
            and (c.y0 + c.y1) / 2 > box[3]
            and not any(_in(c, o) for o in others)
        ]
        if not above:
            break
        line = _lines(above)[-1]  # the nearest line above
        size = statistics.median(c.size for c in line) or 8.0
        bottom = min(c.y0 for c in line)
        if bottom - box[3] > 1.6 * size or CAPTION.match(_text(line)):
            break
        # a line that runs on past the table's edges is body text, not a header
        mid = (line[0].y0 + line[0].y1) / 2
        beside = [
            c
            for c in chars
            if c.text.strip()
            and abs((c.y0 + c.y1) / 2 - mid) < size * 0.5
            and (
                box[0] - 3 * size < (c.x0 + c.x1) / 2 < box[0] - 2
                or box[2] + 2 < (c.x0 + c.x1) / 2 < box[2] + 3 * size
            )
        ]
        if beside:
            break
        if _groups(line) < 2:
            break
        box = (box[0], box[1], box[2], max(c.y1 for c in line) + 1)
    return box


def find_tables(
    path: Path,
    pages: list[PageContent],
    detector: TableDetector | None = None,
    name: str = "slanet-plus",
    threads: int = 4,
) -> FoundTables:
    """Tables on each supported, upright page with text. Never raises for a bad page."""
    try:
        det = detector or get_detector(name, threads)
    except Exception as exc:  # model or runtime missing: tagging goes on without tables
        log.warning("table detector unavailable: %s", exc)
        return FoundTables(unavailable=f"{type(exc).__name__}: {exc}")
    found = FoundTables(detector=det.name)
    try:
        doc = pdfium.PdfDocument(str(path))
    except Exception as exc:
        return FoundTables(detector=det.name, unavailable=f"render: {type(exc).__name__}")
    try:
        for page in pages:
            if not page.supported or page.rotate or len(page.chars) < MIN_CHARS:
                continue
            t0 = time.perf_counter()
            try:
                pg = doc[page.index]
                mb = pg.get_mediabox()
                cb = pg.get_cropbox()
                frame = _Frame(cb[0] - mb[0], cb[3] - mb[1])
                image = pg.render(scale=RENDER_SCALE).to_pil().convert("RGB")
                regions = [(s, frame.to_pdf(b)) for s, b in det.regions(image)]
                regions = [(s, b) for s, b in regions if not _only_caption(b, page.chars)]
                regions = _merge(_dedupe(regions))
                boxes = [b for _, b in regions]
                tables = []
                for s, b in regions:
                    b = _grow_up(
                        _clip_caption(b, page.chars), page.chars, [o for o in boxes if o != b]
                    )
                    t = det.structure(image, frame.to_px(b), s)
                    t.box = b
                    t.cells = [
                        DetectedCell(c.row, c.col, c.rowspan, c.colspan, frame.to_pdf(c.box))
                        for c in t.cells
                    ]
                    tables.append(t)
            except Exception as exc:
                log.info("page %d: table detection failed (%s)", page.index, type(exc).__name__)
                continue
            found.pages[page.index] = PageTables(tables, time.perf_counter() - t0)
    finally:
        doc.close()
    return found
