"""Files that already have tags: repair in place, rebuild when too little is tagged."""

import os
import shutil
from pathlib import Path

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name, String

from a11y_engine.structure.content import read_pages
from a11y_engine.structure.layout import analyse
from a11y_engine.structure.plan import PLACEHOLDER_ALT
from a11y_engine.structure.retag import (
    RepairPlan,
    assess,
    carry_alts,
    guess_role,
    has_tag_marks,
    repair,
    strip_tags,
)
from a11y_engine.structure.tree import read_tree
from a11y_engine.structure.verify import drawing_equivalent, visual_diff

SHOWCASE = Path(__file__).resolve().parents[2] / "docs" / "showcase" / "before"


def _font(pdf: pikepdf.Pdf) -> Dictionary:
    return pdf.make_indirect(
        Dictionary(
            Type=Name.Font,
            Subtype=Name.Type1,
            BaseFont=Name.Helvetica,
            Encoding=Name.WinAnsiEncoding,
        )
    )


def _text(x: float, y: float, size: float, s: str) -> str:
    return f"BT /F1 {size} Tf {x} {y} Td ({s}) Tj ET"


def make_tagged(
    path: Path,
    *,
    tagged_share: str = "most",
    table: bool = False,
    figure_alt: str = "",
) -> Path:
    """A one-page file tagged the way exports often are: partly.

    Tagged: a heading (H1), a paragraph under a custom unmapped type, a heading that skips a
    level (H3), a figure, a note without an ID, optionally a table. Not tagged: a running
    header, a paragraph, a rule line, and a link annotation outside the tree.
    """
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(612, 792))
    img = pikepdf.Stream(pdf, bytes([90] * 16))
    img.Type, img.Subtype = Name.XObject, Name.Image
    img.Width, img.Height, img.BitsPerComponent = 4, 4, 8
    img.ColorSpace = Name.DeviceGray
    page.obj.Resources = Dictionary(Font=Dictionary(F1=_font(pdf)), XObject=Dictionary(Im1=img))
    mc = [
        ("/H1", _text(72, 700, 20, "Annual report")),
        (
            "/BodyText",
            "BT /F1 11 Tf 72 660 Td 13 TL (The first paragraph is tagged by the author, as most) Tj"
            " T* (of the text in exported files is. It runs over three lines so the tree holds) Tj"
            " T* (most of the words on the page, the way it does in real files.) Tj ET",
        ),
        ("/H3", _text(72, 610, 14, "Skipped level")),
        ("/Figure", "q 200 0 0 120 72 450 cm /Im1 Do Q"),
        ("/Note", _text(72, 420, 9, "1. A footnote.")),
    ]
    if table:
        mc.append(("/TD", _text(72, 380, 11, "Cell one")))
    untagged = [
        _text(72, 760, 9, "Running header"),
        _text(72, 300, 11, "This paragraph was left out of the tree by the exporter."),
        _text(72, 280, 11, "Read more at example.org today."),
        "0.5 w 72 250 m 540 250 l S",
    ]
    if tagged_share == "little":
        # most text untagged: only the heading keeps its mark
        untagged += [
            _text(72, 230 - 14 * i, 11, f"Loose line number {i} of text.") for i in range(12)
        ]
    ops: list[str] = []
    for i, (tag, body) in enumerate(mc):
        ops.append(f"{tag} <</MCID {i}>> BDC {body} EMC")
    ops.extend(untagged)
    page.obj.Contents = pdf.make_stream("\n".join(ops).encode("latin-1"))
    link = pdf.make_indirect(
        Dictionary(
            Type=Name.Annot,
            Subtype=Name.Link,
            Rect=Array([72, 276, 300, 292]),
            Border=Array([0, 0, 0]),
            A=Dictionary(S=Name.URI, URI=String("https://example.org/report")),
        )
    )
    page.obj.Annots = Array([link])

    root = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot))
    doc = pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name.Document, P=root, K=Array()))
    root.K = Array([doc])
    parents = Array()
    for i, (tag, _) in enumerate(mc):
        el = Dictionary(Type=Name.StructElem, S=Name(tag), P=doc, Pg=page.obj, K=i)
        if tag == "/Figure" and figure_alt:
            el.Alt = String(figure_alt)
        el = pdf.make_indirect(el)
        if tag == "/TD":
            tr = pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name.TR, K=Array([el])))
            tbl = pdf.make_indirect(
                Dictionary(Type=Name.StructElem, S=Name.Table, P=doc, K=Array([tr]))
            )
            tr.P, el.P = tbl, tr
            doc.K.append(tbl)
        else:
            doc.K.append(el)
        parents.append(el)
    if tagged_share == "little":
        # the author's tree holds the heading (and the table) only
        doc.K = Array([k for k in doc.K if str(k.S) in ("/H1", "/Table")])
    root.ParentTree = pdf.make_indirect(Dictionary(Nums=Array([0, parents])))
    root.ParentTreeNextKey = 1
    page.obj.StructParents = 0
    pdf.Root.StructTreeRoot = root
    pdf.Root.MarkInfo = Dictionary(Marked=True)
    pdf.save(path)
    return path


