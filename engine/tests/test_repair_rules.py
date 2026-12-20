"""Rules the author's tags break, fixed in the tree (structure/repair_rules.py), and the other
fixes for the failures left after the engine (docs/decisions/0013)."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from a11y_engine.pdf import embed_fonts as ef
from a11y_engine.pdf.font_programs import add_missing_glyphs
from a11y_engine.pdf.settings_fix import apply_settings_fixes
from a11y_engine.pipeline.explain import explain
from a11y_engine.structure.retag import assess, repair
from a11y_engine.structure.tree import read_tree
from a11y_engine.structure.verify import drawing_equivalent, visual_diff
from a11y_engine.verapdf import RuleResult, VeraReport

Spec = tuple[str, list[Any]]  # (type, kids): a kid is an MCID, a Spec, or ("OBJR", annot index)


def _text(x: float, y: float, s: str, size: float = 11) -> str:
    return f"BT /F1 {size} Tf {x} {y} Td ({s}) Tj ET"


def build(
    path: Path,
    content: list[str],
    tree: list[Spec],
    links: list[tuple[float, float, float, float]] | None = None,
    parent_tree: bool = True,
    skip_in_parent_tree: set[int] | None = None,
) -> Path:
    """A one-page tagged file. `content` holds raw operators (with their marks); the tree's
    integer kids are MCIDs on the page."""
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(612, 792))
    font = pdf.make_indirect(
        Dictionary(
            Type=Name.Font,
            Subtype=Name.Type1,
            BaseFont=Name.Helvetica,
            Encoding=Name.WinAnsiEncoding,
        )
    )
    page.obj.Resources = Dictionary(Font=Dictionary(F1=font))
    page.obj.Contents = pdf.make_stream("\n".join(content).encode("latin-1"))
    annots = []
    for i, rect in enumerate(links or []):
        annots.append(
            pdf.make_indirect(
                Dictionary(
                    Type=Name.Annot,
                    Subtype=Name.Link,
                    Rect=Array(list(rect)),
                    Border=Array([0, 0, 0]),
                    Contents=String(f"Link {i}"),
                    A=Dictionary(S=Name.URI, URI=String(f"https://example.org/{i}")),
                )
            )
        )
    if annots:
        page.obj.Annots = Array(annots)
    root = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot))
    doc = pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name.Document, P=root, K=Array()))
    root.K = Array([doc])
    owners: dict[int, Dictionary] = {}
    nums: list[Any] = []
    next_key = 1

    def make(spec: Spec, parent: Dictionary) -> Dictionary:
        nonlocal next_key
        kind, kids = spec
        el = pdf.make_indirect(
            Dictionary(Type=Name.StructElem, S=Name("/" + kind), P=parent, Pg=page.obj, K=Array())
        )
        for k in kids:
            if isinstance(k, int):
                el.K.append(k)
                owners[k] = el
            elif k[0] == "OBJR":
                annot = annots[k[1]]
                el.K.append(Dictionary(Type=Name.OBJR, Obj=annot, Pg=page.obj))
                annot.StructParent = next_key
                nums.extend([next_key, el])
                next_key += 1
            else:
                el.K.append(make(k, el))
        return el

    for spec in tree:
        doc.K.append(make(spec, doc))
    if parent_tree:
        arr = Array()
        for m in range(max(owners, default=-1) + 1):
            skip = skip_in_parent_tree or set()
            arr.append(owners[m] if m in owners and m not in skip else None)
        nums[:0] = [0, arr]
        page.obj.StructParents = 0
    root.ParentTree = pdf.make_indirect(Dictionary(Nums=Array(nums)))
    root.ParentTreeNextKey = next_key
    pdf.Root.StructTreeRoot = root
    pdf.Root.MarkInfo = Dictionary(Marked=True)
    pdf.save(path)
    return path


def run_repair(src: Path, tmp_path: Path) -> tuple[Path, Any]:
    out = tmp_path / "out.pdf"
    a = assess(src)
    assert a.route == "repair"
    plan = repair(src, out, a)
    assert drawing_equivalent(src, out) == []
    assert visual_diff(src, out) == []
    return out, plan


def kinds(el: Any) -> list[str]:
    return [c.s for c in el.children]


def mc(tag: str, mcid: int, body: str) -> str:
    return f"/{tag} <</MCID {mcid}>> BDC {body} EMC"


def parent_of(path: Path, mcid: int) -> str:
    with pikepdf.open(path) as pdf:
        nums = pdf.Root.StructTreeRoot.ParentTree.Nums
        pt = {int(nums[i]): nums[i + 1] for i in range(0, len(nums), 2)}
        el = pt[int(pdf.pages[0].obj.StructParents)][mcid]
        return str(el.S)[1:] if isinstance(el, Dictionary) else ""


# ------------------------------------------------------------------ children


def test_figures_and_paragraphs_straight_in_a_row_become_cells(tmp_path: Path) -> None:
    content = [
        mc("TH", 0, _text(72, 700, "Name")),
        mc("TH", 1, _text(300, 700, "Logo")),
        mc("P", 2, _text(72, 680, "Acme")),
        mc("Figure", 3, "0.5 g 300 670 40 20 re f"),
    ]
    tree = [("Table", [("TR", [("TH", [0]), ("TH", [1])]), ("TR", [("P", [2]), ("Figure", [3])])])]
    out, plan = run_repair(build(tmp_path / "in.pdf", content, tree), tmp_path)
    t = read_tree(out)
    rows = [e for e in t.elements if e.std == "TR"]
    assert kinds(rows[1]) == ["TD", "TD"]
    assert [kinds(c) for c in rows[1].children] == [["P"], ["Figure"]]
    assert plan.changes["table row children put in cells"] == 2
    assert any(i.kind == "structure_fix" for i in plan.items)


def test_list_item_children_go_into_the_body(tmp_path: Path) -> None:
    content = [
        mc("Lbl", 0, _text(72, 700, "1.")),
        mc("LBody", 1, _text(90, 700, "First item")),
        mc("Link", 2, _text(170, 700, "see more")),
        mc("Lbl", 3, _text(72, 680, "2.")),
        mc("Reference", 4, _text(90, 680, "Second item")),
    ]
    tree = [
        (
            "L",
            [
                ("LI", [("Lbl", [0]), ("LBody", [1]), ("Link", [2])]),
                ("LI", [("Lbl", [3]), ("Reference", [4])]),
            ],
        )
    ]
    out, _ = run_repair(build(tmp_path / "in.pdf", content, tree), tmp_path)
    items = [e for e in read_tree(out).elements if e.std == "LI"]
    assert kinds(items[0]) == ["Lbl", "LBody"]
    assert kinds(items[0].children[1]) == ["Link"]
    assert kinds(items[1]) == ["Lbl", "LBody"]
    assert kinds(items[1].children[1]) == ["Reference"]


def test_a_link_tagged_inside_a_paragraph_gets_a_link_element(tmp_path: Path) -> None:
    content = [mc("P", 0, _text(72, 700, "Read the report at example.org now."))]
    tree = [("P", [0, ("OBJR", 0)])]
    src = build(tmp_path / "in.pdf", content, tree, links=[(150, 695, 250, 712)])
    out, plan = run_repair(src, tmp_path)
    p = next(e for e in read_tree(out).elements if e.std == "P")
    assert kinds(p) == ["Link"]
    assert plan.changes["links given a Link element"] == 1
    with pikepdf.open(out) as pdf:
        annot = pdf.pages[0].obj.Annots[0]
        nums = pdf.Root.StructTreeRoot.ParentTree.Nums
        pt = {int(nums[i]): nums[i + 1] for i in range(0, len(nums), 2)}
        assert Name.Link == pt[int(annot.StructParent)].S


# ------------------------------------------------------------------ table rows


def _grid_table(tmp_path: Path) -> Path:
    content = [
        mc("TH", 0, _text(150, 700, "First")),
        mc("TH", 1, _text(300, 700, "Second")),
        mc("TH", 2, _text(450, 700, "Third")),
        mc("TD", 3, _text(72, 680, "Group label across the table")),
        mc("TD", 4, _text(150, 660, "1")),
        mc("TD", 5, _text(300, 660, "2")),
        mc("TD", 6, _text(450, 660, "3")),
        mc("TD", 7, _text(300, 640, "5")),
        mc("TD", 8, _text(450, 640, "6")),
    ]
    tree = [
        (
            "Table",
            [
                ("TR", [("TH", [0]), ("TH", [1]), ("TH", [2])]),
                ("TR", [("TD", [3])]),
                ("TR", [("TD", [4]), ("TD", [5]), ("TD", [6])]),
                ("TR", [("TD", [7]), ("TD", [8])]),
            ],
        )
    ]
    return build(tmp_path / "in.pdf", content, tree)


def _row_texts(path: Path) -> list[list[str]]:
    from a11y_engine.structure.retag import _table_attr
    from a11y_engine.structure.tree import read_from

    out = []
    with pikepdf.open(path) as pdf:
        for e in read_from(pdf).elements:
            if e.std != "TR":
                continue
            row = []
            for c in e.children:
                span = _table_attr(c, "/ColSpan")
                mcids = [r.mcid for r in c.mcrs]
                row.append(f"{c.std}{mcids[0] if mcids else '-'}{'x' + str(span) if span else ''}")
            out.append(row)
    return out


def test_rows_line_up_by_where_their_cells_sit(tmp_path: Path) -> None:
    out, plan = run_repair(_grid_table(tmp_path), tmp_path)
    assert _row_texts(out) == [
        ["TH0", "TH1", "TH2"],
        ["TD3x3"],
        ["TD4", "TD5", "TD6"],
        ["TD-", "TD7", "TD8"],  # the empty cell sits where the page shows nothing
    ]
    assert plan.changes["one-cell table rows spanned across the table"] == 1
    assert plan.changes["empty cells added to short table rows"] == 1
    assert sum(i.kind == "structure_fix" for i in plan.items) == 2


def test_a_short_row_without_positions_is_left_for_the_reviewer(tmp_path: Path) -> None:
    content = [
        mc("TH", 0, _text(150, 700, "First")),
        mc("TH", 1, _text(300, 700, "Second")),
        mc("TH", 2, _text(450, 700, "Third")),
        "/TD <</MCID 3>> BDC EMC",  # cells that draw nothing: no position to go by
        "/TD <</MCID 4>> BDC EMC",
    ]
    tree = [
        (
            "Table",
            [("TR", [("TH", [0]), ("TH", [1]), ("TH", [2])]), ("TR", [("TD", [3]), ("TD", [4])])],
        )
    ]
    out, plan = run_repair(build(tmp_path / "in.pdf", content, tree), tmp_path)
    assert _row_texts(out)[1] == ["TD3", "TD4"]
    assert any("check the columns" in i.text for i in plan.items)


def test_a_short_row_of_empty_cells_is_filled_up(tmp_path: Path) -> None:
    content = [
        mc("TH", 0, _text(150, 700, "First")),
        mc("TH", 1, _text(300, 700, "Second")),
        mc("TH", 2, _text(450, 700, "Third")),
        mc("TD", 3, _text(150, 660, "1")),
        mc("TD", 4, _text(300, 660, "2")),
        mc("TD", 5, _text(450, 660, "3")),
    ]
    tree = [
        (
            "Table",
            [
                ("TR", [("TH", [0]), ("TH", [1]), ("TH", [2])]),
                ("TR", [("TD", []), ("TD", [])]),
                ("TR", [("TD", [3]), ("TD", [4]), ("TD", [5])]),
            ],
        )
    ]
    out, _ = run_repair(build(tmp_path / "in.pdf", content, tree), tmp_path)
    assert _row_texts(out)[1] == ["TD-", "TD-", "TD-"]


# ------------------------------------------------------------------ marks and the parent tree


def test_decoration_the_author_tagged_twice_leaves_the_tree(tmp_path: Path) -> None:
    content = [
        "/Artifact <</MCID 0>> BDC 0.9 g 72 690 200 20 re f EMC",
        mc("P", 1, _text(72, 700, "Shaded cell text")),
    ]
    tree = [("Table", [("TR", [("TD", [("Artifact", [0]), ("P", [1])])])])]
    out, plan = run_repair(build(tmp_path / "in.pdf", content, tree), tmp_path)
    t = read_tree(out)
    assert not [e for e in t.elements if e.s == "Artifact"]
    assert parent_of(out, 0) == ""
    assert plan.changes["decoration taken out of the tree"] == 1


def test_a_blank_mark_inside_tagged_text_joins_its_element(tmp_path: Path) -> None:
    content = [
        "/P <</MCID 0>> BDC BT /F1 11 Tf 72 700 Td (Before) Tj /Span <<>> BDC ( ) Tj EMC"
        " (after) Tj ET EMC",
    ]
    out, plan = run_repair(build(tmp_path / "in.pdf", content, [("P", [0])]), tmp_path)
    with pikepdf.open(out) as pdf:
        marks = [
            it.operands
            for it in pikepdf.parse_content_stream(pdf.pages[0])
            if str(it.operator) == "BDC"
        ]
    assert int(marks[1][1].MCID) == 1 and str(marks[1][0]) == "/Span"
    assert parent_of(out, 1) == "P"
    assert plan.changes["blank marked content inside tagged content tagged"] == 1


def test_a_mark_with_letters_inside_tagged_text_is_left_alone(tmp_path: Path) -> None:
    content = [
        "/P <</MCID 0>> BDC BT /F1 11 Tf 72 700 Td (Before) Tj /Span <</Lang (fr)>> BDC (oui) Tj"
        " EMC ET EMC",
    ]
    _, plan = run_repair(build(tmp_path / "in.pdf", content, [("P", [0])]), tmp_path)
    assert "blank marked content inside tagged content tagged" not in plan.changes


def test_parent_tree_gaps_are_filled_from_the_tree(tmp_path: Path) -> None:
    content = [mc("P", 0, _text(72, 700, "One")), mc("P", 1, _text(72, 680, "Two"))]
    src = build(tmp_path / "in.pdf", content, [("P", [0]), ("P", [1])], skip_in_parent_tree={1})
    out, plan = run_repair(src, tmp_path)
    assert parent_of(out, 1) == "P"
    assert plan.changes["parent tree entries filled in"] == 1


# ------------------------------------------------------------------ settings


def test_layer_configurations_get_a_name(tmp_path: Path) -> None:
    pdf = pikepdf.new()
    pdf.add_blank_page()
    ocg = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("Layer")))
    pdf.Root.OCProperties = Dictionary(
        OCGs=Array([ocg]), D=Dictionary(ON=Array([ocg])), Configs=Array([Dictionary()])
    )
    src = tmp_path / "in.pdf"
    pdf.save(src)
    rep = apply_settings_fixes(src, tmp_path / "out.pdf", "in.pdf")
    with pikepdf.open(tmp_path / "out.pdf") as out:
        oc = out.Root.OCProperties
        assert str(oc.D.Name) == "Default layers" and str(oc.Configs[0].Name) == "Layer set 1"
        assert list(oc.D.ON) == [oc.OCGs[0]]
    assert any(c.rule == "layer_config_names" for c in rep.changes)


# ------------------------------------------------------------------ fonts


NIMBUS = "NimbusSans-Regular"


def _nimbus() -> Path:
    path = ef.available_fonts().get(NIMBUS)
    if path is None:
        pytest.skip("fonts-urw-base35 is not installed")
    return path


def _cff_without(path: Path, text: str, drop: str) -> bytes:
    from fontTools import subset
    from fontTools.ttLib import TTFont

    tt = TTFont(str(path))
    opts = subset.Options()
    opts.glyph_names = True
    opts.notdef_outline = False
    sub = subset.Subsetter(opts)
    sub.populate(unicodes=sorted({ord(c) for c in text} - {ord(drop)}))
    sub.subset(tt)
    return bytes(tt["CFF "].compile(tt))


def test_a_missing_space_is_added_to_a_cff_font(tmp_path: Path) -> None:
    text = "Words with spaces"
    cff = _cff_without(_nimbus(), text, " ")
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(612, 792))
    ff = pdf.make_stream(cff)
    ff.Subtype = Name.Type1C
    widths = ef._afm_widths("Helvetica") or {}
    font = pdf.make_indirect(
        Dictionary(
            Type=Name.Font,
            Subtype=Name.Type1,
            BaseFont=Name("/ABCDEF+NimbusSans-Regular"),
            Encoding=Name.WinAnsiEncoding,
            FirstChar=32,
            LastChar=126,
            Widths=Array([round(widths.get(ef._WIN.get(c, ""), 0)) for c in range(32, 127)]),
            FontDescriptor=pdf.make_indirect(
                Dictionary(
                    Type=Name.FontDescriptor,
                    FontName=Name("/ABCDEF+NimbusSans-Regular"),
                    Flags=32,
                    FontBBox=Array([0, -200, 1000, 900]),
                    ItalicAngle=0,
                    Ascent=700,
                    Descent=-200,
                    CapHeight=700,
                    StemV=80,
                    FontFile3=ff,
                )
            ),
        )
    )
    page.obj.Resources = Dictionary(Font=Dictionary(F1=font))
    page.obj.Contents = pdf.make_stream(f"BT /F1 24 Tf 72 700 Td ({text}) Tj ET".encode())
    src = tmp_path / "in.pdf"
    pdf.save(src)
    rep = add_missing_glyphs(src, tmp_path / "out.pdf")
    assert [(f.font, f.glyphs) for f in rep.fixed] == [("NimbusSans-Regular", ["space"])]
    assert visual_diff(src, tmp_path / "out.pdf", scale=3.0) == []
    from fontTools.cffLib import CFFFontSet

    with pikepdf.open(tmp_path / "out.pdf") as out:
        data = out.pages[0].obj.Resources.Font.F1.FontDescriptor.FontFile3.read_bytes()
    cs = CFFFontSet()
    cs.decompile(io.BytesIO(data), None)
    top = cs[cs.fontNames[0]]
    from fontTools.pens.boundsPen import BoundsPen

    glyph = top.CharStrings["space"]
    pen = BoundsPen(None)
    glyph.draw(pen)
    assert pen.bounds is None  # draws nothing
    assert glyph.width == 278  # Helvetica's space, as /Widths states


def test_times_falls_back_to_urw_when_liberation_has_another_width(tmp_path: Path) -> None:
    if "NimbusRoman-Regular" not in ef.available_fonts():
        pytest.skip("fonts-urw-base35 is not installed")
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(612, 792))
    font = pdf.make_indirect(
        Dictionary(
            Type=Name.Font,
            Subtype=Name.Type1,
            BaseFont=Name("/Times-Roman"),
            Encoding=Name.WinAnsiEncoding,
        )
    )
    page.obj.Resources = Dictionary(Font=Dictionary(F1=font))
    # \265 is the micro sign in WinAnsi: 500 wide in Times, 576 in Liberation Serif
    page.obj.Contents = pdf.make_stream(b"BT /F1 12 Tf 72 700 Td (Dose 5 \265g per day) Tj ET")
    src = tmp_path / "in.pdf"
    pdf.save(src)
    rep = ef.embed_fonts_checked(src, tmp_path / "out.pdf")
    assert [d.stem for d in rep.embedded] == ["NimbusRoman-Regular"]
    with pikepdf.open(tmp_path / "out.pdf") as out:
        f = out.pages[0].obj.Resources.Font.F1
        assert f.Subtype == Name.Type1 and f.FontDescriptor.FontFile3.Subtype == Name.Type1C
    assert drawing_equivalent(src, tmp_path / "out.pdf") == []


# ------------------------------------------------------------------ what is left


def test_every_rule_still_failing_is_explained() -> None:
    after = VeraReport(
        profile="PDF/UA-1",
        passed_all=False,
        passed_rules=100,
        failed_rules=3,
        failed=[
            RuleResult("6.1", 1, 1, "header"),
            RuleResult("7.99", 1, 2, "A new rule."),
            RuleResult("5", 1, 1, "identifier"),
        ],
    )
    notes = explain(after)
    assert len(notes) == 3
    assert "rule 6.1-1" in notes[0] and "PDF 2.0" in notes[0]
    assert "rule 7.99-1" in notes[1] and "A new rule" in notes[1]
    assert "identifier" in notes[2]
    assert explain(VeraReport("PDF/UA-1", True, 100, 0)) == []
