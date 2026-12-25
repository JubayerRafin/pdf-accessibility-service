"""Reviewer edits to a structure plan, and writing the file again from the original.

The review console walks a file through the steps of PAVE 2.0 (regions, reading order,
headings, document settings, lists and figures). Each step sends edits here. Edits are
checked against the plan: a block id must exist, the order of a page must list exactly
the page's non-artifact blocks, a heading level must be 1 to 6. A block can be split
between two of its lines and joined again; every operator stays in exactly one block, so
an edit cannot move or drop page content.
"""

from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from a11y_engine.config import Settings
from a11y_engine.forms import FormPlan
from a11y_engine.pipeline import JobContext, StageResult
from a11y_engine.pipeline.base import Stage
from a11y_engine.pipeline.runner import run_pipeline
from a11y_engine.pipeline.stages import (
    BaselineStage,
    DeliverStage,
    IntakeStage,
    LayoutStage,
    ReviewStage,
    SettingsStage,
    StructureStage,
    TextLayerStage,
    ValidateStage,
)
from a11y_engine.structure.content import read_pages
from a11y_engine.structure.layout import build_lines
from a11y_engine.structure.plan import PLACEHOLDER_ALT, Block, PagePlan, Role, StructurePlan
from a11y_engine.structure.retag import RepairPlan

_LANG = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")


class EditError(ValueError):
    pass


class BlockEdit(BaseModel):
    id: str = Field(max_length=40)
    role: Role | None = None
    level: int | None = Field(default=None, ge=1, le=6)
    alt: str | None = Field(default=None, max_length=1000)
    alt_long: str | None = Field(default=None, max_length=2000)  # long description (charts)
    decorative: bool | None = None
    confirmed: bool | None = None
    header_rows: int | None = Field(default=None, ge=0, le=5)  # tables: leading header rows
    row_headers: bool | None = None  # tables: the first column holds row headers


class PlanEdits(BaseModel):
    blocks: list[BlockEdit] = Field(default_factory=list, max_length=5000)
    order: dict[int, list[str]] = Field(default_factory=dict)  # page index -> block ids
    join: list[str] = Field(default_factory=list, max_length=100)  # split-off blocks to put back
    title: str | None = Field(default=None, max_length=300)
    lang: str | None = Field(default=None, max_length=35)
    confirm_all: bool = False  # the reviewer checked every remaining item on screen


