"""Repair the tags of a file that already has them, or rebuild them when too little is tagged.

Most tagged files that clients send are tagged *partly*: Word, InDesign and LaTeX exports
leave page decorations and stray text outside the tree, leave links out of it, invent
custom types without mapping them, and leave pictures without a description. Acrobat's
"Autotag" answer is to throw the author's tree away and tag again, which also throws away
their table structure and their alt text. This module keeps the author's work and fixes
what is missing (see docs/decisions/0010-repair-existing-tags.md):

- assess: read the tree and the pages, and choose a route per file:
  * repair  the tree covers most of the text: fix it in place;
  * rebuild the tree is missing, empty, broken, or covers under half of the text, and the
            file has no tables: remove the old marks and tag from scratch, carrying over
            the author's figure descriptions;
- repair: each fix is small and mechanical, and every change a person should look at is
  recorded as a review item:
  * content outside the tree: page decorations, running headers and footers become
    artifacts; real text becomes a paragraph placed next to its neighbour in the tree;
    a sizeable untagged picture becomes a figure that needs a description;
  * marked content the tree lost track of is attached again;
  * links and other annotations join the tree, and get a text description;
  * custom types without a standard meaning get one (from their name, or from what
    they contain), and remapped standard types are restored;
  * figures and formulas without a description get a placeholder that blocks approval;
  * heading levels that skip are closed up; notes get an ID; layer configurations a name.

Only marked-content operators are added around existing drawing operators; nothing is
moved, removed or changed on the page, and the validate stage proves it.
"""

from __future__ import annotations

import contextlib
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import pikepdf
from pikepdf import Array, Dictionary, Name, Operator, String
from pydantic import BaseModel, Field

from a11y_engine.structure import repair_rules
from a11y_engine.structure.content import TEXT_OPS, PageContent, read_ops, read_pages
from a11y_engine.structure.plan import PLACEHOLDER_ALT, StructurePlan
from a11y_engine.structure.tag_headings import TextElem, find_headings, underline_rules
from a11y_engine.structure.tree import (
    HEADINGS,
    STANDARD_TYPES,
    TABLE_TYPES,
    Element,
    TagTree,
    norm_type,
    read_from,
    resolve,
)

Route = Literal["repair", "rebuild"]
ItemKind = Literal[
    "figure_alt", "new_paragraph", "new_figure", "role_guess", "heading_level", "drawing",
    "unreadable_page", "form_fields", "structure_fix", "new_heading",
]  # fmt: skip

REBUILD_COVERAGE = 0.5  # rebuild when the tree holds less than half of the visible text
MARGIN = 0.07  # top and bottom share of a page where running headers and footers sit
FIGURE_MIN_SHARE = 0.03  # an untagged picture this big (share of the page) becomes a figure
FIGURE_MIN_SIDE = 36.0  # points
DRAWING_FLAG_SHARE = 0.15  # untagged drawings this big get a review note

# Author structure the engine can't recreate: a file holding any of it is never rebuilt.
KEEP_ON_REBUILD = ("Note", "Formula", "TOC", "TOCI", "Form", "Index", "BibEntry")
_GROUPING = frozenset(
    {"Document", "Part", "Art", "Sect", "Div", "BlockQuote", "NonStruct", "Private", "Index", "TOC"}
)
_PAGE_NUM = re.compile(r"^(page\s*)?\d{1,4}(\s*(of|/)\s*\d{1,4})?$|^-\s*\d{1,4}\s*-$", re.I)

# Custom type names (lower case, letters and digits only) and what they mean. Matched on the
# whole name first, then on name parts (see guess_role).
_EXACT = {
    "title": "H1", "documenttitle": "H1", "subtitle": "P",
    "footnote": "Note", "endnote": "Note", "fenote": "Note", "footnotes": "Div",
    "textbox": "Div", "aside": "Div", "sidebar": "Div", "box": "Div", "frame": "Div",
    "article": "Art", "story": "Sect", "section": "Sect", "chapter": "Sect",
    "chart": "Figure", "diagram": "Figure", "inlineshape": "Figure", "shape": "Figure",
    "picture": "Figure", "image": "Figure", "graphic": "Figure", "photo": "Figure",
    "list": "L", "listitem": "LI", "label": "Lbl", "listlabel": "Lbl", "listbody": "LBody",
    "caption": "Caption", "figurecaption": "Caption", "legend": "Caption",
    "quote": "Quote", "blockquote": "BlockQuote", "code": "Code",
    "formula": "Formula", "equation": "Formula", "math": "Formula",
    "toc": "TOC", "tocentry": "TOCI", "toci": "TOCI", "bibentry": "BibEntry",
    "reference": "Reference", "link": "Link", "annotation": "Annot", "artifact": "NonStruct",
    "sub": "Span", "sup": "Span", "em": "Span", "strong": "Span", "emphasis": "Span",
    "normal": "P", "para": "P", "paragraph": "P", "body": "P", "bodytext": "P", "text": "P",
    "table": "Table", "row": "TR", "cell": "TD", "headercell": "TH",
}  # fmt: skip
_INLINE_STD = frozenset(
    {"Span", "Link", "Annot", "Quote", "Reference", "BibEntry", "Code", "Note", "Ruby", "RB",
     "RT", "RP", "Warichu", "WT", "WP", "Lbl"}
)  # fmt: skip
_TEXT_HOLDERS = frozenset({"P", "H", *HEADINGS, "Caption", "TD", "TH", "LBody", "Lbl", "TOCI"})


def guess_role(name: str, has_child_elements: bool, parent_std: str) -> tuple[str, bool]:
    """A standard type for a custom one, and whether the guess needs a person's check."""
    n = norm_type(name)
    if n in _EXACT:
        return _EXACT[n], n in ("title", "chart", "diagram", "inlineshape", "shape", "artifact")
    m = re.fullmatch(r"(?:h|heading|head|level|titre|ueberschrift)(\d)", n)
    if m and 1 <= int(m.group(1)) <= 6:
        return f"H{m.group(1)}", False
    if n.endswith("span") or n in ("char", "charstyle", "characterstyle", "run"):
        return "Span", False
    if "caption" in n or "legend" in n:
        return "Caption", False
    if "footnote" in n or "endnote" in n:
        return "Note", False
    if "head" in n or "title" in n:
        # Style names like CROSSHEAD or SECTION_HEADING: a heading of unknown level.
        # Kept as a paragraph so no level is invented; the reviewer decides.
        return ("Div", True) if has_child_elements else ("P", True)
    if has_child_elements:
        return "Div", True
    if parent_std in _TEXT_HOLDERS or parent_std in _INLINE_STD:
        return "Span", True
    return "P", True


# ------------------------------------------------------------------------- data


class RepairItem(BaseModel):
    """Something the engine changed that a person should look at."""

    id: str
    kind: ItemKind
    page: int | None = None  # 0-based
    text: str = ""  # short snippet or description of the change
    bbox: tuple[float, float, float, float] | None = None
    alt: str = ""
    alt_source: Literal["", "author", "reviewer", "placeholder", "claude"] = ""
    alt_note: str = ""  # what the AI draft says the reviewer should check
    confirmed: bool = False
    undone: bool = False  # new_heading: the reviewer kept the author's paragraph

    def open(self) -> str | None:
        where = f"page {self.page + 1}: " if self.page is not None else ""
        if self.kind in ("figure_alt", "new_figure") and (
            self.alt_source == "placeholder" or not self.alt.strip()
        ):
            note = f" ({self.alt_note})" if self.alt_note else ""
            return f"{where}picture {self.id} has no description{note}"
        if self.confirmed:
            return None
        if self.kind in ("figure_alt", "new_figure") and self.alt_source == "claude":
            note = f" ({self.alt_note})" if self.alt_note else ""
            return f"{where}picture {self.id} has an AI-drafted description to check{note}"
        msgs = {
            "new_paragraph": "text that had no tag is now a paragraph; check where it is read",
            "role_guess": "a custom tag type got a standard meaning by guess",
            "heading_level": "a heading level was changed so no level is skipped",
            "drawing": "a large drawing had no tag and is now decoration; check it is not a chart",
            "unreadable_page": "this page could not be read in full; check its tags by hand",
            "form_fields": "form fields are named and tagged in the forms step",
            "structure_fix": "the author's table or list was completed; check it reads right",
            "new_heading": "a paragraph that looks like a heading is now one; check it is",
            "new_figure": "a picture had no tag and is now a figure",
            "figure_alt": "",
        }
        msg = msgs[self.kind]
        return f"{where}{self.id}: {msg} ({self.text[:60]})" if msg else None


class RepairPlan(BaseModel):
    """What the repair did, and what a person still has to check. Stored as repair.json."""

    version: int = 1
    route: Route = "repair"
    reason: str = ""
    coverage: float | None = None  # share of visible text the author's tree held
    changes: dict[str, int] = Field(default_factory=dict)
    kept: dict[str, int] = Field(default_factory=dict)  # author structure kept, by type
    # author elements taken out on purpose (blank paragraphs, picture pieces joined), by type
    removed: dict[str, int] = Field(default_factory=dict)
    items: list[RepairItem] = Field(default_factory=list)
    reviewed_alts: dict[str, str] = Field(default_factory=dict)  # item id -> reviewer's text
    # item id -> AI draft and its note, used until a reviewer saves their own text (ADR 14)
    drafted_alts: dict[str, str] = Field(default_factory=dict)
    drafted_notes: dict[str, str] = Field(default_factory=dict)
    # new_heading items the reviewer turned back into the author's paragraphs
    kept_as_text: list[str] = Field(default_factory=list)

    def apply_alt(self, item: RepairItem) -> str:
        """The text for a figure item: the reviewer's, else the AI draft, else a placeholder."""
        reviewed = self.reviewed_alts.get(item.id, "").strip()
        drafted = self.drafted_alts.get(item.id, "").strip()
        item.alt_note = "" if reviewed else self.drafted_notes.get(item.id, "")
        if reviewed:
            item.alt, item.alt_source = reviewed, "reviewer"
        elif drafted:
            item.alt, item.alt_source = drafted, "claude"
        return item.alt

    def open_items(self) -> list[str]:
        return [m for i in self.items if (m := i.open()) is not None]


