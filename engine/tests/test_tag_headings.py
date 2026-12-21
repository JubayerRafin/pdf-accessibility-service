"""Headings inside the author's tags: agendas and reports tagged with every line a paragraph."""

from pathlib import Path

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name

from a11y_engine.review import EditError, RepairEdits, apply_repair_edits
from a11y_engine.structure.content import Char, read_ops
from a11y_engine.structure.retag import _page_infos, _page_text_by_mcid, assess, repair
from a11y_engine.structure.tag_headings import TextElem, classify, find_headings
from a11y_engine.structure.tree import read_tree
from a11y_engine.structure.verify import drawing_equivalent

from .test_retag import check_parent_tree

LONG = "At this time the public may address the Commission on items that are not on the agenda,"


def _line(x: float, y: float, size: float, s: str, *, stroke: bool = False) -> str:
    """One line of text; `stroke` draws it the way Word draws bold Aptos: fill and stroke."""
    if stroke:
        return f"q 0.34 w BT /F1 {size} Tf 2 Tr {x} {y} Td ({s}) Tj ET Q"
    return f"BT /F1 {size} Tf {x} {y} Td ({s}) Tj ET"


def make_agenda(path: Path, *, generic_h: bool = False, author_heads: int = 0) -> Path:
    """A one-page agenda tagged as Acrobat tags them: every line a P, the numbered items a
    list, no headings; bold drawn with a stroke, one item underlined."""
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(612, 792))
    font = pdf.make_indirect(
        Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica,
                   Encoding=Name.WinAnsiEncoding)
    )  # fmt: skip
    page.obj.Resources = Dictionary(Font=Dictionary(F1=font))
    # (parent kind, tag, content): "doc" puts a P under the document, "li" a list item body
    rows: list[tuple[str, str, str]] = [
        ("doc", "/P", _line(150, 740, 20, "CITY PLANNING COMMISSION")),
        ("doc", "/P", _line(72, 700, 12, "Tuesday, June 23, 2026", stroke=True)),
        ("doc", "/P", _line(72, 686, 12, "Location: Council Chamber", stroke=True)),
        ("li", "/LBody", _line(72, 650, 12, "1. CALL TO ORDER", stroke=True)),
        ("li", "/LBody", _line(72, 630, 12, "2. PUBLIC COMMENT", stroke=True)),
        ("doc", "/P", _line(90, 612, 12, LONG[:60]) + " " + _line(90, 598, 12, LONG[60:])),
        ("doc", "/P", _line(72, 570, 12, "2.1 Approval of the May Minutes", stroke=True)),
        ("doc", "/P", _line(90, 552, 12, "The Commission will consider the minutes of May.")),
        ("doc", "/P", _line(72, 520, 12, "Background") + " 0 g 72 517 62 0.8 re f"),
        ("doc", "/P", _line(90, 500, 12, "The site was used as a car park from 1990 to 2020.")),
        ("doc", "/P", _line(72, 470, 12, "Figure 1. Location Map", stroke=True)),
        ("doc", "/P", _line(72, 440, 12, "The meeting ends at nine in the evening.")),
        ("doc", "/P", _line(72, 400, 12, "NOES:", stroke=True)),
        ("doc", "/P", _line(72, 386, 12, "ABSENT:", stroke=True)),
        ("doc", "/P", _line(72, 372, 12, "ATTEST:", stroke=True)),
    ]
    for i in range(author_heads):
        rows.append(
            ("doc", "/H2", _line(72, 340 - 20 * i, 12, f"Section {i} heading", stroke=True))
        )
    if generic_h:
        rows.append(("doc", "/H", _line(72, 300, 12, "A generic heading")))
    ops = [f"{tag} <</MCID {i}>> BDC {body} EMC" for i, (_, tag, body) in enumerate(rows)]
    page.obj.Contents = pdf.make_stream("\n".join(ops).encode("latin-1"))

    root = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot))
    doc = pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name.Document, P=root, K=Array()))
    root.K = Array([doc])
    lst = pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name.L, P=doc, K=Array()))
    parents = Array()
    for i, (kind, tag, _) in enumerate(rows):
        el = pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name(tag), Pg=page.obj, K=i))
        if kind == "li":
            li = pdf.make_indirect(
                Dictionary(Type=Name.StructElem, S=Name.LI, P=lst, K=Array([el]))
            )
            el.P = li
            lst.K.append(li)
            if lst not in [k for k in doc.K]:
                doc.K.append(lst)
        else:
            el.P = doc
            doc.K.append(el)
        parents.append(el)
    root.ParentTree = pdf.make_indirect(Dictionary(Nums=Array([0, parents])))
    root.ParentTreeNextKey = 1
    page.obj.StructParents = 0
    pdf.Root.StructTreeRoot = root
    pdf.Root.MarkInfo = Dictionary(Marked=True)
    pdf.save(path)
    return path


