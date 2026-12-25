"""Reading order: recursive XY-cut, tuned for simple column layouts.

Coordinates are PDF-style: y grows upwards. At each step the region is cut where a gap
runs across it. Cuts next to a wide block (a title or a full-width footnote) go first,
then a column gap, then any other horizontal gap. That keeps two-column pages from being
read across the columns when the paragraph gaps happen to line up.

A main column beside a narrow sidebar is itself wide, but nothing crosses the gap between
them. Such a region is cut into columns when the file draws one side and then the other and
the two sides don't line up in rows (a schedule with times on the left does).
"""

from __future__ import annotations

from itertools import combinations, pairwise

Box = tuple[float, float, float, float]

MIN_COLUMN_GAP = 6.0
ROW_TOLERANCE = 3.0  # tops this close are one row
ROWS_SHARE = 0.8  # this share of the shorter side in line with the other side: rows


def _gaps(spans: list[tuple[float, float]], min_gap: float) -> list[tuple[float, float]]:
    spans = sorted(spans)
    out: list[tuple[float, float]] = []
    end = spans[0][1]
    for s, e in spans[1:]:
        if s - end >= min_gap:
            out.append((end, s))
        end = max(end, e)
    return out


def xy_cut(
    boxes: dict[str, Box], page_width: float, stream: dict[str, int] | None = None
) -> list[str]:
    """`stream` is where the file draws each box, a second opinion on what is a column."""
    ids = list(boxes)
    if not ids:
        return []
    return _cut(ids, boxes, page_width, stream or {})


def _sidebar_split(
    ids: list[str], boxes: dict[str, Box], stream: dict[str, int]
) -> tuple[list[str], list[str]] | None:
    """The two sides of a narrow and a wide column, or None when they aren't columns."""
    if any(i not in stream for i in ids):
        return None
    height = _extent(ids, boxes)
    for g in sorted(
        _gaps([(boxes[i][0], boxes[i][2]) for i in ids], MIN_COLUMN_GAP),
        key=lambda g: g[0] - g[1],
    ):
        left = [i for i in ids if boxes[i][2] <= g[0]]
        right = [i for i in ids if boxes[i][0] >= g[1]]
        if min(len(left), len(right)) < 3:
            continue
        if min(_extent(left, boxes), _extent(right, boxes)) < 0.25 * height:
            continue
        sides = [i in set(left) for i in sorted(ids, key=lambda i: stream[i])]
        turns = sum(a != b for a, b in pairwise(sides))
        if turns > max(2, 0.1 * len(ids)):
            continue
        few, many = sorted((left, right), key=len)
        in_line = sum(
            any(abs(boxes[i][3] - boxes[j][3]) <= ROW_TOLERANCE for j in many) for i in few
        )
        if in_line < ROWS_SHARE * len(few):
            return left, right
    return None


def _cut(
    ids: list[str], boxes: dict[str, Box], page_width: float, stream: dict[str, int]
) -> list[str]:
    if len(ids) <= 1:
        return list(ids)
    x0 = min(boxes[i][0] for i in ids)
    x1 = max(boxes[i][2] for i in ids)
    width = max(x1 - x0, 1.0)

    # Horizontal gaps (between rows), y grows upwards: split into top part and bottom part.
    ygaps = _gaps([(boxes[i][1], boxes[i][3]) for i in ids], 0.5)
    wide = {i for i in ids if boxes[i][2] - boxes[i][0] >= 0.6 * width}
    strong = [
        g
        for g in ygaps
        if any(abs(boxes[i][1] - g[1]) < 1 or abs(boxes[i][3] - g[0]) < 1 for i in wide)
    ]
    if strong:
        sides = _sidebar_split(ids, boxes, stream)
        if sides is not None:
            left, right = sides
            return _cut(left, boxes, page_width, stream) + _cut(right, boxes, page_width, stream)
        return _split_y(ids, boxes, page_width, stream, max(strong, key=lambda g: g[1] - g[0]))

    xgaps = _gaps([(boxes[i][0], boxes[i][2]) for i in ids], MIN_COLUMN_GAP)
    if xgaps:
        g = max(xgaps, key=lambda g: g[1] - g[0])
        mid = (g[0] + g[1]) / 2
        left = [i for i in ids if (boxes[i][0] + boxes[i][2]) / 2 < mid]
        right = [i for i in ids if (boxes[i][0] + boxes[i][2]) / 2 >= mid]
        height = max(boxes[i][3] for i in ids) - min(boxes[i][1] for i in ids)
        columns = (
            len(left) >= 2
            and len(right) >= 2
            and min(_extent(left, boxes), _extent(right, boxes)) >= 0.5 * height
        )
        if left and right and (not ygaps or columns):
            return _cut(left, boxes, page_width, stream) + _cut(right, boxes, page_width, stream)

    if ygaps:
        return _split_y(ids, boxes, page_width, stream, max(ygaps, key=lambda g: g[1] - g[0]))

    # Overlapping boxes with no clean cut: top to bottom, then left to right.
    return sorted(ids, key=lambda i: (-round(boxes[i][3]), boxes[i][0]))


def _extent(ids: list[str], boxes: dict[str, Box]) -> float:
    """Top of the highest box to the bottom of the lowest one."""
    return max(boxes[i][3] for i in ids) - min(boxes[i][1] for i in ids)


def _cover(ids: list[str], boxes: dict[str, Box]) -> float:
    """How much height the boxes cover, counting overlaps once."""
    spans = sorted((boxes[i][1], boxes[i][3]) for i in ids)
    total, (start, end) = 0.0, spans[0]
    for s, e in spans[1:]:
        if s > end:
            total += end - start
            start, end = s, e
        else:
            end = max(end, e)
    return total + end - start


def _split_y(
    ids: list[str],
    boxes: dict[str, Box],
    page_width: float,
    stream: dict[str, int],
    gap: tuple[float, float],
) -> list[str]:
    mid = (gap[0] + gap[1]) / 2
    top = [i for i in ids if (boxes[i][1] + boxes[i][3]) / 2 >= mid]
    bottom = [i for i in ids if (boxes[i][1] + boxes[i][3]) / 2 < mid]
    if not top or not bottom:
        return sorted(ids, key=lambda i: (-round(boxes[i][3]), boxes[i][0]))
    return _cut(top, boxes, page_width, stream) + _cut(bottom, boxes, page_width, stream)


def kendall_tau(a: list[str], b: list[str]) -> float:
    """Agreement of two orderings of the same items: 1 same, 0 unrelated, -1 reversed."""
    common = [x for x in a if x in set(b)]
    n = len(common)
    if n < 2:
        return 1.0
    pos = {x: i for i, x in enumerate(b)}
    concordant = discordant = 0
    for x, y in combinations(common, 2):
        if pos[x] < pos[y]:
            concordant += 1
        else:
            discordant += 1
    return (concordant - discordant) / (n * (n - 1) / 2)
