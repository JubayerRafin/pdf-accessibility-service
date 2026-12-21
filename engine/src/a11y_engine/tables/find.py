"""Find the tables on the pages that can hold them.

Docling (fast mode) reads the file first; pages it cannot take (not installed, too little
memory free, failed, past its time budget) go to SLANet-plus, which reads one rendered page
at a time and needs far less memory.

For SLANet-plus:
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

from a11y_engine.sandbox import memory_room_mb
from a11y_engine.structure.content import Char, PageContent
from a11y_engine.tables.base import (
    Box,
    DetectedCell,
    DetectedTable,
    DocumentTableReader,
    TableDetector,
)

log = logging.getLogger(__name__)

RENDER_SCALE = 2.0  # 144 dpi: what the models were measured at
MIN_CHARS = 20  # pages with less text than this hold no table worth reading
MERGE_GAP = 25.0  # points between two regions that are one table split in two
CAPTION = re.compile(r"^(table|tab\.|figure|fig\.|exhibit)\s*[\dIVX]+\b", re.I)

DOCLING_MIN_FREE_MB = 1500  # memory Docling needs free on top of what is in use
DOCLING_BUDGET_S = 240.0  # then the rest of a long file goes to SLANet-plus

_detectors: dict[tuple[str, int], TableDetector] = {}
_readers: dict[int, DocumentTableReader] = {}


@dataclass
class PageTables:
    tables: list[DetectedTable] = field(default_factory=list)
    seconds: float = 0.0


@dataclass
class FoundTables:
    detector: str = ""
    pages: dict[int, PageTables] = field(default_factory=dict)
    unavailable: str = ""  # why no detector ran (model missing, Python version...)
    fallback: str = ""  # why some or all pages went to the light detector

    def count(self) -> int:
        return sum(len(p.tables) for p in self.pages.values())


def get_reader(threads: int = 4) -> DocumentTableReader:
    if threads not in _readers:
        from a11y_engine.tables.docling_reader import DoclingReader

        _readers[threads] = DoclingReader(threads=threads)
    return _readers[threads]


def free_memory_mb() -> float | None:
    """Memory this process can still take: the sandbox's limit when it runs in one, the
    container's limit if one is set, and the machine's available memory, whichever is least.
    None when none can be read."""
    room: list[float] = []
    budget = memory_room_mb()
    if budget is not None:
        room.append(budget)
    try:
        limit = Path("/sys/fs/cgroup/memory.max").read_text().strip()
        used = Path("/sys/fs/cgroup/memory.current").read_text().strip()
        if limit != "max":
            room.append((int(limit) - int(used)) / 2**20)
    except (OSError, ValueError):
        pass
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                room.append(int(line.split()[1]) / 1024)
    except (OSError, ValueError):
        pass
    return min(room) if room else None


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


def _page_tables(
    det: TableDetector, doc: pdfium.PdfDocument, page: PageContent, frame: _Frame
) -> list[DetectedTable]:
    pg = doc[page.index]
    image = pg.render(scale=RENDER_SCALE).to_pil().convert("RGB")
    regions = [(s, frame.to_pdf(b)) for s, b in det.regions(image)]
    regions = [(s, b) for s, b in regions if not _only_caption(b, page.chars)]
    regions = _merge(_dedupe(regions))
    boxes = [b for _, b in regions]
    tables = []
    for s, b in regions:
        b = _grow_up(_clip_caption(b, page.chars), page.chars, [o for o in boxes if o != b])
        t = det.structure(image, frame.to_px(b), s)
        t.box = b
        t.cells = [
            DetectedCell(c.row, c.col, c.rowspan, c.colspan, frame.to_pdf(c.box)) for c in t.cells
        ]
        tables.append(t)
    return tables


def _second_reader(detector: TableDetector | None, threads: int) -> TableDetector | None:
    try:
        return detector or get_detector("slanet-plus", threads)
    except Exception:
        return None


def _check_grids(
    det: TableDetector,
    doc: pdfium.PdfDocument,
    index: int,
    tables: list[DetectedTable],
    frame: _Frame,
) -> list[DetectedTable]:
    """Read each of Docling's regions with the page detector too and keep the better grid."""
    from a11y_engine.tables.combine import combine

    out = []
    image = None
    for t in tables:
        try:
            if image is None:
                image = doc[index].render(scale=RENDER_SCALE).to_pil().convert("RGB")
            other = det.structure(image, frame.to_px(t.box), t.score)
            other.cells = [
                DetectedCell(c.row, c.col, c.rowspan, c.colspan, frame.to_pdf(c.box))
                for c in other.cells
            ]
            out.append(combine(t, other))
        except Exception as exc:
            log.info("second reading of a table failed (%s)", type(exc).__name__)
            out.append(t)
    return out