def apply_edits(plan: StructurePlan, edits: PlanEdits) -> StructurePlan:
    plan = plan.model_copy(deep=True)
    for bid in edits.join:
        _join(plan, bid)
    index = {b.id: (p, b) for p in plan.pages for b in p.blocks}
    for e in edits.blocks:
        if e.id not in index:
            raise EditError(f"unknown block {e.id}")
        page, b = index[e.id]
        if e.role is not None and e.role != b.role and (b.table is not None or e.role == "table"):
            # A table can be read as one paragraph instead, and back; nothing else becomes one.
            if b.table is None or e.role not in ("table", "paragraph"):
                raise EditError(f"{e.id}: a table can be a table or text")
            b.role = e.role
        elif e.role is not None and e.role != b.role:
            # A figure the engine built from drawn shapes may hold real text. The reviewer
            # can turn it back into text so the words are read, not hidden behind alt text.
            drawn = "vector_figure" in b.flags
            picture = (b.role == "figure" or "picture" in b.flags) and not drawn
            if e.role == "figure" and not picture and not drawn:
                raise EditError(f"{e.id}: only pictures can be figures")
            if e.role not in ("figure", "artifact") and picture:
                raise EditError(f"{e.id}: a picture can be a figure or decoration")
            if drawn and e.role not in ("figure", "artifact", "paragraph"):
                raise EditError(f"{e.id}: a drawn figure can be a figure, text or decoration")
            was_artifact = b.role == "artifact"
            if b.role == "figure" and e.role != "figure":
                b.alt, b.alt_source, b.alt_long = "", "", ""
                b.flags = [f for f in b.flags if f != "decorative"]
            if e.role == "figure" and not b.alt:
                b.alt, b.alt_source, b.needs_review = PLACEHOLDER_ALT, "placeholder", True
            b.role = e.role
            if e.role == "artifact":
                b.artifact_kind = b.artifact_kind or "decorative"
                page.order = [i for i in page.order if i != b.id]
            elif was_artifact:
                b.artifact_kind = None
                page.order = _insert_by_position(page.order, b.id, index)
            if e.role == "heading" and b.level is None:
                b.level = 2
        if e.level is not None:
            if b.role != "heading":
                raise EditError(f"{e.id}: only headings have a level")
            b.level = e.level
        if e.alt is not None:
            if b.role != "figure":
                raise EditError(f"{e.id}: only figures have alt text")
            b.alt = e.alt.strip()
            b.alt_source = "reviewer" if b.alt else "placeholder"
        if e.alt_long is not None:
            if b.role != "figure":
                raise EditError(f"{e.id}: only figures have a long description")
            b.alt_long = e.alt_long.strip()
            if b.alt_source == "claude":
                b.alt_source = "reviewer"
        if e.decorative is not None:
            if b.role != "figure":
                raise EditError(f"{e.id}: only figures can be decorative")
            if e.decorative and "decorative" not in b.flags:
                b.flags.append("decorative")
                b.alt, b.alt_source, b.alt_long = "", "reviewer", ""
            if not e.decorative and "decorative" in b.flags:
                b.flags.remove("decorative")
        if e.header_rows is not None or e.row_headers is not None:
            if b.table is None:
                raise EditError(f"{e.id}: only tables have header rows")
            _set_headers(b, e.header_rows, e.row_headers)
        if e.confirmed is not None:
            b.confirmed = e.confirmed
    for page_index, ids in edits.order.items():
        found = next((p for p in plan.pages if p.index == page_index), None)
        if found is None:
            raise EditError(f"unknown page {page_index}")
        page = found
        expected = {b.id for b in page.blocks if b.role != "artifact"}
        if len(ids) != len(set(ids)) or set(ids) != expected:
            raise EditError(f"page {page_index + 1}: the order must list each block once")
        page.order = list(ids)
    if edits.title is not None:
        plan.title = " ".join(edits.title.split())
    if edits.lang is not None:
        lang = edits.lang.strip()
        if lang and not _LANG.match(lang):
            raise EditError("language must be a tag like en or en-US")
        plan.lang = lang
    if edits.confirm_all:
        for b in plan.blocks():
            b.confirmed = True
        for page in plan.pages:
            page.confirmed = True
    _relevel(plan)
    return plan


class TextLine(BaseModel):
    """One line of a block as the page draws it."""

    text: str
    ops: list[int]
    bbox: tuple[float, float, float, float]


def block_lines(
    original: Path,
    settings: Settings,
    page: int,
    ops: list[int],
    ocr_text: list[dict[str, object]] | None = None,
) -> list[TextLine]:
    """The lines of one block, top to bottom, read again from the file `rewrite` starts from
    (repaired and with a scan's text layer put back), so the operator numbers fit the plan."""
    work = Path(tempfile.mkdtemp(prefix="lines-", dir=settings.data_dir))
    try:
        src = work / "input.pdf"
        shutil.copyfile(original, src)
        ctx = JobContext("lines", "document.pdf", src, work, settings)
        ctx.facts["ocr_text"] = list(ocr_text or [])
        for stage in (IntakeStage(), TextLayerStage()):
            result = stage.run(ctx)
            if result.status.value == "failed":
                raise EditError(result.summary)
        mine = set(ops)
        pages = read_pages(ctx.current_path, keep_raw=False, only=page)
        lines = build_lines([c for p in pages for c in p.chars if c.op in mine])
    finally:
        shutil.rmtree(work, ignore_errors=True)
    out: list[TextLine] = []
    for ln in lines:
        box = (round(ln.x0, 2), round(ln.y0, 2), round(ln.x1, 2), round(ln.y1, 2))
        last = out[-1] if out else None
        if last is not None and min(last.bbox[3], ln.y1) - max(last.bbox[1], ln.y0) > 0.5 * (
            min(last.bbox[3] - last.bbox[1], ln.y1 - ln.y0)
        ):  # a wide gap within one line, such as a tab
            last.text = f"{last.text} {ln.text}"
            last.ops = sorted({*last.ops, *ln.ops})
            last.bbox = _around(last.bbox, box)
        else:
            out.append(TextLine(text=ln.text, ops=sorted(ln.ops), bbox=box))
    return out


