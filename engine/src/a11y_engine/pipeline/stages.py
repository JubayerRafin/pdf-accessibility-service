"""The ten pipeline stages. Phase 1 implements intake, baseline, settings and validate for real;
the rest are explicit stubs so the flow and the interfaces are fixed from day one."""

from __future__ import annotations

import shutil

from a11y_engine.pdf import integrity
from a11y_engine.pdf.intake import IntakeError, inspect
from a11y_engine.pdf.settings_fix import apply_settings_fixes
from a11y_engine.pipeline.base import JobContext, StageResult, StageStatus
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


class LayoutStage(_Stub):
    name = "layout"
    plan = "Phase 2: detect blocks per page with PaddleOCR LayoutDetection (PP-DocLayoutV3)."


class StructureStage(_Stub):
    name = "structure"
    plan = "Phase 2: build the tag tree and reading order from the layout."


class JudgmentStage(_Stub):
    name = "judgment"
    plan = (
        "Phase 2: Claude drafts alt text and checks reading order through the "
        "JudgmentClient wrapper, with strict JSON schemas."
    )


class SettingsStage:
    name = "settings"

    def run(self, ctx: JobContext) -> StageResult:
        out = ctx.next_path(self.name)
        report = apply_settings_fixes(ctx.current_path, out, ctx.original_name)
        ctx.facts["settings"] = report
        ctx.current_path = out
        n = len(report.changes)
        return StageResult(self.name, StageStatus.DONE, f"{n} setting(s) changed", report.as_dict())


class ValidateStage:
    name = "validate"

    def run(self, ctx: JobContext) -> StageResult:
        check = integrity.compare(ctx.input_path, ctx.current_path)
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
            summary = (
                f"{len(fixed)} veraPDF rule(s) went from fail to pass; "
                f"{after.failed_rules} still fail"
            )
        else:
            summary = f"{after.failed_rules} veraPDF rule(s) fail"
        return StageResult(self.name, StageStatus.DONE, summary, data)


class ReviewStage:
    name = "review"

    def run(self, ctx: JobContext) -> StageResult:
        # Every fixed file waits for a person. The API's review endpoint records the decision.
        return StageResult(
            self.name, StageStatus.DONE, "Waiting for a person to review the changes.", {}
        )


class DeliverStage:
    name = "deliver"

    def run(self, ctx: JobContext) -> StageResult:
        final = ctx.work_dir / "output.pdf"
        shutil.copyfile(ctx.current_path, final)
        ctx.facts["output_path"] = final
        return StageResult(
            self.name,
            StageStatus.DONE,
            "Output stored; download unlocks after review.",
            {},
        )