def find_tables(
    path: Path,
    pages: list[PageContent],
    detector: TableDetector | None = None,
    name: str = "docling",
    threads: int = 4,
    budget_s: float = DOCLING_BUDGET_S,
    min_free_mb: float = DOCLING_MIN_FREE_MB,
) -> FoundTables:
    """Tables on each supported, upright page with text. Never raises for a bad page.

    `name` "docling" reads with Docling and hands what it cannot take to SLANet-plus;
    "slanet-plus" uses SLANet-plus alone. A `detector` given here is used alone.
    """
    if detector is None and name not in ("docling", "slanet-plus"):
        raise ValueError(f"unknown table detector {name!r}")
    wanted = [p for p in pages if p.supported and not p.rotate and len(p.chars) >= MIN_CHARS]
    try:
        doc = pdfium.PdfDocument(str(path))
    except Exception as exc:
        return FoundTables(detector=name, unavailable=f"render: {type(exc).__name__}")
    try:
        frames: dict[int, _Frame] = {}
        for page in wanted:
            try:
                pg = doc[page.index]
                mb, cb = pg.get_mediabox(), pg.get_cropbox()
                frames[page.index] = _Frame(cb[0] - mb[0], cb[3] - mb[1])
            except Exception as exc:
                log.info("page %d: no page box (%s)", page.index, type(exc).__name__)
        wanted = [p for p in wanted if p.index in frames]
        found = FoundTables()
        left = [p.index for p in wanted]
        used: list[str] = []
        if detector is None and name == "docling" and left:
            free = free_memory_mb()
            if free is not None and free < min_free_mb and not _readers:
                found.fallback = f"{free:.0f} MB free, Docling needs {min_free_mb:.0f}"
            else:
                t0 = time.perf_counter()
                try:
                    reader = get_reader(threads)
                    got, left = reader.read(
                        str(path),
                        left,
                        {i: (f.off_x, f.top) for i, f in frames.items()},
                        budget_s,
                    )
                except Exception as exc:  # not installed, models missing, out of memory
                    log.warning("Docling unavailable, using SLANet-plus: %s", exc)
                    found.fallback = f"Docling: {type(exc).__name__}: {str(exc)[:160]}"
                else:
                    took = (time.perf_counter() - t0) / max(1, len(got))
                    check = _second_reader(detector, threads)
                    for index, tables in got.items():
                        if tables and check is not None:
                            t1 = time.perf_counter()
                            tables = _check_grids(check, doc, index, tables, frames[index])
                            took_here = took + time.perf_counter() - t1
                        else:
                            took_here = took
                        found.pages[index] = PageTables(tables, took_here)
                    used.append(reader.name)
                    if memory_room_mb() is not None and hasattr(reader, "release"):
                        reader.release()  # one file per sandbox child: the models are done
                    if left:
                        found.fallback = (
                            f"{len(left)} pages past Docling's time or memory budget, or failed"
                        )
        if left:
            try:
                det = detector or get_detector("slanet-plus", threads)
            except Exception as exc:  # model or runtime missing: tagging goes on without tables
                log.warning("table detector unavailable: %s", exc)
                found.detector = "+".join(used)
                if not used:
                    found.unavailable = f"{type(exc).__name__}: {exc}"
                return found
            used.append(det.name)
            by_index = {p.index: p for p in wanted}
            for index in left:
                t0 = time.perf_counter()
                try:
                    tables = _page_tables(det, doc, by_index[index], frames[index])
                except Exception as exc:
                    log.info("page %d: table detection failed (%s)", index, type(exc).__name__)
                    continue
                found.pages[index] = PageTables(tables, time.perf_counter() - t0)
        found.detector = "+".join(used) or name
    finally:
        doc.close()
    return found