def block_lines_in_child(
    original: str,
    settings_json: str,
    page: int,
    ops: list[int],
    ocr_text: list[dict[str, object]] | None = None,
) -> list[dict[str, object]]:
    """`block_lines` inside the sandbox; a file that can't be read gives no lines."""
    settings = Settings.model_validate_json(settings_json)
    try:
        return [x.model_dump() for x in block_lines(Path(original), settings, page, ops, ocr_text)]
    except EditError:
        return []


def can_split_after(lines: list[TextLine], after: int) -> bool:
    """Whether a split below line `after` (counted from 1) leaves words on both sides and cuts
    no operator in two."""
    if not 0 < after < len(lines):
        return False
    top = {op for ln in lines[:after] for op in ln.ops}
    return not any(op in top for ln in lines[after:] for op in ln.ops)


def split_block(
    plan: StructurePlan,
    block_id: str,
    lines: list[TextLine],
    after: int,
    role: Literal["heading", "paragraph"],
) -> StructurePlan:
    """The first `after` lines of a block become a block of their own, read just before the rest."""
    plan = plan.model_copy(deep=True)
    page, b = next(((p, x) for p in plan.pages for x in p.blocks if x.id == block_id), (None, None))
    if page is None or b is None:
        raise EditError(f"unknown block {block_id}")
    if b.role in ("figure", "table", "artifact") or b.table is not None:
        raise EditError(f"{block_id}: only text can be split")
    if not 0 < after < len(lines):
        raise EditError(f"{block_id}: choose a line with text below it")
    if not can_split_after(lines, after):
        raise EditError(
            f"{block_id}: the PDF draws these lines as one piece, so they can't be split here"
        )
    above, below = lines[:after], lines[after:]
    first = {op for ln in above for op in ln.ops}
    second = {op for ln in below for op in ln.ops}
    start = min(second)
    # what belongs to no line of words (a space, a rule) goes with the words drawn around it
    first |= {op for op in b.ops if op not in second and op < start}
    head = b.model_copy(deep=True)
    n = 1
    ids = {x.id for x in plan.blocks()}
    while f"p{page.index + 1}-s{n}" in ids:
        n += 1
    head.id, head.split_from = f"p{page.index + 1}-s{n}", b.id
    head.ops = [op for op in b.ops if op in first]
    b.ops = [op for op in b.ops if op not in first]
    if not head.ops or not b.ops:
        raise EditError(f"{block_id}: both parts need text")
    for part, own in ((head, above), (b, below)):
        part.text = " ".join(ln.text for ln in own)[:300]
        part.label_ops = [op for op in part.label_ops if op in part.ops]
        box = own[0].bbox
        for ln in own[1:]:
            box = _around(box, ln.bbox)
        part.bbox = box
        part.confirmed = True  # the reviewer decided what each part is
    head.role, head.level = role, None
    at = page.order.index(b.id)
    if role == "heading":
        by_id = {x.id: x for x in page.blocks}
        before = [by_id[i].level or 1 for i in page.order[:at] if by_id[i].role == "heading"]
        head.level = max(2, before[-1]) if before else 2
    page.blocks.insert(page.blocks.index(b), head)
    page.order.insert(at, head.id)
    _relevel(plan)
    return plan


def _join(plan: StructurePlan, block_id: str) -> None:
    """Undo a split: the split-off part goes back to the start of the block it came from."""
    for page in plan.pages:
        head = page.block(block_id)
        rest = page.block(head.split_from) if head is not None and head.split_from else None
        if head is None or rest is None:
            continue
        rest.ops = sorted({*head.ops, *rest.ops})
        rest.label_ops = sorted({*head.label_ops, *rest.label_ops})
        rest.text = f"{head.text} {rest.text}".strip()[:300]
        rest.bbox = _around(head.bbox, rest.bbox)
        for other in page.blocks:
            if other.split_from == head.id:
                other.split_from = rest.id
        page.blocks.remove(head)
        page.order = [i for i in page.order if i != head.id]
        return
    raise EditError(f"{block_id}: this part was not split off another one")


def _around(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float]
) -> tuple[float, float, float, float]:
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def _set_headers(b: Block, rows: int | None, first_col: bool | None) -> None:
    """The reviewer's answer to which rows and column are headers replaces the engine's."""
    spec = b.table
    assert spec is not None
    if rows is not None:
        if rows >= spec.rows:
            raise EditError(f"{b.id}: a table needs at least one row that is not a header")
        spec.header_rows = rows
    if first_col is not None:
        spec.row_headers = first_col
    for c in spec.cells:
        filled = bool(c.text.strip() or c.figure_ops)
        section = c.col == 0 and c.colspan == spec.cols and c.row >= spec.header_rows
        if not filled:
            c.header = ""
        elif c.row < spec.header_rows:
            c.header = "column"
        elif section or (spec.row_headers and c.col == 0):
            c.header = "row"
        else:
            c.header = ""
    spec.header_source = "reviewer"
    b.flags = [f for f in b.flags if f not in ("table_header_guess", "table_no_headers")]


