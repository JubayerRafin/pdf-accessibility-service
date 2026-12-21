"""The ten pipeline stages.

Phase 2 adds layout, judgment and structure for born-digital files. A file that already has
tags is repaired in place, or rebuilt when its tags hold too little (structure/retag.py).
Scanned pages get an invisible OCR text layer first (ocr/, ADR 16) and are then tagged like
any other page. Fillable form fields are named from their visible labels and tagged after the
structure step (forms/). A file that the structure stages can't handle still gets the settings
fixes and goes to review with the reason, so nothing is silently skipped.
"""

from __future__ import annotations

import json
import pickle
import shutil
from pathlib import Path
from typing import Any

import pikepdf

from a11y_engine import sandbox
from a11y_engine.config import Settings
from a11y_engine.forms import FormPlan, apply_forms
from a11y_engine.llm.client import JudgmentClient
from a11y_engine.pdf import integrity
from a11y_engine.pdf.embed_fonts import EmbedReport, embed_fonts_checked
from a11y_engine.pdf.font_programs import GlyphReport, add_missing_glyphs
from a11y_engine.pdf.fonts import fix_fonts
from a11y_engine.pdf.intake import IntakeError, inspect
from a11y_engine.pdf.safety import SafetyLimits
from a11y_engine.pdf.settings_fix import apply_settings_fixes
from a11y_engine.pdf.uaid import IDENTIFIER_RULE, add_pdfua_identifier
from a11y_engine.pipeline.base import JobContext, StageResult, StageStatus
from a11y_engine.pipeline.explain import explain
from a11y_engine.sandbox import memory_room_mb, trim_memory
from a11y_engine.structure.content import read_pages
from a11y_engine.structure.judgment import JudgmentReport, draft_repair_alts, run_judgment
from a11y_engine.structure.layout import analyse
from a11y_engine.structure.plan import StructurePlan
from a11y_engine.structure.retag import (
    RepairPlan,
    assess,
    carry_alts,
    has_form_fields,
    has_tag_marks,
    repair,
    strip_tags,
)
from a11y_engine.structure.writer import WriteError, write_tagged
from a11y_engine.tables import find_tables
from a11y_engine.verapdf import VeraPdfError, VeraReport, run_verapdf
from a11y_engine.word import ConvertError, WordFixReport, WordLimits, WordRejected, run_word
from a11y_engine.word.alt import make_drafter
from a11y_engine.word.package import sniff_word

UNMASKED_BY_METADATA = frozenset({"5-1", "7.2-33"})
UNMASKED_BY_LANGUAGE = frozenset({"7.2-21", "7.2-22", "7.2-24", "7.2-30"})
# language of form field names (TU), bookmarks and metadata
UNMASKED_WITHOUT_LANGUAGE = frozenset({"7.2-25", "7.2-2", "7.2-33"})


def _has_language(path: Path) -> bool:
    try:
        with pikepdf.open(path) as pdf:
            return bool(str(pdf.Root.get("/Lang", "")).strip())
    except pikepdf.PdfError:
        return True


# Word reasons with the same name as a PDF reason get their own, so the client reads "Word"
_WORD_CODES = {
    "damaged": "word_damaged",
    "password": "word_password",
    "too_complex": "too_complex_word",
    "unsafe": "too_complex_word",
}


def run_word_step(ctx: JobContext) -> StageResult | str:
    """A Word file is checked, fixed and turned into a tagged PDF first (ADR 22); the PDF then
    goes through every stage like any other. Returns a summary to put before intake's own, or
    a failed result with words for the client."""
    s = ctx.settings
    client = judgment_client(ctx, None)
    judged = JudgmentReport()
    drafter = make_drafter(client, judged) if client is not None else None
    try:
        res = run_word(
            ctx.input_path,
            ctx.work_dir / "word",
            ctx.original_name,
            drafter,
            s.soffice_cmd,
            s.word_timeout_s,
            WordLimits(max_bytes=s.max_upload_bytes),
            s.claude_max_figures,
        )
    except WordRejected as exc:
        code = _WORD_CODES.get(exc.code, exc.code)
        return StageResult("intake", StageStatus.FAILED, exc.message, {"code": code})
    except ConvertError as exc:
        return StageResult("intake", StageStatus.FAILED, str(exc), {"code": exc.code})
    rep = res.report
    ctx.facts["word"] = rep
    ctx.facts["word_docx_path"] = res.fixed_docx
    ctx.facts["word_judgment"] = judged
    ctx.facts["word_source_path"] = res.pdf
    ctx.input_path = res.pdf
    ctx.current_path = res.pdf
    before, after = rep.before, rep.after
    return (
        f"Word file: {before.count('error')} error(s), {before.count('warning')} warning(s) and "
        f"{before.count('tip')} tip(s) found, {len(rep.fixed())} fixed, "
        f"{after.count('error')} error(s) left; turned into a tagged PDF with LibreOffice. "
    )


