"""Turn a detected table grid into a table block filled with the page's own text.

The detector (a11y_engine.tables) only gives a region and a grid of cell boxes. Here every
character in the region is placed in a cell by where it is drawn, every text operator goes
to the cell that holds most of its characters, pictures go to the cell they sit in, and
the header rows and columns are worked out from the text itself: bold type, a rule under
the header, words over columns of numbers, or the model's own header group.

Anything uncertain is flagged for the reviewer. A grid that does not fit the text (too
many operators drawing across cells, too few filled cells) is dropped, and the text stays
as paragraphs as before.
"""

from __future__ import annotations

import itertools
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass

from a11y_engine.structure.content import Char, PageContent
from a11y_engine.structure.plan import Block, StructurePlan, TableCell, TableSpec
from a11y_engine.tables.base import DetectedTable

Box = tuple[float, float, float, float]

REGION_PAD = 2.0  # points around a detected region that still count as inside
MAX_SPLIT_SHARE = 0.25  # drop the grid when more text operators than this draw across cells
SPLIT_MINORITY = 0.15  # an operator "draws across cells" when this share is in another cell
MIN_FILLED = 3  # a table needs at least this many cells with text
LOW_STRUCTURE = 0.9  # grid confidence under this goes to the reviewer
MAX_HEADER_ROWS = 3
_NUM = re.compile(
    r"^[\s$€£¥%+\-−–±()*.,:;/<>=≤≥a-zA-Z]{0,4}\d[\d\s.,%()*±\-−–/:]*[a-zA-Z%*†‡§]{0,6}$"
)
_YEAR = re.compile(r"^(1[89]|20|21)\d\d$")


def numeric(text: str) -> bool:
    t = text.strip()
    return bool(t) and bool(_NUM.match(t)) and not _YEAR.match(t)


def norm(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower()))


def _inside(cx: float, cy: float, box: Box, pad: float = 0.0) -> bool:
    return box[0] - pad <= cx <= box[2] + pad and box[1] - pad <= cy <= box[3] + pad


def _union(boxes: list[Box]) -> Box:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _text_of(chars: list[Char]) -> str:
    """Characters in reading order: top line first, left to right, words split at gaps."""
    if not chars:
        return ""
    rows: list[list[Char]] = []
    for c in sorted(chars, key=lambda c: (-round((c.y0 + c.y1) / 2), c.x0)):
        mid = (c.y0 + c.y1) / 2
        if rows and abs((rows[-1][0].y0 + rows[-1][0].y1) / 2 - mid) < max(c.size, 1) * 0.5:
            rows[-1].append(c)
        else:
            rows.append([c])
    parts = []
    for r in rows:
        r.sort(key=lambda c: c.x0)
        s = ""
        for i, c in enumerate(r):
            if i and c.x0 - r[i - 1].x1 > max(c.size, 1) * 0.2 and not s.endswith(" "):
                s += " "
            s += c.text
        parts.append(s.strip())
    return " ".join(p for p in parts if p)


@dataclass
class _Grid:
    rows: int
    cols: int
    owner: dict[tuple[int, int], TableCell]
    cells: list[TableCell]
    row_bounds: list[float]  # y between row r and r+1 (descending)
    col_bounds: list[float]  # x between col c and c+1 (ascending)


def _bands(
    spans: list[tuple[int, float, float]], n: int, reverse: bool
) -> tuple[list[float], bool]:
    """Boundaries between consecutive rows (or columns) from the boxes of single cells.

    `spans` holds (index, near edge, far edge). Returns the n-1 boundaries and whether they
    came out in order (when not, the grid does not match the drawing well).
    """
    near: dict[int, list[float]] = defaultdict(list)
    far: dict[int, list[float]] = defaultdict(list)
    for i, a, b in spans:
        near[i].append(a)
        far[i].append(b)
    mids: list[float] = []
    for i in range(n - 1):
        if far[i] and near[i + 1]:
            mids.append((statistics.median(far[i]) + statistics.median(near[i + 1])) / 2)
        else:
            mids.append(float("nan"))
    # fill rows or columns that only have spanning cells by spacing evenly between neighbours
    known = [(i, m) for i, m in enumerate(mids) if m == m]
    for i, m in enumerate(mids):
        if m != m:
            lo = next(((j, v) for j, v in reversed(known) if j < i), None)
            hi = next(((j, v) for j, v in known if j > i), None)
            if lo and hi:
                mids[i] = lo[1] + (hi[1] - lo[1]) * (i - lo[0]) / (hi[0] - lo[0])
            elif lo:
                mids[i] = lo[1]
            elif hi:
                mids[i] = hi[1]
            else:
                mids[i] = 0.0
    ordered = all((b < a) if reverse else (b > a) for a, b in itertools.pairwise(mids))
    return mids, ordered