def untagged_ops(path: Path) -> list[str]:
    """Visible content still outside both the tree and artifacts."""
    out = []
    for page in read_pages(path):
        by_op = {}
        for c in page.chars:
            by_op.setdefault(c.op, []).append(c.text)
        for o in page.ops:
            if o.in_artifact or o.in_tagged:
                continue
            if o.kind == "text" and not "".join(by_op.get(o.index, [])).strip():
                continue
            out.append(f"{o.kind}:{''.join(by_op.get(o.index, []))}")
    return out


def check_parent_tree(path: Path) -> None:
    """Every MCID on every page maps, through the parent tree, to the element that owns it."""
    with pikepdf.open(path) as pdf:
        root = pdf.Root.StructTreeRoot
        nums = root.ParentTree.Nums
        pt = {int(nums[i]): nums[i + 1] for i in range(0, len(nums), 2)}
        for page in pdf.pages:
            arr = pt[int(page.obj.StructParents)]
            for item in pikepdf.parse_content_stream(page, "BDC"):
                props = item.operands[1]
                if isinstance(props, Dictionary) and "/MCID" in props:
                    el = arr[int(props.MCID)]
                    k = el.K
                    kids = list(k) if isinstance(k, Array) else [k]
                    assert int(props.MCID) in [
                        int(x) for x in kids if not isinstance(x, Dictionary)
                    ]
        for page in pdf.pages:
            for annot in page.obj.get("/Annots", []):
                el = pt[int(annot.StructParent)]
                assert any(isinstance(x, Dictionary) and x.get("/Obj") == annot for x in el.K)


def test_assess_prefers_repair_when_most_text_is_tagged(tmp_path: Path) -> None:
    a = assess(make_tagged(tmp_path / "a.pdf"))
    assert a.route == "repair"
    assert a.coverage is not None and 0.5 < a.coverage < 1


def test_assess_rebuilds_thin_tags_but_never_drops_a_table(tmp_path: Path) -> None:
    thin = assess(make_tagged(tmp_path / "thin.pdf", tagged_share="little"))
    assert thin.route == "rebuild" and "%" in thin.reason
    keep = assess(make_tagged(tmp_path / "t.pdf", tagged_share="little", table=True))
    assert keep.route == "repair" and "table" in keep.reason


def test_repair_changes_nothing_on_the_page_and_tags_everything(tmp_path: Path) -> None:
    src = make_tagged(tmp_path / "in.pdf", table=True)
    dst = tmp_path / "out.pdf"
    plan = repair(src, dst, assess(src))
    assert drawing_equivalent(src, dst) == []
    assert visual_diff(src, dst) == []
    assert untagged_ops(src)  # the starting point really is partly tagged
    assert untagged_ops(dst) == []
    check_parent_tree(dst)
    assert plan.kept["Table"] == 1 and plan.kept["TD"] == 1