class IntakeStage:
    name = "intake"

    def run(self, ctx: JobContext) -> StageResult:
        s = ctx.settings
        word_summary = ""
        if "word" not in ctx.facts and sniff_word(ctx.input_path):
            step = run_word_step(ctx)
            if isinstance(step, StageResult):
                return step
            word_summary = step
        repaired_path = ctx.work_dir / "intake-repaired.pdf"
        try:
            info = inspect(
                ctx.input_path,
                s.max_pages,
                s.max_upload_bytes,
                limits=SafetyLimits(
                    max_page_side_pt=s.max_page_side_pt,
                    max_content_mb_per_page=s.max_content_mb_per_page,
                    max_content_mb_total=s.max_content_mb_total,
                    max_image_mb=s.max_image_mb,
                    max_objects=s.max_objects,
                ),
                repaired_out=repaired_path,
            )
        except IntakeError as exc:
            return StageResult(self.name, StageStatus.FAILED, exc.message, {"code": exc.code})
        ctx.facts["intake"] = info
        summary = word_summary + (
            f"{info.pages} page(s), PDF {info.pdf_version}, "
            f"{'tagged' if info.tagged else 'not tagged'}"
        )
        if (info.repaired or info.tidied) and repaired_path.is_file():
            # every later stage, and the proof that no page changed, start from the repaired copy
            ctx.input_path = repaired_path
            ctx.current_path = repaired_path
            summary += (
                "; damaged structure repaired first"
                if info.repaired
                else "; small faults in the file's structure tidied"
            )
        if info.safety.active_content:
            summary += "; holds " + ", ".join(info.safety.active_content) + " (left as they are)"
        return StageResult(
            self.name,
            StageStatus.DONE,
            summary,
            {
                "pages": info.pages,
                "tagged": info.tagged,
                "has_struct_tree": info.has_struct_tree,
                "encrypted": info.encrypted,
                "has_forms": info.has_forms,
                "repaired": info.repaired,
                "tidied": info.tidied,
                "safety": info.safety.as_dict(),
            }
            | (_word_data(ctx) if word_summary else {}),
        )


def _word_data(ctx: JobContext) -> dict[str, object]:
    rep = ctx.facts.get("word")
    judged = ctx.facts.get("word_judgment")
    data: dict[str, object] = {"source": "docx"}
    if isinstance(rep, WordFixReport):
        data["word"] = rep.as_dict()
    if isinstance(judged, JudgmentReport) and judged.calls:
        data["word_alt_text"] = judged.as_dict()
    return data


class BaselineStage:
    name = "baseline"

    def run(self, ctx: JobContext) -> StageResult:
        try:
            rep = run_verapdf(
                ctx.current_path, ctx.settings.verapdf_cmd, ctx.settings.verapdf_timeout_s
            )
        except VeraPdfError as exc:
            return StageResult(self.name, StageStatus.FAILED, str(exc))
        ctx.facts["baseline"] = rep
        return StageResult(
            self.name,
            StageStatus.DONE,
            f"veraPDF PDF/UA-1: {rep.failed_rules} rule(s) failed, {rep.passed_rules} passed",
            rep.as_dict(),
        )