def _grid(det: DetectedTable) -> tuple[_Grid, bool] | None:
    raw = sorted(det.cells, key=lambda c: (c.row, c.col))
    if not raw:
        return None
    rows = max(c.row + c.rowspan for c in raw)
    cols = max(c.col + c.colspan for c in raw)
    owner: dict[tuple[int, int], TableCell] = {}
    cells: list[TableCell] = []
    for c in raw:
        if (c.row, c.col) in owner:
            continue
        rs, cs = c.rowspan, c.colspan
        # never let a span run over a cell that is already placed
        while rs > 1 and any((c.row + rs - 1, c.col + j) in owner for j in range(cs)):
            rs -= 1
        while cs > 1 and any((c.row + i, c.col + cs - 1) in owner for i in range(rs)):
            cs -= 1
        cell = TableCell(row=c.row, col=c.col, rowspan=rs, colspan=cs, bbox=c.box)
        cells.append(cell)
        for i in range(rs):
            for j in range(cs):
                owner[(c.row + i, c.col + j)] = cell
    single_r = [(c.row, c.bbox[3], c.bbox[1]) for c in cells if c.rowspan == 1]
    single_c = [(c.col, c.bbox[0], c.bbox[2]) for c in cells if c.colspan == 1]
    row_bounds, rows_ok = _bands(single_r, rows, reverse=True)
    col_bounds, cols_ok = _bands(single_c, cols, reverse=False)
    # every position without a cell gets an empty one
    for r in range(rows):
        for k in range(cols):
            if (r, k) not in owner:
                top = row_bounds[r - 1] if r > 0 else det.box[3]
                bottom = row_bounds[r] if r < rows - 1 else det.box[1]
                left = col_bounds[k - 1] if k > 0 else det.box[0]
                right = col_bounds[k] if k < cols - 1 else det.box[2]
                cell = TableCell(row=r, col=k, bbox=(left, bottom, right, top))
                cells.append(cell)
                owner[(r, k)] = cell
    cells.sort(key=lambda c: (c.row, c.col))
    return _Grid(rows, cols, owner, cells, row_bounds, col_bounds), rows_ok and cols_ok


_NOTE = re.compile(r"^(notes?|source|sources|\*|[a-z†‡§¶]\s|\W)", re.I)
_TABLE_CAPTION = re.compile(r"^(table|tab\.)\s*[\dIVX]+\b", re.I)


def _trim(g: _Grid, text: dict[int, str]) -> set[int]:
    """Take out rows and columns that are not table content: empty ones, a caption the
    detector took in at the top, and notes under the table. Returns the operators removed
    (their text goes back to the page as paragraphs and captions)."""

    def row_cells(r: int) -> list[TableCell]:
        return [c for c in g.cells if c.row == r]

    def lone(r: int) -> TableCell | None:
        cs = row_cells(r)
        live = [c for c in cs if text[id(c)].strip() or c.figure_ops]
        if len(live) == 1 and live[0].rowspan == 1 and all(c.rowspan == 1 for c in cs):
            return live[0]
        return None

    drop: set[int] = set()
    for r in range(g.rows):
        cs = row_cells(r)
        empty = not any(text[id(c)].strip() or c.figure_ops for c in cs)
        crossed = any(g.owner[(r, k)].row < r for k in range(g.cols))
        if empty and all(c.rowspan == 1 for c in cs) and not crossed:
            drop.add(r)
    top = 0
    while top < g.rows and top in drop:
        top += 1
    first = lone(top) if top < g.rows else None
    if first is not None and _TABLE_CAPTION.match(text[id(first)].strip()):
        drop.add(top)
    bottom = g.rows - 1
    while bottom >= 0 and bottom in drop:
        bottom -= 1
    while bottom > top:
        last = lone(bottom)
        t = text[id(last)].strip() if last is not None else ""
        if last is None or not (_NOTE.match(t) or len(t) > 80):
            break
        drop.add(bottom)
        bottom -= 1
    removed: set[int] = set()
    if drop:
        keep = [r for r in range(g.rows) if r not in drop]
        new_index = {r: i for i, r in enumerate(keep)}
        for c in list(g.cells):
            if c.row in drop:
                removed.update(c.ops)
                g.cells.remove(c)
            else:
                c.row = new_index[c.row]
        g.row_bounds = [
            b for i, b in enumerate(g.row_bounds) if i in new_index and i + 1 in new_index
        ]
        g.rows = len(keep)
    # empty columns
    empty_cols = [
        k
        for k in range(g.cols)
        if all(
            not text[id(c)].strip() and not c.figure_ops and c.colspan == 1
            for c in g.cells
            if c.col <= k < c.col + c.colspan
        )
    ]
    if empty_cols and len(empty_cols) < g.cols:
        keep_c = [k for k in range(g.cols) if k not in empty_cols]
        cidx = {k: i for i, k in enumerate(keep_c)}
        for c in list(g.cells):
            if c.col in empty_cols:
                g.cells.remove(c)
            else:
                span = sum(1 for k in range(c.col, c.col + c.colspan) if k in cidx)
                c.col, c.colspan = cidx[c.col], max(1, span)
        g.cols = len(keep_c)
    g.owner = {}
    for c in g.cells:
        for i in range(c.rowspan):
            for j in range(c.colspan):
                g.owner[(c.row + i, c.col + j)] = c
    return removed