def test_repair_decisions(tmp_path: Path) -> None:
    src = make_tagged(tmp_path / "in.pdf")
    dst = tmp_path / "out.pdf"
    plan = repair(src, dst, assess(src))
    tree = read_tree(dst)
    types = [e.std for e in tree.elements]
    # running header became an artifact; the loose paragraphs became P after the author's text
    assert plan.changes["untagged headers made artifacts"] == 1
    assert plan.changes["untagged text made paragraphs"] == 2
    assert plan.changes["untagged drawing operators made artifacts"] == 1
    # the custom type has a standard meaning now
    assert tree.rolemap["BodyText"] == "P"
    # H1 then H3 becomes H1 then H2
    assert [t for t in types if t.startswith("H")] == ["H1", "H2"]
    # the link is in the tree, inside the new paragraph, with a description
    link = next(e for e in tree.elements if e.std == "Link")
    assert link.parent is not None and link.parent.std == "P"
    with pikepdf.open(dst) as pdf:
        annot = pdf.pages[0].obj.Annots[0]
        assert str(annot.Contents) == "Read more at example.org today."
        note = next(e for e in pdf.Root.StructTreeRoot.K[0].K if str(e.get("/S")) == "/Note")
        assert str(note.ID) == "note-0"
        assert pikepdf.NameTree(pdf.Root.StructTreeRoot.IDTree)["note-0"] == note
    # the figure has no description: placeholder, and approval is blocked
    fig = next(e for e in tree.elements if e.std == "Figure")
    assert fig.alt == PLACEHOLDER_ALT
    open_items = plan.open_items()
    assert any("has no description" in i for i in open_items)
    assert any("now a paragraph" in i for i in open_items)


def test_repair_reading_order_keeps_new_text_next_to_its_neighbour(tmp_path: Path) -> None:
    src = make_tagged(tmp_path / "in.pdf")
    dst = tmp_path / "out.pdf"
    repair(src, dst, assess(src))
    with pikepdf.open(dst) as pdf:
        kids = list(pdf.Root.StructTreeRoot.K[0].K)
        types = [str(k.S) for k in kids]
    # author order kept; the two new paragraphs follow the note, in content order
    assert types == ["/H1", "/BodyText", "/H2", "/Figure", "/Note", "/P", "/P"]


def test_author_descriptions_are_kept(tmp_path: Path) -> None:
    src = make_tagged(tmp_path / "in.pdf", figure_alt="Bar chart of revenue by year")
    dst = tmp_path / "out.pdf"
    plan = repair(src, dst, assess(src))
    fig = next(e for e in read_tree(dst).elements if e.std == "Figure")
    assert fig.alt == "Bar chart of revenue by year"
    assert not any("has no description" in i for i in plan.open_items())


def test_reviewer_description_is_applied_on_rewrite(tmp_path: Path) -> None:
    src = make_tagged(tmp_path / "in.pdf")
    first = repair(src, tmp_path / "a.pdf", assess(src))
    fig_item = next(i for i in first.items if i.kind == "figure_alt")
    reviewed = RepairPlan(reviewed_alts={fig_item.id: "Photo of the new office"})
    second = repair(src, tmp_path / "b.pdf", assess(src), reviewed)
    fig = next(e for e in read_tree(tmp_path / "b.pdf").elements if e.std == "Figure")
    assert fig.alt == "Photo of the new office"
    assert not any("has no description" in i for i in second.open_items())


def test_rebuild_strips_marks_and_keeps_the_author_description(tmp_path: Path) -> None:
    src = make_tagged(tmp_path / "in.pdf", tagged_share="little", figure_alt="Logo")
    a = assess(src)
    assert a.route == "rebuild"
    stripped = tmp_path / "stripped.pdf"
    assert strip_tags(src, stripped) == 5
    assert drawing_equivalent(src, stripped) == []
    with pikepdf.open(stripped) as pdf:
        assert "/StructTreeRoot" not in pdf.Root
    assert not has_tag_marks(stripped)
    # the author's Figure is outside the thin tree, so there is no description to carry
    plan = analyse(read_pages(stripped))
    assert plan.supported
    assert carry_alts(plan, a) == 0


