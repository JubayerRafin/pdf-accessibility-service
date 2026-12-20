"""Structure rules the author's tags break, fixed in the tree without touching any page.

Run by structure/retag.py after its other repairs, on files that keep the author's tags.
Each fix keeps every element and every piece of content the author tagged; it only adds the
element that the PDF/UA rule asks for around it, or a table attribute, and records an item
for the reviewer. See docs/decisions/0013-remaining-verapdf-failures.md.

- A table row (TR) holds only header and data cells (veraPDF 7.2-10): any other child, such
  as a Figure or a P exported straight into the row, gets a TD around it.
- A list item (LI) holds only a label and a body (7.2-20): other children, such as a Link
  or a Reference, go into the item's LBody (a new one when it has none).
- A link annotation sits in a Link element (7.18.5-1): an OBJR for a link that the author
  put straight into a P or a Span gets a Link element around it.
- Every row of a table spans the same number of columns (7.2-42, 7.2-43). A row with one
  cell, such as a group label, gets a ColSpan over the whole table. A shorter row with more
  cells gets empty data cells where its cells leave columns empty, placed by where the cells
  sit on the page; without positions the row is left for the reviewer.
"""

from __future__ import annotations

import itertools
import statistics
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

import pikepdf
from pikepdf import Array, Dictionary, Name

from a11y_engine.structure.tree import Element, read_from

if TYPE_CHECKING:
    from a11y_engine.structure.retag import _Ctx, _PageInfo

Box = tuple[float, float, float, float]
MAX_COLUMNS = 40  # wider grids are left alone (placement tries combinations)


def _is_elem(k: Any) -> bool:
    return isinstance(k, Dictionary) and "/S" in k


def _std(ctx: _Ctx, obj: Any) -> str:
    from a11y_engine.structure.retag import _std_of

    return _std_of(ctx, obj)


def _page_array(ctx: _Ctx, page: Any) -> Array | None:
    """The parent tree's array of elements by MCID for a page or form XObject."""
    if not isinstance(page, Dictionary):
        return None
    key = page.get("/StructParents")
    if key is None:
        return None
    found = ctx.parents.map.get(int(key))
    return found if isinstance(found, Array) else None


def _reparent(ctx: _Ctx, kid: Any, holder: Dictionary, new: Dictionary) -> None:
    """Point the parent tree at `new` for content that moved from `holder` into it."""
    if isinstance(kid, int):
        arr = _page_array(ctx, holder.get("/Pg"))
        if arr is not None and 0 <= int(kid) < len(arr):
            arr[int(kid)] = new
        return
    if not isinstance(kid, Dictionary):
        return
    kind = kid.get("/Type")
    if kind == Name.MCR:
        target = kid.get("/Stm") if "/Stm" in kid else kid.get("/Pg", holder.get("/Pg"))
        arr = _page_array(ctx, target)
        mcid = kid.get("/MCID")
        if arr is not None and mcid is not None and 0 <= int(mcid) < len(arr):
            arr[int(mcid)] = new
    elif kind == Name.OBJR:
        obj = kid.get("/Obj")
        if isinstance(obj, Dictionary) and "/StructParent" in obj:
            ctx.parents.map[int(obj.StructParent)] = new


def _wrap(ctx: _Ctx, holder: Dictionary, kids: list[Any], role: str, at: int) -> Dictionary:
    """A new `role` element at position `at` of holder's /K holding `kids` (already removed)."""
    from a11y_engine.structure.retag import _new_elem

    new = _new_elem(ctx, role, holder, holder.get("/Pg"))
    k = new.K
    for kid in kids:
        k.append(kid)
        if _is_elem(kid):
            kid.P = new
        else:
            _reparent(ctx, kid, holder, new)
    holder_k = holder.K
    holder_k.insert(at, new)
    return new


def _as_array(holder: Dictionary) -> Array:
    from a11y_engine.structure.retag import _kids

    return _kids(holder)


# ---------------------------------------------------------------- decoration in the tree


