"""Turn characters and pictures into blocks with roles, heading levels and a reading order.

Born-digital PDFs already say exactly where each character is and in which font and size,
so this works from that instead of guessing from pixels (see docs/decisions/0008).
Every decision here is a draft: anything uncertain is flagged for the reviewer.
"""

from __future__ import annotations

import dataclasses
import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from a11y_engine.structure.content import Char, PageContent, Visual
from a11y_engine.structure.order import kendall_tau, xy_cut
from a11y_engine.structure.plan import PLACEHOLDER_ALT, Block, PagePlan, StructurePlan
from a11y_engine.structure.tables import build_table, link_continuations

if TYPE_CHECKING:
    from a11y_engine.ocr.read import OcrReport
    from a11y_engine.tables.find import FoundTables

BULLETS = "•●○◦▪▫■□‣⁃∙·–—-*\uf0b7\uf0a7\uf076\uf0d8\uf0fc\uf0a8"
_ENUM = re.compile(r"^\(?(\d{1,2}|[a-zA-Z]|[ivxlIVXL]{1,4})[.)]\s+\S")
_NUMBERED_HEADING = re.compile(r"^(\d{1,2}(\.\d{1,2}){0,3}|[A-Z]|[IVX]{1,4})\.?\s+[A-Z]")
_CAPTION = re.compile(r"^(figure|fig\.|table|chart|exhibit|graph|map)\s*[\dIVX]+", re.I)
_PAGE_NUM = re.compile(r"^(page\s*)?(#+|[ivxlc]+)(\s*(of|/)\s*#+)?$|^-\s*#+\s*-$", re.I)
_BULLET_SET = set(BULLETS) - {"-", "*"}
# A label set apart from its text by a tab: "a.", "(3)", "iv.", "Section 1.", "Article II".
# Word documents (ordinances, resolutions, minutes) put a tab after these, which is wider
# than the gap that splits a line; without joining them, "a." and "Section 1." were tagged as
# paragraphs of their own, and "Section 1." was read after its text.
_TAB_LABEL = re.compile(
    r"^(\(?(\d{1,3}|[a-zA-Z]|[ivxlcIVXLC]{1,5})[.):]|"
    r"(section|sec\.|article|art\.|part|chapter|item|exhibit)\s+[\dA-Za-z]{1,6}(\.\d{1,3})*[.:]?)$",
    re.I,
)
TAB_LABEL_GAP_EM = 6.0  # a tab after a label is at most this wide (Word's stops are 0.5")
MARGIN_BAND = 0.1  # top and bottom share of the page where headers and footers live


@dataclass
class Line:
    chars: list[Char]
    x0: float
    y0: float
    x1: float
    y1: float
    size: float
    bold: bool
    text: str
    rotated: bool = False

    @property
    def ops(self) -> set[int]:
        return {c.op for c in self.chars}


@dataclass
class RawBlock:
    lines: list[Line] = field(default_factory=list)

    @property
    def x0(self) -> float:
        return min(ln.x0 for ln in self.lines)

    @property
    def x1(self) -> float:
        return max(ln.x1 for ln in self.lines)

    @property
    def y0(self) -> float:
        return min(ln.y0 for ln in self.lines)

    @property
    def y1(self) -> float:
        return max(ln.y1 for ln in self.lines)

    @property
    def size(self) -> float:
        return statistics.median(ln.size for ln in self.lines)

    @property
    def bold(self) -> bool:
        n = sum(len(ln.chars) for ln in self.lines)
        b = sum(len(ln.chars) for ln in self.lines if ln.bold)
        return b * 2 > n

    @property
    def text(self) -> str:
        return " ".join(ln.text for ln in self.lines).strip()


# ------------------------------------------------------------------ lines and blocks


def _line_text(chars: list[Char]) -> str:
    out: list[str] = []
    prev: Char | None = None
    for c in chars:
        if (
            prev is not None
            and c.x0 - prev.x1 > 0.15 * max(c.size, 1)
            and not (out and out[-1].endswith(" "))
            and not c.text.startswith(" ")
        ):
            out.append(" ")
        out.append(c.text)
        prev = c
    return " ".join("".join(out).split())


