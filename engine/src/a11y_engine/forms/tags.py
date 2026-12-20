"""Give form fields their names and put each widget in the tag tree.

Runs on the file the structure step wrote (new tags or repaired ones):

* every field gets a tooltip (TU), the name a screen reader says; a meaningful tooltip the
  author wrote is kept;
* every widget gets its own Form element holding one object reference to it. A new Form
  element goes right after the label's text in the tree, so the tab order (pages are set to
  follow the structure, Tabs /S) reaches the field just after its label is read;
* a radio button's Form element also carries its choice ("Filing status: Single") as Alt;
* author Form elements that hold more than one widget, or text as well as a widget, are split
  so each holds one widget (PDF/UA-1 7.18.4); widgets tagged as something else are wrapped.

Nothing here touches a content stream, an appearance stream, a field value, a field flag or an
action, so pages look the same and the form fills in and calculates exactly as before.
"""

from __future__ import annotations

import contextlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pikepdf
from pikepdf import Array, Dictionary, Name, String

from a11y_engine.forms.fields import FieldRef, has_xfa, read_fields
from a11y_engine.forms.labels import Phrase, label_fields
from a11y_engine.forms.plan import FormField, FormPlan
from a11y_engine.structure.tree import Element, read_from, resolve

_INLINE = frozenset(
    {"Span", "Link", "Annot", "Quote", "Reference", "BibEntry", "Code", "Note", "Ruby", "Warichu",
     "Lbl", "Form", "Figure", "Formula"}
)  # fmt: skip
_GROUPING = frozenset({"Document", "Part", "Art", "Sect", "Div", "NonStruct", "Private"})
_TEXT_HOLDERS = frozenset(
    {"P", "H", "H1", "H2", "H3", "H4", "H5", "H6", "Caption", "TD", "TH", "LBody", "Lbl", "TOCI"}
)


@dataclass
class FormsReport:
    fields: int = 0
    widgets: int = 0
    changes: Counter[str] = field(default_factory=Counter)
    tree: bool = False  # the file has a tag tree, so Form elements could be added

    def as_dict(self) -> dict[str, Any]:
        return {
            "fields": self.fields,
            "widgets": self.widgets,
            "tagged": self.tree,
            "changes": dict(sorted(self.changes.items())),
        }


def overlay(plan: FormPlan, reviewed: FormPlan) -> None:
    """Carry the reviewer's names and checks over, matched by id and field name."""
    old = {(f.id, f.name): f for f in reviewed.fields}
    for f in plan.fields:
        r = old.get((f.id, f.name))
        if r is None:
            continue
        if r.source == "reviewer":
            f.label, f.source = r.label, "reviewer"
            f.flags = []
            f.needs_review = False
        f.required = r.required
        f.confirmed = r.confirmed


# ------------------------------------------------------------------------ apply


@dataclass
class _Tree:
    pdf: pikepdf.Pdf
    root: Dictionary
    rolemap: dict[str, str]
    parents: dict[int, Any]
    owner: dict[tuple[tuple[int, int], int], Element]
    holder: dict[tuple[int, int], Element]  # annotation -> element holding its OBJR
    after: Counter[tuple[tuple[int, int], int]] = field(default_factory=Counter)

    def std(self, obj: Any) -> str:
        s = str(obj.get("/S", ""))[1:] if isinstance(obj, Dictionary) else ""
        return resolve(s, self.rolemap) or s

    def next_key(self) -> int:
        nk = self.root.get("/ParentTreeNextKey")
        keys = [max(self.parents) + 1 if self.parents else 0]
        if nk is not None:
            with contextlib.suppress(TypeError, ValueError):
                keys.append(int(nk))
        return max(keys)


def _read_parents(root: Dictionary) -> dict[int, Any]:
    out: dict[int, Any] = {}

    def walk(node: Any, depth: int) -> None:
        if depth > 20 or not isinstance(node, Dictionary):
            return
        nums = node.get("/Nums")
        if isinstance(nums, Array):
            for i in range(0, len(nums) - 1, 2):
                try:
                    out[int(nums[i])] = nums[i + 1]
                except (TypeError, ValueError):
                    continue
        for kid in node.get("/Kids", []) or []:
            walk(kid, depth + 1)

    walk(root.get("/ParentTree"), 0)
    return out


def _write_parents(t: _Tree) -> None:
    nums = Array()
    for k in sorted(t.parents):
        nums.append(k)
        nums.append(t.parents[k])
    t.root.ParentTree = t.pdf.make_indirect(Dictionary(Nums=nums))
    t.root.ParentTreeNextKey = t.next_key()


