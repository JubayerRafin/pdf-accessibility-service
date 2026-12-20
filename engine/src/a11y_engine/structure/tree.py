"""Read an existing structure tree: elements, their standard types, and who owns each MCID.

Files from Word, InDesign, LaTeX and Acrobat arrive with tags of very mixed quality. Before
the engine repairs or rebuilds anything it needs a faithful picture of what the author made:
which element owns which piece of marked content on which page, what each custom type maps
to, which figures have descriptions, and whether the tree itself is sound (no loops, no
references to marked content that isn't there).

Nothing here changes the file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pikepdf
from pikepdf import Array, Dictionary

# ISO 32000-1 (PDF 1.7) standard structure types, the set PDF/UA-1 checks against.
STANDARD_TYPES = frozenset(
    {
        "Document", "Part", "Art", "Sect", "Div", "BlockQuote", "Caption", "TOC", "TOCI",
        "Index", "NonStruct", "Private", "P", "H", "H1", "H2", "H3", "H4", "H5", "H6", "L",
        "LI", "Lbl", "LBody", "Table", "TR", "TH", "TD", "THead", "TBody", "TFoot", "Span",
        "Quote", "Note", "Reference", "BibEntry", "Code", "Link", "Annot", "Ruby", "RB",
        "RT", "RP", "Warichu", "WT", "WP", "Figure", "Formula", "Form",
    }
)  # fmt: skip
HEADINGS = frozenset({"H1", "H2", "H3", "H4", "H5", "H6"})
TABLE_TYPES = frozenset({"Table", "TR", "TH", "TD", "THead", "TBody", "TFoot"})
MAX_ELEMENTS = 200_000


@dataclass
class McRef:
    """One piece of marked content an element owns."""

    page: tuple[int, int]  # page object id
    mcid: int
    stream: tuple[int, int] | None = None  # a form XObject, for MCRs with /Stm


@dataclass
class Element:
    obj: Any = field(repr=False)  # the pikepdf dictionary (only valid while the file is open)
    s: str  # type as written, without the slash
    std: str  # standard type after the role map ("" when it maps to nothing standard)
    depth: int
    parent: Element | None = field(default=None, repr=False)
    alt: str = ""
    actual_text: str = ""
    mcrs: list[McRef] = field(default_factory=list)
    objrs: list[Any] = field(default_factory=list, repr=False)
    children: list[Element] = field(default_factory=list, repr=False)


@dataclass
class TagTree:
    has_root: bool
    elements: list[Element] = field(default_factory=list)
    rolemap: dict[str, str] = field(default_factory=dict)
    owner: dict[tuple[tuple[int, int], int], Element] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)

    def unmapped(self) -> list[str]:
        return sorted({e.s for e in self.elements if not e.std})

    def count(self, *types: str) -> int:
        want = set(types)
        return sum(1 for e in self.elements if e.std in want)


def _name(v: Any) -> str:
    return str(v)[1:] if isinstance(v, pikepdf.Name) else ""


def _text(v: Any) -> str:
    if isinstance(v, pikepdf.String):
        try:
            return str(v)
        except Exception:
            return ""
    return ""


def resolve(s: str, rolemap: dict[str, str]) -> str:
    """Follow the role map until a standard type; "" for a loop or a dead end."""
    seen: set[str] = set()
    cur = s
    while cur not in STANDARD_TYPES:
        if cur in seen or cur not in rolemap:
            return ""
        seen.add(cur)
        cur = rolemap[cur]
    # A standard type that the role map sends elsewhere is still read as itself here;
    # PDF/UA forbids remapping standard types and the repair step removes such entries.
    return cur


def read_rolemap(root: Any) -> dict[str, str]:
    rm = root.get("/RoleMap") if isinstance(root, Dictionary) else None
    out: dict[str, str] = {}
    if isinstance(rm, Dictionary):
        for k, v in rm.items():
            name = _name(v)
            if name:
                out[str(k)[1:]] = name
    return out


def read_from(pdf: pikepdf.Pdf) -> TagTree:
    root = pdf.Root.get("/StructTreeRoot")
    if not isinstance(root, Dictionary):
        return TagTree(has_root=False)
    tree = TagTree(has_root=True, rolemap=read_rolemap(root))
    seen: set[tuple[int, int]] = set()

    def page_of(d: Any, inherited: tuple[int, int] | None) -> tuple[int, int] | None:
        pg = d.get("/Pg") if isinstance(d, Dictionary) else None
        if isinstance(pg, Dictionary) and pg.is_indirect:
            return pg.objgen
        return inherited

    def visit(node: Any, parent: Element | None, depth: int, pg: tuple[int, int] | None) -> None:
        if len(tree.elements) >= MAX_ELEMENTS:
            if "too many elements" not in tree.problems:
                tree.problems.append("too many elements")
            return
        if not isinstance(node, Dictionary):
            return
        if node.is_indirect:
            if node.objgen in seen:
                tree.problems.append("loop in the structure tree")
                return
            seen.add(node.objgen)
        s = _name(node.get("/S"))
        if not s:
            tree.problems.append("element without a type")
            return
        el = Element(
            obj=node,
            s=s,
            std=resolve(s, tree.rolemap),
            depth=depth,
            parent=parent,
            alt=_text(node.get("/Alt")),
            actual_text=_text(node.get("/ActualText")),
        )
        tree.elements.append(el)
        if parent is not None:
            parent.children.append(el)
        here = page_of(node, pg)
        k = node.get("/K")
        kids = list(k) if isinstance(k, Array) else ([] if k is None else [k])
        for kid in kids:
            if isinstance(kid, int) or (
                isinstance(kid, pikepdf.Object) and kid._type_code == pikepdf.ObjectType.integer
            ):
                if here is None:
                    tree.problems.append("marked content without a page")
                    continue
                ref = McRef(here, int(kid))
                el.mcrs.append(ref)
                tree.owner.setdefault((here, int(kid)), el)
            elif isinstance(kid, Dictionary):
                kind = _name(kid.get("/Type"))
                if kind == "MCR":
                    kpg = page_of(kid, here)
                    mcid = kid.get("/MCID")
                    if kpg is None or mcid is None:
                        tree.problems.append("marked content reference without page or id")
                        continue
                    stm = kid.get("/Stm")
                    ref = McRef(
                        kpg, int(mcid), stm.objgen if isinstance(stm, pikepdf.Stream) else None
                    )
                    el.mcrs.append(ref)
                    if ref.stream is None:
                        tree.owner.setdefault((kpg, int(mcid)), el)
                elif kind == "OBJR":
                    el.objrs.append(kid.get("/Obj"))
                else:
                    visit(kid, el, depth + 1, here)

    k = root.get("/K")
    for kid in list(k) if isinstance(k, Array) else ([] if k is None else [k]):
        visit(kid, None, 0, None)
    return tree


def read_tree(path: Path) -> TagTree:
    with pikepdf.open(path) as pdf:
        tree = read_from(pdf)
        for e in tree.elements:  # drop live pikepdf objects before the file closes
            e.obj = None
            e.objrs = []
        return tree


def norm_type(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())