def build_lines(chars: list[Char]) -> list[Line]:
    """Group characters into lines: overlapping heights, no gap wider than about one em.

    Rotated text (for example a margin stamp) is kept apart, one line per run of operators.
    """
    upright = [c for c in chars if c.upright and (c.x1 > c.x0 or c.text.strip())]
    rotated = [c for c in chars if not c.upright]
    upright.sort(key=lambda c: (-(c.y0 + c.y1) / 2, c.x0))
    bands: list[tuple[float, float, list[Char]]] = []
    for c in upright:
        h = max(c.y1 - c.y0, 0.1)
        placed = False
        for n in range(len(bands) - 1, max(len(bands) - 7, -1), -1):
            y0, y1, band = bands[n]
            overlap = min(y1, c.y1) - max(y0, c.y0)
            if overlap >= 0.5 * min(h, y1 - y0):
                band.append(c)
                if c.size >= band[0].size * 0.8:  # superscripts do not stretch the band
                    bands[n] = (min(y0, c.y0), max(y1, c.y1), band)
                placed = True
                break
        if not placed:
            bands.append((c.y0, c.y1, [c]))
    lines: list[Line] = []
    for _, _, band in bands:
        band.sort(key=lambda c: c.x0)
        seg: list[Char] = []
        first_seg = True
        for c in band:
            gap = c.x0 - seg[-1].x1 if seg else 0.0
            label = "".join(x.text for x in seg).strip() if seg else ""
            lone_bullet = bool(seg) and label in _BULLET_SET
            em = max(seg[-1].size if seg else 1, c.size, 1)
            limit = (4.0 if lone_bullet else 1.0) * em
            if first_seg and seg and len(label) <= 14 and _TAB_LABEL.match(label):
                limit = max(limit, TAB_LABEL_GAP_EM * em)
            if seg and gap > limit:
                lines.append(_make_line(seg))
                seg = []
                first_seg = False
            seg.append(c)
        if seg:
            lines.append(_make_line(seg))
    runs: list[list[Char]] = []
    for c in rotated:
        if runs and abs(c.op - runs[-1][-1].op) <= 1:
            runs[-1].append(c)
        else:
            runs.append([c])
    for run in runs:
        ln = _make_line(run)
        ln.text = " ".join("".join(c.text for c in run).split())
        ln.rotated = True
        lines.append(ln)
    return [ln for ln in lines if ln.text]


def _make_line(chars: list[Char]) -> Line:
    inked = [c for c in chars if c.text.strip()] or chars
    sizes = [c.size for c in inked]
    return Line(
        chars=chars,
        x0=min(c.x0 for c in chars),
        y0=min(c.y0 for c in inked),
        x1=max(c.x1 for c in chars),
        y1=max(c.y1 for c in inked),
        size=round(statistics.median(sizes), 1),
        bold=sum(c.bold for c in inked) * 2 > len(inked),
        text=_line_text(chars),
    )


def starts_item(text: str) -> bool:
    t = text.lstrip()
    if not t:
        return False
    if t[0] in BULLETS and (len(t) == 1 or t[1] in " \t\u00a0" or t[0] in "•●○◦▪■\uf0b7\uf0a7"):
        return t[0] not in "-–—*" or (len(t) > 1 and t[1] == " ")
    return bool(_ENUM.match(t))


def build_blocks(lines: list[Line]) -> list[RawBlock]:
    """Join lines into paragraphs: overlapping columns, small gap, same style."""
    ordered = sorted(lines, key=lambda ln: (-ln.y1, ln.x0))
    blocks: list[RawBlock] = []
    rights = _column_rights(ordered)
    for ln in ordered:
        target: RawBlock | None = None
        for blk in reversed(blocks[-12:]):
            last = blk.lines[-1]
            gap = last.y0 - ln.y1
            overlap = min(last.x1, ln.x1) - max(last.x0, ln.x0)
            narrow = min(last.x1 - last.x0, ln.x1 - ln.x0)
            same_style = abs(last.size - ln.size) <= 0.1 * max(last.size, 1) and (
                last.bold == ln.bold or len(ln.text) > 60
            )
            if (
                -0.3 * ln.size <= gap <= 0.9 * max(ln.size, last.size)
                and overlap > 0.3 * max(narrow, 1)
                and same_style
                and not starts_item(ln.text)
                and not ln.rotated
                and not last.rotated
                and not _new_paragraph(blk, ln, rights)
            ):
                target = blk
                break
        if target is None:
            blocks.append(RawBlock([ln]))
        else:
            target.lines.append(ln)
    return blocks


def _column_rights(lines: list[Line]) -> dict[int, float]:
    """How far right the text goes, for lines that start at the same place."""
    out: dict[int, float] = {}
    for ln in lines:
        key = round(ln.x0)
        for k in (key - 1, key, key + 1):
            out[k] = max(out.get(k, ln.x1), ln.x1)
    return out