def _kids(obj: Dictionary) -> Array:
    k = obj.get("/K")
    if isinstance(k, Array):
        return k
    arr = Array() if k is None else Array([k])
    obj.K = arr
    return arr


def _same(a: Any, b: Any) -> bool:
    return (
        isinstance(a, Dictionary)
        and isinstance(b, Dictionary)
        and a.is_indirect
        and b.is_indirect
        and a.objgen == b.objgen
    )


def _new_form(t: _Tree, parent: Dictionary, page: Any, widget: Any, alt: str) -> Dictionary:
    form = t.pdf.make_indirect(
        Dictionary(
            Type=Name.StructElem,
            S=Name.Form,
            P=parent,
            Pg=page,
            K=Array([Dictionary(Type=Name.OBJR, Obj=widget, Pg=page)]),
        )
    )
    if alt:
        form.Alt = String(alt)
    key = t.next_key()
    widget.StructParent = key
    t.parents[key] = form
    return form


def _container(t: _Tree) -> Dictionary:
    k = t.root.get("/K")
    first = k[0] if isinstance(k, Array) and len(k) else k
    if isinstance(first, Dictionary) and t.std(first) in _GROUPING:
        return first
    doc = t.pdf.make_indirect(
        Dictionary(Type=Name.StructElem, S=Name.Document, P=t.root, K=Array())
    )
    old = list(k) if isinstance(k, Array) else ([] if k is None else [k])
    for kid in old:
        if isinstance(kid, Dictionary):
            kid.P = doc
    doc.K = Array(old)
    t.root.K = Array([doc])
    return doc


def _anchor(
    t: _Tree, page_id: tuple[int, int], phrases: list[Phrase], marks: dict[int, Any]
) -> tuple[Dictionary, int] | None:
    """(element, position in its /K) right after the label's last tagged character."""
    best: tuple[int, int, int] | None = None  # (op, mcid) of the latest labelled character
    for p in phrases:
        for c in p.chars:
            m = marks.get(c.op)
            if m is None or m.mcid is None or m.artifact:
                continue
            if best is None or c.op > best[0]:
                best = (c.op, m.mcid, 0)
    if best is None:
        return None
    el = t.owner.get((page_id, best[1]))
    if el is None:
        return None
    obj = el.obj
    kids = _kids(obj)
    pos = None
    for i, k in enumerate(kids):
        mcid = None
        if isinstance(k, int):
            mcid = int(k)
        elif isinstance(k, Dictionary) and str(k.get("/Type", "")) == "/MCR" and "/MCID" in k:
            pg = k.get("/Pg")
            if "/Stm" in k or (isinstance(pg, Dictionary) and pg.objgen != page_id):
                continue
            mcid = int(k.MCID)
        if mcid == best[1]:
            pos = i
            break
    if pos is None:
        return None
    # inline and picture elements can't hold a field well: go up to the block around them
    for _ in range(8):
        if t.std(obj) not in _INLINE:
            break
        parent = obj.get("/P")
        if not isinstance(parent, Dictionary) or str(parent.get("/Type", "")) == "/StructTreeRoot":
            break
        pk = _kids(parent)
        pos = next((i for i, k in enumerate(pk) if _same(k, obj)), len(pk) - 1)
        obj = parent
    return obj, pos


def _fallback_anchor(
    t: _Tree,
    page_id: tuple[int, int],
    box: tuple[float, float, float, float],
    chars: list[Any],
    marks: dict[int, Any],
) -> tuple[Dictionary, int] | None:
    """No label: after the tagged text that comes just before the field in reading order."""
    top = box[3]
    before = [
        c
        for c in chars
        if c.text.strip()
        and (
            (c.y0 + c.y1) / 2 > top
            or (abs((c.y0 + c.y1) / 2 - (box[1] + box[3]) / 2) < 4 and c.x1 <= box[0] + 2)
        )
    ]
    # the nearest: the lowest line above the field (or the field's own line), rightmost on it
    if not before:
        return None
    lowest = min((c.y0 + c.y1) / 2 for c in before)
    line = [c for c in before if abs((c.y0 + c.y1) / 2 - lowest) < 3]
    pick = max(line, key=lambda c: c.x1)
    return _anchor(t, page_id, [Phrase(pick.text, (0, 0, 0, 0), 0.0, [pick])], marks)