class TextLayerStage:
    """OCR the scanned pages and add an invisible text layer (ADR 16)."""

    name = "text_layer"

    def run(self, ctx: JobContext) -> StageResult:
        from a11y_engine.ocr.layer import PageText, add_text_layer
        from a11y_engine.ocr.read import OcrReport, add_ocr_layer

        stored = ctx.facts.get("ocr_text")
        if isinstance(stored, list):
            # A reviewed plan is written again: put back the same words, without reading again.
            texts = [PageText.from_json(t) for t in stored]
            if not texts:
                return StageResult(self.name, StageStatus.SKIPPED, "No scanned pages.")
            out = ctx.next_path(self.name)
            written = add_text_layer(ctx.current_path, out, texts)
            ctx.current_path = out
            ctx.facts["ocr_pages"] = sorted(written)
            return StageResult(
                self.name, StageStatus.DONE, f"Text layer put back on {len(written)} page(s)"
            )
        if not ctx.settings.ocr_enabled:
            return StageResult(self.name, StageStatus.SKIPPED, "OCR is switched off.")
        out = ctx.next_path(self.name)
        try:
            report: OcrReport = add_ocr_layer(
                ctx.current_path,
                out,
                languages=ctx.settings.ocr_languages,
                threads=ctx.settings.ocr_threads,
                hybrid_below=ctx.settings.ocr_hybrid_below,
                budget_s=ctx.settings.ocr_budget_s,
            )
        except Exception as exc:  # a file PDFium or pikepdf can't take: go on without a layer
            return StageResult(
                self.name, StageStatus.SKIPPED, f"OCR not run ({type(exc).__name__})"
            )
        ctx.facts["ocr"] = report
        data = report.as_dict()
        if report.texts:
            ctx.current_path = out
            ctx.facts["ocr_pages"] = [p.index for p in report.read]
            path = ctx.work_dir / "ocr.json"
            path.write_text(json.dumps([t.to_json() for t in report.texts]))
            ctx.facts["ocr_text_path"] = path
        if not report.scanned and not report.scanner_layers:
            msg = "No scanned pages."
            if report.partly_scanned:
                n = len(report.partly_scanned)
                msg += f" {n} page(s) are mostly a picture with a little text; not read."
            return StageResult(self.name, StageStatus.SKIPPED, msg, data)
        if report.unavailable:
            return StageResult(
                self.name,
                StageStatus.SKIPPED,
                f"{len(report.scanned)} scanned page(s) not read: {report.unavailable}",
                data,
            )
        engines = sorted({p.engine for p in report.read})
        summary = f"Read {len(report.read)} of {len(report.scanned)} scanned page(s)"
        if engines:
            summary += f" ({', '.join(engines)})"
        uncertain = [p.index + 1 for p in report.read if p.uncertain]
        if uncertain:
            summary += f"; reading uncertain on page(s) {uncertain[:10]}"
        if report.not_read:
            summary += f"; not read: page(s) {sorted(i + 1 for i in report.not_read)[:10]}"
        if report.scanner_layers:
            summary += f"; {len(report.scanner_layers)} page(s) keep the scanner's own text"
        return StageResult(self.name, StageStatus.DONE, summary, data)


def save_repair(ctx: JobContext, plan: RepairPlan) -> None:
    path = ctx.work_dir / "repair.json"
    path.write_text(plan.model_dump_json(indent=1))
    ctx.facts["repair_plan"] = plan
    ctx.facts["repair_path"] = path


def save_plan(ctx: JobContext, plan: StructurePlan) -> None:
    path = ctx.work_dir / "plan.json"
    path.write_text(plan.model_dump_json(indent=1))
    ctx.facts["plan"] = plan
    ctx.facts["plan_path"] = path


def analyse_file(ctx: JobContext, path: Path) -> tuple[StructurePlan, dict[str, object]]:
    """Layout analysis with the tables the detector finds (when tables are switched on).

    Inside a sandbox child, this runs in a process of its own (in the same session, under the
    same limits): the page readers and the table models hold about 2 GB on a 200-page file and
    Python gives little of it back, so the later steps and veraPDF's Java would start from there.
    When that process ends, all of it is returned (ADR 17)."""
    ocr = ctx.facts.get("ocr")
    if memory_room_mb() is None:
        return _analyse_file(ctx.settings, path, ocr)
    ocr_file = None
    if ocr is not None:
        # The OCR report is this job's own data (made a stage ago in this process), so it
        # travels to the layout process as a pickle in the job's work folder.
        ocr_file = ctx.work_dir / "ocr-report.pickle"
        ocr_file.write_bytes(pickle.dumps(ocr))
    v = sandbox.run(
        "a11y_engine.pipeline.stages:analyse_in_child",
        {
            "path": str(path),
            "settings_json": ctx.settings.model_dump_json(
                exclude={"signing_secret", "reviewer_token"}
            ),
            "ocr_path": str(ocr_file) if ocr_file else None,
        },
        sandbox.Limits(wall_s=ctx.settings.job_timeout_s, memory_mb=ctx.settings.job_memory_mb),
        ctx.work_dir / "layout",
        own_session=False,
    )
    if not v.ok:
        raise RuntimeError(f"layout stopped: {v.code}")
    return StructurePlan.model_validate_json(v.value["plan"]), dict(v.value["info"])


def analyse_in_child(
    path: str, settings_json: str, ocr_path: str | None = None
) -> dict[str, object]:
    ocr = pickle.loads(Path(ocr_path).read_bytes()) if ocr_path else None  # noqa: S301 (ours)
    plan, info = _analyse_file(Settings.model_validate_json(settings_json), Path(path), ocr)
    return {"plan": plan.model_dump_json(), "info": info}