def _item_goes_on(last: Line, ln: Line, rights: dict[int, float]) -> bool:
    """Whether a line that starts under an item's bullet is the item's own next line.

    Lists without a hanging indent wrap back to the bullet. The sentence is still open, and
    either the next line starts in lower case, or its first word had no room on the line before.
    """
    if last.text.endswith((".", "!", "?", ":")):
        return False
    if ln.text[:1].islower():
        return True
    em = max(ln.size, 1)
    right = rights.get(round(ln.x0), last.x1)
    if right - ln.x0 < 30 * em:  # too narrow to tell a full line from a short one
        return False
    word = ln.chars[0].x1
    for c in ln.chars:
        if not c.text.strip() or c.x0 - word > 0.15 * em:
            break
        word = c.x1
    return last.x1 + 0.25 * em + (word - ln.x0) > right


def _new_paragraph(blk: RawBlock, ln: Line, rights: dict[int, float]) -> bool:
    """Paragraphs with no gap between them: a first-line indent, or a short line before.

    A list item keeps lines indented past its label (the hanging indent), and lines under its
    label when its sentence runs on.
    """
    last = blk.lines[-1]
    em = max(ln.size, 1)
    if starts_item(blk.lines[0].text):
        if ln.x0 <= blk.lines[0].x0 + 0.5 * em:
            return not (abs(ln.x0 - blk.lines[0].x0) <= 1.5 and _item_goes_on(last, ln, rights))
        # the hanging indent: lines under the item's text, past its label
        if ln.x0 - blk.lines[0].x0 <= TAB_LABEL_GAP_EM * em:
            return False
    left, right = blk.x0, max(blk.x1, ln.x1)
    if len(blk.lines) >= 1 and ln.x0 - left >= 0.8 * em and ln.x0 - left <= 4 * em:
        return abs(last.x0 - left) < 0.5 * em
    return len(blk.lines) >= 2 and right - last.x1 > 4 * em and abs(ln.x0 - left) < 0.5 * em


# ------------------------------------------------------------------ document-level facts


def body_font_size(pages: list[list[Line]]) -> float:
    weights: Counter[float] = Counter()
    for lines in pages:
        for ln in lines:
            weights[round(ln.size * 2) / 2] += len(ln.text)
    return weights.most_common(1)[0][0] if weights else 10.0


def _norm(text: str) -> str:
    return re.sub(r"\d+", "#", text.lower()).strip()


def running_texts(pages: list[tuple[PageContent, list[RawBlock]]]) -> set[str]:
    """Texts that repeat in the top or bottom band of several pages: headers and footers."""
    seen: defaultdict[str, set[int]] = defaultdict(set)
    for page, blocks in pages:
        for b in blocks:
            if _in_margin(b.y0, b.y1, page.height):
                seen[_norm(b.text)].add(page.index)
    n = len(pages)
    need = 2 if n < 5 else max(2, round(0.3 * n))
    return {t for t, idx in seen.items() if len(idx) >= need and t}


def _in_margin(y0: float, y1: float, height: float) -> bool:
    return y0 >= height * (1 - MARGIN_BAND) - 1 or y1 <= height * MARGIN_BAND + 1


# ------------------------------------------------------------------ roles


def _heading_like(b: RawBlock, body: float) -> bool:
    text = b.text
    if not text or len(text) > 200 or len(b.lines) > 3:
        return False
    letters = sum(ch.isalpha() for ch in text)
    if letters < 2 or letters < 0.5 * len(text.replace(" ", "")):
        return False
    if b.size >= body * 1.15:
        return True
    if b.bold and b.size >= body * 0.95 and len(text) <= 120 and len(b.lines) <= 2:
        return not text.endswith((".", ",", ";")) or bool(_NUMBERED_HEADING.match(text))
    return False


def caps_title_like(b: RawBlock, page_width: float, body: float) -> bool:
    """A centred line in capitals at body size, such as "ORDINANCE NO. 2012-6" or
    "RESOLUTION OF THE CITY COUNCIL": the way Word documents from councils and clerks mark
    their titles and section names, with no bigger or bold font. Checked by the reviewer."""
    text = b.text
    if not text or len(text) > 160 or len(b.lines) > 3 or b.size < body * 0.95:
        return False
    letters = [ch for ch in text if ch.isalpha()]
    if len(letters) < 4 or any(ch.islower() for ch in letters):
        return False
    if text.endswith((",", ";")) or _PAGE_NUM.match(_norm(text)):
        return False
    width = b.x1 - b.x0
    centre = (b.x0 + b.x1) / 2
    return width < 0.8 * page_width and abs(centre - page_width / 2) < 0.04 * page_width


# Text sizes on a scanned page come from the height of each OCR line, which varies by a few
# percent between lines of the same style; sizes this close count as one heading style.
OCR_SIZE_TOLERANCE = 0.12