def drop_artifact_elements(
    ctx: _Ctx, infos: list[_PageInfo], page_ids: list[tuple[int, int]]
) -> None:
    """Elements of the type "Artifact" (PDF 2.0, not PDF/UA-1) whose content the page also
    marks as an artifact: the author said twice that it is decoration (Word exports cell
    shading this way), but tagged decoration breaks 7.1-1 and 7.1-2. The element leaves the
    tree; the content stays on the page, marked as an artifact as before."""
    index = {pid: i for i, pid in enumerate(page_ids)}
    marked: dict[int, set[int]] = {}
    plain: dict[int, set[int]] = {}
    for i, info in enumerate(infos):
        for mark in info.marks.values():
            if mark.mcid is None:
                continue
            (marked if mark.tag == "Artifact" and mark.artifact else plain).setdefault(
                i, set()
            ).add(mark.mcid)
    tree = read_from(ctx.pdf)
    for el in tree.elements:
        if el.s != "Artifact" or el.children or el.objrs or not el.mcrs or el.parent is None:
            continue
        ok = all(
            ref.stream is None
            and ref.page in index
            and ref.mcid in marked.get(index[ref.page], set())
            and ref.mcid not in plain.get(index[ref.page], set())
            for ref in el.mcrs
        )
        if not ok:
            continue
        kids = _as_array(el.parent.obj)
        for i in reversed(range(len(kids))):
            k = kids[i]
            if isinstance(k, Dictionary) and k.is_indirect and k.objgen == el.obj.objgen:
                del kids[i]
        for ref in el.mcrs:
            page = ctx.pdf.get_object(ref.page)
            arr = _page_array(ctx, page)
            if arr is not None and 0 <= ref.mcid < len(arr):
                arr[ref.mcid] = None
        ctx.changes["decoration taken out of the tree"] += 1


# ---------------------------------------------------------------- parent tree


def sync_parent_tree(ctx: _Ctx) -> None:
    """Every MCID an element in the tree owns is found again through the parent tree, which
    is how veraPDF and screen readers go from the page to the tag (7.1-3). Entries that are
    missing, empty or point at an element the tree doesn't reach are filled in; an entry that
    names another element in the tree is left alone."""
    tree = read_from(ctx.pdf)
    reach = {e.obj.objgen for e in tree.elements if e.obj.is_indirect}
    for el in tree.elements:
        if not el.obj.is_indirect:
            continue
        for ref in el.mcrs:
            holder = ctx.pdf.get_object(ref.stream if ref.stream is not None else ref.page)
            if not isinstance(holder, Dictionary):
                continue
            arr = _page_array(ctx, holder)
            if arr is None:
                if "/StructParents" in holder:
                    continue  # the key points at something else: leave it
                key = ctx.parents.next_key()
                holder.StructParents = key
                arr = Array()
                ctx.parents.map[key] = arr
            while len(arr) <= ref.mcid:
                arr.append(None)
            known = arr[ref.mcid]
            if _is_elem(known) and known.is_indirect and known.objgen in reach:
                continue
            arr[ref.mcid] = el.obj
            ctx.changes["parent tree entries filled in"] += 1


# ---------------------------------------------------------------- nested marks

_TEXT_SHOW = {"Tj", "TJ", "'", '"'}
_BLANK = set(b" \t\r\n\xa0\x00")


def _blank_text(items: list[Any]) -> bool:
    """No letters drawn: every text string in these operators is spaces (one-byte codes)."""
    for it in items:
        if isinstance(it, pikepdf.ContentStreamInlineImage):
            return False
        if str(it.operator) not in _TEXT_SHOW:
            continue
        for o in it.operands:
            parts = list(o) if isinstance(o, Array) else [o]
            for p in parts:
                if isinstance(p, pikepdf.String) and not set(bytes(p)) <= _BLANK:
                    return False
    return True