def _analyse_file(
    settings: Settings, path: Path, ocr: Any = None
) -> tuple[StructurePlan, dict[str, object]]:
    pages = read_pages(path, keep_raw=False)  # tagging untagged pages never rewrites operators
    trim_memory()  # what the readers freed goes back before the table models load
    found = None
    info: dict[str, object] = {}
    if settings.tables_enabled:
        found = find_tables(
            path,
            pages,
            name=settings.table_detector,
            threads=settings.table_threads,
            budget_s=settings.table_docling_budget_s,
            min_free_mb=settings.table_docling_min_free_mb,
        )
        info = {
            "detector": found.detector,
            "regions": found.count(),
            "seconds": round(sum(p.seconds for p in found.pages.values()), 2),
        }
        if found.unavailable:
            info["unavailable"] = found.unavailable
        if found.fallback:
            info["fallback"] = found.fallback
    plan = analyse(pages, found, ocr)
    info["tables"] = sum(1 for b in plan.blocks() if b.role == "table")
    return plan, info


class LayoutStage:
    name = "layout"

    def run(self, ctx: JobContext) -> StageResult:
        if isinstance(ctx.facts.get("plan"), StructurePlan):
            plan: StructurePlan = ctx.facts["plan"]
            return StageResult(
                self.name, StageStatus.DONE, "Using the reviewed plan", plan.counts()
            )
        info = ctx.facts.get("intake")
        if isinstance(ctx.facts.get("repair_plan"), RepairPlan):
            a = assess(ctx.current_path)
            a.route = "repair"
            ctx.facts["assessment"] = a
            return StageResult(
                self.name, StageStatus.DONE, "Using the reviewed repair", {"route": "repair"}
            )
        if (info is not None and info.has_struct_tree) or has_tag_marks(ctx.current_path):
            return self._already_tagged(ctx)
        plan, tables = analyse_file(ctx, ctx.current_path)
        if not plan.supported:
            return StageResult(
                self.name,
                StageStatus.SKIPPED,
                f"Not tagged: {plan.reason}",
                {"code": "unsupported"},
            )
        save_plan(ctx, plan)
        counts = plan.counts()
        flagged = [p.index + 1 for p in plan.pages if p.flags]
        summary = ", ".join(f"{v} {k}" for k, v in sorted(counts.items()) if k != "artifact")
        return StageResult(
            self.name,
            StageStatus.DONE,
            f"Found {summary}" + (f"; pages to check: {flagged[:10]}" if flagged else ""),
            {"counts": counts, "pages_flagged": flagged, "tables": tables},
        )

    def _already_tagged(self, ctx: JobContext) -> StageResult:
        """Keep the author's tags and repair them, or rebuild when there is too little to keep."""
        a = assess(ctx.current_path)
        data: dict[str, object] = {
            "route": a.route,
            "reason": a.reason,
            "coverage": round(a.coverage, 3) if a.coverage is not None else None,
            "tables": a.tables,
        }
        if a.route == "rebuild":
            stripped = ctx.next_path("strip")
            removed = strip_tags(ctx.current_path, stripped)
            plan, tables = analyse_file(ctx, stripped)
            if plan.supported:
                kept = carry_alts(plan, a)
                ctx.current_path = stripped
                save_plan(ctx, plan)
                data.update(
                    {
                        "marks_removed": removed,
                        "descriptions_kept": kept,
                        "counts": plan.counts(),
                        "tables": tables,
                    }
                )
                return StageResult(
                    self.name,
                    StageStatus.DONE,
                    f"Old tags rebuilt ({a.reason}); {kept} author description(s) kept",
                    data,
                )
            data["route"] = "repair"
            data["reason"] = f"{a.reason}; rebuilding was not possible ({plan.reason})"
            a.route = "repair"
            a.reason = str(data["reason"])
        ctx.facts["assessment"] = a
        return StageResult(
            self.name, StageStatus.DONE, f"Existing tags will be repaired: {a.reason}", data
        )


def judgment_client(ctx: JobContext, injected: JudgmentClient | None) -> JudgmentClient | None:
    """One Claude client per file, shared by the stages, so the per-file cap covers them all.
    None when Claude is off (no key): pictures then keep placeholders for the reviewer."""
    shared = ctx.facts.get("judgment_client")
    if isinstance(shared, JudgmentClient):
        return shared
    if injected is not None:
        client = injected
    elif ctx.settings.claude_on:
        client = JudgmentClient(ctx.settings)
    else:
        return None
    ctx.facts["judgment_client"] = client
    return client