def apply_forms(
    src: Path, dst: Path, reviewed: FormPlan | None = None
) -> tuple[FormPlan, FormsReport]:
    """Label, name and tag the form fields of `src`; write `dst`."""
    from a11y_engine.structure.retag import _page_infos  # the same reading the repair uses

    infos = _page_infos(src)
    pages = [i.content for i in infos]
    report = FormsReport()
    with pikepdf.open(src) as pdf:
        refs = read_fields(pdf, [p.origin for p in pages])
        chosen = label_fields(refs, pages)
        plan = FormPlan(xfa=has_xfa(pdf), fields=[r.info for r in refs if r.info])
        if reviewed is not None:
            overlay(plan, reviewed)
        report.fields = len(refs)
        report.widgets = sum(len(r.widgets) for r in refs)
        _write_names(refs, report)
        root = pdf.Root.get("/StructTreeRoot")
        if isinstance(root, Dictionary) and refs:
            report.tree = True
            tree = read_from(pdf)
            holder: dict[tuple[int, int], Element] = {}
            for el in tree.elements:
                for o in el.objrs:
                    if isinstance(o, Dictionary) and o.is_indirect:
                        holder.setdefault(o.objgen, el)
            t = _Tree(pdf, root, tree.rolemap, _read_parents(root), tree.owner, holder)
            page_ids = [p.obj.objgen for p in pdf.pages]
            order = sorted(
                ((r, i) for r in refs for i in range(len(r.widgets))),
                key=lambda ri: (
                    ri[0].widgets[ri[1]][0],
                    -round(ri[0].info.widgets[ri[1]].bbox[3]) if ri[0].info else 0,
                    ri[0].info.widgets[ri[1]].bbox[0] if ri[0].info else 0,
                ),
            )
            for r, i in order:
                _tag_widget(t, r, i, chosen, infos, page_ids, report)
            _fix_widgetless_forms(t, report)
            _write_parents(t)
        pdf.save(dst)
    return plan, report


def _write_names(refs: list[FieldRef], report: FormsReport) -> None:
    for r in refs:
        f = r.info
        assert f is not None
        name = f.spoken()
        if f.source == "author" and name == f.author_tu:
            report.changes["author names kept"] += 1
            continue
        if name == f.author_tu:
            continue
        r.field.TU = String(name)
        if f.source == "none":
            report.changes["placeholder names"] += 1
        elif f.author_tu:
            report.changes["names replaced"] += 1
        else:
            report.changes["names added"] += 1
        if f.required and not f.required_flag:
            report.changes["marked required in the name"] += 1


def _alt_for(f: FormField, i: int) -> str:
    if f.kind != "radio" or len(f.widgets) < 2:
        return ""
    opt = f.widgets[i].option
    if not opt:
        return ""
    q = f.group or (f.label if f.source != "none" else "")
    return f"{q}: {opt}" if q else opt


def _tag_widget(
    t: _Tree,
    r: FieldRef,
    i: int,
    chosen: dict[str, list[Phrase]],
    infos: list[Any],
    page_ids: list[tuple[int, int]],
    report: FormsReport,
) -> None:
    f = r.info
    assert f is not None
    pi, widget = r.widgets[i]
    page = t.pdf.pages[pi].obj
    alt = _alt_for(f, i)
    have = t.holder.get(widget.objgen)
    if have is not None:
        _fix_existing(t, have.obj, widget, page, alt, report)
        return
    info = infos[pi] if pi < len(infos) else None
    spot = None
    if info is not None:
        label = chosen.get(f.id, []) if f.source != "author" or f.id in chosen else []
        if label:
            spot = _anchor(t, page_ids[pi], label, info.marks)
        if spot is None:
            spot = _fallback_anchor(
                t, page_ids[pi], f.widgets[i].bbox, info.content.chars, info.marks
            )
    if spot is None:
        parent = _container(t)
        form = _new_form(t, parent, page, widget, alt)
        _kids(parent).append(form)
        report.changes["form tags added at the end"] += 1
    else:
        parent, pos = spot
        key = (parent.objgen, pos)
        n = t.after[key]
        t.after[key] += 1
        form = _new_form(t, parent, page, widget, alt)
        _kids(parent).insert(pos + 1 + n, form)
        report.changes["form tags added after their label"] += 1
    t.holder[widget.objgen] = Element(form, "Form", "Form", 0)
    if alt:
        report.changes["radio button choices described"] += 1