@dataclass
class Assessment:
    route: Route
    reason: str
    coverage: float | None
    tables: int
    forms: bool
    figure_alts: list[tuple[int, tuple[float, float, float, float], str]] = field(
        default_factory=list
    )  # page index, bbox, author's description (carried into a rebuild)


# ---------------------------------------------------------------- page reading


@dataclass
class _OpMark:
    mcid: int | None  # innermost MCID around the operator
    artifact: bool
    tag: str = ""  # the marked-content tag of that MCID ("P", "Span", "Figure"...)


def _marks_by_position(raw: list[Any]) -> dict[int, _OpMark]:
    out: dict[int, _OpMark] = {}
    stack: list[tuple[str, int | None, str]] = []
    for pos, item in enumerate(raw):
        if isinstance(item, pikepdf.ContentStreamInlineImage):
            op = "INLINE IMAGE"
        else:
            op = str(item.operator)
        if op in ("BMC", "BDC"):
            tag = str(item.operands[0]) if item.operands else ""
            mcid = None
            if op == "BDC" and len(item.operands) > 1:
                props = item.operands[1]
                if isinstance(props, Dictionary) and "/MCID" in props:
                    try:
                        mcid = int(props.MCID)
                    except (TypeError, ValueError):
                        mcid = None
            kind = "artifact" if tag == "/Artifact" else "other"
            stack.append((kind, mcid, tag[1:]))
            continue
        if op == "EMC":
            if stack:
                stack.pop()
            continue
        inner = next(((m, t) for _, m, t in reversed(stack) if m is not None), (None, ""))
        out[pos] = _OpMark(inner[0], any(k == "artifact" for k, _, _ in stack), inner[1])
    return out


def _form(page: pikepdf.Page, name: Any) -> Any:
    try:
        xo = page.obj.Resources.XObject[str(name)]
    except Exception:
        return None
    return xo if isinstance(xo, pikepdf.Stream) and xo.is_indirect else None


def _form_marks(page: pikepdf.Page, name: Any) -> str:
    """How a form XObject is marked inside: "tagged" (it has MCIDs: tagged through MCRs,
    leave it alone), "artifact" (it marks its own decoration), or "none"."""
    try:
        xo = page.obj.Resources.XObject[str(name)]
        data = xo.read_bytes() if str(xo.get("/Subtype")) == "/Form" else b""
    except Exception:
        return "tagged"  # can't read it: don't touch it
    if b"/MCID" in data:
        return "tagged"
    if b"/Artifact" in data:
        return "artifact"
    return "none"


@dataclass
class _PageInfo:
    content: PageContent
    marks: dict[int, _OpMark]  # by counted op index
    reliable: bool  # pdfminer and pikepdf agree on the operators


def _page_infos(path: Path) -> list[_PageInfo]:
    out: list[_PageInfo] = []
    for pc in read_pages(path):
        by_pos = _marks_by_position(pc.raw_ops) if pc.raw_ops else {}
        marks = {o.index: by_pos.get(o.position, _OpMark(None, o.in_artifact)) for o in pc.ops}
        reliable = not pc.reason.startswith(("operator count", "parse", "interpret"))
        out.append(_PageInfo(pc, marks, reliable))
    return out


# ------------------------------------------------------------------- assessment


def has_form_fields(pdf: pikepdf.Pdf) -> bool:
    """Real form fields: an AcroForm that lists fields, or widget annotations on a page.

    InDesign and others often write an empty AcroForm; that is not a form.
    """
    form = pdf.Root.get("/AcroForm")
    if isinstance(form, Dictionary):
        fields = form.get("/Fields")
        if isinstance(fields, Array) and len(fields) > 0:
            return True
    for page in pdf.pages:
        for annot in page.obj.get("/Annots", []) or []:
            if isinstance(annot, Dictionary) and str(annot.get("/Subtype", "")) == "/Widget":
                return True
    return False


def _visible(text: str) -> bool:
    return bool(text.strip())


def assess(path: Path) -> Assessment:
    """Choose repair or rebuild for a file that has tags (a tree, or marks without one)."""
    with pikepdf.open(path) as pdf:
        tree = read_from(pdf)
        page_ids = [p.obj.objgen for p in pdf.pages]
        forms = has_form_fields(pdf)
        tables = tree.count("Table")
        infos = _page_infos(path)
        owned = loose = 0
        for pi, info in zip(page_ids, infos, strict=False):
            if not info.reliable:
                continue
            for ch in info.content.chars:
                if not _visible(ch.text):
                    continue
                mark = info.marks.get(ch.op)
                if mark is None or mark.artifact:
                    continue
                if mark.mcid is not None and (pi, mark.mcid) in tree.owner:
                    owned += 1
                else:
                    loose += 1
        coverage = owned / (owned + loose) if owned + loose else None
        alts = _figure_boxes(tree, page_ids, infos)

    keep_reason = ""
    special = tree.count(*KEEP_ON_REBUILD)
    if tables:
        keep_reason = f"it has {tables} table(s), which are kept"
    elif special:
        keep_reason = f"it has {special} note, formula or contents element(s), which are kept"
    rebuild_reason = ""
    if not tree.has_root:
        rebuild_reason = "the file has tag marks but no structure tree"
    elif not tree.elements:
        rebuild_reason = "the structure tree is empty"
    elif "loop in the structure tree" in tree.problems:
        rebuild_reason = "the structure tree loops back on itself"
    elif coverage is not None and coverage < REBUILD_COVERAGE:
        rebuild_reason = f"the tags hold only {round(coverage * 100)}% of the text"
    if rebuild_reason and not keep_reason:
        return Assessment("rebuild", rebuild_reason, coverage, tables, forms, alts)
    reason = "the tags hold most of the text"
    if rebuild_reason:
        reason = f"{rebuild_reason}, but {keep_reason}; repaired instead of rebuilt"
    elif coverage is not None:
        reason = f"the tags hold {round(coverage * 100)}% of the text"
    return Assessment("repair", reason, coverage, tables, forms, alts)


def _union(boxes: list[tuple[float, float, float, float]]) -> tuple[float, float, float, float]:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def _op_boxes(info: _PageInfo) -> dict[int, list[tuple[float, float, float, float]]]:
    out: dict[int, list[tuple[float, float, float, float]]] = {}
    for ch in info.content.chars:
        out.setdefault(ch.op, []).append((ch.x0, ch.y0, ch.x1, ch.y1))
    for v in info.content.visuals:
        out.setdefault(v.op, []).append(v.bbox)
    for p in info.content.paths:
        out.setdefault(p.op, []).append(p.bbox)
    return out


def _figure_boxes(
    tree: TagTree, page_ids: list[tuple[int, int]], infos: list[_PageInfo]
) -> list[tuple[int, tuple[float, float, float, float], str]]:
    """Where each described figure sits, so a rebuild can give its description back."""
    out: list[tuple[int, tuple[float, float, float, float], str]] = []
    index = {pid: i for i, pid in enumerate(page_ids)}
    boxes_by_page: dict[int, dict[int, list[tuple[float, float, float, float]]]] = {}
    for el in tree.elements:
        alt = (el.alt or el.actual_text).strip()
        if el.std != "Figure" or not alt:
            continue
        found: dict[int, list[tuple[float, float, float, float]]] = {}
        for ref in el.mcrs:
            pidx = index.get(ref.page)
            if pidx is None or pidx >= len(infos) or not infos[pidx].reliable:
                continue
            info = infos[pidx]
            if pidx not in boxes_by_page:
                boxes_by_page[pidx] = _op_boxes(info)
            for op, mark in info.marks.items():
                if mark.mcid == ref.mcid:
                    found.setdefault(pidx, []).extend(boxes_by_page[pidx].get(op, []))
        for pidx, boxes in found.items():
            if boxes:
                out.append((pidx, _union(boxes), alt))
    return out