def _headings(path: Path) -> list[tuple[str, str]]:
    """(type, text) of every heading, in tree order."""
    texts = _page_text_by_mcid(_page_infos(path)[0])
    return [
        (e.std, " ".join(texts.get(r.mcid, "") for r in e.mcrs).strip())
        for e in read_tree(path).elements
        if e.std.startswith("H")
    ]


def test_render_mode_follows_q_and_q(tmp_path: Path) -> None:
    pdf = pikepdf.new()
    page = pdf.add_blank_page()
    page.obj.Contents = pdf.make_stream(
        b"q 2 Tr BT /F1 9 Tf (a) Tj ET Q BT /F1 9 Tf (b) Tj ET BT 6 Tr (c) Tj ET"
    )
    _, ops = read_ops(page)
    assert [o.render_mode for o in ops if o.kind == "text"] == [2, 0, 6]


def test_agenda_gets_headings_inside_the_author_tags(tmp_path: Path) -> None:
    src = make_agenda(tmp_path / "agenda.pdf")
    a = assess(src)
    assert a.route == "repair"
    dst = tmp_path / "out.pdf"
    plan = repair(src, dst, a)
    heads = _headings(dst)
    assert heads == [
        ("H1", "CITY PLANNING COMMISSION"),
        ("H2", "1. CALL TO ORDER"),
        ("H2", "2. PUBLIC COMMENT"),
        ("H3", "2.1 Approval of the May Minutes"),
        ("H4", "Background"),
    ]
    items = {i.text.split(": ", 1)[1]: i for i in plan.items if i.kind == "new_heading"}
    assert items["Background"].confirmed is False  # underlined, mixed case: the reviewer checks
    assert items["1. CALL TO ORDER"].confirmed is True
    assert plan.changes["headings added from the author's paragraphs"] == 5
    # the list stays a list: the heading is inside the list item body
    tree = read_tree(dst)
    lbody = [e for e in tree.elements if e.std == "LBody"]
    assert [c.std for e in lbody for c in e.children] == ["H2", "H2"]
    assert all(not e.mcrs for e in lbody)
    check_parent_tree(dst)
    assert drawing_equivalent(src, dst) == []


def test_reviewer_turns_a_heading_back_into_a_paragraph(tmp_path: Path) -> None:
    src = make_agenda(tmp_path / "agenda.pdf")
    first = repair(src, tmp_path / "a.pdf", assess(src))
    background = next(i for i in first.items if i.text.endswith("Background"))
    call = next(i for i in first.items if i.text.endswith("CALL TO ORDER"))
    edited = apply_repair_edits(first, RepairEdits(headings={background.id: False}))
    assert edited.kept_as_text == [background.id]
    again = repair(src, tmp_path / "b.pdf", assess(src), edited)
    assert ("H4", "Background") not in _headings(tmp_path / "b.pdf")
    redo = next(i for i in again.items if i.id == background.id)
    assert redo.undone and redo.open() is None
    # and back again; a list item body can be turned back too
    edited = apply_repair_edits(edited, RepairEdits(headings={background.id: True, call.id: False}))
    repair(src, tmp_path / "c.pdf", assess(src), edited)
    heads = _headings(tmp_path / "c.pdf")
    assert ("H4", "Background") in heads or ("H3", "Background") in heads
    assert not any(t == "1. CALL TO ORDER" for _, t in heads)
    check_parent_tree(tmp_path / "c.pdf")


