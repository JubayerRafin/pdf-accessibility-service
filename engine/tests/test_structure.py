import itertools
from pathlib import Path

import pikepdf
import pytest

from a11y_engine.structure.content import read_pages
from a11y_engine.structure.layout import analyse
from a11y_engine.structure.order import kendall_tau, xy_cut
from a11y_engine.structure.plan import PLACEHOLDER_ALT, StructurePlan
from a11y_engine.structure.verify import drawing_equivalent, visual_diff
from a11y_engine.structure.writer import WriteError, write_tagged


def roles(plan: StructurePlan, page: int = 0) -> list[tuple[str, int | None, str]]:
    pp = plan.pages[page]
    by = {b.id: b for b in pp.blocks}
    return [(by[i].role, by[i].level, by[i].text) for i in pp.order]


def test_two_readings_line_up(samples: Path) -> None:
    pages = read_pages(samples / "3-untagged-report.pdf")
    assert len(pages) == 1 and pages[0].supported, pages[0].reason
    page = pages[0]
    assert {o.kind for o in page.ops} >= {"text", "path", "xobject"}
    assert all(0 <= c.op < len(page.ops) for c in page.chars)
    assert page.visuals and page.visuals[0].kind == "image"


def test_tagged_page_is_not_supported(samples: Path) -> None:
    page = read_pages(samples / "1-tagged-report.pdf")[0]
    assert not page.supported and "tagged" in page.reason


def test_roles_and_order(report_pdf: Path) -> None:
    plan = analyse(read_pages(report_pdf))
    assert plan.supported
    first = roles(plan)
    assert first[0] == ("heading", 1, "Annual Water Quality Report")
    assert [r for r in first if r[0] == "heading"][1:] == [
        ("heading", 2, "Testing"),
        ("heading", 2, "What you can do"),
    ]
    items = [r[2] for r in first if r[0] == "list_item"]
    assert len(items) == 2 and items[0].endswith("morning")
    assert any(r[0] == "caption" for r in first)
    figure = next(b for b in plan.pages[0].blocks if b.role == "figure")
    assert figure.alt == PLACEHOLDER_ALT and figure.alt_source == "placeholder"
    assert figure.caption.startswith("Figure 1")
    arts = {b.text: b.artifact_kind for b in plan.blocks() if b.role == "artifact" and b.text}
    assert arts["Riverside Water Board"] == "footer"
    assert arts["1"] == "page_number"
    # page 2 starts with a heading that follows the page 1 levels
    assert roles(plan, 1)[0] == ("heading", 2, "Results")


def test_writer_adds_tags_without_changing_the_page(report_pdf: Path, tmp_path: Path) -> None:
    plan = analyse(read_pages(report_pdf))
    out = tmp_path / "tagged.pdf"
    rep = write_tagged(report_pdf, out, plan)
    assert drawing_equivalent(report_pdf, out) == []
    assert visual_diff(report_pdf, out) == []
    assert rep.elements["H1"] == 1 and rep.elements["H2"] == 3
    assert rep.elements["L"] == 1 and rep.elements["LI"] == 2 and rep.elements["Figure"] == 1
    assert rep.links_tagged == 1 and rep.bookmarks == 4
    with pikepdf.open(out) as pdf:
        root = pdf.Root.StructTreeRoot
        doc = root.K[0]
        assert pikepdf.Name.Document == doc.S
        assert bool(pdf.Root.MarkInfo.Marked)
        nums = list(root.ParentTree.Nums)
        assert int(root.ParentTreeNextKey) == len(nums) // 2
        for i, page in enumerate(pdf.pages):
            assert int(page.obj.StructParents) in [int(n) for n in nums[0::2]]
        link = pdf.pages[1].obj.Annots[0]
        assert "/StructParent" in link and str(link.Contents) == "Link to example.org"
        fig = next(k for k in doc.K if pikepdf.Name.Figure == k.S)
        assert str(fig.Alt) == PLACEHOLDER_ALT and pikepdf.Name.Layout == fig.A.O
        text = pikepdf.unparse_content_stream(pikepdf.parse_content_stream(pdf.pages[0]))
        assert b"/Artifact" in text and b"/MCID" in text


def test_decorative_figure_becomes_artifact(report_pdf: Path, tmp_path: Path) -> None:
    plan = analyse(read_pages(report_pdf))
    fig = next(b for b in plan.blocks() if b.role == "figure")
    fig.flags.append("decorative")
    rep = write_tagged(report_pdf, tmp_path / "t.pdf", plan)
    assert "Figure" not in rep.elements