def _split_wide(g: _Grid, by_op: dict[int, list[Char]]) -> None:
    """A cell the model spread over several columns whose text is really separate labels,
    one per column, becomes one cell per column. A label centred over two columns (a real
    merged header) is one piece of text and stays merged."""
    for cell in [c for c in g.cells if c.colspan > 1]:
        cols: dict[int, list[int]] = defaultdict(list)
        ok = True
        for op in cell.ops:
            chars = [ch for ch in by_op[op] if ch.text.strip()]
            if not chars:
                continue
            where = {
                min(
                    max(sum(1 for b in g.col_bounds if (ch.x0 + ch.x1) / 2 > b), cell.col),
                    cell.col + cell.colspan - 1,
                )
                for ch in chars
            }
            if len(where) > 1:
                ok = False
                break
            cols[where.pop()].append(op)
        if not ok or len(cols) < 2:
            continue
        spans = sorted(
            (
                min(ch.x0 for op in ops for ch in by_op[op]),
                max(ch.x1 for op in ops for ch in by_op[op]),
            )
            for ops in cols.values()
        )
        size = statistics.median(ch.size for op in cell.ops for ch in by_op[op]) or 8.0
        if any(b[0] - a[1] < size for a, b in itertools.pairwise(spans)):
            continue
        g.cells.remove(cell)
        for k in range(cell.col, cell.col + cell.colspan):
            left = g.col_bounds[k - 1] if k > 0 else cell.bbox[0]
            right = g.col_bounds[k] if k < g.cols - 1 else cell.bbox[2]
            part = TableCell(
                row=cell.row,
                col=k,
                rowspan=cell.rowspan,
                bbox=(left, cell.bbox[1], right, cell.bbox[3]),
                ops=sorted(cols.get(k, [])),
            )
            g.cells.append(part)
            for i in range(cell.rowspan):
                g.owner[(cell.row + i, k)] = part
    g.cells.sort(key=lambda c: (c.row, c.col))


def _locate(g: _Grid, x: float, y: float) -> TableCell:
    r = sum(1 for b in g.row_bounds if y < b)
    c = sum(1 for b in g.col_bounds if x > b)
    return g.owner[(min(r, g.rows - 1), min(c, g.cols - 1))]


@dataclass
class _Features:
    text: str
    bold: float  # share of letters in bold type


def _rules(page: PageContent, box: Box) -> list[float]:
    """y of thin horizontal lines across most of the table (header rules, booktabs)."""
    width = box[2] - box[0]
    out = []
    for p in page.paths:
        x0, y0, x1, y1 = p.bbox
        if y1 - y0 <= 2.5 and x1 - x0 >= 0.5 * width and _inside((x0 + x1) / 2, y0, box, 4):
            out.append((y0 + y1) / 2)
    return out