def test_only_headings_can_be_turned_back(tmp_path: Path) -> None:
    plan = repair(make_agenda(tmp_path / "a.pdf"), tmp_path / "b.pdf", assess(tmp_path / "a.pdf"))
    plan.items.append(plan.items[0].model_copy(update={"id": "r99", "kind": "figure_alt"}))
    for bad in ("r99", "r404"):
        with pytest.raises(EditError):
            apply_repair_edits(plan, RepairEdits(headings={bad: False}))


def test_generic_h_in_the_tree_means_no_numbered_headings_are_added(tmp_path: Path) -> None:
    src = make_agenda(tmp_path / "agenda.pdf", generic_h=True)
    plan = repair(src, tmp_path / "out.pdf", assess(src))
    assert not [i for i in plan.items if i.kind == "new_heading"]


def test_author_headings_guide_what_is_added(tmp_path: Path) -> None:
    # The author tagged three bold 12-point lines as H2: only paragraphs in that style are
    # added (at H2), and nothing in a style the author never used for a heading, except a
    # title in bigger type above their first heading.
    src = make_agenda(tmp_path / "agenda.pdf", author_heads=3)
    plan = repair(src, tmp_path / "out.pdf", assess(src))
    added = [i.text for i in plan.items if i.kind == "new_heading"]
    assert added[0] == "H1, a title above the author's headings: CITY PLANNING COMMISSION"
    assert len(added) > 1 and all("like the author's headings" in t for t in added[1:])
    assert not any(t.endswith("Background") for t in added)


def _elem(text: str, size: float = 12, *, bold: bool = False, inside: frozenset[str] = frozenset(),
          x: float = 72, key: int = 0) -> TextElem:  # fmt: skip
    chars, cx = [], x
    for ch in text:
        w = size * 0.5
        chars.append(Char(ch, cx, 500, cx + w, 500 + size, size,
                          "Helvetica-Bold" if bold else "Helvetica", key))  # fmt: skip
        cx += w
    return TextElem(key, "P", 0, chars, 612, 792, inside=inside).measure()


@pytest.mark.parametrize(
    ("text", "kw", "want"),
    [
        ("1. CALL TO ORDER", {"bold": True}, True),
        ("5.1 Approval of the minutes", {"bold": True}, True),
        ("EXECUTIVE SUMMARY:", {"bold": True}, True),
        ("A much longer label that ends in a colon and is bold:", {"bold": True}, None),
        ("Location: Council Chamber", {"bold": True}, False),
        ("The meeting starts at seven.", {"bold": True}, None),
        ("Figure 1. Location Map", {"bold": True}, None),
        ("Table 2. Fees", {"bold": True}, None),
        ("- END -", {"bold": True}, None),
        ("Plain text line", {}, None),
        ("Total units", {"bold": True, "inside": frozenset({"TD", "TR", "Table"})}, None),
        ("Annual report", {"size": 18}, True),
    ],
)
def test_classify(text: str, kw: dict, want: bool | None) -> None:
    c = classify(_elem(text, **kw), 12)
    assert (c.sure if c is not None else None) == want


def test_a_bold_body_text_is_not_a_heading() -> None:
    # every paragraph bold: bold marks nothing out
    elems = [_elem(f"{i}. ITEM {i}", bold=True, key=i) for i in range(1, 4)]
    elems += [_elem(LONG, bold=True, key=10 + i) for i in range(6)]
    assert find_headings(elems) == []


@pytest.mark.parametrize(
    "text",
    ["e-mail: pip@ed.ac.uk", "api.govinfo.gov", "https://example.org/agenda", "olivier@ulb.be"],
)
def test_addresses_are_not_headings(text: str) -> None:
    assert classify(_elem(text, size=18), 12) is None


def test_numbers_and_repeats() -> None:
    pm = classify(_elem("2 pm to 4 pm", bold=True), 12)
    assert pm is not None and pm.depth == 0 and not pm.sure  # a bold line, not a numbered item
    assert classify(_elem("12. ADJOURNMENT", bold=True), 12).depth == 1  # type: ignore[union-attr]
    assert classify(_elem("5.1.2 Development Fees", bold=True), 12).depth == 3  # type: ignore[union-attr]
    # the same big word on every slide is part of a picture, not a section
    body = [_elem(LONG, key=10 + i) for i in range(6)]
    words = [_elem("ACCESSIBLE", size=24, key=i) for i in range(3)]
    assert find_headings([*words, *body]) == []