def test_writer_refuses_tagged_or_unsupported(samples: Path, tmp_path: Path) -> None:
    plan = analyse(read_pages(samples / "1-tagged-report.pdf"))
    assert not plan.supported
    with pytest.raises(WriteError):
        write_tagged(samples / "1-tagged-report.pdf", tmp_path / "x.pdf", plan)
    scan = analyse(read_pages(samples / "4-scanned-report.pdf"))
    assert not scan.supported


def test_heading_levels_never_skip(tmp_path: Path) -> None:
    from tests.conftest import make_text_pdf

    pdf = make_text_pdf(
        tmp_path / "h.pdf",
        [
            [
                (72, 720, 12, "Small first heading", True),
                (72, 700, 11, "Body text that is long enough to be the body of the page."),
                (72, 670, 24, "Very big heading later", True),
                (72, 650, 11, "More body text that is long enough to count as body text."),
                (72, 620, 12, "Small heading again", True),
                (72, 600, 11, "Even more body text so the body size is clearly eleven."),
            ]
        ],
    )
    plan = analyse(read_pages(pdf))
    levels = [r[1] for r in roles(plan) if r[0] == "heading"]
    assert levels[0] == 1
    assert all(b <= a + 1 for a, b in itertools.pairwise(levels))


def test_xy_cut_reads_columns_after_a_wide_title() -> None:
    boxes = {
        "title": (72, 700, 540, 720),
        "l1": (72, 500, 290, 680),
        "l2": (72, 300, 290, 480),
        "r1": (320, 500, 540, 680),
        "r2": (320, 300, 540, 480),
        "foot": (72, 100, 540, 140),
    }
    assert xy_cut(boxes, 612) == ["title", "l1", "l2", "r1", "r2", "foot"]


def _sidebar(pitch: float) -> tuple[dict[str, tuple[float, float, float, float]], list[str]]:
    """A CV: a narrow column of short facts beside a main column over 60% of the text width."""
    side = {f"s{n}": (33, 760 - n * pitch, 160, 772 - n * pitch) for n in range(10)}
    main = {f"m{n}": (202, 740 - n * 40, 561, 770 - n * 40) for n in range(15)}
    return {**side, **main}, [*side, *main]


def test_a_wide_main_column_is_not_taken_for_full_width_titles() -> None:
    """Regression: a two-column CV was read across both columns, a line from each in turn."""
    boxes, columns = _sidebar(31)
    stream = {i: n for n, i in enumerate(columns)}
    assert xy_cut(boxes, 595, stream) == columns
    # a sidebar that ends well above the main column is still a column
    boxes, columns = _sidebar(20)
    assert xy_cut(boxes, 595, stream) == columns
    # a title across both columns still comes first, a footnote across both last
    boxes = {"title": (33, 790, 561, 815), **boxes, "foot": (33, 60, 561, 80)}
    stream = {i: n for n, i in enumerate(boxes)}
    assert xy_cut(boxes, 595, stream) == ["title", *columns, "foot"]


def test_labels_beside_wide_text_stay_in_rows() -> None:
    """A schedule: each time is read with the item beside it, whichever way the file draws it."""
    rows = [
        (
            f"t{n}",
            (72, 700 - n * 40, 130, 712 - n * 40),
            f"x{n}",
            (180, 685 - n * 40, 540, 712 - n * 40),
        )
        for n in range(8)
    ]
    boxes = {k: v for t, tb, x, xb in rows for k, v in ((t, tb), (x, xb))}
    by_row = [i for t, _, x, _ in rows for i in (t, x)]
    by_column = [t for t, *_ in rows] + [x for _, _, x, _ in rows]
    for drawn in (by_row, by_column):
        assert xy_cut(boxes, 612, {i: n for n, i in enumerate(drawn)}) == by_row
    # not lined up, but drawn row by row: the file's own order says these are rows
    loose = {
        k: (a, b - 6, c, d - 6) if k[0] == "t" else (a, b, c, d)
        for k, (a, b, c, d) in boxes.items()
    }
    assert xy_cut(loose, 612, {i: n for n, i in enumerate(by_row)}) == by_row


def test_xy_cut_keeps_small_tables_in_rows() -> None:
    boxes = {
        "h": (90, 359, 169, 372),
        "c1": (90, 317, 170, 354),
        "c2": (306, 317, 371, 354),
        "next": (90, 290, 166, 303),
        "li": (90, 246, 235, 287),
    }
    assert xy_cut(boxes, 612) == ["h", "c1", "c2", "next", "li"]


