"""Turn characters and pictures into blocks with roles, heading levels and a reading order.

Born-digital PDFs already say exactly where each character is and in which font and size,
so this works from that instead of guessing from pixels (see docs/decisions/0008).
Every decision here is a draft: anything uncertain is flagged for the reviewer.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from a11y_engine.structure.content import Char, PageContent, Visual
from a11y_engine.structure.order import kendall_tau, xy_cut
from a11y_engine.structure.plan import PLACEHOLDER_ALT, Block, PagePlan, StructurePlan

BULLETS = "•●○◦▪▫■□‣⁃∙·–—-*\uf0b7\uf0a7\uf076\uf0d8\uf0fc\uf0a8"
_ENUM = re.compile(r"^\(?(\d{1,2}|[a-zA-Z]|[ivxlIVXL]{1,4})[.)]\s+\S")
_NUMBERED_HEADING = re.compile(r"^(\d{1,2}(\.\d{1,2}){0,3}|[A-Z]|[IVX]{1,4})\.?\s+[A-Z]")
_CAPTION = re.compile(r"^(figure|fig\.|table|chart|exhibit|graph|map)\s*[\dIVX]+", re.I)
_PAGE_NUM = re.compile(r"^(page\s*)?(#+|[ivxlc]+)(\s*(of|/)\s*#+)?$|^-\s*#+\s*-$", re.I)
_BULLET_SET = set(BULLETS) - {"-", "*"}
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
        for c in band:
            gap = c.x0 - seg[-1].x1 if seg else 0.0
            lone_bullet = bool(seg) and "".join(x.text for x in seg).strip() in _BULLET_SET
            limit = (4.0 if lone_bullet else 1.0) * max(seg[-1].size if seg else 1, c.size, 1)
            if seg and gap > limit:
                lines.append(_make_line(seg))
                seg = []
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
                and not _new_paragraph(blk, ln)
            ):
                target = blk
                break
        if target is None:
            blocks.append(RawBlock([ln]))
        else:
            target.lines.append(ln)
    return blocks


def _new_paragraph(blk: RawBlock, ln: Line) -> bool:
    """Paragraphs with no gap between them: a first-line indent, or a short line before."""
    last = blk.lines[-1]
    em = max(ln.size, 1)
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


def _figures(page: PageContent, repeated_images: set[tuple[int, ...]]) -> list[Block]:
    """Image and picture-like XObjects become figures unless they look decorative."""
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
        elif w * h >= 0.85 * area:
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


def _assign_ops(blocks: list[tuple[str, RawBlock]]) -> dict[int, str]:
    """Each text operator goes to the block that holds most of its characters."""
    votes: defaultdict[int, Counter[str]] = defaultdict(Counter)
    for bid, b in blocks:
        for ln in b.lines:
            for c in ln.chars:
                votes[c.op][bid] += 1 if c.text.strip() else 0.1  # type: ignore[assignment]
    return {op: v.most_common(1)[0][0] for op, v in votes.items() if v}


def analyse(pages: list[PageContent]) -> StructurePlan:
    plan = StructurePlan()
    usable_chars: list[list[Char]] = []
    for page in pages:
        skip = {o.index for o in page.ops if o.in_artifact or o.invisible}
        usable_chars.append(
            [
                c
                for c in page.chars
                if c.op not in skip
                and c.x1 >= -1
                and c.x0 <= page.width + 1
                and c.y1 >= -1
                and c.y0 <= page.height + 1
            ]
        )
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
        text_ops = [o for o in page.ops if o.kind == "text"]
        if text_ops and all(o.invisible for o in text_ops):
            pp.supported = False
            pp.reason = "scanned page (invisible text layer)"
            continue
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
                heading_styles.append((round(b.size * 2) / 2, b.bold))
            if not ops:
                continue
            pp.blocks.append(blk)
        pp.blocks.extend(_figures(page, repeated_images))
        _link_captions(pp)
        _page_flags(page, pp, lines_per_page[page.index])

    levels = heading_levels(heading_styles, body)
    for pp in plan.pages:
        for blk in pp.blocks:
            if blk.role == "heading":
                blk.level = levels.get((round(blk.font_size * 2) / 2, blk.bold), 6)
                if len(blk.text) < 3:
                    blk.needs_review = True

    for page, pp in zip(pages, plan.pages, strict=True):
        if pp.supported:
            _order(page, pp)
    _normalise_levels(plan)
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
    order = xy_cut(boxes, page.width)
    pp.order = order
    first_op = {b.id: min(b.ops) if b.ops else 10**9 for b in tagged}
    stream = sorted(order, key=lambda i: first_op[i])
    if len(order) >= 3:
        pp.order_agreement = round(kendall_tau(order, stream), 3)
        if pp.order_agreement < 0.8:
            pp.flags.append("order_unclear")
            for b in tagged:
                b.needs_review = b.needs_review or b.role != "figure"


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