def size_groups(sizes: list[float], tol: float | None = None) -> Callable[[float], float]:
    """Map each size to the largest size of its group (sizes within `tol` of that largest)."""
    tol = OCR_SIZE_TOLERANCE if tol is None else tol
    tops: list[float] = []
    for s in sorted(set(sizes), reverse=True):
        if not tops or s < tops[-1] * (1 - tol):
            tops.append(s)

    def group(size: float) -> float:
        top = next((t for t in tops if size >= t * (1 - tol)), size)
        return round(top * 2) / 2

    return group


def heading_levels(sizes: list[tuple[float, bool]], body: float) -> dict[tuple[float, bool], int]:
    """Rank heading styles: bigger first; bold-at-body-size last. Max six levels."""
    styles = sorted(set(sizes), key=lambda s: (-s[0], not s[1]))
    return {s: min(i + 1, 6) for i, s in enumerate(styles)}


# ------------------------------------------------------------------ page analysis


def _bbox(b: RawBlock) -> tuple[float, float, float, float]:
    return (round(b.x0, 2), round(b.y0, 2), round(b.x1, 2), round(b.y1, 2))


def _merge_boxes(
    boxes: list[tuple[float, float, float, float]],
) -> tuple[float, float, float, float]:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _touch(a: tuple[float, ...], b: tuple[float, ...], pad: float = 2.0) -> bool:
    return not (a[2] + pad < b[0] or b[2] + pad < a[0] or a[3] + pad < b[1] or b[3] + pad < a[1])


def _figures(
    page: PageContent,
    repeated_images: set[tuple[int, ...]],
    under_text: list[Char] | None = None,
) -> list[Block]:
    """Image and picture-like XObjects become figures unless they look decorative.

    On a scan with a text layer (`under_text` holds the layer's characters), a picture that
    has layer text on it is the scanned page itself: its text is tagged from the layer, so the
    picture is a background artifact, whatever its size.
    """
    area = page.width * page.height
    groups: list[list[Visual]] = []
    for v in page.visuals:
        if v.has_text or not v.has_image:
            continue
        for g in groups:
            if any(_touch(v.bbox, o.bbox) for o in g):
                g.append(v)
                break
        else:
            groups.append([v])
    out: list[Block] = []
    for n, g in enumerate(groups):
        box = _merge_boxes([v.bbox for v in g])
        w, h = box[2] - box[0], box[3] - box[1]
        ops = sorted({v.op for v in g})
        key = tuple(round(x) for x in box)
        kind = None
        if w < 6 or h < 6 or w * h < 0.001 * area:
            kind = "decorative"
        elif w * h >= 0.85 * area or (
            under_text is not None
            and any(
                box[0] <= (c.x0 + c.x1) / 2 <= box[2] and box[1] <= (c.y0 + c.y1) / 2 <= box[3]
                for c in under_text
            )
        ):
            kind = "background"
        elif key in repeated_images and _in_margin(box[1], box[3], page.height):
            kind = "header" if box[1] > page.height / 2 else "footer"
        if kind:
            out.append(
                Block(
                    id=f"p{page.index + 1}-f{n + 1}",
                    role="artifact",
                    artifact_kind=kind,  # type: ignore[arg-type]
                    bbox=box,
                    ops=ops,
                    flags=["picture"],
                )
            )
        else:
            out.append(
                Block(
                    id=f"p{page.index + 1}-f{n + 1}",
                    role="figure",
                    bbox=box,
                    ops=ops,
                    alt=PLACEHOLDER_ALT,
                    alt_source="placeholder",
                    needs_review=True,
                )
            )
    return out


def _clusters(
    boxes: list[tuple[int, tuple[float, float, float, float]]], pad: float
) -> list[tuple[tuple[float, float, float, float], list[int]]]:
    """Group touching path boxes. Returns (bounding box, operator indices) per group."""
    groups: list[tuple[list[float], list[int]]] = []
    for op, box in sorted(boxes, key=lambda b: (-b[1][3], b[1][0])):
        for g in groups[-40:]:
            if _touch(tuple(g[0]), box, pad):
                g[0][:] = [
                    min(g[0][0], box[0]),
                    min(g[0][1], box[1]),
                    max(g[0][2], box[2]),
                    max(g[0][3], box[3]),
                ]
                g[1].append(op)
                break
        else:
            groups.append(([*box], [op]))
    merged = True
    while merged:  # groups that grew into each other
        merged = False
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                if _touch(tuple(groups[i][0]), tuple(groups[j][0]), pad):
                    a, b = groups[i], groups[j]
                    a[0][:] = [
                        min(a[0][0], b[0][0]),
                        min(a[0][1], b[0][1]),
                        max(a[0][2], b[0][2]),
                        max(a[0][3], b[0][3]),
                    ]
                    a[1].extend(b[1])
                    del groups[j]
                    merged = True
                    break
            if merged:
                break
    return [((g[0][0], g[0][1], g[0][2], g[0][3]), g[1]) for g in groups]