def test_kendall_tau() -> None:
    assert kendall_tau(["a", "b", "c"], ["a", "b", "c"]) == 1.0
    assert kendall_tau(["a", "b", "c"], ["c", "b", "a"]) == -1.0
    assert kendall_tau(["a"], ["a"]) == 1.0


def test_open_items_block_approval(report_pdf: Path) -> None:
    plan = analyse(read_pages(report_pdf))
    items = plan.open_items()
    assert any("no description" in i for i in items)
    fig = next(b for b in plan.blocks() if b.role == "figure")
    fig.alt, fig.alt_source = "Bar chart of 40 sites tested each month", "reviewer"
    for b in plan.blocks():
        b.confirmed = True
    assert plan.open_items() == []


@pytest.mark.verapdf
def test_real_verapdf_full_pipeline(samples: Path, tmp_path: Path, settings) -> None:
    import os

    from a11y_engine.pipeline import JobContext, run_pipeline

    cmd = os.environ.get("A11Y_VERAPDF_CMD")
    if not cmd:
        pytest.skip("A11Y_VERAPDF_CMD not set")
    settings.verapdf_cmd = cmd
    work = tmp_path / "w"
    work.mkdir()
    src = samples / "3-untagged-report.pdf"
    ctx = JobContext("j", src.name, src, work, settings)
    by = {r.stage: r for r in run_pipeline(ctx)}
    v = by["validate"]
    assert v.status.value == "done", v.summary
    assert v.data["after"]["failed_rules"] == 0
    assert v.data["identifier"].startswith("added")
    with pikepdf.open(ctx.facts["output_path"]) as pdf, pdf.open_metadata() as meta:
        assert meta.get("pdfuaid:part") == "1"


def test_chart_drawn_with_lines_becomes_one_figure(tmp_path: Path) -> None:
    from tests.conftest import make_text_pdf

    src = make_text_pdf(
        tmp_path / "chart.pdf",
        [
            [
                (72, 720, 18, "Water use", True),
                (72, 690, 11, "Use fell every year since the new meters went in at each home."),
                (80, 470, 7, "2023"),
                (160, 470, 7, "2024"),
                (240, 470, 7, "2025"),
                (72, 440, 9, "Figure 1. Water use by year."),
            ]
        ],
    )
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        bars = "".join(
            f"0.2 0.4 0.9 rg {80 + i * 25} 480 18 {40 + i * 15} re f\n" for i in range(10)
        )
        axes = "0 0 0 RG 1 w 75 480 m 340 480 l S 75 480 m 75 660 l S\n"
        old = page.obj.Contents.read_bytes()
        page.obj.Contents = pdf.make_stream(old + b"\n" + (bars + axes).encode())
        pdf.save(src)
    plan = analyse(read_pages(src))
    figs = [b for b in plan.blocks() if b.role == "figure"]
    assert len(figs) == 1 and "vector_figure" in figs[0].flags
    texts = [b.text for b in plan.blocks()]
    assert "2023" not in texts  # the axis labels belong to the chart now
    assert figs[0].caption.startswith("Figure 1")
    out = tmp_path / "t.pdf"
    write_tagged(src, out, plan)
    assert drawing_equivalent(src, out) == [] and visual_diff(src, out) == []


def test_columns_are_read_left_first_even_when_the_left_starts_lower() -> None:
    boxes = {
        "chart-label": (80, 640, 120, 650),
        "l1": (72, 400, 290, 600),
        "l2": (72, 100, 290, 380),
        "r1": (320, 650, 540, 720),
        "r2": (320, 400, 540, 640),
        "r3": (320, 100, 540, 380),
    }
    order = xy_cut(boxes, 612)
    assert order.index("l2") < order.index("r1")


REPO = Path(__file__).resolve().parents[2]
AGENDA = REPO / "docs" / "showcase" / "before" / "CDTF-agenda-December-3-2026.pdf"


def _prepend(src: Path, drawing: str) -> None:
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        old = page.obj.Contents.read_bytes()
        page.obj.Contents = pdf.make_stream(drawing.encode() + b"\n" + old)
        pdf.save(src)


def test_agenda_body_is_never_one_picture() -> None:
    """Regression: shaded rows behind an agenda were taken for a chart that swallowed the text."""
    if not AGENDA.exists():
        pytest.skip("showcase file not present")
    plan = analyse(read_pages(AGENDA))
    assert [b for b in plan.blocks() if b.role == "figure"] == []
    counts = plan.counts()
    assert counts.get("list_item", 0) >= 10
    assert counts.get("h1", 0) >= 1
    words = sum(len(b.text.split()) for b in plan.blocks() if b.role != "artifact")
    assert words > 100  # the body is read as text