def _insert_by_position(
    order: list[str], bid: str, index: dict[str, tuple[PagePlan, Block]]
) -> list[str]:
    """Put a block back into the order before the first block that sits below it."""
    _, blk = index[bid]
    top = blk.bbox[3]
    for n, other in enumerate(order):
        if index[other][1].bbox[3] < top:
            return [*order[:n], bid, *order[n:]]
    return [*order, bid]


def _relevel(plan: StructurePlan) -> None:
    """Keep the PDF/UA heading rules after edits: the first heading is H1, no skipped level."""
    prev = 0
    for page in plan.pages:
        by_id = {b.id: b for b in page.blocks}
        for bid in page.order:
            b = by_id[bid]
            if b.role != "heading":
                continue
            level = b.level or 1
            b.level = 1 if prev == 0 else min(level, prev + 1)
            prev = b.level


def rewrite(
    original: Path,
    original_name: str,
    plan: StructurePlan,
    settings: Settings,
    forms: FormPlan | None = None,
    ocr_text: list[dict[str, object]] | None = None,
) -> tuple[list[StageResult], Path | None, Path]:
    """Write the file again from the untouched original with a reviewed plan.

    A scan's text layer is put back from `ocr_text` (the words stored with the job), never
    read again, so the plan's operator numbers still fit.

    Returns the stage results, the new output (None if a stage failed) and the work folder,
    which the caller deletes once the files are stored.
    """
    work = Path(tempfile.mkdtemp(prefix="review-", dir=settings.data_dir))
    src = work / "input.pdf"
    shutil.copyfile(original, src)
    ctx = JobContext("review", original_name, src, work, settings)
    ctx.facts["plan"] = plan
    ctx.facts["plan_reviewed"] = True
    if forms is not None:
        ctx.facts["form_plan"] = forms
    ctx.facts["ocr_text"] = list(ocr_text or [])
    stages: list[Stage] = [
        IntakeStage(),
        BaselineStage(),
        TextLayerStage(),
        StructureStage(),
        SettingsStage(),
        ValidateStage(),
        ReviewStage(),
        DeliverStage(),
    ]
    results = run_pipeline(ctx, stages=stages)
    failed = any(r.status.value == "failed" for r in results)
    return results, None if failed else ctx.facts.get("output_path"), work


class RepairEdits(BaseModel):
    """Reviewer edits for a file whose existing tags were repaired."""

    alts: dict[str, str] = Field(default_factory=dict, max_length=2000)  # item id -> text
    # new_heading item id -> keep it as a heading (True) or as the author's paragraph (False)
    headings: dict[str, bool] = Field(default_factory=dict, max_length=2000)
    confirm_all: bool = False  # the reviewer checked every remaining item on screen


def apply_repair_edits(plan: RepairPlan, edits: RepairEdits) -> RepairPlan:
    plan = plan.model_copy(deep=True)
    items = {i.id: i for i in plan.items}
    for item_id, text in edits.alts.items():
        item = items.get(item_id)
        if item is None or item.kind not in ("figure_alt", "new_figure"):
            raise EditError(f"{item_id}: only figures have alt text")
        if len(text) > 1000:
            raise EditError(f"{item_id}: alt text is too long")
        text = " ".join(text.split())
        if text:
            plan.reviewed_alts[item_id] = text
        else:
            plan.reviewed_alts.pop(item_id, None)
    for item_id, keep in edits.headings.items():
        item = items.get(item_id)
        if item is None or item.kind != "new_heading":
            raise EditError(f"{item_id}: not a heading the engine added")
        back = set(plan.kept_as_text)
        if keep:
            back.discard(item_id)
        else:
            back.add(item_id)
        plan.kept_as_text = sorted(back, key=lambda i: int(i[1:]) if i[1:].isdigit() else 0)
        item.confirmed = True  # the reviewer decided
    if edits.confirm_all:
        for i in plan.items:
            i.confirmed = True
    return plan