class JudgmentStage:
    name = "judgment"

    def __init__(self, client: JudgmentClient | None = None) -> None:
        self.client = client

    def run(self, ctx: JobContext) -> StageResult:
        plan = ctx.facts.get("plan")
        if not isinstance(plan, StructurePlan):
            return StageResult(self.name, StageStatus.SKIPPED, "No structure plan to judge.")
        figures = [b for b in plan.blocks() if b.role == "figure"]
        if ctx.facts.get("plan_reviewed"):
            return StageResult(self.name, StageStatus.SKIPPED, "Plan already reviewed by a person.")
        client = judgment_client(ctx, self.client)
        if client is None:
            return StageResult(
                self.name,
                StageStatus.SKIPPED,
                f"Claude is off: {len(figures)} picture(s) need a description from the reviewer.",
                {"figures": len(figures)},
            )
        report = run_judgment(
            client,
            plan,
            ctx.current_path,
            ctx.settings.claude_max_figures,
            ctx.settings.claude_order_check_below,
            ctx.settings.claude_min_figure_pt,
        )
        save_plan(ctx, plan)
        data = report.as_dict()
        return StageResult(
            self.name,
            StageStatus.DONE,
            f"{report.summary()}; {report.pages_checked} page(s) order-checked, "
            f"{len(report.pages_flagged)} flagged",
            data,
        )


def save_forms(ctx: JobContext, plan: FormPlan) -> None:
    path = ctx.work_dir / "forms.json"
    path.write_text(plan.model_dump_json(indent=1))
    ctx.facts["form_plan"] = plan
    ctx.facts["form_path"] = path


def run_forms(ctx: JobContext) -> tuple[str, dict[str, object]] | None:
    """Name and tag the form fields of the current file (after tags and font text maps, so
    labels read as text). Returns a summary and data, or None for a file without fields."""
    try:
        with pikepdf.open(ctx.current_path) as pdf:
            if not has_form_fields(pdf):
                ctx.facts.pop("form_plan", None)
                return None
    except pikepdf.PdfError:
        return None
    reviewed = ctx.facts.get("form_plan")
    out = ctx.next_path("forms")
    try:
        plan, report = apply_forms(
            ctx.current_path, out, reviewed if isinstance(reviewed, FormPlan) else None
        )
    except Exception as exc:  # a form the step can't read: keep the file as it was
        return f"form fields not tagged ({type(exc).__name__})", {"error": type(exc).__name__}
    ctx.current_path = out
    save_forms(ctx, plan)
    ctx.facts["form_alts"] = bool(report.changes.get("radio button choices described"))
    named = report.fields - report.changes.get("placeholder names", 0)
    summary = f"{named} of {report.fields} form field(s) named"
    if report.tree:
        summary += ", each in a form tag"
    return summary, report.as_dict() | {"open_items": len(plan.open_items())}


