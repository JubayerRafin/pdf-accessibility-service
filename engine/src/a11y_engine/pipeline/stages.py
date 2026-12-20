"""The ten pipeline stages.

Phase 2 adds layout, judgment and structure for born-digital files. The text layer for
scanned pages is still a stub (phase 3). A file that the structure stages can't handle
(already tagged, forms, scans) still gets the settings fixes and goes to review with the
reason, so nothing is silently skipped.
"""

from __future__ import annotations

import json
import shutil

from a11y_engine.llm.client import JudgmentClient
from a11y_engine.pdf import integrity
from a11y_engine.pdf.fonts import fix_fonts
from a11y_engine.pdf.intake import IntakeError, inspect
from a11y_engine.pdf.settings_fix import apply_settings_fixes
from a11y_engine.pdf.uaid import IDENTIFIER_RULE, add_pdfua_identifier
from a11y_engine.pipeline.base import JobContext, StageResult, StageStatus
from a11y_engine.structure.content import read_pages
from a11y_engine.structure.judgment import run_judgment
from a11y_engine.structure.layout import analyse
from a11y_engine.structure.plan import StructurePlan
from a11y_engine.structure.writer import WriteError, write_tagged
from a11y_engine.verapdf import VeraPdfError, VeraReport, run_verapdf

UNMASKED_BY_METADATA = frozenset({"5-1", "7.2-33"})


class IntakeStage:
    name = "intake"

    def run(self, ctx: JobContext) -> StageResult:
        try:
            info = inspect(ctx.input_path, ctx.settings.max_pages, ctx.settings.max_upload_bytes)
        except IntakeError as exc:
            return StageResult(self.name, StageStatus.FAILED, exc.message, {"code": exc.code})
        ctx.facts["intake"] = info
        return StageResult(
            self.name,
            StageStatus.DONE,
            f"{info.pages} page(s), PDF {info.pdf_version}, "
            f"{'tagged' if info.tagged else 'not tagged'}",
            {
                "pages": info.pages,
                "tagged": info.tagged,
                "has_struct_tree": info.has_struct_tree,
                "encrypted": info.encrypted,
                "has_forms": info.has_forms,
            },
        )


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


class _Stub:
    name = "stub"
    plan = ""

    def run(self, ctx: JobContext) -> StageResult:
        return StageResult(self.name, StageStatus.NOT_IMPLEMENTED, self.plan)


class TextLayerStage(_Stub):
    name = "text_layer"
    plan = "Phase 2: OCR scanned pages (OCRmyPDF) and add an invisible text layer."


def save_plan(ctx: JobContext, plan: StructurePlan) -> None:
    path = ctx.work_dir / "plan.json"
    path.write_text(plan.model_dump_json(indent=1))
    ctx.facts["plan"] = plan
    ctx.facts["plan_path"] = path


class LayoutStage:
    name = "layout"

    def run(self, ctx: JobContext) -> StageResult:
        if isinstance(ctx.facts.get("plan"), StructurePlan):
            plan: StructurePlan = ctx.facts["plan"]
            return StageResult(
                self.name, StageStatus.DONE, "Using the reviewed plan", plan.counts()
            )
        info = ctx.facts.get("intake")
        if info is not None and info.has_struct_tree:
            return StageResult(
                self.name,
                StageStatus.SKIPPED,
                "The file already has tags; checking and redoing existing tags is a later phase.",
                {"code": "already_tagged"},
            )
        if info is not None and info.has_forms:
            return StageResult(
                self.name,
                StageStatus.SKIPPED,
                "The file has form fields; forms are quoted and fixed by hand.",
                {"code": "forms"},
            )
        plan = analyse(read_pages(ctx.current_path))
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
            {"counts": counts, "pages_flagged": flagged},
        )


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
        if self.client is None and not ctx.settings.claude_on:
            return StageResult(
                self.name,
                StageStatus.SKIPPED,
                f"Claude is off: {len(figures)} picture(s) need a description from the reviewer.",
                {"figures": len(figures)},
            )
        client = self.client or JudgmentClient(ctx.settings)
        report = run_judgment(
            client,
            plan,
            ctx.current_path,
            ctx.settings.claude_max_figures,
            ctx.settings.claude_order_check_below,
        )
        save_plan(ctx, plan)
        data = report.as_dict()
        return StageResult(
            self.name,
            StageStatus.DONE,
            f"{report.alt_drafted} alt text draft(s), {report.marked_decorative} decorative, "
            f"{report.pages_checked} page(s) order-checked, {len(report.pages_flagged)} flagged",
            data,
        )


class StructureStage:
    name = "structure"

    def run(self, ctx: JobContext) -> StageResult:
        plan = ctx.facts.get("plan")
        if not isinstance(plan, StructurePlan):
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


class SettingsStage:
    name = "settings"

    def run(self, ctx: JobContext) -> StageResult:
        out = ctx.next_path(self.name)
        plan = ctx.facts.get("plan")
        title = plan.title if isinstance(plan, StructurePlan) else ""
        lang = plan.lang if isinstance(plan, StructurePlan) else ""
        report = apply_settings_fixes(ctx.current_path, out, ctx.original_name, title, lang)
        ctx.facts["settings"] = report
        fonts_out = ctx.next_path("fonts")
        fonts = fix_fonts(out, fonts_out)
        ctx.facts["fonts"] = fonts
        ctx.current_path = fonts_out
        n = len(report.changes)
        data = report.as_dict()
        data["fonts"] = fonts.as_dict()
        summary = f"{n} setting(s) changed"
        if fonts.changed:
            summary += f"; text maps added or completed for {len(fonts.tounicode_added)} font(s)"
        return StageResult(self.name, StageStatus.DONE, summary, data)


class ValidateStage:
    name = "validate"

    def run(self, ctx: JobContext) -> StageResult:
        fonts = ctx.facts.get("fonts")
        check = integrity.compare(
            ctx.input_path,
            ctx.current_path,
            allow_text_change=bool(fonts is not None and fonts.tounicode_added),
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
            new = sorted(new_all - unmasked)
            data["rules_unmasked"] = sorted(unmasked)
            data.update({"rules_fixed": fixed, "rules_newly_failing": new})
            if new:
                return StageResult(
                    self.name, StageStatus.FAILED, f"{len(new)} rule(s) newly failing", data
                )
            if after.failed_ids == {IDENTIFIER_RULE} and "structure" in ctx.facts:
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
        summary = "Waiting for a person to review the changes."
        if items:
            summary += f" {len(items)} item(s) to check before approval."
        return StageResult(self.name, StageStatus.DONE, summary, {"open_items": items})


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
        return StageResult(
            self.name,
            StageStatus.DONE,
            "Output stored; download unlocks after review.",
            {},
        )