def test_rebuild_carries_descriptions_by_position(tmp_path: Path) -> None:
    src = make_tagged(tmp_path / "in.pdf", figure_alt="Company logo")
    a = assess(src)
    assert a.figure_alts and a.figure_alts[0][2] == "Company logo"
    stripped = tmp_path / "s.pdf"
    strip_tags(src, stripped)
    plan = analyse(read_pages(stripped))
    assert carry_alts(plan, a) == 1
    fig = next(b for b in plan.blocks() if b.role == "figure")
    assert fig.alt == "Company logo" and fig.alt_source == "author"


def test_marks_without_a_tree_are_rebuilt(tmp_path: Path) -> None:
    src = make_tagged(tmp_path / "in.pdf")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        del pdf.Root["/StructTreeRoot"]
        pdf.save(src)
    assert has_tag_marks(src)
    assert assess(src).route == "rebuild"


@pytest.mark.parametrize(
    ("name", "kids", "parent", "want"),
    [
        ("Heading 2", False, "Document", "H2"),
        ("HEAD_31", False, "Story", "P"),
        ("Footnote", False, "P", "Note"),
        ("HyphenSpan", False, "P", "Span"),
        ("InlineShape", False, "P", "Figure"),
        ("Story", True, "Document", "Sect"),
        ("Textbox", True, "Document", "Div"),
        ("MyStyle", True, "Document", "Div"),
        ("MyStyle", False, "P", "Span"),
        ("MyStyle", False, "Sect", "P"),
        ("Title", False, "Document", "H1"),
    ],
)
def test_guess_role(name: str, kids: bool, parent: str, want: str) -> None:
    assert guess_role(name, kids, parent)[0] == want


def test_pipeline_repairs_a_tagged_sample(samples: Path, tmp_path: Path, settings) -> None:
    from a11y_engine.pipeline import JobContext, run_pipeline

    work = tmp_path / "w"
    work.mkdir()
    src = samples / "2-tagged-picture-missing-description.pdf"
    ctx = JobContext("j", src.name, src, work, settings)
    by = {r.stage: r for r in run_pipeline(ctx)}
    assert by["layout"].data["route"] == "repair"
    assert by["structure"].status.value == "done", by["structure"].summary
    assert by["validate"].status.value == "done", by["validate"].summary
    integ = by["validate"].data["integrity"]
    assert integ["pages_with_changed_content"] == [] and integ["pages_rendering_differently"] == []
    rp = RepairPlan.model_validate_json(ctx.facts["repair_path"].read_text())
    assert any("has no description" in i for i in rp.open_items())
    assert by["review"].data["open_items"] == rp.open_items()


@pytest.mark.verapdf
@pytest.mark.parametrize(
    ("name", "left"),
    [
        ("Excerpt-DataGovernance.pdf", set()),
        # a font the engine never embeds (that could change the look), and so no identifier
        ("Clerk-Initial-Unique-ID.pdf", {"7.21.4.1-1", "5-1"}),
    ],
)
def test_real_verapdf_showcase_reports(name: str, left: set[str], tmp_path: Path, settings) -> None:
    from a11y_engine.pipeline import JobContext, run_pipeline

    cmd = os.environ.get("A11Y_VERAPDF_CMD")
    if not cmd:
        pytest.skip("A11Y_VERAPDF_CMD not set")
    settings.verapdf_cmd = cmd
    work = tmp_path / "w"
    work.mkdir()
    src = tmp_path / name
    shutil.copyfile(SHOWCASE / name, src)
    ctx = JobContext("j", name, src, work, settings)
    by = {r.stage: r for r in run_pipeline(ctx)}
    v = by["validate"]
    assert v.status.value == "done", v.summary
    assert {r["rule_id"] for r in v.data["after"]["failed"]} == left
    assert v.data["rules_newly_failing"] == []
    assert v.data["integrity"]["ok"]