def _inside(inner: tuple[float, ...], outer: tuple[float, ...], share: float = 0.8) -> bool:
    w = min(inner[2], outer[2]) - max(inner[0], outer[0])
    h = min(inner[3], outer[3]) - max(inner[1], outer[1])
    area = max((inner[2] - inner[0]) * (inner[3] - inner[1]), 1e-6)
    return w > 0 and h > 0 and w * h / area >= share


CHART_LABEL_CHARS = 40  # a chart label is short; longer text is reading text
FIGURE_TEXT_LIMIT = 40  # characters of text a figure may hold before a person must look
LARGE_FIGURE_SHARE = 0.4  # a figure covering more of the page than this is checked by a person


def _is_label(b: Block, body: float) -> bool:
    """Short text in smaller type: what charts put on axes and legends."""
    return 0 < len(b.text) <= CHART_LABEL_CHARS and 0 < b.font_size <= body * 0.95


def _vector_figures(page: PageContent, pp: PagePlan, body: float) -> None:
    """Charts and diagrams drawn with lines become one figure, with their labels inside it.

    Text is never swallowed: a group of lines that has reading text inside or next to it
    (anything that is not a short label in smaller type) is not a chart. Shapes drawn
    behind text (row shading, table cells, boxes around a paragraph) are not counted as
    chart lines at all. Such pages are flagged for the reviewer instead.
    """
    area = page.width * page.height
    text = [b for b in pp.blocks if b.role != "artifact" and b.role != "figure" and b.text]

    def behind_text(box: tuple[float, float, float, float]) -> bool:
        return any(_inside(b.bbox, box, 0.6) for b in text)

    boxes = [
        (p.op, p.bbox)
        for p in page.paths
        if (p.bbox[2] - p.bbox[0]) * (p.bbox[3] - p.bbox[1]) < 0.5 * area
        and not behind_text(p.bbox)
    ]
    candidates: list[tuple[tuple[float, float, float, float], list[int]]] = []
    if 8 <= len(boxes) <= 5000:
        candidates.extend(_clusters(boxes, pad=3.0))
    # a chart drawn inside a form XObject (axis labels and lines in one Do)
    candidates.extend((v.bbox, [v.op]) for v in page.visuals if v.has_text and v.n_paths >= 8)
    n = 0
    for box, ops in candidates:
        w, h = box[2] - box[0], box[3] - box[1]
        if (len(ops) < 8 and len(ops) != 1) or w < 40 or h < 40 or w * h < 0.015 * area:
            continue
        opset = set(ops)
        near = (box[0] - 15, box[1] - 15, box[2] + 15, box[3] + 15)
        touching = [
            b
            for b in pp.blocks
            if b.role not in ("artifact", "figure")
            and (_inside(b.bbox, box, 0.3) or (b.ops and set(b.ops) <= opset))
        ]
        reading = [b for b in touching if not _is_label(b, body)]
        if reading:
            if "text_over_shapes" not in pp.flags:
                pp.flags.append("text_over_shapes")
            covered = sum((b.bbox[2] - b.bbox[0]) * (b.bbox[3] - b.bbox[1]) for b in reading)
            if covered > 0.35 * w * h:
                continue  # text on shaded rows or in a table: the shapes stay decoration
            # a chart with a longer legend or note: the drawing becomes the figure and the
            # reading text stays text, read in its own place
            touching = [b for b in touching if b not in reading]
        # axis labels and legends also sit just outside the drawn lines
        inner = touching + [
            b
            for b in pp.blocks
            if b not in touching
            and b.role not in ("artifact", "figure", "caption", "heading")
            and _inside(b.bbox, near)
            and _is_label(b, body)
        ]
        if sum(len(b.text) for b in inner) > 6 * CHART_LABEL_CHARS:
            pp.flags.append("possible_table")
            continue
        if inner:
            box = _merge_boxes([box, *(b.bbox for b in inner)])
        n += 1
        figure = Block(
            id=f"p{page.index + 1}-v{n}",
            role="figure",
            bbox=tuple(round(v, 2) for v in box),  # type: ignore[arg-type]
            ops=sorted({*ops, *(op for b in inner for op in b.ops)}),
            alt=PLACEHOLDER_ALT,
            alt_source="placeholder",
            needs_review=True,
            flags=["vector_figure"],
            text=" ".join(b.text for b in inner)[:300],
        )
        drop = {b.id for b in inner}
        pp.blocks = [b for b in pp.blocks if b.id not in drop]
        pp.blocks.append(figure)