def rewrite_repair(
    original: Path,
    original_name: str,
    plan: RepairPlan,
    settings: Settings,
    forms: FormPlan | None = None,
) -> tuple[list[StageResult], Path | None, Path, RepairPlan | None]:
    """Repair the untouched original again with the reviewer's descriptions and checks."""
    work = Path(tempfile.mkdtemp(prefix="review-", dir=settings.data_dir))
    src = work / "input.pdf"
    shutil.copyfile(original, src)
    ctx = JobContext("review", original_name, src, work, settings)
    ctx.facts["repair_plan"] = plan
    if forms is not None:
        ctx.facts["form_plan"] = forms
    stages: list[Stage] = [
        IntakeStage(),
        BaselineStage(),
        LayoutStage(),
        StructureStage(),
        SettingsStage(),
        ValidateStage(),
        ReviewStage(),
        DeliverStage(),
    ]
    results = run_pipeline(ctx, stages=stages)
    failed = any(r.status.value == "failed" for r in results)
    new = ctx.facts.get("repair_plan")
    if failed or not isinstance(new, RepairPlan):
        return results, None, work, None
    return results, ctx.facts.get("output_path"), work, new


class FormEdits(BaseModel):
    """Reviewer edits to form field names (see forms/plan.py)."""

    names: dict[str, str] = Field(default_factory=dict, max_length=5000)  # field id -> name
    required: dict[str, bool] = Field(default_factory=dict, max_length=5000)
    confirmed: dict[str, bool] = Field(default_factory=dict, max_length=5000)
    confirm_all: bool = False  # the reviewer checked every field on screen


def apply_form_edits(plan: FormPlan, edits: FormEdits) -> FormPlan:
    plan = plan.model_copy(deep=True)
    fields = {f.id: f for f in plan.fields}
    for fid in [*edits.names, *edits.required, *edits.confirmed]:
        if fid not in fields:
            raise EditError(f"unknown form field {fid}")
    for fid, name in edits.names.items():
        name = " ".join(name.split())
        if not name:
            raise EditError(f"{fid}: a form field needs a name")
        if len(name) > 300:
            raise EditError(f"{fid}: the name is too long")
        f = fields[fid]
        f.label, f.source, f.flags, f.needs_review = name, "reviewer", [], False
        f.confirmed = True
    for fid, req in edits.required.items():
        fields[fid].required = req
    for fid, ok in edits.confirmed.items():
        fields[fid].confirmed = ok
    if edits.confirm_all:
        for f in plan.fields:
            f.confirmed = True
    return plan


def rewrite_forms(
    original: Path,
    original_name: str,
    forms: FormPlan,
    settings: Settings,
    plan: StructurePlan | None = None,
    repair: RepairPlan | None = None,
    ocr_text: list[dict[str, object]] | None = None,
) -> tuple[list[StageResult], Path | None, Path]:
    """Write the file again from the original with the reviewer's form field names, keeping
    the reviewed structure plan or repair (and a scan's stored text layer)."""
    if plan is not None:
        return rewrite(original, original_name, plan, settings, forms, ocr_text)
    if repair is not None:
        results, out, work, _ = rewrite_repair(original, original_name, repair, settings, forms)
        return results, out, work
    work = Path(tempfile.mkdtemp(prefix="review-", dir=settings.data_dir))
    src = work / "input.pdf"
    shutil.copyfile(original, src)
    ctx = JobContext("review", original_name, src, work, settings)
    ctx.facts["form_plan"] = forms
    stages: list[Stage] = [
        IntakeStage(),
        BaselineStage(),
        LayoutStage(),
        StructureStage(),
        SettingsStage(),
        ValidateStage(),
        ReviewStage(),
        DeliverStage(),
    ]
    results = run_pipeline(ctx, stages=stages)
    failed = any(r.status.value == "failed" for r in results)
    return results, None if failed else ctx.facts.get("output_path"), work


def _results_out(results: list[StageResult]) -> list[dict[str, object]]:
    return [
        {
            "stage": r.stage,
            "status": r.status.value,
            "summary": r.summary,
            "data": r.data,
            "seconds": r.seconds,
        }
        for r in results
    ]