def test_shaded_rows_behind_text_stay_text(tmp_path: Path) -> None:
    from tests.conftest import make_text_pdf

    rows = [
        (72, 700 - i * 20, 11, f"{9 + i}:00 Item {i + 1} on the agenda for the meeting")
        for i in range(12)
    ]
    src = make_text_pdf(tmp_path / "rows.pdf", [[(72, 740, 18, "Meeting agenda", True), *rows]])
    shading = "".join(
        f"0.9 0.9 0.95 rg 70 {696 - i * 20} 470 14 re f 0.7 g 70 {696 - i * 20} 470 0.5 re f\n"
        for i in range(12)
    )
    _prepend(src, shading)
    pages = read_pages(src)
    plan = analyse(pages)
    assert [b for b in plan.blocks() if b.role == "figure"] == []
    text_ops = {o.index for o in pages[0].ops if o.kind == "text"}
    reading = ("heading", "paragraph", "list_item")
    read_ops = {op for b in plan.blocks() if b.role in reading for op in b.ops}
    assert text_ops <= read_ops  # every line is read as text, none hidden in a picture
    out = tmp_path / "t.pdf"
    write_tagged(src, out, plan)
    assert drawing_equivalent(src, out) == [] and visual_diff(src, out) == []


def test_chart_keeps_reading_text_out_of_the_picture(tmp_path: Path) -> None:
    """A chart with a sentence-long note over it: bars become a figure, the note stays text."""
    from tests.conftest import make_text_pdf

    note = "Note: these figures include homes that joined the scheme late in the year."
    src = make_text_pdf(
        tmp_path / "chart-note.pdf",
        [
            [
                (72, 720, 18, "Water use", True),
                (72, 690, 11, "Use fell every year since the new meters went in at each home."),
                (80, 470, 7, "2023"),
                (160, 470, 7, "2024"),
                (78, 640, 11, note),
                (72, 440, 9, "Figure 1. Water use by year."),
            ]
        ],
    )
    bars = "".join(f"0.2 0.4 0.9 rg {80 + i * 25} 480 18 {40 + i * 10} re f\n" for i in range(10))
    _prepend(src, bars + "0 0 0 RG 1 w 75 480 m 340 480 l S 75 480 m 75 660 l S\n")
    plan = analyse(read_pages(src))
    figs = [b for b in plan.blocks() if b.role == "figure"]
    assert len(figs) == 1
    assert note not in figs[0].text
    assert any(b.text == note and b.role == "paragraph" for b in plan.blocks())
    assert "text_over_shapes" in plan.pages[0].flags


def test_figure_safety_flags_large_pictures_and_text(report_pdf: Path) -> None:
    from a11y_engine.structure.layout import figure_safety

    plan = analyse(read_pages(report_pdf))
    page = plan.pages[0]
    fig = next(b for b in page.blocks if b.role == "figure")
    fig.bbox = (36, 36, page.width - 36, page.height - 36)
    fig.text = "Residents checked the budget for next year as promised in the meeting."
    figure_safety(page)
    assert {"large_figure", "figure_has_text"} <= set(fig.flags)
    assert fig.needs_review
    items = plan.open_items()
    assert any("% of the page" in i for i in items)
    assert any("screen reader will skip" in i for i in items)
    fig.confirmed = True
    assert not any("% of the page" in i for i in plan.open_items())


def test_reviewer_can_turn_a_drawn_figure_back_into_text(tmp_path: Path) -> None:
    from a11y_engine.review import BlockEdit, EditError, PlanEdits, apply_edits

    test_chart_drawn_with_lines_becomes_one_figure(tmp_path)
    src = tmp_path / "chart.pdf"
    plan = analyse(read_pages(src))
    fig = next(b for b in plan.blocks() if b.role == "figure")
    with pytest.raises(EditError):
        apply_edits(plan, PlanEdits(blocks=[BlockEdit(id=fig.id, role="heading")]))
    edited = apply_edits(
        plan, PlanEdits(blocks=[BlockEdit(id=fig.id, role="paragraph", confirmed=True)])
    )
    now = next(b for b in edited.blocks() if b.id == fig.id)
    assert now.role == "paragraph" and now.alt == "" and "2023" in now.text
    assert not any(fig.id in i for i in edited.open_items())
    out = tmp_path / "as-text.pdf"
    write_tagged(src, out, edited)
    assert drawing_equivalent(src, out) == [] and visual_diff(src, out) == []