def test_marks_inside_a_group_are_repaired_and_checked(tmp_path: Path) -> None:
    """A form XObject (a group of drawing operators) tagged inside through MCRs: what it
    leaves out is fixed inside the group, and the zero-change proof covers the group too."""
    src = make_tagged(tmp_path / "in.pdf")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        form = pikepdf.Stream(
            pdf,
            b"/P <</MCID 0>> BDC BT /F1 10 Tf 0 0 Td (Boxed text) Tj ET EMC 0 0 m 100 0 l S",
        )
        form.Type, form.Subtype = Name.XObject, Name.Form
        form.BBox = Array([0, 0, 200, 40])
        form.Resources = Dictionary(Font=page.obj.Resources.Font)
        form = pdf.make_indirect(form)
        page.obj.Resources.XObject.Fm1 = form
        page.contents_add(pdf.make_stream(b"q 1 0 0 1 300 600 cm /Fm1 Do Q"))
        doc = pdf.Root.StructTreeRoot.K[0]
        holder = pdf.make_indirect(
            Dictionary(
                Type=Name.StructElem,
                S=Name.P,
                P=doc,
                Pg=page.obj,
                K=Dictionary(Type=Name.MCR, Pg=page.obj, Stm=form, MCID=0),
            )
        )
        doc.K.append(holder)
        form.StructParents = 1
        pdf.Root.StructTreeRoot.ParentTree.Nums.extend([1, Array([holder])])
        pdf.Root.StructTreeRoot.ParentTreeNextKey = 2
        pdf.save(src)
    dst = tmp_path / "out.pdf"
    plan = repair(src, dst, assess(src))
    assert plan.changes["untagged drawings inside groups made artifacts"] == 1
    assert drawing_equivalent(src, dst) == [] and visual_diff(src, dst) == []
    with pikepdf.open(dst) as pdf:
        data = pdf.pages[0].obj.Resources.XObject.Fm1.read_bytes()
    assert b"/Artifact" in data and b"MCID 0" in data


def test_drawing_check_sees_changes_inside_groups(tmp_path: Path) -> None:
    src = make_tagged(tmp_path / "in.pdf")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        form = pdf.make_indirect(pikepdf.Stream(pdf, b"0 0 m 10 0 l S"))
        form.Type, form.Subtype, form.BBox = Name.XObject, Name.Form, Array([0, 0, 10, 10])
        pdf.pages[0].obj.Resources.XObject.Fm1 = form
        pdf.save(src)
    changed = tmp_path / "changed.pdf"
    with pikepdf.open(src) as pdf:
        pdf.pages[0].obj.Resources.XObject.Fm1.write(b"0 0 m 20 0 l S")
        pdf.save(changed)
    assert drawing_equivalent(src, changed) == [1]


def test_repair_that_breaks_validation_falls_back_to_settings_only(
    samples: Path, tmp_path: Path, settings, monkeypatch
) -> None:
    from a11y_engine.pipeline import JobContext, run_pipeline, stages

    def bad_repair(src, dst, assessment, reviewed=None):  # draws something new
        with pikepdf.open(src) as pdf:
            pdf.pages[0].contents_add(pdf.make_stream(b"0 0 m 50 50 l S"))
            pdf.save(dst)
        return RepairPlan()

    monkeypatch.setattr(stages, "repair", bad_repair)
    work = tmp_path / "w"
    work.mkdir()
    src = samples / "1-tagged-report.pdf"
    ctx = JobContext("j", src.name, src, work, settings)
    by = {r.stage: r for r in run_pipeline(ctx)}
    v = by["validate"]
    assert v.status.value == "done", v.summary
    assert "Repair undone" in v.summary and v.data["integrity"]["ok"]
    assert "repair_path" not in ctx.facts