def tag_nested_blank_marks(ctx: _Ctx) -> None:
    """A marked sequence with no MCID inside one with an MCID counts as untagged for veraPDF
    (7.1-3). When it draws no letters (a stray space from Word), it gets an MCID of its own,
    owned by the same element as the sequence around it, so nothing is read differently. Only
    the marked-content operators change; every drawing operator stays as it was."""
    for page in ctx.pdf.pages:
        arr = _page_array(ctx, page.obj)
        if arr is None:
            continue
        try:
            raw = list(pikepdf.parse_content_stream(page))
        except pikepdf.PdfError:  # a damaged stream: leave the page as it is
            continue
        used = {
            int(it.operands[1].MCID)
            for it in raw
            if not isinstance(it, pikepdf.ContentStreamInlineImage)
            and str(it.operator) == "BDC"
            and len(it.operands) > 1
            and isinstance(it.operands[1], Dictionary)
            and "/MCID" in it.operands[1]
        }
        next_id = max([*used, len(arr) - 1, -1]) + 1
        stack: list[tuple[bool, int | None, int]] = []  # artifact, mcid, start position
        changed = False
        out = list(raw)
        for pos, it in enumerate(raw):
            if isinstance(it, pikepdf.ContentStreamInlineImage):
                continue
            op = str(it.operator)
            if op in ("BMC", "BDC"):
                tag = it.operands[0] if it.operands else Name("/Span")
                props = it.operands[1] if op == "BDC" and len(it.operands) > 1 else None
                mcid = (
                    int(props.MCID) if isinstance(props, Dictionary) and "/MCID" in props else None
                )
                stack.append((tag == Name.Artifact, mcid, pos))
            elif op == "EMC" and stack:
                artifact, mcid, start = stack.pop()
                outer = next((m for a, m, _ in reversed(stack) if m is not None), None)
                if artifact or mcid is not None or outer is None:
                    continue
                if any(a for a, _, _ in stack) or not _blank_text(raw[start + 1 : pos]):
                    continue
                owner = arr[outer] if outer < len(arr) else None
                if not (
                    isinstance(owner, Dictionary)
                    and "/S" in owner
                    and owner.is_indirect
                    and owner.objgen in ctx.in_tree
                ):
                    continue
                begin = raw[start]
                props = begin.operands[1] if len(begin.operands) > 1 else None
                if props is not None and not isinstance(props, Dictionary):
                    continue  # a named property list: leave it
                new_props = Dictionary()
                if isinstance(props, Dictionary):
                    for key, value in props.items():
                        new_props[key] = value
                new_props.MCID = next_id
                out[start] = pikepdf.ContentStreamInstruction(
                    [begin.operands[0], new_props], pikepdf.Operator("BDC")
                )
                kids = _as_array(owner)
                at = next(
                    (i + 1 for i, k in enumerate(kids) if isinstance(k, int) and int(k) == outer),
                    len(kids),
                )
                kids.insert(at, next_id)
                while len(arr) <= next_id:
                    arr.append(None)
                arr[next_id] = owner
                next_id += 1
                changed = True
                ctx.changes["blank marked content inside tagged content tagged"] += 1
        if changed:
            page.obj.Contents = ctx.pdf.make_stream(pikepdf.unparse_content_stream(out))


# ---------------------------------------------------------------- children


def fix_children(ctx: _Ctx) -> None:
    """TR children that are not cells, and LI children that are not Lbl or LBody."""
    tree = read_from(ctx.pdf)
    for el in tree.elements:
        std = _std(ctx, el.obj)
        if std == "TR":
            _fix_row_children(ctx, el.obj)
        elif std == "LI":
            _fix_item_children(ctx, el.obj)


def _content_kid(k: Any) -> bool:
    return isinstance(k, int) or (
        isinstance(k, Dictionary) and k.get("/Type") in (Name.MCR, Name.OBJR)
    )