def figure_safety(pp: PagePlan) -> None:
    """Flag any figure that covers a large part of the page or holds real text.

    A screen reader reads a figure's alt text instead of what is inside it, so text inside a
    figure is skipped. These flags make a person look before the file can be approved.
    """
    area = max(pp.width * pp.height, 1.0)
    for b in pp.blocks:
        if b.role != "figure":
            continue
        share = (b.bbox[2] - b.bbox[0]) * (b.bbox[3] - b.bbox[1]) / area
        if share > LARGE_FIGURE_SHARE and "large_figure" not in b.flags:
            b.flags.append("large_figure")
            b.needs_review = True
        if len(b.text.replace(" ", "")) > FIGURE_TEXT_LIMIT and "figure_has_text" not in b.flags:
            b.flags.append("figure_has_text")
            b.needs_review = True


def _assign_ops(blocks: list[tuple[str, RawBlock]]) -> dict[int, str]:
    """Each text operator goes to the block that holds most of its characters."""
    votes: defaultdict[int, Counter[str]] = defaultdict(Counter)
    for bid, b in blocks:
        for ln in b.lines:
            for c in ln.chars:
                votes[c.op][bid] += 1 if c.text.strip() else 0.1  # type: ignore[assignment]
    return {op: v.most_common(1)[0][0] for op, v in votes.items() if v}


def _page_tables(page: PageContent, chars: list[Char], found: FoundTables | None) -> list[Block]:
    """Table blocks for the regions the detector found on this page (see structure/tables)."""
    if found is None or page.index not in found.pages or not page.supported:
        return []
    out: list[Block] = []
    taken: set[int] = set()
    for det in found.pages[page.index].tables:
        blk = build_table(page, det, chars, taken, len(out) + 1)
        if blk is not None:
            out.append(blk)
            taken.update(blk.ops)
    return out


def _without_tables(page: PageContent, tables: list[Block]) -> PageContent:
    """The page as the figure finders should see it: no table pictures or table lines."""
    if not tables:
        return page
    ops = {op for t in tables for op in t.ops}
    boxes = [t.bbox for t in tables]

    def in_table(b: tuple[float, float, float, float]) -> bool:
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        return any(t[0] - 3 <= cx <= t[2] + 3 and t[1] - 3 <= cy <= t[3] + 3 for t in boxes)

    return dataclasses.replace(
        page,
        visuals=[v for v in page.visuals if v.op not in ops],
        paths=[p for p in page.paths if not in_table(p.bbox)],
    )


# A block read from a scan is checked by a person when its words' mean confidence is under
# OCR_BLOCK_MEAN, or more than OCR_BLOCK_LOW_SHARE of its words are under OCR_LOW_WORD (ADR 16).
OCR_BLOCK_MEAN = 0.75
OCR_LOW_WORD = 0.6
OCR_BLOCK_LOW_SHARE = 0.3


def text_layer_only(page: PageContent) -> bool:
    """All of the page's text is invisible: a scan with a text layer (ours or the scanner's)."""
    text_ops = [o for o in page.ops if o.kind == "text"]
    return bool(text_ops) and all(o.invisible for o in text_ops)


