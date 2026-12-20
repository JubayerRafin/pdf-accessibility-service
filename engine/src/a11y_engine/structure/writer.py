"""Write a structure plan into the PDF as tags.

The writer only adds marked-content operators (BDC/BMC ... EMC) around existing drawing
operators, and adds the structure tree, parent tree, link tags and bookmarks. It never
moves, removes or changes a drawing operator, so the page looks exactly the same; the
validate step proves that for every page.

Marked-content sequences are kept as tight as possible: around one painted path, one
image, or a run of text operators inside a single BT/ET text object. That keeps them from
straddling a text object, a path object or the original file's own marked content.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pikepdf
from pikepdf import Array, Dictionary, Name, Operator, String

from a11y_engine.structure.content import TEXT_OPS, read_ops
from a11y_engine.structure.layout import BULLETS
from a11y_engine.structure.plan import PLACEHOLDER_ALT, Block, StructurePlan

_HEADING = {i: Name(f"/H{i}") for i in range(1, 7)}
_PAGINATION = {"header": "/Header", "footer": "/Footer", "page_number": "/Footer"}


class WriteError(RuntimeError):
    pass


@dataclass
class WriteReport:
    pages: int = 0
    mcids: int = 0
    elements: dict[str, int] = field(default_factory=dict)
    artifacts: int = 0
    links_tagged: int = 0
    annots_tagged: int = 0
    bookmarks: int = 0
    links_needing_text: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "pages": self.pages,
            "marked_content_ids": self.mcids,
            "elements": self.elements,
            "artifact_sequences": self.artifacts,
            "links_tagged": self.links_tagged,
            "other_annotations_tagged": self.annots_tagged,
            "bookmarks": self.bookmarks,
            "links_needing_text": self.links_needing_text,
        }


class _Tree:
    def __init__(self, pdf: pikepdf.Pdf, report: WriteReport) -> None:
        self.pdf = pdf
        self.report = report
        self.root = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot, K=Array()))
        self.doc = self.elem(Name.Document, self.root, None)
        self.root.K = Array([self.doc])

    def elem(self, role: Name, parent: Any, page: Any, **extra: Any) -> Any:
        d = Dictionary(Type=Name.StructElem, S=role, P=parent, K=Array(), **extra)
        if page is not None:
            d.Pg = page
        obj = self.pdf.make_indirect(d)
        key = str(role)[1:]
        self.report.elements[key] = self.report.elements.get(key, 0) + 1
        return obj


def _seq_open(target: Any, mcid: int) -> pikepdf.ContentStreamInstruction:
    return pikepdf.ContentStreamInstruction([target, Dictionary(MCID=mcid)], Operator("BDC"))


def _artifact_open(kind: str | None) -> pikepdf.ContentStreamInstruction:
    if kind in _PAGINATION:
        props = Dictionary(Type=Name.Pagination, Subtype=Name(_PAGINATION[kind]))
        return pikepdf.ContentStreamInstruction([Name.Artifact, props], Operator("BDC"))
    if kind == "background":
        props = Dictionary(Type=Name.Background)
        return pikepdf.ContentStreamInstruction([Name.Artifact, props], Operator("BDC"))
    return pikepdf.ContentStreamInstruction([Name.Artifact], Operator("BMC"))


_EMC = pikepdf.ContentStreamInstruction([], Operator("EMC"))


def _layout_attr(b: Block, origin: tuple[float, float], rotate: int) -> Dictionary | None:
    if rotate:
        return None
    x0, y0, x1, y1 = b.bbox
    ox, oy = origin
    return Dictionary(
        O=Name.Layout,
        Placement=Name.Block,
        BBox=Array([x0 + ox, y0 + oy, x1 + ox, y1 + oy]),
    )


def write_tagged(src: Path, dst: Path, plan: StructurePlan, title: str = "") -> WriteReport:
    if not plan.supported:
        raise WriteError(plan.reason or "plan not supported")
    report = WriteReport()
    with pikepdf.open(src) as pdf:
        if "/StructTreeRoot" in pdf.Root:
            raise WriteError("file already has a structure tree")
        tree = _Tree(pdf, report)
        nums = Array()
        parent_key = 0
        headings: list[tuple[str, int, int]] = []  # text, level, page index
        for page, pp in zip(pdf.pages, plan.pages, strict=True):
            report.pages += 1
            raw, ops = read_ops(page)
            blocks = {b.id: b for b in pp.blocks}
            # who owns each counted operator: ("tag", block id) / ("label", block id) / artifact
            owner: dict[int, tuple[str, str]] = {}
            for b in pp.blocks:
                for op in b.ops:
                    if b.role == "artifact" or (b.role == "figure" and _decorative(b)):
                        owner[op] = ("artifact", b.artifact_kind or "decorative")
                    else:
                        owner[op] = ("label" if op in b.label_ops else "tag", b.id)

            # struct elements in reading order
            targets: dict[tuple[str, str], Any] = {}  # (kind, block id) -> element for MCIDs
            page_elems: dict[str, Any] = {}
            current_list: Any = None
            list_kind = ""
            for bid in pp.order:
                b = blocks[bid]
                if b.role == "list_item":
                    kind = "bullet" if b.text[:1] in BULLETS else "number"
                    if current_list is not None and kind != list_kind:
                        current_list = None  # a bulleted list next to a numbered one
                    list_kind = kind
                    if current_list is None:
                        current_list = tree.elem(Name.L, tree.doc, page.obj)
                        tree.doc.K.append(current_list)
                    li = tree.elem(Name.LI, current_list, page.obj)
                    current_list.K.append(li)
                    if b.label_ops:
                        lbl = tree.elem(Name.Lbl, li, page.obj)
                        li.K.append(lbl)
                        targets[("label", bid)] = lbl
                    body = tree.elem(Name.LBody, li, page.obj)
                    li.K.append(body)
                    targets[("tag", bid)] = body
                    page_elems[bid] = body
                    continue
                current_list = None
                if b.role == "figure" and _decorative(b):
                    continue
                if b.role == "heading":
                    role = _HEADING[b.level or 1]
                    headings.append((b.text, b.level or 1, pp.index))
                elif b.role == "figure":
                    role = Name.Figure
                else:
                    role = Name.P
                extra: dict[str, Any] = {}
                if b.role == "figure":
                    extra["Alt"] = String(b.alt.strip() or PLACEHOLDER_ALT)
                    attr = _layout_attr(b, pp.origin, pp.rotate)
                    if attr is not None:
                        extra["A"] = attr
                el = tree.elem(role, tree.doc, page.obj, **extra)
                tree.doc.K.append(el)
                targets[("tag", bid)] = el
                page_elems[bid] = el

            mcid_owner: list[Any] = []
            new_ops = _rewrite(raw, ops, owner, targets, mcid_owner, page.obj, report)
            page.obj.Contents = pdf.make_stream(pikepdf.unparse_content_stream(new_ops))
            page.obj.StructParents = parent_key
            nums.append(parent_key)
            nums.append(Array(mcid_owner))
            parent_key += 1
            report.mcids += len(mcid_owner)

            parent_key = _tag_annotations(pdf, tree, page, pp, page_elems, nums, parent_key, report)

        tree.root.ParentTree = pdf.make_indirect(Dictionary(Nums=nums))
        tree.root.ParentTreeNextKey = parent_key
        pdf.Root.StructTreeRoot = tree.root
        mark = pdf.Root.get("/MarkInfo")
        if mark is None:
            pdf.Root.MarkInfo = Dictionary(Marked=True)
        else:
            mark.Marked = True
            if "/Suspects" in mark:
                del mark["/Suspects"]
        report.bookmarks = _bookmarks(pdf, headings)
        pdf.save(dst)
    return report


def _decorative(b: Block) -> bool:
    return "decorative" in b.flags


def _rewrite(
    raw: list[Any],
    ops: list[Any],
    owner: dict[int, tuple[str, str]],
    targets: dict[tuple[str, str], Any],
    mcid_owner: list[Any],
    page: Any,
    report: WriteReport,
) -> list[Any]:
    by_pos = {o.position: o for o in ops}
    path_starts = {o.path_start: o for o in ops if o.path_start is not None}
    out: list[Any] = []
    open_key: tuple[str, str] | None = None  # current text run: owner key
    open_text = False
    last_text_key: tuple[str, str] | None = None

    def new_mcid(key: tuple[str, str]) -> int:
        el = targets[key]
        mcid = len(mcid_owner)
        mcid_owner.append(el)
        el.K.append(mcid)
        return mcid

    def open_for(key: tuple[str, str]) -> Any:
        if key[0] == "artifact":
            report.artifacts += 1
            return _artifact_open(key[1])
        return _seq_open(targets[key].S, new_mcid(key))

    def close() -> None:
        nonlocal open_text, open_key
        if open_text:
            out.append(_EMC)
            open_text = False
            open_key = None

    for pos, item in enumerate(raw):
        name = (
            "INLINE IMAGE"
            if isinstance(item, pikepdf.ContentStreamInlineImage)
            else str(item.operator)
        )
        if name in ("BT", "ET", "BMC", "BDC", "EMC"):
            close()
            if name in ("BT", "ET"):
                last_text_key = None
            out.append(item)
            continue
        if pos in path_starts:
            op = path_starts[pos]
            if not op.in_artifact:
                close()
                out.append(open_for(_key(owner, op.index, "layout")))
            out.append(item)
            continue
        info = by_pos.get(pos)
        if info is None:
            out.append(item)
            continue
        if info.in_artifact:
            close()
            out.append(item)
            continue
        if name in TEXT_OPS:
            key = owner.get(info.index)
            if key is None:
                # whitespace or empty text: keep it with the run it sits in
                key = open_key or last_text_key or ("artifact", "empty")
            if key[0] != "artifact" and key not in targets:
                key = ("artifact", "empty")
            if open_text and key != open_key:
                close()
            if not open_text:
                out.append(open_for(key))
                open_text = True
                open_key = key
            out.append(item)
            last_text_key = key
            if not info.in_text_object:
                close()
            continue
        # a painted path (its start was handled above), shading, image or XObject
        close()
        if info.kind == "path" and info.path_start is not None:
            out.append(item)
            out.append(_EMC)
            continue
        key = _key(
            owner, info.index, "layout" if info.kind in ("path", "shading") else "decorative"
        )
        out.append(open_for(key))
        out.append(item)
        out.append(_EMC)
    close()
    return out


def _key(owner: dict[int, tuple[str, str]], index: int, default: str) -> tuple[str, str]:
    key = owner.get(index)
    if key is None:
        return ("artifact", default)
    return key


def _rect_overlap(a: list[float], b: tuple[float, float, float, float]) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return max(w, 0) * max(h, 0)


def _tag_annotations(
    pdf: pikepdf.Pdf,
    tree: _Tree,
    page: pikepdf.Page,
    pp: Any,
    page_elems: dict[str, Any],
    nums: Array,
    key: int,
    report: WriteReport,
) -> int:
    annots = page.obj.get("/Annots")
    if annots is None:
        return key
    blocks = {b.id: b for b in pp.blocks}
    ox, oy = pp.origin
    for annot in annots:
        if not isinstance(annot, Dictionary):
            continue
        sub = str(annot.get("/Subtype", ""))
        flags = int(annot.get("/F", 0) or 0)
        if sub in ("/Widget", "/Popup", "/PrinterMark") or flags & 2:
            continue
        rect = [float(v) for v in annot.get("/Rect", [0, 0, 0, 0])]
        rect = [
            min(rect[0], rect[2]) - ox,
            min(rect[1], rect[3]) - oy,
            max(rect[0], rect[2]) - ox,
            max(rect[1], rect[3]) - oy,
        ]
        if rect[2] - rect[0] <= 0 or rect[3] - rect[1] <= 0:
            continue
        best = None
        if not pp.rotate:
            scored = [(_rect_overlap(rect, blocks[bid].bbox), bid) for bid in page_elems]
            scored = [s for s in scored if s[0] > 0]
            if scored:
                best = max(scored)[1]
        parent = page_elems[best] if best else tree.doc
        role = Name.Link if sub == "/Link" else Name.Annot
        el = tree.elem(role, parent, page.obj)
        el.K.append(Dictionary(Type=Name.OBJR, Obj=annot, Pg=page.obj))
        parent.K.append(el)
        annot.StructParent = key
        nums.append(key)
        nums.append(el)
        key += 1
        if sub == "/Link":
            report.links_tagged += 1
            if not str(annot.get("/Contents", "")).strip():
                annot.Contents = String(_link_text(annot, pp, rect, best, blocks))
                if best is None:
                    report.links_needing_text.append(f"page {pp.index + 1}")
        else:
            report.annots_tagged += 1
    return key


def _link_text(
    annot: Dictionary, pp: Any, rect: list[float], best: str | None, blocks: dict[str, Block]
) -> str:
    action = annot.get("/A")
    uri = ""
    if isinstance(action, Dictionary) and str(action.get("/S", "")) == "/URI":
        uri = str(action.get("/URI", ""))
    if uri.startswith("mailto:"):
        return f"Email {uri[7:]}"
    if uri:
        host = uri.split("//", 1)[-1].split("/", 1)[0]
        return f"Link to {host}" if host else "Link"
    return f"Link on page {pp.index + 1}"


def _bookmarks(pdf: pikepdf.Pdf, headings: list[tuple[str, int, int]]) -> int:
    if len(headings) < 2 or len(pdf.pages) < 2:
        return 0
    with pdf.open_outline() as outline:
        if outline.root:
            return 0
        stack: list[tuple[int, Any]] = []
        n = 0
        for text, level, page_index in headings:
            item = pikepdf.OutlineItem(text[:120], page_index)
            while stack and stack[-1][0] >= level:
                stack.pop()
            if stack:
                stack[-1][1].children.append(item)
            else:
                outline.root.append(item)
            stack.append((level, item))
            n += 1
    return n