def _fix_row_children(ctx: _Ctx, row: Dictionary) -> None:
    kids = _as_array(row)
    i = 0
    while i < len(kids):
        k = kids[i]
        if (_is_elem(k) and _std(ctx, k) not in ("TH", "TD")) or _content_kid(k):
            what = _std(ctx, k) if _is_elem(k) else "content"
            del kids[i]
            _wrap(ctx, row, [k], "TD", i)
            ctx.changes["table row children put in cells"] += 1
            ctx.item("structure_fix", text=f"a {what} sat straight in a table row; now a cell")
        i += 1


def _fix_item_children(ctx: _Ctx, item: Dictionary) -> None:
    kids = _as_array(item)
    stray = [
        i
        for i, k in enumerate(kids)
        if (_is_elem(k) and _std(ctx, k) not in ("Lbl", "LBody")) or _content_kid(k)
    ]
    if not stray:
        return
    bodies = [i for i, k in enumerate(kids) if _is_elem(k) and _std(ctx, k) == "LBody"]
    moved = [kids[i] for i in stray]
    whats = sorted({_std(ctx, k) if _is_elem(k) else "content" for k in moved})
    for i in reversed(stray):
        del kids[i]
    if len(bodies) == 1:
        body = cast(Dictionary, next(k for k in kids if _is_elem(k) and _std(ctx, k) == "LBody"))
        body_k = _as_array(body)
        before = [k for i, k in zip(stray, moved, strict=True) if i < bodies[0]]
        after = [k for i, k in zip(stray, moved, strict=True) if i > bodies[0]]
        for pos, k in enumerate(before):
            body_k.insert(pos, k)
        for k in after:
            body_k.append(k)
        for k in moved:
            if _is_elem(k):
                k.P = body
            else:
                _reparent(ctx, k, item, body)
    else:
        at = min(stray) - sum(1 for b in bodies if b < min(stray))
        at = max(0, min(at, len(kids)))
        _wrap(ctx, item, moved, "LBody", at)
    ctx.changes["list item children put in the item body"] += len(moved)
    ctx.item("structure_fix", text=f"{', '.join(whats)} in a list item moved into its body")


# ---------------------------------------------------------------- links


def fix_link_parents(ctx: _Ctx) -> None:
    """Link annotations the author tagged inside a P or Span get a Link element."""
    tree = read_from(ctx.pdf)
    for el in tree.elements:
        if _std(ctx, el.obj) in ("Link", "Annot", "Form"):
            continue
        kids = _as_array(el.obj)
        for i in range(len(kids)):
            k = kids[i]
            if not (isinstance(k, Dictionary) and k.get("/Type") == Name.OBJR):
                continue
            annot = k.get("/Obj")
            if not isinstance(annot, Dictionary) or annot.get("/Subtype") != Name.Link:
                continue
            del kids[i]
            link = _wrap(ctx, el.obj, [k], "Link", i)
            if "/StructParent" not in annot:
                key = ctx.parents.next_key()
                annot.StructParent = key
                ctx.parents.map[key] = link
            if "/Pg" in k and "/Pg" not in link:
                link.Pg = k.Pg
            ctx.changes["links given a Link element"] += 1


# ---------------------------------------------------------------- table rows


@dataclass
class _Cell:
    el: Element
    col: int = 0
    colspan: int = 1
    rowspan: int = 1


def _span(el: Element, key: str) -> int:
    from a11y_engine.structure.retag import _table_attr

    v = _table_attr(el, key)
    try:
        return max(1, int(v)) if v is not None else 1
    except (TypeError, ValueError):
        return 1


def _set_attr(el: Element, key: str, value: Any) -> None:
    a = el.obj.get("/A")
    seq = list(a) if isinstance(a, Array) else ([a] if a is not None else [])
    for d in seq:
        if isinstance(d, Dictionary) and d.get("/O") == Name.Table:
            d[key] = value
            return
    new = Dictionary(O=Name.Table)
    new[key] = value
    el.obj.A = new if not seq else Array([*seq, new])


def _rows(ctx: _Ctx, table: Element) -> list[Element]:
    out: list[Element] = []
    for kid in table.children:
        s = _std(ctx, kid.obj)
        if s == "TR":
            out.append(kid)
        elif s in ("THead", "TBody", "TFoot"):
            out.extend(r for r in kid.children if _std(ctx, r.obj) == "TR")
    return out