def test_ordinance_labels_lists_and_capital_title(tmp_path: Path) -> None:
    """A Word ordinance as clerks send it (found in a pilot run on San Mateo ordinances): a
    centred title in capitals at body size, "Section 1." and "a." labels set apart by a tab,
    and list items whose second line hangs under the text. Before, the labels were paragraphs
    of their own, "Section 1." was read after its text, each item's second line was a separate
    paragraph and the document had no heading."""
    from tests.conftest import make_text_pdf

    body = "WHEREAS, the City is following the procedure set forth for this charge; and"
    pdf = make_text_pdf(
        tmp_path / "ordinance.pdf",
        [
            [
                (232, 720, 12, "ORDINANCE NO. 2026-6"),
                (108, 690, 12, body),
                (72, 676, 12, "the notice was mailed to ratepayers and property owners in May."),
                (108, 648, 12, "a."),
                (144, 648, 12, "The revenues derived from the charge do not exceed the funds"),
                (144, 634, 12, "required to provide sewer service."),
                (108, 606, 12, "b."),
                (144, 606, 12, "The revenues will not be used for any other purpose than this,"),
                (144, 592, 12, "the provision of sewer service."),
                (108, 564, 12, "Section 1."),
                (180, 564, 12, "The sewer service charge for the year is hereby set as shown"),
                (72, 550, 12, "in the report of the engineer, incorporated by reference here."),
            ]
        ],
    )
    plan = analyse(read_pages(pdf))
    got = roles(plan)
    texts = [t for _, _, t in got]
    assert got[0][:2] == ("heading", 1) and texts[0].startswith("ORDINANCE NO. 2026-6")
    head = plan.pages[0].block(plan.pages[0].order[0])
    assert head is not None and head.needs_review and "caps_heading" in head.flags
    items = [t for r, _, t in got if r == "list_item"]
    assert len(items) == 2
    assert items[0].startswith("a. The revenues") and items[0].endswith("sewer service.")
    assert items[1].endswith("provision of sewer service.")
    section = next(t for t in texts if "Section 1." in t)
    assert section.startswith("Section 1. The sewer service charge")
    assert section.endswith("incorporated by reference here.")
    assert not any(t in ("a.", "b.", "Section 1.") for t in texts)
    assert any("centred in capitals" in i for i in plan.open_items())


def test_a_document_with_no_heading_asks_the_reviewer(tmp_path: Path) -> None:
    from tests.conftest import make_text_pdf

    lines = [
        (72, 720 - 30 * i, 11, f"Plain paragraph number {i} of a notice with no title at all.")
        for i in range(6)
    ]
    plan = analyse(read_pages(make_text_pdf(tmp_path / "flat.pdf", [lines])))
    assert "heading" not in {r for r, _, _ in roles(plan)}
    assert any("no headings were found" in i for i in plan.open_items())


def test_items_without_a_hanging_indent_keep_their_lines(tmp_path: Path) -> None:
    """Regression: in a CV whose bullets wrap back under the bullet, every second line became a
    paragraph, and a line of bold tools after it made the last one a heading."""
    from tests.conftest import make_text_pdf

    pdf = make_text_pdf(
        tmp_path / "cv.pdf",
        [
            [
                (72, 700, 18, "Projects", True),
                (
                    72,
                    676,
                    11,
                    "This paragraph fills the full width of the column and shows where text ends.",
                ),
                (
                    72,
                    650,
                    11,
                    "\x95 Led a team project with a four-stage offline pipeline for extraction and",
                ),
                (72, 637, 11, "redacts personal data while keeping the layout."),
                (
                    72,
                    624,
                    11,
                    "\x95 Measured the quality on many held-out paragraphs, with good results;",
                ),
                (72, 611, 11, "1,900 pages into Korean at good speed."),
                (
                    72,
                    598,
                    10,
                    "Tools: Python, FastAPI, Next.js, Docker, PostgreSQL, Redis and others",
                    True,
                ),
                (72, 570, 11, "\x95 Short item"),
                (72, 557, 11, "Another paragraph follows the list."),
            ]
        ],
    )
    got = [(r[0], r[2]) for r in roles(analyse(read_pages(pdf)))]
    items = [t for role, t in got if role == "list_item"]
    assert len(items) == 3
    assert items[0].endswith("keeping the layout.") and items[1].endswith("at good speed.")
    assert items[2].endswith("Short item")
    assert ("paragraph", "Another paragraph follows the list.") in got
    assert any(t.startswith("Tools:") for _, t in got)