def _fix_widgetless_forms(t: _Tree, report: FormsReport) -> None:
    """Form elements without a widget: empty ones go, ones holding text become text."""
    seen: set[tuple[int, int]] = set()
    stack: list[Any] = [t.root]
    while stack:
        node = stack.pop()
        if not isinstance(node, Dictionary) or (node.is_indirect and node.objgen in seen):
            continue
        if node.is_indirect:
            seen.add(node.objgen)
        k = node.get("/K")
        kids = list(k) if isinstance(k, Array) else ([] if k is None else [k])
        keep: list[Any] = []
        changed = False
        for kid in kids:
            is_elem = isinstance(kid, Dictionary) and "/S" in kid
            split: list[Dictionary] = []
            if (
                isinstance(kid, Dictionary)
                and is_elem
                and t.std(kid) == "Form"
                and not _has_role(kid)
            ):
                inner = kid.get("/K")
                inner_kids = (
                    list(inner) if isinstance(inner, Array) else ([] if inner is None else [inner])
                )
                objrs = [
                    x
                    for x in inner_kids
                    if isinstance(x, Dictionary) and str(x.get("/Type", "")) == "/OBJR"
                ]
                # references to objects that are not annotations (LiveCycle's placeholders)
                stray = [x for x in objrs if not _is_annot(x.get("/Obj"))]
                if stray:
                    inner_kids = [x for x in inner_kids if not any(x is y for y in stray)]
                    objrs = [x for x in objrs if not any(x is y for y in stray)]
                    kid.K = Array(inner_kids)
                    report.changes["references to non-annotations taken out of form tags"] += len(
                        stray
                    )
                if len(objrs) > 1:
                    # widgets the field list does not reach (not on any page's list): one each
                    extra = objrs[1:]
                    kid.K = Array([x for x in inner_kids if not any(x is y for y in extra)])
                    for x in extra:
                        w = x.Obj
                        split.append(_new_form(t, node, x.get("/Pg", w.get("/P")), w, ""))
                        report.changes["form tags split to one widget each"] += 1
                    changed = True
                if not inner_kids:
                    changed = True
                    report.changes["empty form tags removed"] += 1
                    continue
                if not objrs:
                    kid.S = Name.Span if t.std(node) in _TEXT_HOLDERS else Name.P
                    report.changes["text kept out of form tags"] += 1
            keep.append(kid)
            keep.extend(split)
            if is_elem:
                stack.append(kid)
        if changed:
            node.K = Array(keep)


def _is_annot(obj: Any) -> bool:
    return isinstance(obj, Dictionary) and "/Subtype" in obj


def _has_role(obj: Dictionary) -> bool:
    a = obj.get("/A")
    for d in a if isinstance(a, Array) else [a]:
        if isinstance(d, Dictionary) and "/Role" in d:
            return True
    return False


def _fix_existing(
    t: _Tree, holder: Dictionary, widget: Any, page: Any, alt: str, report: FormsReport
) -> None:
    """A widget already in the tree: make sure a Form element holds it alone."""
    sp = widget.get("/StructParent")
    kids = _kids(holder)
    if t.std(holder) == "Form" and (len(kids) == 1 or _has_role(holder)):
        if alt and "/Alt" not in holder:
            holder.Alt = String(alt)
            report.changes["radio button choices described"] += 1
        try:
            known = t.parents.get(int(sp)) if sp is not None else None
        except (TypeError, ValueError):
            known = None
        if not _same(known, holder):
            key = t.next_key()
            widget.StructParent = key
            t.parents[key] = holder
            report.changes["form parent keys fixed"] += 1
        return
    # the OBJR moves into a Form element of its own, placed where it was
    pos = next(
        (
            n
            for n, k in enumerate(kids)
            if isinstance(k, Dictionary)
            and str(k.get("/Type", "")) == "/OBJR"
            and _same(k.get("/Obj"), widget)
        ),
        None,
    )
    if pos is None:
        return
    del kids[pos]
    if t.std(holder) == "Form":
        parent = holder.get("/P")
        if not isinstance(parent, Dictionary):
            return
        pk = _kids(parent)
        at = next((n for n, k in enumerate(pk) if _same(k, holder)), len(pk) - 1)
        n = t.after[(holder.objgen, -1)]
        t.after[(holder.objgen, -1)] += 1
        form = _new_form(t, parent, page, widget, alt)
        pk.insert(at + 1 + n, form)
        report.changes["form tags split to one widget each"] += 1
        left = [k for k in kids if isinstance(k, Dictionary) and str(k.get("/Type", "")) == "/OBJR"]
        if len(kids) == 0:
            # the old Form is empty now: the new ones take its place
            del pk[at]
        elif not left:
            # what is left is the label text the author put inside the Form element
            holder.S = Name.Span if t.std(parent) in _TEXT_HOLDERS else Name.P
            report.changes["text kept out of form tags"] += 1
    else:
        form = _new_form(t, holder, page, widget, alt)
        kids.insert(pos, form)
        report.changes["widgets wrapped in form tags"] += 1
    t.holder[widget.objgen] = Element(form, "Form", "Form", 0)
