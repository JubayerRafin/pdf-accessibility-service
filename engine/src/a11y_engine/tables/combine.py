"""Check Docling's grid against SLANet-plus's reading of the same region, and take the better.

Docling finds tables more reliably and reads most grids better, but it builds its grid from
the text it matched: a column with no text (a column of pictures) drops out and shifts the
header row, on long tables two rows are sometimes read as one, and it rarely marks cells
that span rows. SLANet-plus reads the drawn grid from
the picture of the page. So for every table Docling finds:

- when SLANet-plus's grid fits the cells' positions better (fewer cells sitting in another
  column's place, or holding two rows of text as one), its grid is used inside Docling's
  region;
- when both grids have the same rows and columns, SLANet-plus's spans are copied onto
  Docling's cells where Docling has a single cell inside the span.
"""

from __future__ import annotations

import statistics
from collections import defaultdict

from a11y_engine.tables.base import DetectedCell, DetectedTable

MIN_STRUCTURE = 0.75  # SLANet-plus grids less sure than this are not used


def _centers(cells: list[DetectedCell], axis: int) -> dict[int, float]:
    """Median centre of each column (axis 0) or row (axis 1), from cells that span one."""
    got: dict[int, list[float]] = defaultdict(list)
    for c in cells:
        span = c.colspan if axis == 0 else c.rowspan
        if span != 1:
            continue
        lo, hi = (c.box[0], c.box[2]) if axis == 0 else (c.box[1], c.box[3])
        got[c.col if axis == 0 else c.row].append((lo + hi) / 2)
    return {k: statistics.median(v) for k, v in got.items()}


def misplaced(t: DetectedTable) -> int:
    """Cells whose position does not fit the row or column they were given: nearer another
    column's centre, or stretching over another column's or row's centre while spanning one
    (two rows of text read as one row, two columns as one)."""
    cols, rows = _centers(t.cells, 0), _centers(t.cells, 1)
    bad = 0
    for c in t.cells:
        wrong = False
        if c.colspan == 1 and len(cols) > 1 and c.col in cols:
            mid = (c.box[0] + c.box[2]) / 2
            own = cols[c.col]
            nearest = min(cols, key=lambda k: abs(cols[k] - mid))
            wrong = nearest != c.col and abs(cols[nearest] - mid) + 2 < abs(own - mid)
            wrong = wrong or any(
                k != c.col and c.box[0] + 2 < x < c.box[2] - 2 for k, x in cols.items()
            )
        if c.rowspan == 1 and len(rows) > 1 and not wrong:
            wrong = any(k != c.row and c.box[1] + 2 < y < c.box[3] - 2 for k, y in rows.items())
        bad += wrong
    return bad


def _shape(t: DetectedTable) -> tuple[int, int]:
    if not t.cells:
        return 0, 0
    return max(c.row + c.rowspan for c in t.cells), max(c.col + c.colspan for c in t.cells)


def _copy_spans(doc: DetectedTable, sla: DetectedTable) -> int:
    """Give Docling's cells SLANet-plus's spans. A span is taken when Docling has exactly
    one cell inside it (a merged cell's text may sit in its middle row, where Docling puts
    it) and that cell's text lies inside the span's drawn box."""
    copied = 0
    for s in sla.cells:
        if s.rowspan == 1 and s.colspan == 1:
            continue
        inside = [
            d
            for d in doc.cells
            if s.row <= d.row < s.row + s.rowspan and s.col <= d.col < s.col + s.colspan
        ]
        if len(inside) != 1:
            continue  # none: nothing to span; several: Docling saw separate cells
        d = inside[0]
        if d.rowspan != 1 or d.colspan != 1:
            continue
        mx, my = (d.box[0] + d.box[2]) / 2, (d.box[1] + d.box[3]) / 2
        if not (s.box[0] - 2 <= mx <= s.box[2] + 2 and s.box[1] - 2 <= my <= s.box[3] + 2):
            continue
        d.row, d.col, d.rowspan, d.colspan = s.row, s.col, s.rowspan, s.colspan
        copied += 1
    if copied:
        doc.head_rows = max(doc.head_rows, _span_head(doc))
    return copied


def _span_head(t: DetectedTable) -> int:
    """Header rows grow down to cover a header cell that now spans rows."""
    n = t.head_rows
    for c in t.cells:
        if c.header == "column" and c.row < n:
            n = max(n, c.row + c.rowspan)
    return n


def combine(doc: DetectedTable, sla: DetectedTable | None) -> DetectedTable:
    """Docling's table with the better grid of the two."""
    if sla is None or not sla.cells or sla.structure_score < MIN_STRUCTURE:
        return doc
    if misplaced(sla) < misplaced(doc) and _shape(sla)[1] >= _shape(doc)[1]:
        return DetectedTable(
            box=doc.box,
            cells=sla.cells,
            head_rows=sla.head_rows,
            score=doc.score,
            structure_score=min(doc.structure_score, sla.structure_score),
            source=f"{doc.source}, grid {sla.source}",
        )
    if _shape(sla) == _shape(doc) and _copy_spans(doc, sla):
        doc.source = f"{doc.source}, spans {sla.source}"
    return doc