def _iou(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    inter = max(w, 0) * max(h, 0)
    area = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / area if area > 0 else 0.0


def carry_alts(plan: StructurePlan, assessment: Assessment) -> int:
    """Give the author's figure descriptions to the matching figures of a rebuilt plan."""
    n = 0
    for page in plan.pages:
        for b in page.blocks:
            if b.role != "figure":
                continue
            best = max(
                (
                    (_iou(b.bbox, box), alt)
                    for p, box, alt in assessment.figure_alts
                    if p == page.index
                ),
                default=(0.0, ""),
            )
            if best[0] >= 0.5:
                b.alt, b.alt_source, b.needs_review = best[1], "author", False
                b.flags = [f for f in b.flags if f != "decorative"]
                n += 1
    return n


# ---------------------------------------------------------------------- strip


def strip_tags(src: Path, dst: Path) -> int:
    """Remove the old tree and its marks so the file can be tagged from scratch.

    Marked content with an MCID loses the MCID; a mark that carries nothing else is removed
    with its EMC. Marks that carry other properties (ActualText, Lang, Alt, E) keep them.
    Artifacts and optional-content marks stay as they are. Returns the marks removed.
    """
    removed = 0
    with pikepdf.open(src) as pdf:
        for page in pdf.pages:
            raw = list(pikepdf.parse_content_stream(page))
            out: list[Any] = []
            drop: list[bool] = []  # per open mark: was its BDC removed?
            changed = False
            for item in raw:
                if isinstance(item, pikepdf.ContentStreamInlineImage):
                    out.append(item)
                    continue
                op = str(item.operator)
                if op in ("BMC", "BDC"):
                    props = item.operands[1] if op == "BDC" and len(item.operands) > 1 else None
                    tag = str(item.operands[0]) if item.operands else ""
                    if isinstance(props, Dictionary) and "/MCID" in props and tag != "/Artifact":
                        rest = {k: v for k, v in props.items() if k != "/MCID"}
                        changed = True
                        removed += 1
                        if rest:
                            out.append(
                                pikepdf.ContentStreamInstruction(
                                    [Name.Span, Dictionary(rest)], Operator("BDC")
                                )
                            )
                            drop.append(False)
                        else:
                            drop.append(True)
                        continue
                    drop.append(False)
                    out.append(item)
                    continue
                if op == "EMC":
                    if drop and drop.pop():
                        continue
                    out.append(item)
                    continue
                out.append(item)
            if changed:
                page.obj.Contents = pdf.make_stream(pikepdf.unparse_content_stream(out))
            if "/StructParents" in page.obj:
                del page.obj["/StructParents"]
            for annot in page.obj.get("/Annots", []) or []:
                if isinstance(annot, Dictionary) and "/StructParent" in annot:
                    del annot["/StructParent"]
        if "/StructTreeRoot" in pdf.Root:
            del pdf.Root["/StructTreeRoot"]
        pdf.save(dst)
    return removed


# --------------------------------------------------------------------- repair


class _ParentTree:
    """The parent tree as a flat dict; written back as one /Nums array."""

    def __init__(self, root: Dictionary) -> None:
        self.root = root
        self.map: dict[int, Any] = {}
        pt = root.get("/ParentTree")
        if isinstance(pt, Dictionary):
            self._read(pt, 0)

    def _read(self, node: Dictionary, depth: int) -> None:
        if depth > 20:
            return
        nums = node.get("/Nums")
        if isinstance(nums, Array):
            for i in range(0, len(nums) - 1, 2):
                try:
                    self.map[int(nums[i])] = nums[i + 1]
                except (TypeError, ValueError):
                    continue
        for kid in node.get("/Kids", []) or []:
            if isinstance(kid, Dictionary):
                self._read(kid, depth + 1)

    def next_key(self) -> int:
        nk = self.root.get("/ParentTreeNextKey")
        candidates = [max(self.map) + 1 if self.map else 0]
        if nk is not None:
            with contextlib.suppress(TypeError, ValueError):
                candidates.append(int(nk))
        return max(candidates)

    def write(self, pdf: pikepdf.Pdf) -> None:
        nums = Array()
        for k in sorted(self.map):
            nums.append(k)
            nums.append(self.map[k])
        self.root.ParentTree = pdf.make_indirect(Dictionary(Nums=nums))
        self.root.ParentTreeNextKey = self.next_key()


def _kids(obj: Dictionary) -> Array:
    """The element's /K as an array (converting a single kid in place)."""
    k = obj.get("/K")
    if isinstance(k, Array):
        return k
    arr = Array() if k is None else Array([k])
    obj.K = arr
    return arr


@dataclass
class _Ctx:
    pdf: pikepdf.Pdf
    tree: TagTree
    root: Dictionary
    parents: _ParentTree
    plan: RepairPlan
    changes: Counter[str] = field(default_factory=Counter)
    rolemap_add: dict[str, str] = field(default_factory=dict)
    op_owner: dict[int, dict[int, Dictionary]] = field(default_factory=dict)  # page -> op -> el
    form_owner: dict[tuple[int, int], Dictionary] = field(default_factory=dict)  # form -> el
    forms_done: set[tuple[int, int]] = field(default_factory=set)
    item_elems: dict[str, Dictionary] = field(default_factory=dict)  # figure item -> element
    removed: set[tuple[int, int]] = field(default_factory=set)  # elements taken out of the tree
    removed_types: Counter[str] = field(default_factory=Counter)
    n_items: int = 0
    in_tree: set[tuple[int, int]] = field(default_factory=set)  # elements reachable from root
    new_heads: dict[tuple[int, int], RepairItem] = field(default_factory=dict)  # element -> item

    def item(self, kind: ItemKind, **kw: Any) -> RepairItem:
        self.n_items += 1
        it = RepairItem(id=f"r{self.n_items}", kind=kind, **kw)
        self.plan.items.append(it)
        return it


def _std_of(ctx: _Ctx, obj: Any) -> str:
    s = str(obj.get("/S", ""))[1:] if isinstance(obj, Dictionary) else ""
    return ctx.rolemap_add.get(s) or resolve(s, ctx.tree.rolemap) or s


def _new_elem(ctx: _Ctx, role: str, parent: Any, page: Any, **extra: Any) -> Dictionary:
    d = Dictionary(Type=Name.StructElem, S=Name("/" + role), P=parent, K=Array(), **extra)
    if page is not None:
        d.Pg = page
    d = ctx.pdf.make_indirect(d)
    ctx.in_tree.add(d.objgen)
    return d


def _container(ctx: _Ctx) -> Dictionary:
    """The top element new content goes into when nothing nearby can anchor it."""
    k = ctx.root.get("/K")
    first = k[0] if isinstance(k, Array) and len(k) else k
    if isinstance(first, Dictionary) and _std_of(ctx, first) in _GROUPING:
        return first
    doc = _new_elem(ctx, "Document", ctx.root, None)
    old = list(k) if isinstance(k, Array) else ([] if k is None else [k])
    for kid in old:
        if isinstance(kid, Dictionary):
            kid.P = doc
    doc.K = Array(old)
    ctx.root.K = Array([doc])
    ctx.changes["document element added"] += 1
    return doc


def _block_anchor(ctx: _Ctx, el: Dictionary) -> tuple[Dictionary, Dictionary]:
    """(parent, sibling): the block-level element around `el` that new text can follow."""
    cur = el
    outer_table: Dictionary | None = None
    outer_list: Dictionary | None = None
    for _ in range(64):
        parent = cur.get("/P")
        std = _std_of(ctx, cur)
        if std in TABLE_TYPES and std == "Table":
            outer_table = cur
        if std == "L":
            outer_list = cur
        if not isinstance(parent, Dictionary) or str(parent.get("/Type", "")) == "/StructTreeRoot":
            break
        if _std_of(ctx, parent) in _GROUPING and std not in TABLE_TYPES - {"Table"}:
            break
        cur = parent
    target = outer_table or outer_list or cur
    parent = target.get("/P")
    if not isinstance(parent, Dictionary) or str(parent.get("/Type", "")) == "/StructTreeRoot":
        return _container(ctx), target
    return parent, target


def _insert_after(parent: Dictionary, sibling: Dictionary | None, new: Dictionary) -> None:
    kids = _kids(parent)
    pos = len(kids)
    if sibling is not None:
        for i, k in enumerate(kids):
            if isinstance(k, Dictionary) and k.is_indirect and k.objgen == sibling.objgen:
                pos = i + 1
                break
    kids.insert(pos, new)
    new.P = parent


def _seq_open(tag: str, mcid: int) -> pikepdf.ContentStreamInstruction:
    return pikepdf.ContentStreamInstruction(
        [Name("/" + tag), Dictionary(MCID=mcid)], Operator("BDC")
    )


def _artifact_open(kind: str) -> pikepdf.ContentStreamInstruction:
    if kind in ("header", "footer", "page_number"):
        sub = "/Header" if kind == "header" else "/Footer"
        props = Dictionary(Type=Name.Pagination, Subtype=Name(sub))
        return pikepdf.ContentStreamInstruction([Name.Artifact, props], Operator("BDC"))
    return pikepdf.ContentStreamInstruction([Name.Artifact], Operator("BMC"))


_EMC = pikepdf.ContentStreamInstruction([], Operator("EMC"))


@dataclass
class _Run:
    """A group of untagged operators that get one action."""

    ops: list[int]
    kind: str  # text | visual
    text: str = ""
    bbox: tuple[float, float, float, float] | None = None


def _text_runs(info: _PageInfo, loose: set[int]) -> list[_Run]:
    """Consecutive untagged text operators inside one text object, in content order."""
    runs: list[_Run] = []
    cur: list[int] = []
    last_pos = -1
    raw = info.content.raw_ops
    by_index = {o.index: o for o in info.content.ops}
    for o in info.content.ops:
        if o.index not in loose or o.kind != "text":
            if cur:
                runs.append(_Run(cur, "text"))
                cur = []
            continue
        if cur:
            between = raw[last_pos + 1 : o.position]
            breaks = any(
                not isinstance(x, pikepdf.ContentStreamInlineImage)
                and str(x.operator) in ("BT", "ET", "BMC", "BDC", "EMC")
                for x in between
            )
            if breaks:
                runs.append(_Run(cur, "text"))
                cur = []
        cur.append(o.index)
        last_pos = o.position
    if cur:
        runs.append(_Run(cur, "text"))
    chars_by_op: dict[int, list[Any]] = {}
    for ch in info.content.chars:
        chars_by_op.setdefault(ch.op, []).append(ch)
    for r in runs:
        chars = [c for i in r.ops for c in chars_by_op.get(i, [])]
        r.text = "".join(c.text for c in chars)
        if chars:
            r.bbox = _union([(c.x0, c.y0, c.x1, c.y1) for c in chars])
        elif any(by_index[i].invisible for i in r.ops):
            r.text = "(invisible text)"
    return runs


def repair(
    src: Path, dst: Path, assessment: Assessment, reviewed: RepairPlan | None = None
) -> RepairPlan:
    """Repair the tags of `src` in place and write `dst`. Returns what was done."""
    plan = RepairPlan(route="repair", reason=assessment.reason, coverage=assessment.coverage)
    if reviewed is not None:
        plan.reviewed_alts = dict(reviewed.reviewed_alts)
        plan.drafted_alts = dict(reviewed.drafted_alts)
        plan.drafted_notes = dict(reviewed.drafted_notes)
        plan.kept_as_text = list(reviewed.kept_as_text)
    with pikepdf.open(src) as pdf:
        tree = read_from(pdf)
        root = pdf.Root.get("/StructTreeRoot")
        made_root = not isinstance(root, Dictionary)
        if made_root:
            # Marks without a tree (often with form fields, so not rebuilt): build the tree
            # from the marks, with each mark's own tag as its type.
            root = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot, K=Array()))
            pdf.Root.StructTreeRoot = root
        assert isinstance(root, Dictionary)
        ctx = _Ctx(pdf, tree, root, _ParentTree(root), plan)
        ctx.in_tree = {e.obj.objgen for e in tree.elements if e.obj.is_indirect}
        if made_root:
            ctx.changes["structure tree built from existing marks"] += 1
            _container(ctx)
        before_types = Counter(e.std or e.s for e in tree.elements)
        for e in tree.elements:
            for ref in e.mcrs:
                if ref.stream is not None:
                    ctx.form_owner.setdefault(ref.stream, e.obj)
        infos = _page_infos(src)
        _fix_roles(ctx)
        _fix_table_scopes(ctx)
        page_ids = [p.obj.objgen for p in pdf.pages]
        for page, info in zip(pdf.pages, infos, strict=False):
            _fix_page(ctx, page, info)
        _fix_annotations(ctx, infos)
        _drop_blank_elements(ctx, infos, page_ids)
        _join_picture_pieces(ctx, infos, page_ids)
        _fix_figures(ctx, infos, page_ids)
        _add_headings(ctx, infos, page_ids)
        _fix_headings(ctx, infos, page_ids)
        _fix_notes(ctx)
        _fix_layers(ctx)
        repair_rules.drop_artifact_elements(ctx, infos, page_ids)
        repair_rules.fix_children(ctx)
        repair_rules.fix_link_parents(ctx)
        repair_rules.fix_table_rows(ctx, infos, page_ids)
        repair_rules.tag_nested_blank_marks(ctx)
        repair_rules.sync_parent_tree(ctx)
        if ctx.rolemap_add:
            rm = root.get("/RoleMap")
            if not isinstance(rm, Dictionary):
                root.RoleMap = Dictionary()
                rm = root.RoleMap
            for k, v in sorted(ctx.rolemap_add.items()):
                rm[Name("/" + k)] = Name("/" + v)
        ctx.parents.write(pdf)
        mark = pdf.Root.get("/MarkInfo")
        if not isinstance(mark, Dictionary):
            pdf.Root.MarkInfo = Dictionary(Marked=True)
        else:
            mark.Marked = True
        after = read_from(pdf)
        after_types = Counter(e.std or e.s for e in after.elements)
        plan.removed = dict(sorted(ctx.removed_types.items()))
        plan.kept = {
            k: min(v - ctx.removed_types.get(k, 0), after_types.get(k, 0))
            for k, v in sorted(before_types.items())
            if k in {"Table", "TH", "TD", "L", "LI", "Figure", "Link", "Note", *HEADINGS}
        }
        plan.changes = dict(sorted(ctx.changes.items()))
        pdf.save(dst)
    return plan