class StructureStage:
    name = "structure"

    def __init__(self, client: JudgmentClient | None = None) -> None:
        self.client = client

    def run(self, ctx: JobContext) -> StageResult:
        plan = ctx.facts.get("plan")
        if not isinstance(plan, StructurePlan):
            if "assessment" in ctx.facts:
                return self._repair(ctx)
            return StageResult(self.name, StageStatus.SKIPPED, "No structure plan; tags not added.")
        out = ctx.next_path(self.name)
        try:
            report = write_tagged(ctx.current_path, out, plan)
        except WriteError as exc:
            return StageResult(self.name, StageStatus.SKIPPED, f"Tags not added: {exc}")
        ctx.current_path = out
        ctx.facts["structure"] = report
        return StageResult(
            self.name,
            StageStatus.DONE,
            f"Tagged {report.pages} page(s): {sum(report.elements.values())} tags, "
            f"{report.links_tagged} link(s), {report.bookmarks} bookmark(s)",
            report.as_dict(),
        )

    def _repair(self, ctx: JobContext) -> StageResult:
        out = ctx.next_path(self.name)
        reviewed = ctx.facts.get("repair_plan")
        ctx.facts["pre_repair_path"] = ctx.current_path
        try:
            rp = repair(
                ctx.current_path,
                out,
                ctx.facts["assessment"],
                reviewed if isinstance(reviewed, RepairPlan) else None,
            )
        except Exception as exc:  # a file the repair can't read: keep it as it was
            return StageResult(
                self.name, StageStatus.SKIPPED, f"Tags not repaired ({type(exc).__name__})"
            )
        if isinstance(reviewed, RepairPlan):
            # the reviewer's confirmations carry over (items are rebuilt in the same order)
            done = {i.id for i in reviewed.items if i.confirmed}
            for item in rp.items:
                item.confirmed = item.confirmed or item.id in done
        drafts: dict[str, object] | None = None
        if not isinstance(reviewed, RepairPlan):
            out, rp, drafts = self._draft_alts(ctx, out, rp)
        ctx.current_path = out
        save_repair(ctx, rp)
        n = sum(rp.changes.values())
        data = rp.model_dump(exclude={"items", "drafted_alts", "drafted_notes"})
        data["items"] = len(rp.items)
        summary = f"Repaired existing tags: {n} change(s), {len(rp.open_items())} item(s) to check"
        if drafts is not None:
            data["judgment"] = drafts
            summary += f"; {drafts['alt_drafted']} picture description(s) drafted by AI"
        return StageResult(self.name, StageStatus.DONE, summary, data)

    def _draft_alts(
        self, ctx: JobContext, out: Path, rp: RepairPlan
    ) -> tuple[Path, RepairPlan, dict[str, object] | None]:
        """AI drafts for pictures the author left without a description, then the repair
        once more so the drafts reach the file. Any failure keeps the first repair."""
        if "word" in ctx.facts:
            # A PDF made from a Word file: descriptions belong in the Word file, where the
            # Word step drafted them, so both files say the same (ADR 22).
            return out, rp, None
        wanted = [
            i
            for i in rp.items
            if i.kind in ("figure_alt", "new_figure") and i.alt_source == "placeholder"
        ]
        if not wanted:
            return out, rp, None
        client = judgment_client(ctx, self.client)
        if client is None:
            return out, rp, None
        src = ctx.facts["pre_repair_path"]
        report = draft_repair_alts(
            client, rp, src, ctx.settings.claude_max_figures, ctx.settings.claude_min_figure_pt
        )
        if rp.drafted_alts or rp.drafted_notes:
            again = ctx.next_path("structure-drafts")
            try:
                rp = repair(src, again, ctx.facts["assessment"], rp)
                out = again
            except Exception as exc:  # keep the first repair; the drafts are lost
                report.errors.append(f"repair with drafts: {type(exc).__name__}")
        return out, rp, report.as_dict()


class SettingsStage:
    name = "settings"

    def run(self, ctx: JobContext) -> StageResult:
        out = ctx.next_path(self.name)
        plan = ctx.facts.get("plan")
        title = plan.title if isinstance(plan, StructurePlan) else ""
        lang = plan.lang if isinstance(plan, StructurePlan) else ""
        choose_from: tuple[str, ...] = ()
        if ctx.facts.get("ocr_pages"):  # text we read from scans is in an OCR language
            from a11y_engine.ocr.read import OCR_LANG_CODES

            models = ctx.settings.ocr_languages.split("+")
            choose_from = tuple(OCR_LANG_CODES[m] for m in models if m in OCR_LANG_CODES)
        # text maps first: the title and language are then read from the text a screen
        # reader will get (a font that had no map reads as glyph numbers before)
        fonts_out = ctx.next_path("fonts")
        fonts = fix_fonts(ctx.current_path, fonts_out)
        ctx.facts["fonts"] = fonts
        glyphs_out = ctx.next_path("glyphs")
        glyphs = add_missing_glyphs(fonts_out, glyphs_out)
        ctx.facts["glyphs"] = glyphs
        if glyphs.changed:
            fonts_out = glyphs_out
        report = apply_settings_fixes(fonts_out, out, ctx.original_name, title, lang, choose_from)
        ctx.facts["settings"] = report
        ctx.current_path = out
        n = len(report.changes)
        data = report.as_dict()
        data["fonts"] = fonts.as_dict()
        data["glyphs"] = glyphs.as_dict()
        summary = f"{n} setting(s) changed"
        if fonts.tounicode_added:
            summary += f"; text maps added or completed for {len(fonts.tounicode_added)} font(s)"
        if glyphs.changed:
            summary += f"; empty letters added to {len(glyphs.fixed)} embedded font(s)"
        if fonts.ligatures_mapped:
            summary += (
                f"; joined letters given their letters in {len(fonts.ligatures_mapped)} font(s)"
            )
        if fonts.symbols_mapped:
            n_sym = len(fonts.symbols_mapped)
            summary += f"; bullets and symbols given real characters in {n_sym} font(s)"
        # form fields before font embedding, so undoing the embedding keeps the field names
        forms = run_forms(ctx)
        if forms is not None:
            summary += f"; {forms[0]}"
            data["forms"] = forms[1]
        ctx.facts.pop("embedded_fonts", None)
        ctx.facts.pop("pre_embed_path", None)
        if ctx.settings.embed_fonts and not ctx.facts.get("embedding_undone"):
            embed_out = ctx.next_path("embed")
            before_embed = ctx.current_path
            emb = embed_fonts_checked(before_embed, embed_out)
            data["embedded_fonts"] = emb.as_dict()
            data["font_notes"] = emb.open_items()
            ctx.facts["embedded_fonts"] = emb
            if emb.changed:
                ctx.facts["pre_embed_path"] = before_embed
                ctx.current_path = embed_out
                summary += f"; {len(emb.embedded)} font(s) embedded with same-width free fonts"
            if emb.left or emb.undone:
                summary += f"; {len(emb.left) + len(emb.undone)} font(s) still not embedded"
        return StageResult(self.name, StageStatus.DONE, summary, data)


