"""Tables: detection on CPU, cells filled with the page's own text, Table/TR/TH/TD tags."""

from __future__ import annotations

from pathlib import Path

import pikepdf
import pytest

from a11y_engine.review import EditError, PlanEdits, apply_edits
from a11y_engine.structure.content import read_pages
from a11y_engine.structure.layout import analyse
from a11y_engine.structure.plan import Block, StructurePlan
from a11y_engine.structure.retag import assess, repair
from a11y_engine.structure.tree import read_from
from a11y_engine.structure.verify import drawing_equivalent, visual_diff
from a11y_engine.structure.writer import write_tagged
from a11y_engine.tables import find as find_mod
from a11y_engine.tables import find_tables
from a11y_engine.tables.base import Box, DetectedCell, DetectedTable
from a11y_engine.tables.combine import combine, misplaced
from a11y_engine.tables.find import _dedupe, _merge, get_reader
from a11y_engine.tables.slanet import grid_from_tokens

pytest.importorskip("onnxruntime")

FIX = Path(__file__).parent / "fixtures" / "tables"


def _docling_ready() -> str:
    try:
        get_reader(2)
    except Exception as exc:
        return f"Docling or its models are not available here: {type(exc).__name__}"
    return ""


@pytest.fixture(params=["docling", "slanet-plus"])
def reader(request: pytest.FixtureRequest) -> str:
    if request.param == "docling" and (why := _docling_ready()):
        pytest.skip(why)
    return str(request.param)


def plan_for(path: Path, reader: str = "docling") -> StructurePlan:
    pages = read_pages(path)
    found = find_tables(path, pages, name=reader, threads=2)
    assert not found.unavailable, found.unavailable
    assert not found.fallback, found.fallback
    assert found.detector.startswith(reader)
    return analyse(pages, found)


def tables(plan: StructurePlan) -> list[Block]:
    return [b for b in plan.blocks() if b.role == "table"]


def cell(b: Block, row: int, col: int):  # type: ignore[no-untyped-def]
    assert b.table is not None
    return next(c for c in b.table.cells if c.row == row and c.col == col)


def test_grid_tokens_place_spans_and_header_group() -> None:
    tokens = [
        "<thead>", "<tr>", "<td", ' rowspan="2"', ">", "</td>", "<td", ' colspan="2"', ">",
        "</td>", "</tr>", "<tr>", "<td></td>", "<td></td>", "</tr>", "</thead>", "<tbody>",
        "<tr>", "<td></td>", "<td></td>", "<td></td>", "</tr>", "</tbody>",
    ]  # fmt: skip
    boxes: list[Box] = [(float(i), 0.0, float(i) + 1, 1.0) for i in range(6)]
    cells, head = grid_from_tokens(tokens, boxes)
    assert head == 2
    assert [(c.row, c.col, c.rowspan, c.colspan) for c in cells] == [
        (0, 0, 2, 1), (0, 1, 1, 2), (1, 1, 1, 1), (1, 2, 1, 1), (2, 0, 1, 1), (2, 1, 1, 1),
        (2, 2, 1, 1),
    ]  # fmt: skip


def test_regions_side_by_side_and_split_in_two() -> None:
    left, right = (0.0, 0.0, 100.0, 200.0), (120.0, 0.0, 220.0, 200.0)
    both = (0.0, 0.0, 220.0, 200.0)
    assert sorted(b for _, b in _dedupe([(0.9, left), (0.9, right), (0.8, both)])) == [left, right]
    head, body = (0.0, 210.0, 200.0, 240.0), (2.0, 20.0, 200.0, 200.0)
    assert _merge([(0.8, head), (0.9, body)]) == [(0.9, (0.0, 20.0, 200.0, 240.0))]


def test_merged_cells_and_two_header_rows(reader: str) -> None:
    plan = plan_for(FIX / "merged-ruled.pdf", reader)
    (t,) = tables(plan)
    spec = t.table
    assert spec is not None and (spec.rows, spec.cols) == (10, 6)
    assert spec.header_rows == 2 and spec.row_headers
    assert (cell(t, 0, 0).text, cell(t, 0, 0).rowspan) == ("Region", 2)
    assert (cell(t, 0, 2).text, cell(t, 0, 2).colspan, cell(t, 0, 2).header) == (
        "Budget",
        2,
        "column",
    )
    assert (cell(t, 2, 0).text, cell(t, 2, 0).rowspan, cell(t, 2, 0).header) == (
        "Coastal",
        3,
        "row",
    )
    assert cell(t, 2, 2).header == "" and cell(t, 2, 2).text.startswith("$")
    # the table's text is no longer also read as paragraphs
    words = {w for b in plan.blocks() if b.role != "table" for w in b.text.split()}
    assert "Bayview" not in words and "Coastal" not in words