# -------------------------------------------------------------- the fixes


def _fix_roles(ctx: _Ctx) -> None:
    """Give every custom type a standard meaning; undo remapped standard types."""
    rm = ctx.root.get("/RoleMap")
    if isinstance(rm, Dictionary):
        for k in list(rm.keys()):
            if k[1:] in STANDARD_TYPES:
                del rm[k]
                ctx.tree.rolemap.pop(k[1:], None)
                ctx.changes["standard types no longer remapped"] += 1
    seen: dict[str, str] = {}
    for el in ctx.tree.elements:
        el.std = resolve(el.s, ctx.tree.rolemap)
        if el.std or el.s in seen:
            continue
        has_kids = bool(el.children)
        parent_std = el.parent.std if el.parent is not None else ""
        role, unsure = guess_role(el.s, has_kids, parent_std)
        seen[el.s] = role
        ctx.rolemap_add[el.s] = role
        ctx.changes["custom types mapped"] += 1
        if unsure:
            ctx.item("role_guess", text=f"{el.s} is now read as {role}", confirmed=False)
    for el in ctx.tree.elements:
        if not el.std:
            el.std = seen.get(el.s, "")


def _table_attr(el: Element, key: str) -> Any:
    a = el.obj.get("/A")
    for d in a if isinstance(a, Array) else [a]:
        if isinstance(d, Dictionary) and key in d:
            return d[key]
    return None


def _fix_table_scopes(ctx: _Ctx) -> None:
    """PDF/UA 7.5: a header cell says which way it applies (Scope) unless the table links
    cells to headers by ID. Only the attribute is added; the author's rows and cells stay
    as they are. Column when the header is in a header group or a row of headers, Row when
    it starts a row of data cells."""
    n = 0
    for table in (e for e in ctx.tree.elements if e.std == "Table"):
        rows: list[tuple[Element, bool]] = []
        for kid in table.children:
            if kid.std == "TR":
                rows.append((kid, False))
            elif kid.std in ("THead", "TBody", "TFoot"):
                rows.extend((r, kid.std == "THead") for r in kid.children if r.std == "TR")
        cells = [c for r, _ in rows for c in r.children if c.std in ("TH", "TD")]
        if any(_table_attr(c, "/Headers") is not None for c in cells):
            continue  # headers are linked by ID: Scope is not needed
        for i, (row, in_head) in enumerate(rows):
            kids = [c for c in row.children if c.std in ("TH", "TD")]
            all_th = all(c.std == "TH" for c in kids)
            for j, cell in enumerate(kids):
                if cell.std != "TH" or _table_attr(cell, "/Scope") is not None:
                    continue
                column = in_head or all_th or (i == 0 and j > 0)
                scope = Name.Column if column else Name.Row
                a = cell.obj.get("/A")
                if a is None:
                    cell.obj.A = Dictionary(O=Name.Table, Scope=scope)
                elif isinstance(a, Dictionary) and a.get("/O") == Name.Table:
                    a.Scope = scope
                else:
                    seq = list(a) if isinstance(a, Array) else [a]
                    table_dict = next(
                        (d for d in seq if isinstance(d, Dictionary) and d.get("/O") == Name.Table),
                        None,
                    )
                    if table_dict is not None:
                        table_dict.Scope = scope
                    else:
                        cell.obj.A = Array([*seq, Dictionary(O=Name.Table, Scope=scope)])
                n += 1
    if n:
        ctx.changes["table header scopes added"] += n