def results_in(rows: list[dict[str, object]]) -> list[StageResult]:
    """Stage results back from a sandbox child's JSON."""
    from a11y_engine.pipeline.base import StageStatus

    return [
        StageResult(
            str(r["stage"]),
            StageStatus(str(r["status"])),
            str(r["summary"]),
            dict(r.get("data") or {}),  # type: ignore[call-overload]
            float(r.get("seconds") or 0.0),  # type: ignore[arg-type]
        )
        for r in rows
    ]


def _forms(forms_json: str | None) -> FormPlan | None:
    return FormPlan.model_validate_json(forms_json) if forms_json else None


def rewrite_in_child(
    original: str,
    original_name: str,
    plan_json: str,
    settings_json: str,
    forms_json: str | None = None,
    ocr_text: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    """`rewrite` inside the sandbox (review console edits run on a client's file)."""
    settings = Settings.model_validate_json(settings_json)
    plan = StructurePlan.model_validate_json(plan_json)
    results, output, work = rewrite(
        Path(original), original_name, plan, settings, _forms(forms_json), ocr_text
    )
    return {
        "results": _results_out(results),
        "output": str(output) if output else None,
        "work": str(work),
    }


def rewrite_repair_in_child(
    original: str,
    original_name: str,
    plan_json: str,
    settings_json: str,
    forms_json: str | None = None,
) -> dict[str, object]:
    settings = Settings.model_validate_json(settings_json)
    plan = RepairPlan.model_validate_json(plan_json)
    results, output, work, written = rewrite_repair(
        Path(original), original_name, plan, settings, _forms(forms_json)
    )
    return {
        "results": _results_out(results),
        "output": str(output) if output else None,
        "work": str(work),
        "written": written.model_dump_json() if written is not None else None,
    }


def rewrite_forms_in_child(
    original: str,
    original_name: str,
    forms_json: str,
    settings_json: str,
    plan_json: str | None = None,
    repair_json: str | None = None,
    ocr_text: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    """`rewrite_forms` inside the sandbox."""
    settings = Settings.model_validate_json(settings_json)
    results, output, work = rewrite_forms(
        Path(original),
        original_name,
        FormPlan.model_validate_json(forms_json),
        settings,
        StructurePlan.model_validate_json(plan_json) if plan_json else None,
        RepairPlan.model_validate_json(repair_json) if repair_json else None,
        ocr_text,
    )
    return {
        "results": _results_out(results),
        "output": str(output) if output else None,
        "work": str(work),
    }


def rewrite_word(
    docx: Path, settings: Settings
) -> tuple[list[StageResult], Path | None, Path, Path | None]:
    """Make the tagged PDF again from a Word file the reviewer edited (ADR 22), and run every
    PDF stage on it. Claude is not called: the reviewer has written what was missing.

    Returns the stage results, the new output (None if a stage failed), the work folder and
    the PDF LibreOffice made (the new source for the console's PDF steps)."""
    from a11y_engine.pipeline.stages import JudgmentStage
    from a11y_engine.word import ConvertError, to_pdf

    work = Path(tempfile.mkdtemp(prefix="review-", dir=settings.data_dir))
    quiet = settings.model_copy(update={"claude_enabled": False})
    try:
        pdf = to_pdf(docx, work / "convert", settings.soffice_cmd, settings.word_timeout_s)
    except ConvertError as exc:
        from a11y_engine.pipeline.base import StageStatus

        return (
            [StageResult("intake", StageStatus.FAILED, str(exc), {"code": exc.code})],
            None,
            work,
            None,
        )
    ctx = JobContext("review", "document.pdf", pdf, work, quiet)
    ctx.facts["word_rewrite"] = True
    stages: list[Stage] = [
        IntakeStage(),
        BaselineStage(),
        TextLayerStage(),
        LayoutStage(),
        JudgmentStage(),
        StructureStage(),
        SettingsStage(),
        ValidateStage(),
        ReviewStage(),
        DeliverStage(),
    ]
    results = run_pipeline(ctx, stages=stages)
    failed = any(r.status.value == "failed" for r in results)
    return results, None if failed else ctx.facts.get("output_path"), work, pdf


def rewrite_word_in_child(docx: str, settings_json: str) -> dict[str, object]:
    """`rewrite_word` inside the sandbox."""
    settings = Settings.model_validate_json(settings_json)
    results, output, work, pdf = rewrite_word(Path(docx), settings)
    return {
        "results": _results_out(results),
        "output": str(output) if output else None,
        "work": str(work),
        "source": str(pdf) if pdf else None,
    }