def test_borderless_table_with_rules_only(reader: str) -> None:
    (t,) = tables(plan_for(FIX / "merged-borderless.pdf", reader))
    assert t.table is not None and (t.table.rows, t.table.cols) == (10, 6)
    assert t.table.header_rows == 2


def test_no_table_on_a_page_of_text(reader: str) -> None:
    assert tables(plan_for(FIX / "no-table.pdf", reader)) == []


def test_tags_table_rows_headers_and_spans(tmp_path: Path, reader: str) -> None:
    src = FIX / "merged-ruled.pdf"
    out = tmp_path / "tagged.pdf"
    report = write_tagged(src, out, plan_for(src, reader))
    assert report.elements["Table"] == 1 and report.elements["TR"] == 10
    assert drawing_equivalent(src, out) == [] and visual_diff(src, out) == []
    with pikepdf.open(out) as pdf:
        tree = read_from(pdf)
        th = [e for e in tree.elements if e.std == "TH"]
        assert th and all(str(e.obj.A.Scope) in ("/Column", "/Row") for e in th)
        spans = [e for e in tree.elements if e.std in ("TH", "TD") and "/A" in e.obj]
        assert any(int(e.obj.A.get("/RowSpan", 1)) == 3 for e in spans)
        assert any(int(e.obj.A.get("/ColSpan", 1)) == 2 for e in spans)
        groups = [e.std for e in tree.elements if e.parent is not None and e.parent.std == "Table"]
        assert groups == ["THead", "TBody"]
        assert len(pdf.pages) == 1


def test_pictures_in_cells_become_figures_inside_the_cell(tmp_path: Path, reader: str) -> None:
    src = FIX / "pictures.pdf"
    plan = plan_for(src, reader)
    (t,) = tables(plan)
    assert t.table is not None
    assert sum(len(c.figure_ops) for c in t.table.cells) == 5
    assert all(c.col == 0 for c in t.table.cells if c.figure_ops)
    assert not [b for b in plan.blocks() if b.role == "figure"]
    assert "table_pictures" in t.flags and t.needs_review
    out = tmp_path / "tagged.pdf"
    write_tagged(src, out, plan)
    with pikepdf.open(out) as pdf:
        figs = [e for e in read_from(pdf).elements if e.std == "Figure"]
        assert len(figs) == 5 and all(f.parent is not None and f.parent.std == "TD" for f in figs)
        assert all(str(f.obj.Alt) for f in figs)
    assert visual_diff(src, out) == []


def test_table_over_pages_is_one_table(tmp_path: Path, reader: str) -> None:
    src = FIX / "multipage.pdf"
    plan = plan_for(src, reader)
    found = tables(plan)
    assert len(found) == 4
    first = found[0]
    assert all(t.table is not None and t.table.continues == first.id for t in found[1:])
    out = tmp_path / "tagged.pdf"
    report = write_tagged(src, out, plan)
    assert report.elements["Table"] == 1
    assert report.elements["TR"] == 76  # header and 75 rows on four pages
    assert drawing_equivalent(src, out) == []


def test_detector_failure_keeps_text_as_paragraphs() -> None:
    class Broken:
        name = "broken"

        def regions(self, image):  # type: ignore[no-untyped-def]
            raise RuntimeError("model crashed")

        def structure(self, image, box, score):  # type: ignore[no-untyped-def]
            return DetectedTable(box=box)

    src = FIX / "merged-ruled.pdf"
    pages = read_pages(src)
    plan = analyse(pages, find_tables(src, pages, detector=Broken()))
    assert plan.supported and tables(plan) == []
    assert "Bayview" in " ".join(b.text for b in plan.blocks())