def _fix_page(ctx: _Ctx, page: pikepdf.Page, info: _PageInfo) -> None:
    pid = page.obj.objgen
    tree = ctx.tree
    loose: set[int] = set()
    artifact_forms: set[int] = set()  # forms that mark their own decoration: keep them artifacts
    lost_forms: list[tuple[int, Any]] = []  # forms with MCIDs that no element refers to
    inner_forms: list[tuple[int, Any]] = []  # forms tagged inside: check what they leave out
    tagged_forms = {ref.stream for e in tree.elements for ref in e.mcrs if ref.stream is not None}
    dangling: dict[int, list[int]] = {}  # mcid -> ops
    for o in info.content.ops:
        mark = info.marks.get(o.index)
        if mark is None or mark.artifact:
            continue
        if mark.mcid is not None:
            if (pid, mark.mcid) not in tree.owner:
                dangling.setdefault(mark.mcid, []).append(o.index)
            continue
        if o.kind == "xobject":
            inside = _form_marks(page, _do_name(info, o.position))
            if inside == "tagged":
                form = _form(page, _do_name(info, o.position))
                if form is not None and form.objgen not in tagged_forms:
                    lost_forms.append((o.index, form))
                elif form is not None:
                    inner_forms.append((o.index, form))
                continue
            if inside == "artifact":
                artifact_forms.add(o.index)
        loose.add(o.index)
    # who owns each op that is tagged, for anchoring new elements next to their neighbours
    owner_by_op: dict[int, Dictionary] = {}
    for o in info.content.ops:
        mark = info.marks.get(o.index)
        if mark is not None and mark.mcid is not None:
            el = tree.owner.get((pid, mark.mcid))
            if el is not None:
                owner_by_op[o.index] = el.obj
    ctx.op_owner[info.content.index] = owner_by_op
    for _, form in inner_forms:
        holder = ctx.form_owner.get(form.objgen)
        if holder is not None:
            _fix_form(ctx, page, form, holder)
    if not loose and not dangling and not lost_forms:
        return
    if not info.reliable:
        ctx.item("unreadable_page", page=info.content.index, text="tags added without layout")

    raw_key = page.obj.get("/StructParents")
    found = ctx.parents.map.get(int(raw_key)) if raw_key is not None else None
    if isinstance(found, Array):
        arr = found
    else:
        pkey = ctx.parents.next_key()
        page.obj.StructParents = pkey
        arr = Array()
        ctx.parents.map[pkey] = arr
    used = {int(m.mcid) for m in info.marks.values() if m.mcid is not None}
    next_mcid = max([*used, len(arr) - 1, -1]) + 1

    def set_parent(mcid: int, el: Dictionary) -> None:
        while len(arr) <= mcid:
            arr.append(None)
        arr[mcid] = el

    # 1. marked content the tree lost track of: attach it again, no page change needed
    for mcid, ops in sorted(dangling.items(), key=lambda kv: min(kv[1])):
        known = arr[mcid] if mcid < len(arr) else None
        # The parent tree may point at an element the tree itself no longer reaches (an
        # orphan left by the authoring tool): that one doesn't count, a new element does.
        if (
            isinstance(known, Dictionary)
            and "/S" in known
            and known.is_indirect
            and known.objgen in ctx.in_tree
        ):
            _kids(known).append(mcid)
            ctx.changes["lost marked content attached again"] += 1
            for i in ops:
                owner_by_op[i] = known
            continue
        anchor = _nearest_owner(info, ops[0], owner_by_op)
        parent, sib = _block_anchor(ctx, anchor) if anchor is not None else (_container(ctx), None)
        role = _role_for_mark(info.marks[ops[0]].tag)
        new = _new_elem(ctx, role, parent, page.obj)
        _insert_after(parent, sib, new)
        _kids(new).append(mcid)
        set_parent(mcid, new)
        for i in ops:
            owner_by_op[i] = new
        if role == "Figure":
            new.Alt = String(PLACEHOLDER_ALT)
            boxes = _op_boxes(info)
            own = [b for i in ops for b in boxes.get(i, [])]
            fig_item = ctx.item(
                "new_figure",
                page=info.content.index,
                text="picture marked by the author, with no description",
                bbox=_union(own) if own else None,
                alt=PLACEHOLDER_ALT,
                alt_source="placeholder",
            )
            ctx.item_elems[fig_item.id] = new
            ctx.changes["lost marked pictures given a figure"] += 1
        else:
            ctx.changes[
                "lost marked content given a paragraph"
                if role == "P"
                else "lost marked content given its own tag"
            ] += 1

    # marked content inside a form XObject that no element refers to: point a paragraph at it
    seen_forms: set[tuple[int, int]] = set()
    for i, form in lost_forms:
        if form.objgen in seen_forms:
            continue
        seen_forms.add(form.objgen)
        mcids = sorted(
            {
                int(item.operands[1].MCID)
                for item in pikepdf.parse_content_stream(form, "BDC")
                if len(item.operands) > 1
                and isinstance(item.operands[1], Dictionary)
                and "/MCID" in item.operands[1]
            }
        )
        if not mcids:
            continue
        new = _place_new(ctx, "P", page, _nearest_owner(info, i, owner_by_op), {})
        farr = Array()
        for m in mcids:
            _kids(new).append(Dictionary(Type=Name.MCR, Pg=page.obj, Stm=form, MCID=m))
            while len(farr) <= m:
                farr.append(None)
            farr[m] = new
        fkey = ctx.parents.next_key()
        form.StructParents = fkey
        ctx.parents.map[fkey] = farr
        owner_by_op[i] = new
        ctx.form_owner[form.objgen] = new
        _fix_form(ctx, page, form, new)
        ctx.changes["lost marked content in groups given a paragraph"] += 1
        text = "".join(c.text for c in info.content.chars if c.op == i)
        ctx.item("new_paragraph", page=info.content.index, text=" ".join(text.split())[:120])

    # 2. untagged content: decide per run
    action: dict[int, tuple[str, Any]] = {}  # op index -> ("artifact", kind) | ("tag", elem)
    height = info.content.height or 792.0
    width = info.content.width or 612.0
    last_new: dict[tuple[int, int], Dictionary] = {}  # anchor id -> last element added after it
    for run in _text_runs(info, loose):
        text = " ".join(run.text.split())
        if not text:
            for i in run.ops:
                action[i] = ("artifact", "empty")
            continue
        if run.bbox is not None and info.reliable and len(text) <= 100:
            y0, y1 = run.bbox[1], run.bbox[3]
            if y0 >= height * (1 - MARGIN):
                kind = "page_number" if _PAGE_NUM.match(text) else "header"
                for i in run.ops:
                    action[i] = ("artifact", kind)
                ctx.changes[f"untagged {kind.replace('_', ' ')}s made artifacts"] += 1
                continue
            if y1 <= height * MARGIN:
                kind = "page_number" if _PAGE_NUM.match(text) else "footer"
                for i in run.ops:
                    action[i] = ("artifact", kind)
                ctx.changes[f"untagged {kind.replace('_', ' ')}s made artifacts"] += 1
                continue
        anchor = _nearest_owner(info, run.ops[0], owner_by_op)
        new = _place_new(ctx, "P", page, anchor, last_new)
        for i in run.ops:
            action[i] = ("tag", new)
            owner_by_op[i] = new
        ctx.changes["untagged text made paragraphs"] += 1
        ctx.item(
            "new_paragraph",
            page=info.content.index,
            text=text[:120],
            bbox=run.bbox,
            confirmed=False,
        )

    by_index = {o.index: o for o in info.content.ops}
    visuals = {v.op: v for v in info.content.visuals}
    drawn_area = 0.0
    for i in sorted(loose):
        o = by_index[i]
        if o.kind == "text":
            continue
        v = visuals.get(i)
        if i in artifact_forms:
            action[i] = ("artifact", "decorative")
            ctx.changes["untagged decoration groups made artifacts"] += 1
            continue
        if o.kind in ("xobject", "inline_image") and v is not None:
            w, h = v.bbox[2] - v.bbox[0], v.bbox[3] - v.bbox[1]
            big = (w * h) >= FIGURE_MIN_SHARE * width * height and min(w, h) >= FIGURE_MIN_SIDE
            if v.has_text and info.reliable:
                new = _place_new(ctx, "P", page, _nearest_owner(info, i, owner_by_op), last_new)
                action[i] = ("tag", new)
                owner_by_op[i] = new
                ctx.changes["untagged drawn text made paragraphs"] += 1
                ctx.item(
                    "new_paragraph",
                    page=info.content.index,
                    text="text drawn as a group",
                    bbox=v.bbox,
                )
                continue
            if big and (v.has_image or v.n_paths > 0):
                new = _place_new(
                    ctx, "Figure", page, _nearest_owner(info, i, owner_by_op), last_new
                )
                new.Alt = String(PLACEHOLDER_ALT)
                x0, y0, x1, y1 = v.bbox
                ox, oy = info.content.origin
                if not info.content.rotate:
                    new.A = Dictionary(
                        O=Name.Layout, BBox=Array([x0 + ox, y0 + oy, x1 + ox, y1 + oy])
                    )
                action[i] = ("tag", new)
                owner_by_op[i] = new
                ctx.changes["untagged pictures made figures"] += 1
                fig_item = ctx.item(
                    "new_figure",
                    page=info.content.index,
                    text="untagged picture",
                    bbox=v.bbox,
                    alt=PLACEHOLDER_ALT,
                    alt_source="placeholder",
                )
                ctx.item_elems[fig_item.id] = new
                continue
            action[i] = ("artifact", "decorative")
            ctx.changes["untagged small pictures made artifacts"] += 1
            continue
        action[i] = ("artifact", "layout")
        ctx.changes["untagged drawing operators made artifacts"] += 1
        for p in info.content.paths:
            if p.op == i:
                drawn_area += max(p.bbox[2] - p.bbox[0], 0) * max(p.bbox[3] - p.bbox[1], 0)
    if drawn_area >= DRAWING_FLAG_SHARE * width * height and info.content.chars:
        ctx.item(
            "drawing",
            page=info.content.index,
            text=f"{round(100 * drawn_area / (width * height))}% of the page",
        )

    if not action:
        return
    # 3. write the marks
    mcid_of: dict[tuple[int, int], int] = {}

    def open_for(key: tuple[str, Any]) -> pikepdf.ContentStreamInstruction:
        nonlocal next_mcid
        kind, target = key
        if kind == "artifact":
            return _artifact_open(str(target))
        mcid = next_mcid
        next_mcid += 1
        _kids(target).append(mcid)
        set_parent(mcid, target)
        mcid_of[target.objgen] = mcid
        return _seq_open(str(target.S)[1:], mcid)

    new_ops = _rewrite(info.content.raw_ops, info.content.ops, action, open_for)
    page.obj.Contents = ctx.pdf.make_stream(pikepdf.unparse_content_stream(new_ops))
    ctx.changes["pages with marks added"] += 1


class _FormView:
    def __init__(self, form: Any) -> None:
        self.obj = form


def _fix_form(ctx: _Ctx, page: pikepdf.Page, form: Any, holder: Dictionary) -> None:
    """Inside a form that is tagged through MCRs: decoration it leaves out becomes an
    artifact, and text it leaves out joins the element that holds the form's content."""
    if form.objgen in ctx.forms_done:
        return
    ctx.forms_done.add(form.objgen)
    try:
        raw, ops = read_ops(_FormView(form))
    except Exception:
        return
    marks = _marks_by_position(raw)
    action: dict[int, tuple[str, Any]] = {}
    for o in ops:
        m = marks.get(o.position)
        if m is None or m.artifact or m.mcid is not None:
            continue
        if o.kind == "xobject":
            continue  # a nested form: left as it is
        action[o.index] = ("tag", holder) if o.kind == "text" else ("artifact", "layout")
    if not action:
        return
    used = [m.mcid for m in marks.values() if m.mcid is not None]
    next_mcid = max(used, default=-1) + 1
    sp = form.get("/StructParents")
    farr = ctx.parents.map.get(int(sp)) if sp is not None else None
    if not isinstance(farr, Array):
        key = ctx.parents.next_key()
        form.StructParents = key
        farr = Array()
        ctx.parents.map[key] = farr

    def open_for(key: tuple[str, Any]) -> pikepdf.ContentStreamInstruction:
        nonlocal next_mcid
        kind, target = key
        if kind == "artifact":
            return _artifact_open(str(target))
        mcid = next_mcid
        next_mcid += 1
        _kids(target).append(Dictionary(Type=Name.MCR, Pg=page.obj, Stm=form, MCID=mcid))
        while len(farr) <= mcid:
            farr.append(None)
        farr[mcid] = target
        return _seq_open(str(target.S)[1:], mcid)

    new_ops = _rewrite(raw, ops, action, open_for)
    form.write(pikepdf.unparse_content_stream(new_ops))
    n_text = sum(1 for a in action.values() if a[0] == "tag")
    if n_text:
        ctx.changes["untagged text inside groups joined its element"] += 1
    if len(action) > n_text:
        ctx.changes["untagged drawings inside groups made artifacts"] += 1