def _grid(ctx: _Ctx, rows: list[Element]) -> tuple[list[list[_Cell]], list[set[int]]]:
    """Cells per row with their first column, and the columns each row has filled
    (including cells spanning down from rows above), as veraPDF counts them."""
    filled: list[set[int]] = [set() for _ in rows]
    cells: list[list[_Cell]] = []
    for r, row in enumerate(rows):
        out: list[_Cell] = []
        col = 0
        for kid in row.children:
            if _std(ctx, kid.obj) not in ("TH", "TD"):
                continue
            while col in filled[r]:
                col += 1
            c = _Cell(kid, col, _span(kid, "/ColSpan"), _span(kid, "/RowSpan"))
            for rr in range(r, min(len(rows), r + c.rowspan)):
                filled[rr].update(range(col, col + c.colspan))
            col += c.colspan
            out.append(c)
        cells.append(out)
    return cells, filled


def fix_table_rows(ctx: _Ctx, infos: list[_PageInfo], page_ids: list[tuple[int, int]]) -> None:
    boxes = _BoxFinder(infos, page_ids)
    tree = read_from(ctx.pdf)
    for table in (e for e in tree.elements if _std(ctx, e.obj) == "Table"):
        rows = _rows(ctx, table)
        if len(rows) < 2:
            continue
        cells, filled = _grid(ctx, rows)
        width = max((max(f) + 1 for f in filled if f), default=0)
        if width < 2 or width > MAX_COLUMNS:
            continue
        if all(len(f) == width and max(f) + 1 == width for f in filled if f):
            continue
        centres = _column_centres(cells, filled, width, boxes)
        for r, row in enumerate(rows):
            free = [c for c in range(width) if c not in filled[r]]
            if not free or not cells[r]:
                continue
            row_cells = cells[r]
            only = row_cells[0] if len(row_cells) == 1 else None
            if only is not None and only.colspan == 1 and len(free) == width - 1:
                _set_attr(only.el, "/ColSpan", width)
                for rr in range(r, min(len(rows), r + only.rowspan)):
                    filled[rr].update(range(width))
                ctx.changes["one-cell table rows spanned across the table"] += 1
                ctx.item(
                    "structure_fix",
                    page=boxes.page_index(only.el),
                    text=f"table row {r + 1} has one cell; it now spans all {width} columns",
                )
                continue
            placed = _place(row_cells, free, filled[r], width, centres, boxes)
            if placed is None:
                ctx.item(
                    "structure_fix",
                    page=boxes.page_index(row_cells[0].el),
                    text=f"table row {r + 1} has fewer cells than the others; check the columns",
                )
                continue
            _fill_row(ctx, row, placed)
            filled[r] = set(range(width))
            ctx.changes["empty cells added to short table rows"] += sum(
                1 for _, c in placed if c is None
            )
            ctx.item(
                "structure_fix",
                page=boxes.page_index(row_cells[0].el),
                text=f"table row {r + 1} had fewer cells; empty cells were added where its "
                "columns are empty on the page",
            )


class _BoxFinder:
    """Where an element's content sits on its page (union of its marked content)."""

    def __init__(self, infos: list[_PageInfo], page_ids: list[tuple[int, int]]) -> None:
        self.infos = infos
        self.index = {pid: i for i, pid in enumerate(page_ids)}
        self._by_page: dict[int, dict[int, list[Box]]] = {}

    def _mcid_boxes(self, pidx: int) -> dict[int, list[Box]]:
        if pidx not in self._by_page:
            from a11y_engine.structure.retag import _op_boxes

            info = self.infos[pidx]
            ops = _op_boxes(info)
            out: dict[int, list[Box]] = {}
            for op, mark in info.marks.items():
                if mark.mcid is not None:
                    out.setdefault(mark.mcid, []).extend(ops.get(op, []))
            self._by_page[pidx] = out
        return self._by_page[pidx]

    def page_index(self, el: Element) -> int | None:
        from a11y_engine.structure.retag import _all_mcrs

        for ref in _all_mcrs(el):
            if ref.page in self.index:
                return self.index[ref.page]
        return None

    def box(self, el: Element) -> Box | None:
        from a11y_engine.structure.retag import _all_mcrs, _union

        found: list[Box] = []
        for ref in _all_mcrs(el):
            pidx = self.index.get(ref.page)
            if pidx is None or pidx >= len(self.infos) or ref.stream is not None:
                continue
            if not self.infos[pidx].reliable:
                return None
            found.extend(self._mcid_boxes(pidx).get(ref.mcid, []))
        return _union(found) if found else None