class ValidateStage:
    name = "validate"

    def run(self, ctx: JobContext) -> StageResult:
        res = self._check(ctx)
        emb = ctx.facts.get("embedded_fonts")
        pre_embed = ctx.facts.get("pre_embed_path")
        if res.status is StageStatus.FAILED and isinstance(emb, EmbedReport) and pre_embed:
            # Something failed with the free fonts in: check again without them, and keep
            # them out if the repair below runs the settings stage again.
            ctx.current_path = pre_embed
            ctx.facts["embedding_undone"] = res.summary
            ctx.facts.pop("pre_embed_path", None)
            emb.undo_all(f"the file failed a check with it ({res.summary})")
            again = self._check(ctx)
            again.data["fonts_undone"] = res.summary
            again.data["embedded_fonts"] = emb.as_dict()
            res = again
        pre = ctx.facts.get("pre_repair_path")
        if res.status is not StageStatus.FAILED or pre is None:
            return res
        # The repair of existing tags made something worse: deliver the file with settings
        # fixes only, as before the repair existed, and say why.
        ctx.current_path = pre
        ctx.facts.pop("repair_plan", None)
        ctx.facts.pop("repair_path", None)
        ctx.facts.pop("pre_repair_path", None)
        SettingsStage().run(ctx)
        again = self._check(ctx)
        again.data["repair_undone"] = res.summary
        again.summary = f"Repair undone ({res.summary}); settings fixes only. {again.summary}"
        return again

    def _check(self, ctx: JobContext) -> StageResult:
        fonts = ctx.facts.get("fonts")
        emb = ctx.facts.get("embedded_fonts")
        check = integrity.compare(
            ctx.input_path,
            ctx.current_path,
            allow_text_change=bool(fonts is not None and fonts.text_maps_changed)
            or bool(ctx.facts.get("ocr_pages")),
            letter_fonts=emb.font_names() if isinstance(emb, EmbedReport) else None,
        )
        data: dict[str, object] = {"integrity": check}
        if not check["ok"]:
            return StageResult(
                self.name, StageStatus.FAILED, "The output changed page content or text.", data
            )
        try:
            after = run_verapdf(
                ctx.current_path, ctx.settings.verapdf_cmd, ctx.settings.verapdf_timeout_s
            )
        except VeraPdfError as exc:
            return StageResult(self.name, StageStatus.FAILED, str(exc), data)
        before: VeraReport | None = ctx.facts.get("baseline")
        ctx.facts["after"] = after
        data["after"] = after.as_dict()
        if before is not None:
            fixed = sorted(before.failed_ids - after.failed_ids)
            new_all = after.failed_ids - before.failed_ids
            # Adding an XMP stream (to fix 7.1-8) lets veraPDF run rules that need one:
            # 5-1, the PDF/UA identifier, which we never set on purpose, and 7.2-33, the
            # language of the metadata, which fails only when no language could be set.
            # Those are "unmasked", not regressions.
            unmasked = UNMASKED_BY_METADATA & new_all if "7.1-8" in before.failed_ids else set()
            if "repair_plan" in ctx.facts:
                # veraPDF checks font data and the language of descriptions only for content
                # in the tree. Repairing puts more content in the tree, so it can expose a
                # font problem that was always there (the engine never changes fonts here),
                # or a description whose language is unknown because the document's is.
                unmasked |= {r for r in new_all if r.startswith("7.21.")}
                if "7.2-34" in after.failed_ids:
                    unmasked |= UNMASKED_BY_LANGUAGE & new_all
            if "7.2-34" in after.failed_ids or not _has_language(ctx.current_path):
                # The document's language is still unknown (often text without a font map,
                # or no text at all): names, bookmarks and metadata the engine adds can't
                # have a known language either, nor the choice described on a radio button's
                # form tag. Setting the language, a review step, fixes all of them.
                unmasked |= UNMASKED_WITHOUT_LANGUAGE & new_all
                if ctx.facts.get("form_alts"):
                    unmasked |= {"7.2-22"} & new_all
            new = sorted(new_all - unmasked)
            data["rules_unmasked"] = sorted(unmasked)
            data.update({"rules_fixed": fixed, "rules_newly_failing": new})
            if new:
                return StageResult(
                    self.name, StageStatus.FAILED, f"{len(new)} rule(s) newly failing", data
                )
            if after.failed_ids == {IDENTIFIER_RULE} and (
                "structure" in ctx.facts or "repair_plan" in ctx.facts
            ):
                after = self._with_identifier(ctx, data) or after
                fixed = sorted(before.failed_ids - after.failed_ids)
                data.update({"rules_fixed": fixed})
            summary = (
                f"{len(fixed)} veraPDF rule(s) went from fail to pass; "
                f"{after.failed_rules} still fail"
            )
        else:
            summary = f"{after.failed_rules} veraPDF rule(s) fail"
        return StageResult(self.name, StageStatus.DONE, summary, data)

    def _with_identifier(self, ctx: JobContext, data: dict[str, object]) -> VeraReport | None:
        """Only the PDF/UA identifier is missing: add it and check again."""
        out = ctx.next_path("uaid")
        add_pdfua_identifier(ctx.current_path, out)
        try:
            rep = run_verapdf(out, ctx.settings.verapdf_cmd, ctx.settings.verapdf_timeout_s)
        except VeraPdfError:
            return None
        if rep.failed_rules:
            data["identifier"] = "not added: other rules failed with it"
            return None
        ctx.current_path = out
        ctx.facts["after"] = rep
        data["after"] = rep.as_dict()
        data["identifier"] = "added after every machine-checkable rule passed"
        return rep