_MARK_ROLES = frozenset(
    {"P", "H1", "H2", "H3", "H4", "H5", "H6", "Caption", "Figure", "Formula", "BlockQuote", "Code"}
)


def _role_for_mark(tag: str) -> str:
    """The element type for marked content whose element is missing, from the mark's tag.

    Block types the mark names are kept (a heading stays a heading); inline types (Span),
    list and table parts, and anything unknown become a paragraph, because their parents
    are missing too. Formulas are kept as figures would be: they need a description.
    """
    if tag in _MARK_ROLES:
        return "Figure" if tag == "Formula" else tag
    guess, _ = guess_role(tag, False, "Document") if tag else ("P", True)
    return guess if guess in _MARK_ROLES - {"Formula"} else "P"


def _do_name(info: _PageInfo, position: int) -> Any:
    item = info.content.raw_ops[position]
    return item.operands[0] if getattr(item, "operands", None) else None


def _nearest_owner(
    info: _PageInfo, index: int, owner_by_op: dict[int, Dictionary]
) -> Dictionary | None:
    """The element that owns the closest tagged operator before (else after) this one."""
    before = [i for i in owner_by_op if i < index]
    if before:
        return owner_by_op[max(before)]
    after = [i for i in owner_by_op if i > index]
    return owner_by_op[min(after)] if after else None


def _place_new(
    ctx: _Ctx,
    role: str,
    page: pikepdf.Page,
    anchor: Dictionary | None,
    last_new: dict[tuple[int, int], Dictionary],
) -> Dictionary:
    if anchor is None:
        parent, sib = _container(ctx), None
    else:
        parent, sib = _block_anchor(ctx, anchor)
    key = sib.objgen if sib is not None else (-1, -1)
    prev = last_new.get(key, sib)
    el = _new_elem(ctx, role, parent, page.obj)
    _insert_after(parent, prev, el)
    last_new[key] = el
    return el


def _rewrite(
    raw: list[Any],
    ops: list[Any],
    action: dict[int, tuple[str, Any]],
    open_for: Any,
) -> list[Any]:
    by_pos = {o.position: o for o in ops}
    path_starts = {o.path_start: o for o in ops if o.path_start is not None}
    out: list[Any] = []
    open_key: tuple[str, Any] | None = None

    def same(a: tuple[str, Any] | None, b: tuple[str, Any]) -> bool:
        if a is None or a[0] != b[0]:
            return False
        if a[0] == "artifact":
            return bool(a[1] == b[1])
        return bool(a[1].objgen == b[1].objgen)

    def close() -> None:
        nonlocal open_key
        if open_key is not None:
            out.append(_EMC)
            open_key = None

    for pos, item in enumerate(raw):
        if isinstance(item, pikepdf.ContentStreamInlineImage):
            name = "INLINE IMAGE"
        else:
            name = str(item.operator)
        if name in ("BT", "ET", "BMC", "BDC", "EMC"):
            close()
            out.append(item)
            continue
        if pos in path_starts:
            op = path_starts[pos]
            close()
            if op.index in action:
                out.append(open_for(action[op.index]))
            out.append(item)
            continue
        o = by_pos.get(pos)
        if o is None:
            out.append(item)
            continue
        act = action.get(o.index)
        if name in TEXT_OPS:
            if act is None:
                close()
                out.append(item)
                continue
            if not same(open_key, act):
                close()
                out.append(open_for(act))
                open_key = act
            out.append(item)
            if not o.in_text_object:
                close()
            continue
        close()
        if o.kind == "path" and o.path_start is not None:
            out.append(item)
            if act is not None:
                out.append(_EMC)
            continue
        if act is None:
            out.append(item)
            continue
        out.append(open_for(act))
        out.append(item)
        out.append(_EMC)
    close()
    return out


def _page_text_by_mcid(info: _PageInfo) -> dict[int, str]:
    by_op: dict[int, list[str]] = {}
    for ch in info.content.chars:
        by_op.setdefault(ch.op, []).append(ch.text)
    out: dict[int, str] = {}
    for op, mark in info.marks.items():
        if mark.mcid is not None and op in by_op:
            out[mark.mcid] = out.get(mark.mcid, "") + "".join(by_op[op])
    return out


def _fix_annotations(ctx: _Ctx, infos: list[_PageInfo]) -> None:
    """Put links and other annotations in the tree and give them a text description."""
    from a11y_engine.structure.writer import _link_text  # one wording for both paths

    tree = ctx.tree
    objr_of: dict[tuple[int, int], Dictionary] = {}  # annotation -> element holding its OBJR
    for el in tree.elements:
        for o in el.objrs:
            if isinstance(o, Dictionary) and o.is_indirect:
                objr_of.setdefault(o.objgen, el.obj)
    for page, info in zip(ctx.pdf.pages, infos, strict=False):
        annots = page.obj.get("/Annots")
        if not isinstance(annots, Array):
            continue
        ox, oy = info.content.origin
        chars = info.content.chars
        for annot in annots:
            if not isinstance(annot, Dictionary):
                continue
            sub = str(annot.get("/Subtype", ""))
            flags = int(annot.get("/F", 0) or 0)
            if sub in ("/Widget", "/Popup", "/PrinterMark", "/TrapNet") or flags & 2:
                continue
            rect = [float(v) for v in annot.get("/Rect", [0, 0, 0, 0])]
            r = (
                min(rect[0], rect[2]) - ox,
                min(rect[1], rect[3]) - oy,
                max(rect[0], rect[2]) - ox,
                max(rect[1], rect[3]) - oy,
            )
            if r[2] - r[0] <= 0 or r[3] - r[1] <= 0:
                continue
            inside = [
                c
                for c in chars
                if c.x0 >= r[0] - 1 and c.x1 <= r[2] + 1 and c.y0 >= r[1] - 1 and c.y1 <= r[3] + 1
            ]
            if not str(annot.get("/Contents", "")).strip():
                visible = " ".join("".join(c.text for c in inside).split())
                if sub == "/Link":
                    host = _link_text(annot, info.content, list(r), None, {})
                    text = visible if 2 <= len(visible) <= 150 else host
                else:
                    text = visible[:150] or sub[1:]
                annot.Contents = String(text)
                ctx.changes["annotation descriptions added"] += 1
            if annot.is_indirect and annot.objgen in objr_of:
                # in the tree, but the parent tree may not lead back to it
                holder = objr_of[annot.objgen]
                sp = annot.get("/StructParent")
                known = ctx.parents.map.get(int(sp)) if sp is not None else None
                if not (
                    isinstance(known, Dictionary)
                    and known.is_indirect
                    and known.objgen == holder.objgen
                ):
                    key = ctx.parents.next_key()
                    annot.StructParent = key
                    ctx.parents.map[key] = holder
                    ctx.changes["annotation parent keys fixed"] += 1
                continue
            # the element that owns the text under the annotation
            owner: Dictionary | None = None
            votes: Counter[tuple[int, int]] = Counter()
            objs: dict[tuple[int, int], Dictionary] = {}
            owners = ctx.op_owner.get(info.content.index, {})
            for c in inside:
                obj = owners.get(c.op)
                if obj is not None and obj.is_indirect:
                    votes[obj.objgen] += 1
                    objs[obj.objgen] = obj
            if votes:
                owner = objs[votes.most_common(1)[0][0]]
            role = "Link" if sub == "/Link" else "Annot"
            key = ctx.parents.next_key()
            objr = Dictionary(Type=Name.OBJR, Obj=annot, Pg=page.obj)
            if owner is not None and _std_of(ctx, owner) == role:
                _kids(owner).append(objr)
                target = owner
            else:
                if owner is not None and _std_of(ctx, owner) in _TEXT_HOLDERS | _INLINE_STD:
                    parent = owner
                    sib = None
                elif owner is not None:
                    parent, sib = _block_anchor(ctx, owner)
                else:
                    parent, sib = _container(ctx), None
                target = _new_elem(ctx, role, parent, page.obj)
                _insert_after(parent, sib, target)
                _kids(target).append(objr)
            annot.StructParent = key
            ctx.parents.map[key] = target
            ctx.changes[
                "links added to the tree" if role == "Link" else "annotations added to the tree"
            ] += 1


def _fix_figures(ctx: _Ctx, infos: list[_PageInfo], page_ids: list[tuple[int, int]]) -> None:
    """Figures and formulas without a description get a placeholder that blocks approval."""
    index = {pid: i for i, pid in enumerate(page_ids)}
    texts: dict[int, dict[int, str]] = {}
    for el in ctx.tree.elements:
        if el.std not in ("Figure", "Formula") or el.obj.objgen in ctx.removed:
            continue
        if (el.alt or el.actual_text).strip():
            continue
        page = None
        bbox = None
        if el.mcrs:
            page = index.get(el.mcrs[0].page)
            if page is not None and page < len(infos):
                info = infos[page]
                boxes = _op_boxes(info)
                own = [
                    b
                    for op, m in info.marks.items()
                    if m.mcid == el.mcrs[0].mcid
                    for b in boxes.get(op, [])
                ]
                bbox = _union(own) if own else None
                if page not in texts:
                    texts[page] = _page_text_by_mcid(info)
        item = ctx.item(
            "figure_alt",
            page=page,
            bbox=bbox,
            text=el.std.lower(),
            alt=PLACEHOLDER_ALT,
            alt_source="placeholder",
        )
        el.obj.Alt = String(ctx.plan.apply_alt(item))
        ctx.changes[
            {
                "reviewer": "descriptions from the reviewer",
                "claude": "descriptions drafted by AI (to review)",
            }.get(item.alt_source, "descriptions needed (placeholder)")
        ] += 1
    for item in ctx.plan.items:
        if item.kind == "new_figure":
            before = item.alt_source
            text = ctx.plan.apply_alt(item)
            if item.alt_source != before:
                target = ctx.item_elems.get(item.id)
                if target is not None:
                    target.Alt = String(text)