def analyse(
    pages: list[PageContent],
    tables: FoundTables | None = None,
    ocr: OcrReport | None = None,
) -> StructurePlan:
    plan = StructurePlan()
    usable_chars: list[list[Char]] = []
    table_blocks: dict[int, list[Block]] = {}
    for page in pages:
        # Invisible text is skipped, except on a scan whose only text is its text layer.
        layer = text_layer_only(page)
        skip = {o.index for o in page.ops if o.in_artifact or (o.invisible and not layer)}
        chars = [
            c
            for c in page.chars
            if c.op not in skip
            and c.x1 >= -1
            and c.x0 <= page.width + 1
            and c.y1 >= -1
            and c.y0 <= page.height + 1
        ]
        found = _page_tables(page, chars, tables)
        table_blocks[page.index] = found
        in_tables = {op for t in found for op in t.ops}
        usable_chars.append([c for c in chars if c.op not in in_tables])
    lines_per_page = [build_lines(chars) for chars in usable_chars]
    body = body_font_size(lines_per_page)
    plan.body_font_size = body
    raw_pages = [(p, build_blocks(lines)) for p, lines in zip(pages, lines_per_page, strict=True)]
    running = running_texts(raw_pages)

    image_boxes: Counter[tuple[int, ...]] = Counter()
    for page in pages:
        for v in page.visuals:
            image_boxes[tuple(round(x) for x in v.bbox)] += 1
    repeated_images = {k for k, n in image_boxes.items() if n >= 2}

    heading_styles: list[tuple[float, bool]] = []
    layer_heads: list[Block] = []
    for page, raw in raw_pages:
        pp = PagePlan(
            index=page.index,
            width=round(page.width, 2),
            height=round(page.height, 2),
            rotate=page.rotate,
            origin=page.origin,
            supported=page.supported,
            reason=page.reason,
        )
        plan.pages.append(pp)
        if not page.supported:
            continue
        layer = text_layer_only(page)
        read = ocr.page(page.index) if ocr is not None else None
        if ocr is not None and page.index in ocr.not_read:
            pp.supported = False
            pp.reason = f"scanned page not read ({ocr.not_read[page.index]})"
            continue
        if layer:
            if read is not None:
                pp.flags.append("ocr")
                if read.uncertain:
                    pp.flags.append("ocr_uncertain")
                if read.pictures:
                    pp.flags.append("scan_picture")
            else:
                pp.flags.append("scanner_text_layer")
        named = [(f"p{page.index + 1}-b{i + 1}", b) for i, b in enumerate(raw)]
        owner = _assign_ops(named)
        for bid, b in named:
            ops = sorted(op for op, o in owner.items() if o == bid)
            text = b.text
            blk = Block(
                id=bid,
                role="paragraph",
                bbox=_bbox(b),
                text=text[:300],
                ops=ops,
                font_size=b.size,
                bold=b.bold,
            )
            margin = _in_margin(b.y0, b.y1, page.height)
            side = b.x1 <= page.width * 0.12 or b.x0 >= page.width * 0.88
            if any(ln.rotated for ln in b.lines) and side:
                blk.role = "artifact"
                blk.artifact_kind = "layout"
                blk.flags.append("rotated_text")
            elif margin and (_norm(text) in running or _PAGE_NUM.match(_norm(text))):
                blk.role = "artifact"
                if _PAGE_NUM.match(_norm(text)):
                    blk.artifact_kind = "page_number"
                else:
                    blk.artifact_kind = "header" if b.y0 > page.height / 2 else "footer"
            elif starts_item(text):
                blk.role = "list_item"
                first = b.lines[0]
                candidates = {c.op for c in first.chars[:3] if c.text.strip() in _BULLET_SET}
                # a label counts only when its operator draws nothing but the label
                blk.label_ops = sorted(
                    op
                    for op in candidates
                    if "".join(c.text for ln in b.lines for c in ln.chars if c.op == op).strip()
                    in _BULLET_SET
                )
            elif _CAPTION.match(text):
                blk.role = "caption"
            elif _heading_like(b, body):
                blk.role = "heading"
                if layer:  # sizes read from a scan vary from line to line: grouped below
                    layer_heads.append(blk)
                else:
                    heading_styles.append((round(b.size * 2) / 2, b.bold))
            elif caps_title_like(b, page.width, body):
                blk.role = "heading"
                blk.needs_review = True
                blk.flags.append("caps_heading")
                if layer:
                    layer_heads.append(blk)
                else:
                    heading_styles.append((round(b.size * 2) / 2, b.bold))
            if not ops:
                continue
            pp.blocks.append(blk)
        pp.blocks.extend(table_blocks.get(page.index, []))
        seen = _without_tables(page, table_blocks.get(page.index, []))
        pp.blocks.extend(_figures(seen, repeated_images, under_text=page.chars if layer else None))
        if read is not None:
            _ocr_confidence(page, pp, read.word_confidences)
        _vector_figures(seen, pp, body)
        figure_safety(pp)
        _link_captions(pp)
        _page_flags(page, pp, lines_per_page[page.index])

    group = size_groups([blk.font_size for blk in layer_heads])
    layer_keys = {blk.id: (group(blk.font_size), blk.bold) for blk in layer_heads}
    heading_styles.extend(layer_keys.values())
    levels = heading_levels(heading_styles, body)
    for pp in plan.pages:
        for blk in pp.blocks:
            if blk.role == "heading":
                key = layer_keys.get(blk.id, (round(blk.font_size * 2) / 2, blk.bold))
                blk.level = levels.get(key, 6)
                if len(blk.text) < 3:
                    blk.needs_review = True

    for page, pp in zip(pages, plan.pages, strict=True):
        if pp.supported:
            _order(page, pp)
    link_continuations(plan)
    _normalise_levels(plan)
    _flag_no_headings(plan)
    unsupported = [p for p in plan.pages if not p.supported]
    if unsupported:
        plan.supported = False
        plan.reason = f"{len(unsupported)} page(s) not supported: {unsupported[0].reason}"
    if not any(b.role != "artifact" for b in plan.blocks()):
        plan.supported = False
        plan.reason = plan.reason or "no readable content found"
    return plan