class ReviewStage:
    name = "review"

    def run(self, ctx: JobContext) -> StageResult:
        # Every fixed file waits for a person. The API's review endpoint records the decision.
        plan = ctx.facts.get("plan")
        items = plan.open_items() if isinstance(plan, StructurePlan) else []
        rp = ctx.facts.get("repair_plan")
        if isinstance(rp, RepairPlan):
            items += rp.open_items()
        fp = ctx.facts.get("form_plan")
        if isinstance(fp, FormPlan):
            items += fp.open_items()
        wr = ctx.facts.get("word")
        if isinstance(wr, WordFixReport):
            items = wr.open_items() + items
        summary = "Waiting for a person to review the changes."
        if items:
            summary += f" {len(items)} item(s) to check before approval."
        emb = ctx.facts.get("embedded_fonts")
        notes = emb.open_items() if isinstance(emb, EmbedReport) else []
        glyphs = ctx.facts.get("glyphs")
        if isinstance(glyphs, GlyphReport):
            notes += glyphs.open_items()
        after = ctx.facts.get("after")
        notes += explain(after if isinstance(after, VeraReport) else None, ctx.current_path)
        return StageResult(
            self.name, StageStatus.DONE, summary, {"open_items": items, "notes": notes}
        )


class DeliverStage:
    name = "deliver"

    def run(self, ctx: JobContext) -> StageResult:
        final = ctx.work_dir / "output.pdf"
        shutil.copyfile(ctx.current_path, final)
        ctx.facts["output_path"] = final
        plan = ctx.facts.get("plan")
        if isinstance(plan, StructurePlan):
            (ctx.work_dir / "plan.json").write_text(json.dumps(plan.model_dump(), indent=1))
            ctx.facts["plan_path"] = ctx.work_dir / "plan.json"
        rp = ctx.facts.get("repair_plan")
        if isinstance(rp, RepairPlan):
            save_repair(ctx, rp)
        fp = ctx.facts.get("form_plan")
        if isinstance(fp, FormPlan):
            save_forms(ctx, fp)
        wr = ctx.facts.get("word")
        docx = ctx.facts.get("word_docx_path")
        if isinstance(wr, WordFixReport) and isinstance(docx, Path):
            shutil.copyfile(docx, ctx.work_dir / "output.docx")
            ctx.facts["docx_output_path"] = ctx.work_dir / "output.docx"
            (ctx.work_dir / "word.json").write_text(json.dumps(wr.as_dict(), indent=1))
            ctx.facts["word_path"] = ctx.work_dir / "word.json"
        return StageResult(
            self.name,
            StageStatus.DONE,
            "Output stored; download unlocks after review.",
            {},
        )