def test_docling_missing_falls_back_to_slanet(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(threads: int = 4):  # type: ignore[no-untyped-def]
        raise ImportError("No module named 'docling'")

    monkeypatch.setattr(find_mod, "get_reader", missing)
    monkeypatch.setattr(find_mod, "_readers", {})
    src = FIX / "merged-ruled.pdf"
    pages = read_pages(src)
    found = find_tables(src, pages)
    assert found.detector == "slanet-plus" and "ImportError" in found.fallback
    (t,) = tables(analyse(pages, found))
    assert t.table is not None and t.table.detector == "slanet-plus"


def test_little_free_memory_uses_the_light_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(find_mod, "_readers", {})
    monkeypatch.setattr(find_mod, "free_memory_mb", lambda: 600.0)
    src = FIX / "merged-ruled.pdf"
    found = find_tables(src, read_pages(src), min_free_mb=1500)
    assert found.detector == "slanet-plus" and "600 MB free" in found.fallback
    assert found.count() == 1


def _cells(spec: list[tuple[int, int, float, float]], header: str = "") -> list[DetectedCell]:
    return [
        DetectedCell(r, c, 1, 1, (x0, 100.0 - 10 * r, x1, 108.0 - 10 * r), header)
        for r, c, x0, x1 in spec
    ]


def test_grid_from_the_page_reader_when_a_column_of_pictures_dropped_out() -> None:
    # Docling: "Photo" sits alone in column 0, "Price In stock" stretches over two columns
    docling = DetectedTable(
        box=(0, 0, 400, 120),
        cells=_cells([(0, 0, 10, 40), (0, 1, 100, 130), (0, 2, 200, 330)], "column")
        + _cells(
            [
                (r, k, x0, x1)
                for r in (1, 2)
                for k, (x0, x1) in enumerate([(100, 150), (200, 240), (300, 320)])
            ]
        ),
        head_rows=1,
        score=0.95,
        structure_score=0.95,
        source="docling-fast",
    )
    page = DetectedTable(
        box=(0, 0, 400, 120),
        cells=_cells(
            [
                (r, k, x0, x1)
                for r in (0, 1, 2)
                for k, (x0, x1) in enumerate([(5, 60), (95, 160), (195, 250), (295, 330)])
            ]
        ),
        head_rows=1,
        structure_score=0.98,
        source="slanet-plus",
    )
    assert misplaced(docling) > misplaced(page) == 0
    best = combine(docling, page)
    assert best.cells is page.cells and best.score == 0.95 and "grid slanet-plus" in best.source


def test_spans_from_the_page_reader_fill_empty_cells_only() -> None:
    docling = DetectedTable(
        box=(0, 0, 300, 120),
        cells=_cells(
            [(0, 0, 10, 50), (0, 1, 100, 150), (1, 1, 100, 150), (2, 0, 10, 50), (2, 1, 100, 150)]
        ),
        source="docling-fast",
        structure_score=0.9,
    )
    page = DetectedTable(
        box=(0, 0, 300, 120),
        cells=[
            DetectedCell(0, 0, 2, 1, (5, 80, 60, 108)),
            DetectedCell(0, 1, 1, 1, (95, 100, 160, 108)),
            DetectedCell(1, 1, 1, 1, (95, 90, 160, 98)),
            DetectedCell(2, 0, 1, 2, (5, 80, 160, 88)),
        ],
        structure_score=0.95,
        source="slanet-plus",
    )
    best = combine(docling, page)
    at = {(c.row, c.col): c for c in best.cells}
    assert at[(0, 0)].rowspan == 2  # the cell under it was empty in Docling's grid
    assert at[(2, 0)].colspan == 1  # Docling has text in the cell it would cover


def test_reviewer_sets_header_rows_and_first_column() -> None:
    plan = plan_for(FIX / "merged-ruled.pdf")
    (t,) = tables(plan)
    edited = apply_edits(
        plan,
        PlanEdits.model_validate(
            {"blocks": [{"id": t.id, "header_rows": 1, "row_headers": False}]}
        ),
    )
    (e,) = tables(edited)
    assert e.table is not None and e.table.header_rows == 1 and e.table.header_source == "reviewer"
    assert {c.header for c in e.table.cells if c.row == 1} == {""}
    assert {c.header for c in e.table.cells if c.row == 0 and c.text} == {"column"}
    as_text = apply_edits(
        plan, PlanEdits.model_validate({"blocks": [{"id": t.id, "role": "paragraph"}]})
    )
    assert tables(as_text) == []
    with pytest.raises(EditError):
        apply_edits(plan, PlanEdits.model_validate({"blocks": [{"id": t.id, "role": "heading"}]}))


def test_repair_adds_scope_to_header_cells(tmp_path: Path) -> None:
    src = FIX / "merged-ruled.pdf"
    tagged = tmp_path / "tagged.pdf"
    write_tagged(src, tagged, plan_for(src))
    with pikepdf.open(tagged, allow_overwriting_input=True) as pdf:
        for e in read_from(pdf).elements:
            if e.std == "TH":
                e.obj.A = pikepdf.Dictionary(O=pikepdf.Name.Table)
        pdf.save(tagged)
    out = tmp_path / "repaired.pdf"
    rp = repair(tagged, out, assess(tagged))
    assert rp.changes.get("table header scopes added") == 11
    with pikepdf.open(out) as pdf:
        th = [e for e in read_from(pdf).elements if e.std == "TH"]
        assert len(th) == 11 and all("/Scope" in e.obj.A for e in th)
    assert rp.kept["Table"] == 1 and rp.kept["TH"] == 11