def _link_captions(pp: PagePlan) -> None:
    caps = [b for b in pp.blocks if b.role == "caption"]
    for fig in (b for b in pp.blocks if b.role == "figure"):
        best: tuple[float, Block] | None = None
        for c in caps:
            overlap = min(fig.bbox[2], c.bbox[2]) - max(fig.bbox[0], c.bbox[0])
            if overlap <= 0:
                continue
            dist = min(abs(fig.bbox[1] - c.bbox[3]), abs(c.bbox[1] - fig.bbox[3]))
            if dist < 60 and (best is None or dist < best[0]):
                best = (dist, c)
        if best:
            fig.caption = best[1].text


def _ocr_confidence(page: PageContent, pp: PagePlan, confidences: list[float]) -> None:
    """Flag blocks whose words the OCR read with low confidence.

    The layer is written after the page's own content, one Tj per word, so its words are the
    page's last text operators, in the order of `confidences`.
    """
    text_ops = sorted(o.index for o in page.ops if o.kind == "text")
    if not confidences or len(confidences) > len(text_ops):
        return
    conf = dict(zip(text_ops[-len(confidences) :], confidences, strict=True))
    for b in pp.blocks:
        ops = [*b.ops]
        if b.table is not None:
            ops += [op for c in b.table.cells for op in c.ops]
        got = [conf[op] for op in ops if op in conf]
        if not got:
            continue
        mean = sum(got) / len(got)
        low = sum(c < OCR_LOW_WORD for c in got) / len(got)
        if mean < OCR_BLOCK_MEAN or low > OCR_BLOCK_LOW_SHARE:
            b.flags.append("ocr_low_confidence")
            if b.role != "artifact":
                b.needs_review = True


def _page_flags(page: PageContent, pp: PagePlan, lines: list[Line]) -> None:
    rows: Counter[int] = Counter()
    for ln in lines:
        rows[round((ln.y0 + ln.y1) / 2 / 3)] += 1
    if sum(1 for n in rows.values() if n >= 3) >= 3:
        pp.flags.append("possible_table")
    paths = sum(1 for o in page.ops if o.kind == "path")
    if paths >= 40:
        pp.flags.append("vector_graphics")
    forms_text = [v for v in page.visuals if v.has_text]
    if forms_text:
        pp.flags.append("text_in_xobject")


def _order(page: PageContent, pp: PagePlan) -> None:
    tagged = [b for b in pp.blocks if b.role != "artifact"]
    boxes = {b.id: b.bbox for b in tagged}
    first_op = {b.id: min(b.ops) if b.ops else 10**9 for b in tagged}
    order = xy_cut(boxes, page.width, first_op)
    pp.order = order
    stream = sorted(order, key=lambda i: first_op[i])
    if len(order) >= 3:
        pp.order_agreement = round(kendall_tau(order, stream), 3)
        if pp.order_agreement < 0.8:
            pp.flags.append("order_unclear")
            for b in tagged:
                if b.role != "figure" and not b.needs_review:
                    b.needs_review = True
                    b.flags.append("order_unclear")  # one item for the page, not one per block


def _flag_no_headings(plan: StructurePlan) -> None:
    """A document of some length with no heading at all usually has a title the engine
    couldn't see. Ask the reviewer about its first block rather than say nothing."""
    text = [b for b in plan.blocks() if b.role in ("paragraph", "list_item", "table")]
    if len(text) < 5 or any(b.role == "heading" for b in plan.blocks()):
        return
    for pp in plan.pages:
        by_id = {b.id: b for b in pp.blocks}
        first = next((by_id[i] for i in pp.order if by_id[i].role == "paragraph"), None)
        if first is not None:
            first.needs_review = True
            first.flags.append("no_headings")
            return


def _normalise_levels(plan: StructurePlan) -> None:
    """PDF/UA: the first heading is H1 and levels never skip going deeper."""
    prev = 0
    for pp in plan.pages:
        by_id = {b.id: b for b in pp.blocks}
        for bid in pp.order:
            b = by_id[bid]
            if b.role != "heading" or b.level is None:
                continue
            lvl = 1 if prev == 0 else min(b.level, prev + 1)
            if lvl != b.level:
                b.flags.append(f"level_from_{b.level}")
            b.level = lvl
            prev = lvl