def _add_headings(ctx: _Ctx, infos: list[_PageInfo], page_ids: list[tuple[int, int]]) -> None:
    """Retype the author's paragraphs that are headings on the page (see tag_headings.py).

    A paragraph becomes Hn in place, keeping its kids, attributes and descriptions. A list
    item body that holds its text directly gets an Hn inside it, so the list stays as the
    author made it. Unsure headings are open review items; the reviewer can turn any of
    them back into the author's paragraph (plan.kept_as_text).
    """
    elements = ctx.tree.elements
    if any(el.std == "H" for el in elements):
        return  # generic H and numbered Hn can't be mixed (PDF/UA 7.4.4)
    index = {pid: i for i, pid in enumerate(page_ids)}
    by_mcid: dict[tuple[int, int], list[Any]] = {}
    bold_ops: list[set[int]] = []
    rules: list[list[tuple[float, float, float, float]]] = []
    for pi, info in enumerate(infos):
        bold_ops.append(
            {o.index for o in info.content.ops if o.kind == "text" and o.render_mode in (2, 6)}
        )
        rules.append(underline_rules([pb.bbox for pb in info.content.paths]))
        if not info.reliable:
            continue
        for ch in info.content.chars:
            m = info.marks.get(ch.op)
            if m is not None and m.mcid is not None and not m.artifact:
                by_mcid.setdefault((pi, m.mcid), []).append(ch)
    texts: list[TextElem] = []
    author: list[tuple[TextElem, int]] = []
    for n, el in enumerate(elements):
        if el.std not in ("P", "LBody", *HEADINGS):
            continue
        if any(c.std not in _INLINE_STD for c in el.children):
            continue  # holds blocks: its own children are the candidates
        if el.std == "LBody" and (not el.mcrs or el.objrs):
            continue
        refs = [r for r in _all_mcrs(el) if r.stream is None]
        pages = {index.get(r.page) for r in refs}
        if len(pages) != 1 or None in pages:
            continue
        page = pages.pop()
        assert page is not None
        if page >= len(infos):
            continue
        chars = [c for r in refs for c in by_mcid.get((page, r.mcid), [])]
        if not chars:
            continue
        inside: set[str] = set()
        up = el.parent
        while up is not None:
            inside.add(up.std or up.s)
            up = up.parent
        te = TextElem(
            n, el.std, page, chars, infos[page].content.width, infos[page].content.height,
            bold_ops[page], rules[page], frozenset(inside),
        )  # fmt: skip
        if el.std in HEADINGS:
            author.append((te, int(el.std[1])))
        else:
            texts.append(te)
    found = find_headings(texts, author)
    if not found:
        return
    targets = [(f, elements[f.key]) for f in found]
    undone = set(ctx.plan.kept_as_text)
    added = 0
    for f, el in targets:
        snippet = " ".join(f.text.split())[:80]
        item = ctx.item(
            "new_heading", page=f.page, text=f"H{f.level}, {f.why}: {snippet}", confirmed=f.sure
        )
        if item.id in undone:
            item.undone = item.confirmed = True
            continue
        role = f"H{f.level}"
        if el.std == "P":
            el.obj.S = Name("/" + role)
            el.std = role
            ctx.new_heads[el.obj.objgen] = item
        elif not _wrap_in_heading(ctx, el, role, item):
            continue
        added += 1
    if added:
        ctx.changes["headings added from the author's paragraphs"] += added


def _wrap_in_heading(ctx: _Ctx, el: Element, role: str, item: RepairItem) -> bool:
    """Put a list item body's text in a new heading inside it."""
    page_ref = el.mcrs[0].page
    page = next((p for p in ctx.pdf.pages if p.obj.objgen == page_ref), None)
    key = page.obj.get("/StructParents") if page is not None else None
    arr = ctx.parents.map.get(int(key)) if key is not None else None
    if not isinstance(arr, Array) or not el.obj.is_indirect:
        return False
    kids = list(_kids(el.obj))
    head = _new_elem(ctx, role, el.obj, el.obj.get("/Pg"))
    head.K = Array(kids)
    for kid in kids:
        if isinstance(kid, Dictionary) and "/S" in kid:
            kid.P = head
    for ref in el.mcrs:
        if ref.page == page_ref and ref.mcid < len(arr):
            arr[ref.mcid] = head
    el.obj.K = Array([head])
    new = Element(obj=head, s=role, std=role, depth=el.depth + 1, parent=el)
    new.mcrs, new.children = el.mcrs, el.children
    for child in new.children:
        child.parent = new
    el.mcrs, el.children = [], [new]
    for ref in new.mcrs:
        ctx.tree.owner[(ref.page, ref.mcid)] = new
    at = next(i for i, x in enumerate(ctx.tree.elements) if x is el)
    ctx.tree.elements.insert(at + 1, new)
    ctx.new_heads[head.objgen] = item
    return True


def _fix_headings(ctx: _Ctx, infos: list[_PageInfo], page_ids: list[tuple[int, int]]) -> None:
    """The first heading is H1 and no level is skipped (PDF/UA 7.4.2)."""
    index = {pid: i for i, pid in enumerate(page_ids)}
    prev = 0
    texts: dict[int, dict[int, str]] = {}
    for el in ctx.tree.elements:  # tree order is reading order
        if el.std not in HEADINGS or el.obj.objgen in ctx.removed:
            continue
        level = int(el.std[1])
        new = 1 if prev == 0 else min(level, prev + 1)
        added = ctx.new_heads.get(el.obj.objgen) if el.obj.is_indirect else None
        if new != level and added is not None:  # a heading this step added: no second item
            el.obj.S = Name(f"/H{new}")
            el.std = f"H{new}"
            added.text = f"H{new}" + added.text[added.text.index(",") :]
        elif new != level:
            el.obj.S = Name(f"/H{new}")
            el.std = f"H{new}"
            refs = _all_mcrs(el)
            page = index.get(refs[0].page) if refs else None
            text = ""
            if page is not None and page < len(infos):
                if page not in texts:
                    texts[page] = _page_text_by_mcid(infos[page])
                text = " ".join(
                    texts[page].get(m.mcid, "")
                    for m in refs
                    if index.get(m.page) == page and m.stream is None
                )
            ctx.item(
                "heading_level",
                page=page,
                text=f"H{level} to H{new}: {' '.join(text.split()) or '(a heading with no text)'}",
            )
            ctx.changes["heading levels closed up"] += 1
        prev = new


def _all_mcrs(el: Element) -> list[Any]:
    """The marked content of an element and everything under it, in tree order."""
    out = list(el.mcrs)
    for child in el.children:
        out.extend(_all_mcrs(child))
    return out


def _fix_notes(ctx: _Ctx) -> None:
    """Every Note needs an ID (PDF/UA 7.9), registered in the tree's ID tree."""
    notes = [el for el in ctx.tree.elements if el.std == "Note" and "/ID" not in el.obj]
    if not notes:
        return
    ids = ctx.root.get("/IDTree")
    if not isinstance(ids, Dictionary):
        ctx.root.IDTree = ctx.pdf.make_indirect(Dictionary(Names=Array()))
        ids = ctx.root.IDTree
    nt = pikepdf.NameTree(ids)
    n = 0
    for el in notes:
        while f"note-{n}" in nt:
            n += 1
        el.obj.ID = String(f"note-{n}")
        nt[f"note-{n}"] = el.obj
        ctx.changes["note IDs added"] += 1


def _fix_layers(ctx: _Ctx) -> None:
    """Each optional-content configuration needs a name (PDF/UA 7.10)."""
    oc = ctx.pdf.Root.get("/OCProperties")
    if not isinstance(oc, Dictionary):
        return
    configs: list[Any] = []
    if isinstance(oc.get("/D"), Dictionary):
        configs.append(oc.D)
    configs.extend(c for c in oc.get("/Configs", []) or [] if isinstance(c, Dictionary))
    for n, conf in enumerate(configs):
        if not str(conf.get("/Name", "")).strip():
            conf.Name = String("Default" if n == 0 else f"Layers {n}")
            ctx.changes["layer configurations named"] += 1


# ------------------------------------------------- blank elements and picture pieces

# Text elements a screen reader announces even when they hold nothing: Word writes one for
# every empty line, so a reader hears "blank" between paragraphs.
_BLANK_TYPES = frozenset({"P", "H", *HEADINGS, "Span", "Div"})
_BLANK_KINDS = frozenset({"text", "path", "shading"})  # no picture, no form group
PIECE_SIDE = 12.0  # a figure narrower than this (points) is a piece of a drawing...
PIECE_AREA = 400.0  # ...or one this small (square points)
PIECE_GAP = 6.0  # pieces this close count as touching