def _header_rows(
    g: _Grid,
    feats: dict[int, _Features],
    rules: list[float],
    model_head: int,
    row_extent: dict[int, tuple[float, float]],
) -> tuple[int, str, bool]:
    """How many leading rows are column headers, which signal said so, and whether it is a
    guess the reviewer should check."""

    def row_cells(r: int) -> list[TableCell]:
        return [c for c in g.cells if c.row == r]

    def filled(c: TableCell) -> bool:
        return bool(feats[id(c)].text.strip())

    data_cols = [c for c in range(g.cols) if g.cols == 1 or c > 0] or [0]
    limit = min(MAX_HEADER_ROWS, g.rows - 1)

    # 1. bold header over a regular body
    def row_bold(r: int) -> bool | None:
        cs = [c for c in row_cells(r) if filled(c) and c.col in data_cols]
        if not cs:
            return None
        return statistics.mean(feats[id(c)].bold for c in cs) >= 0.6

    body_rows = range(min(limit, g.rows), g.rows)
    body_bold = [row_bold(r) for r in body_rows]
    body_bold_share = sum(1 for b in body_bold if b) / max(
        1, sum(1 for b in body_bold if b is not None)
    )
    sig_bold = 0
    if body_bold_share < 0.3:
        for r in range(limit):
            if row_bold(r):
                sig_bold = r + 1
            else:
                break

    # 2. a rule under the header that is not one of the lines between every row
    sig_rule = 0
    gaps = []
    for k in range(1, g.rows):
        hi = row_extent.get(k - 1)
        lo = row_extent.get(k)
        if hi and lo:
            gaps.append((k, lo[1], hi[0]))  # top of row k, bottom of row k-1
    ruled = {
        k for k, top_k, bottom_prev in gaps if any(top_k - 1 <= y <= bottom_prev + 1 for y in rules)
    }
    if ruled and len(ruled) <= max(2, len(gaps) // 2) and min(ruled) <= limit:
        sig_rule = min(ruled)

    # 3. words over columns of numbers
    num_cols = []
    for c in data_cols:
        vals = [feats[id(x)].text for x in g.cells if x.col == c and x.colspan == 1 and filled(x)]
        body = vals[len(vals) // 3 :]
        if body and sum(numeric(v) for v in body) / len(body) >= 0.6:
            num_cols.append(c)
    sig_type = 0
    if num_cols:
        for r in range(limit):
            cs = [c for c in row_cells(r) if c.col in num_cols and filled(c)]
            if cs and any(numeric(feats[id(c)].text) for c in cs):
                break
            if not cs and not any(filled(c) for c in row_cells(r) if c.col > 0):
                break  # a section row such as "Type of device:" ends the header
            sig_type = r + 1

    sig_model = model_head if 0 < model_head <= limit else 0
    signals = {"bold": sig_bold, "rule": sig_rule, "type": sig_type, "model": sig_model}
    found = {k: v for k, v in signals.items() if v}
    source = ""
    if found:
        for name in ("bold", "rule", "type", "model"):
            if name in found:
                band, source = found[name], name
                break
        agree = sum(1 for v in found.values() if v == band)
        guess = (len(found) > 1 and agree < len(found)) or (len(found) == 1 and source == "model")
    else:
        top = [c for c in row_cells(0) if filled(c)]
        if g.rows >= 3 and len(top) >= 2 and not any(numeric(feats[id(c)].text) for c in top):
            band, source, guess = 1, "first row", True
        else:
            return 0, "", True
    # a top row with grouped (spanning) headers carries a second header row under it
    if band == 1 and g.rows > 2 and any(c.colspan > 1 for c in row_cells(0)):
        second = [c for c in row_cells(1) if filled(c) and c.col in data_cols]
        if second and not any(numeric(feats[id(c)].text) for c in second):
            band = 2
    return band, source, guess


def build_table(
    page: PageContent,
    det: DetectedTable,
    chars: list[Char],
    taken_ops: set[int],
    index: int,
) -> Block | None:
    """A table block for one detected region, or None when the grid does not fit the text."""
    made = _grid(det)
    if made is None:
        return None
    g, ordered = made
    if g.rows < 2 or g.cols < 2:
        return None
    region = _union([det.box, *(c.box for c in det.cells)])

    by_op: dict[int, list[Char]] = defaultdict(list)
    for c in chars:
        by_op[c.op].append(c)
    inside: Counter[int] = Counter()
    for c in chars:
        if _inside((c.x0 + c.x1) / 2, (c.y0 + c.y1) / 2, region, REGION_PAD):
            inside[c.op] += 1
    ops = {op for op, n in inside.items() if n >= 0.5 * len(by_op[op]) and op not in taken_ops}
    if not ops:
        return None

    votes: dict[int, Counter[int]] = defaultdict(Counter)
    for op in ops:
        for c in by_op[op]:
            cell = _locate(g, (c.x0 + c.x1) / 2, (c.y0 + c.y1) / 2)
            votes[op][id(cell)] += 1 if c.text.strip() else 0
    by_id = {id(c): c for c in g.cells}
    split = 0
    for op in sorted(ops):
        v = votes[op]
        total = sum(v.values())
        if not total:
            # whitespace only: keep it with the cell its first character falls in
            ch = by_op[op][0]
            cell = _locate(g, (ch.x0 + ch.x1) / 2, (ch.y0 + ch.y1) / 2)
        else:
            best, n = v.most_common(1)[0]
            cell = by_id[best]
            if total - n > SPLIT_MINORITY * total:
                split += 1
        cell.ops.append(op)
    if split > max(2, MAX_SPLIT_SHARE * len(ops)):
        return None
    _split_wide(g, by_op)
    pictures = 0
    for vis in page.visuals:
        if vis.kind != "image" and not (vis.has_image and not vis.has_text):
            continue
        cx, cy = (vis.bbox[0] + vis.bbox[2]) / 2, (vis.bbox[1] + vis.bbox[3]) / 2
        # a picture in a cell lies within the table; a scanned page behind it does not
        vx0, vy0, vx1, vy1 = vis.bbox
        overlap = max(0.0, min(vx1, region[2]) - max(vx0, region[0])) * max(
            0.0, min(vy1, region[3]) - max(vy0, region[1])
        )
        if overlap < 0.6 * max((vx1 - vx0) * (vy1 - vy0), 1e-6):
            continue
        if _inside(cx, cy, region, REGION_PAD) and vis.op not in taken_ops:
            _locate(g, cx, cy).figure_ops.append(vis.op)
            pictures += 1
    cell_chars: dict[int, list[Char]] = {
        id(c): [ch for op in c.ops for ch in by_op[op]] for c in g.cells
    }
    dropped = _trim(g, {id(c): _text_of(cell_chars[id(c)]) for c in g.cells})
    ops -= dropped
    if g.rows < 2 or g.cols < 2:
        return None
    pictures = sum(len(c.figure_ops) for c in g.cells)

    feats = {
        id(c): _Features(
            _text_of(cell_chars[id(c)]),
            (
                sum(1 for ch in cell_chars[id(c)] if ch.text.strip() and ch.bold)
                / max(1, sum(1 for ch in cell_chars[id(c)] if ch.text.strip()))
            ),
        )
        for c in g.cells
    }
    filled = [c for c in g.cells if feats[id(c)].text.strip()]
    if len(filled) < MIN_FILLED:
        return None

    row_extent: dict[int, tuple[float, float]] = {}
    for r in range(g.rows):
        cs = [ch for c in g.cells if c.row == r and c.rowspan == 1 for ch in cell_chars[id(c)]]
        if cs:
            row_extent[r] = (min(ch.y0 for ch in cs), max(ch.y1 for ch in cs))
    band, source, guess = _header_rows(g, feats, _rules(page, region), det.head_rows, row_extent)

    # the first column holds row headers when it is words beside numbers, or bold beside plain
    first = [c for c in g.cells if c.col == 0 and c.row >= band and feats[id(c)].text.strip()]
    others = [c for c in g.cells if c.col > 0 and c.row >= band and feats[id(c)].text.strip()]
    row_headers = False
    if first and others and g.cols > 1:
        words = sum(not numeric(feats[id(c)].text) for c in first) / len(first)
        num_other = sum(numeric(feats[id(c)].text) for c in others) / len(others)
        bold_first = statistics.mean(feats[id(c)].bold for c in first)
        bold_other = statistics.mean(feats[id(c)].bold for c in others)
        row_headers = (words >= 0.8 and num_other >= 0.5) or (
            bold_first >= 0.6 and bold_other < 0.3
        )

    # section rows ("Type of device:") read as one header across the row
    for r in range(band, g.rows):
        lead = g.owner[(r, 0)]
        rest = [x for x in g.cells if x.row == r and x is not lead]
        if (
            lead.row == r
            and lead.rowspan == 1
            and feats[id(lead)].text.strip()
            and rest
            and all(
                c.rowspan == 1 and not feats[id(c)].text.strip() and not c.figure_ops for c in rest
            )
            and not any(g.owner[(r, k)].row < r for k in range(g.cols))
            and g.rows > 2
            and sum(1 for c in g.cells if c.row >= band and c.col > 0 and feats[id(c)].text.strip())
            > 0
        ):
            for x in rest:
                g.cells.remove(x)
            lead.colspan = g.cols
            lead.bbox = _union([lead.bbox, *(x.bbox for x in rest)])
            lead.header = "row"

    for tc in g.cells:
        f = feats.get(id(tc))
        text = f.text if f else ""
        tc.text = text[:120]
        if not text.strip() and not tc.figure_ops:
            continue
        if tc.row < band:
            tc.header = "column"
        elif row_headers and tc.col == 0 and not tc.header:
            tc.header = "row"
        tc.ops.sort()

    spec = TableSpec(
        rows=g.rows,
        cols=g.cols,
        header_rows=band,
        row_headers=row_headers,
        header_source=source,
        cells=sorted(g.cells, key=lambda c: (c.row, c.col)),
        detector=det.source,
        score=round(det.structure_score, 3),
    )
    flags = []
    if guess:
        flags.append("table_header_guess")
    if band == 0 and not row_headers:
        flags.append("table_no_headers")
    if split:
        flags.append("table_text_across_cells")
    if sum(1 for c in g.cells if not c.text.strip() and not c.figure_ops) > 0.5 * len(g.cells):
        flags.append("table_empty_cells")
    if det.structure_score < LOW_STRUCTURE or not ordered:
        flags.append("table_low_confidence")
    if pictures:
        flags.append("table_pictures")
    header_text = " | ".join(c.text for c in spec.cells if c.row == 0 and c.text)[:200]
    all_ops = sorted({op for c in spec.cells for op in [*c.ops, *c.figure_ops]})
    boxes = [region] + [
        (ch.x0, ch.y0, ch.x1, ch.y1) for op in ops for ch in by_op[op] if ch.text.strip()
    ]
    return Block(
        id=f"p{page.index + 1}-t{index}",
        role="table",
        bbox=_union(boxes),
        text=f"Table, {g.rows} rows by {g.cols} columns: {header_text}"[:300],
        ops=all_ops,
        flags=flags,
        needs_review=bool(set(flags) - {"table_pictures"}) or pictures > 0,
        table=spec,
    )


def link_continuations(plan: StructurePlan) -> None:
    """A table that ends one page and starts the next with the same columns is one table."""
    prev_last: Block | None = None
    for pp in plan.pages:
        by_id = {b.id: b for b in pp.blocks}
        tagged = [by_id[i] for i in pp.order if i in by_id]
        first = tagged[0] if tagged else None
        if (
            prev_last is not None
            and first is not None
            and first.role == "table"
            and first.table is not None
            and prev_last.table is not None
            and first.table.cols == prev_last.table.cols
            and abs(first.bbox[0] - prev_last.bbox[0]) < 20
            and abs(first.bbox[2] - prev_last.bbox[2]) < 20
        ):
            spec, before = first.table, prev_last.table
            spec.continues = prev_last.table.continues or prev_last.id
            prev_head = [norm(c.text) for c in before.cells if c.row < before.header_rows]
            head = [norm(c.text) for c in spec.cells if c.row < spec.header_rows]
            if before.header_rows and head and head == prev_head:
                spec.repeated_header_ops = sorted(
                    op for c in spec.cells if c.row < spec.header_rows for op in c.ops
                )
            else:
                for c in spec.cells:
                    if c.header == "column":
                        c.header = "row" if before.row_headers and c.col == 0 else ""
                spec.header_rows = 0
                spec.row_headers = before.row_headers
            first.flags = [
                f for f in first.flags if f not in ("table_header_guess", "table_no_headers")
            ]
            first.flags.append("table_continued")
            first.needs_review = (
                bool(set(first.flags) - {"table_pictures", "table_continued"})
                or "table_pictures" in first.flags
            )
        last = tagged[-1] if tagged else None
        prev_last = last if last is not None and last.role == "table" else None