def _column_centres(
    cells: list[list[_Cell]], filled: list[set[int]], width: int, boxes: _BoxFinder
) -> list[float | None]:
    """The median horizontal centre of each column, from the rows whose own one-column
    cells fill every column (a short row's cells may sit in any column)."""
    by_col: dict[int, list[float]] = {c: [] for c in range(width)}
    for row in cells:
        if len(row) != width or any(c.colspan != 1 or c.rowspan != 1 for c in row):
            continue
        for c in row:
            b = boxes.box(c.el)
            if b is not None:
                by_col[c.col].append((b[0] + b[2]) / 2)
    return [statistics.median(v) if v else None for c, v in sorted(by_col.items())]


def _all_mcrs(el: Element) -> list[Any]:
    from a11y_engine.structure.retag import _all_mcrs as all_mcrs

    return all_mcrs(el)


def _place(
    row_cells: list[_Cell],
    free: list[int],
    filled: set[int],
    width: int,
    centres: list[float | None],
    boxes: _BoxFinder,
) -> list[tuple[int, _Cell | None]] | None:
    """Columns for the row's own cells (in order, nearest to each column's centre); None
    when a position is unknown. Returns (column, cell or None for an empty cell) in order."""
    own = list(row_cells)
    taken_by_above = filled - {col for c in own for col in range(c.col, c.col + c.colspan)}
    open_cols = [c for c in range(width) if c not in taken_by_above]
    if any(c.colspan != 1 for c in own) or len(own) > len(open_cols):
        return None
    if not any(_all_mcrs(c.el) or c.el.objrs for c in own):
        # a row of empty cells: where the extra empty cells go makes no difference
        return [(col, own[i] if i < len(own) else None) for i, col in enumerate(open_cols)]
    xs: list[float] = []
    for c in own:
        b = boxes.box(c.el)
        if b is None:
            return None
        xs.append((b[0] + b[2]) / 2)
    if any(centres[c] is None for c in open_cols):
        return None
    best: tuple[float, tuple[int, ...]] | None = None
    for combo in itertools.combinations(open_cols, len(own)):
        cost = sum(abs(xs[i] - (centres[col] or 0.0)) for i, col in enumerate(combo))
        if best is None or cost < best[0]:
            best = (cost, combo)
    if best is None:
        return None
    at = dict(zip(best[1], own, strict=True))
    return [(col, at.get(col)) for col in open_cols]


def _fill_row(ctx: _Ctx, row: Element, placed: list[tuple[int, _Cell | None]]) -> None:
    """Rewrite the row's cell order with empty TDs in the open columns."""
    from a11y_engine.structure.retag import _new_elem

    kids = _as_array(row.obj)
    cell_pos = [i for i, k in enumerate(kids) if _is_elem(k) and _std(ctx, k) in ("TH", "TD")]
    others = [k for i, k in enumerate(kids) if i not in cell_pos]
    ordered: list[Any] = []
    for _, cell in placed:
        if cell is None:
            ordered.append(_new_elem(ctx, "TD", row.obj, row.obj.get("/Pg")))
        else:
            ordered.append(cell.el.obj)
    # anything that isn't a cell (fix_children has wrapped the rest) keeps its side
    row.obj.K = Array(others + ordered if cell_pos and min(cell_pos) > 0 else ordered + others)