def _leaf_mcids(obj: Dictionary, page: Any) -> list[int] | None:
    """The MCIDs an element holds on `page`, or None when it holds anything else (child
    elements, annotations, marked content in a group or on another page)."""
    k = obj.get("/K")
    kids = list(k) if isinstance(k, Array) else ([] if k is None else [k])
    out: list[int] = []
    own_page = obj.get("/Pg")
    for kid in kids:
        if isinstance(kid, Dictionary):
            if str(kid.get("/Type", "")) != "/MCR" or "/Stm" in kid or "/MCID" not in kid:
                return None
            pg = kid.get("/Pg", own_page)
            if pg is None or pg.objgen != page.objgen:
                return None
            out.append(int(kid.MCID))
            continue
        try:
            mcid = int(kid)
        except (TypeError, ValueError):
            return None
        if own_page is None or own_page.objgen != page.objgen:
            return None
        out.append(mcid)
    return out


def _page_parents(ctx: _Ctx, page: pikepdf.Page) -> Array | None:
    key = page.obj.get("/StructParents")
    found = ctx.parents.map.get(int(key)) if key is not None else None
    return found if isinstance(found, Array) else None


def _detach(ctx: _Ctx, el: Element) -> bool:
    """Take an element out of its parent's kids."""
    parent = el.obj.get("/P")
    if not isinstance(parent, Dictionary):
        return False
    kids = parent.get("/K")
    if isinstance(kids, Dictionary):
        if kids.objgen == el.obj.objgen:
            parent.K = Array()
            ctx.removed.add(el.obj.objgen)
            ctx.removed_types[el.std] += 1
            return True
        return False
    if not isinstance(kids, Array):
        return False
    for i, kid in enumerate(kids):
        if isinstance(kid, Dictionary) and kid.objgen == el.obj.objgen:
            del kids[i]
            ctx.removed.add(el.obj.objgen)
            ctx.removed_types[el.std] += 1
            return True
    return False


def _bdc_mcid(item: Any) -> int | None:
    if isinstance(item, pikepdf.ContentStreamInlineImage) or str(item.operator) != "BDC":
        return None
    if len(item.operands) < 2 or not isinstance(item.operands[1], Dictionary):
        return None
    try:
        return int(item.operands[1].MCID) if "/MCID" in item.operands[1] else None
    except (TypeError, ValueError):
        return None


def _drop_blank_elements(
    ctx: _Ctx, infos: list[_PageInfo], page_ids: list[tuple[int, int]]
) -> None:
    """Paragraphs and headings that hold nothing, or only spaces, leave the tree.

    The page is not changed: only the mark around the spaces changes from a tag to an
    artifact, so nothing a reader can see or select is lost.
    """
    index = {pid: i for i, pid in enumerate(page_ids)}
    by_page: dict[int, list[tuple[Element, list[int]]]] = {}
    pages = list(ctx.pdf.pages)
    for el in ctx.tree.elements:
        if el.std not in _BLANK_TYPES or el.children or el.objrs:
            continue
        if (el.alt or el.actual_text).strip() or el.obj.objgen in ctx.removed:
            continue
        k = el.obj.get("/K")
        if k is None or (isinstance(k, Array) and len(k) == 0):
            if _detach(ctx, el):  # an element with nothing in it at all
                ctx.changes["blank paragraphs made artifacts"] += 1
            continue
        if not el.mcrs or len({r.page for r in el.mcrs}) != 1:
            continue
        pidx = index.get(el.mcrs[0].page)
        if pidx is None or pidx >= len(infos) or not infos[pidx].reliable:
            continue
        mcids = _leaf_mcids(el.obj, pages[pidx].obj)
        if mcids:
            by_page.setdefault(pidx, []).append((el, mcids))
    for pidx, found in sorted(by_page.items()):
        info = infos[pidx]
        page = pages[pidx]
        arr = _page_parents(ctx, page)
        if arr is None:
            continue
        raw = list(pikepdf.parse_content_stream(page))
        once = Counter(m for m in map(_bdc_mcid, raw) if m is not None)
        text = _page_text_by_mcid(info)
        kinds: dict[int, set[str]] = {}
        for o in info.content.ops:
            mark = info.marks.get(o.index)
            if mark is not None and mark.mcid is not None:
                kinds.setdefault(mark.mcid, set()).add(o.kind)
        blank = [
            (el, mcids)
            for el, mcids in found
            if all(
                once.get(m) == 1
                and not text.get(m, "").strip()
                and kinds.get(m, set()) <= _BLANK_KINDS
                for m in mcids
            )
        ]
        if not blank:
            continue
        wanted = {m for _, mcids in blank for m in mcids}
        ops = [_artifact_open("layout") if _bdc_mcid(item) in wanted else item for item in raw]
        page.obj.Contents = ctx.pdf.make_stream(pikepdf.unparse_content_stream(ops))
        for el, mcids in blank:
            for m in mcids:
                if m < len(arr):
                    arr[m] = None
            if _detach(ctx, el):
                ctx.changes["blank paragraphs made artifacts"] += 1


def _boxes_by_mcid(info: _PageInfo) -> dict[int, list[tuple[float, float, float, float]]]:
    boxes = _op_boxes(info)
    out: dict[int, list[tuple[float, float, float, float]]] = {}
    for op, mark in info.marks.items():
        if mark.mcid is not None:
            out.setdefault(mark.mcid, []).extend(boxes.get(op, []))
    return out


def _is_piece(b: tuple[float, float, float, float]) -> bool:
    w, h = b[2] - b[0], b[3] - b[1]
    return min(w, h) < PIECE_SIDE or w * h < PIECE_AREA


def _belongs_together(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    """One picture: one lies inside the other, or a small piece touches the other."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    inter = max(w, 0) * max(h, 0)
    for x in (a, b):
        area = (x[2] - x[0]) * (x[3] - x[1])
        if area > 0 and inter >= 0.9 * area:
            return True
    if not (_is_piece(a) or _is_piece(b)):  # type: ignore[arg-type]
        return False
    g = PIECE_GAP
    return a[0] - g <= b[2] and b[0] - g <= a[2] and a[1] - g <= b[3] and b[1] - g <= a[3]


def _root(up: list[int], i: int) -> int:
    while up[i] != i:
        up[i] = up[up[i]]
        i = up[i]
    return i


def _join_picture_pieces(
    ctx: _Ctx, infos: list[_PageInfo], page_ids: list[tuple[int, int]]
) -> None:
    """Figures that are pieces of one picture become one figure.

    Drawings pasted from design programs often arrive with every line as its own figure: a
    reviewer would be asked to describe hundreds of strokes. Sibling figures on one page that
    lie inside each other, or small pieces that touch, are joined into the first of them.
    """
    index = {pid: i for i, pid in enumerate(page_ids)}
    pages = list(ctx.pdf.pages)
    boxes: dict[int, dict[int, list[tuple[float, float, float, float]]]] = {}
    groups: dict[tuple[tuple[int, int], int], list[tuple[Element, tuple[float, ...], bool]]] = {}
    for el in ctx.tree.elements:
        if el.std != "Figure" or el.children or el.objrs or el.obj.objgen in ctx.removed:
            continue
        if not el.mcrs or len({r.page for r in el.mcrs}) != 1:
            continue
        pidx = index.get(el.mcrs[0].page)
        if pidx is None or pidx >= len(infos) or not infos[pidx].reliable:
            continue
        parent = el.obj.get("/P")
        if not isinstance(parent, Dictionary) or not parent.is_indirect:
            continue
        mcids = _leaf_mcids(el.obj, pages[pidx].obj)
        if not mcids:
            continue
        if pidx not in boxes:
            boxes[pidx] = _boxes_by_mcid(infos[pidx])
        own = [b for m in mcids for b in boxes[pidx].get(m, [])]
        if not own:
            continue
        described = bool((el.alt or el.actual_text).strip())
        groups.setdefault((parent.objgen, pidx), []).append((el, _union(own), described))
    for (_, pidx), figs in groups.items():
        if len(figs) < 2:
            continue
        up = list(range(len(figs)))
        for i in range(len(figs)):
            for j in range(i + 1, len(figs)):
                a, b = _root(up, i), _root(up, j)
                if a != b and _belongs_together(figs[i][1], figs[j][1]):
                    up[b] = a
        parts: dict[int, list[int]] = {}
        for i in range(len(figs)):
            parts.setdefault(_root(up, i), []).append(i)
        page = pages[pidx]
        arr = _page_parents(ctx, page)
        if arr is None:
            continue
        for members in parts.values():
            if len(members) < 2:
                continue
            with_alt = [i for i in members if figs[i][2]]
            if len(with_alt) > 1:
                continue  # two descriptions: two pictures, as the author said
            keep = figs[with_alt[0] if with_alt else members[0]][0]
            target = _kids(keep.obj)
            own_pg = keep.obj.get("/Pg")
            plain = isinstance(own_pg, Dictionary) and own_pg.objgen == page.obj.objgen
            for i in members:
                el = figs[i][0]
                if el is keep:
                    continue
                for m in _leaf_mcids(el.obj, page.obj) or []:
                    target.append(m if plain else Dictionary(Type=Name.MCR, Pg=page.obj, MCID=m))
                    while len(arr) <= m:
                        arr.append(None)
                    arr[m] = keep.obj
                if _detach(ctx, el):
                    ctx.changes["picture pieces joined into one figure"] += 1


def has_tag_marks(path: Path, max_pages: int = 20) -> bool:
    """Marked content with MCIDs (left behind when a tree was removed or never written)."""
    try:
        with pikepdf.open(path) as pdf:
            for page in pdf.pages[:max_pages]:
                for item in pikepdf.parse_content_stream(page, "BDC"):
                    ops = item.operands
                    if len(ops) > 1 and isinstance(ops[1], Dictionary) and "/MCID" in ops[1]:
                        return True
    except Exception:
        return False
    return False


__all__ = [
    "Assessment",
    "Element",
    "RepairItem",
    "RepairPlan",
    "assess",
    "carry_alts",
    "guess_role",
    "has_tag_marks",
    "repair",
    "strip_tags",
]
