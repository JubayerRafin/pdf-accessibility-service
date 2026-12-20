"""RQ job function: runs the pipeline for one job and records the outcome."""

from __future__ import annotations

import json
import logging
import shutil
import tempfile
from dataclasses import asdict
from pathlib import Path

from a11y_engine.config import Settings, get_settings
from a11y_engine.jobs import JobStore
from a11y_engine.pipeline import JobContext, StageResult, StageStatus, run_pipeline
from a11y_engine.storage import LocalStorage, Storage

log = logging.getLogger("a11y_engine.worker")


def plan_key(job_id: str) -> str:
    """The structure plan lives next to the report and expires with it."""
    return f"plans/{job_id.replace('-', '')}.json"


def forms_key(job_id: str) -> str:
    """The form fields and their names; lives and expires with the plan."""
    return f"plans/{job_id.replace('-', '')}-forms.json"


def repair_key(job_id: str) -> str:
    """What the repair of an already-tagged file did; lives and expires with the plan."""
    return f"plans/{job_id.replace('-', '')}-repair.json"


def ocr_key(job_id: str) -> str:
    """The words the OCR put on scanned pages, so a reviewed plan is written without OCR."""
    return f"plans/{job_id.replace('-', '')}-ocr.json"


def report_key(job_id: str) -> str:
    return f"reports/{job_id.replace('-', '')}.json"


def _summary(res: StageResult) -> dict[str, object]:
    # Only status, wording and timing go to the database; details go to the report object.
    return {
        "stage": res.stage,
        "status": res.status.value,
        "summary": res.summary,
        "seconds": res.seconds,
    }


def process_job(
    job_id: str,
    original_name: str = "document.pdf",
    settings: Settings | None = None,
    store: JobStore | None = None,
    storage: Storage | None = None,
) -> str:
    settings = settings or get_settings()
    store = store or JobStore(settings.database_url)
    storage = storage or LocalStorage(
        settings.data_dir, settings.signing_secret, settings.public_base_url
    )
    job = store.get(job_id)
    if job is None:
        raise LookupError(job_id)
    if job.status != "queued" or not storage.exists(job.upload_key):
        # deleted by the purge while it waited, or already taken by another worker
        log.info("skip job %s (%s)", job_id, job.status)
        return "skipped"
    store.update(job_id, status="running")
    work = Path(tempfile.mkdtemp(prefix="job-", dir=settings.data_dir))
    try:
        local_in = work / "input.pdf"
        shutil.copyfile(storage.path(job.upload_key), local_in)
        ctx = JobContext(job_id, original_name, local_in, work, settings)
        summaries: list[dict[str, object]] = []

        def on_stage(res: StageResult) -> None:
            summaries.append(_summary(res))
            store.update(job_id, stages=summaries)
            log.info("stage %s", json.dumps(_summary(res)))

        results = run_pipeline(ctx, on_stage=on_stage)
        report = {"job_id": job_id, "stages": [asdict(r) for r in results]}
        rkey = report_key(job_id)
        report_file = work / "report.json"
        report_file.write_text(json.dumps(report, default=str, indent=2))
        storage.put_file(rkey, report_file)

        failed = next((r for r in results if r.status is StageStatus.FAILED), None)
        pages = ctx.facts["intake"].pages if "intake" in ctx.facts else None
        if failed is not None:
            code = str(failed.data.get("code", f"{failed.stage}_failed"))
            store.update(job_id, status="failed", error_code=code, report_key=rkey, pages=pages)
            storage.delete(job.upload_key)  # nothing to deliver: drop the original now
            return "failed"
        output_key = f"outputs/{job_id.replace('-', '')}.pdf"
        storage.put_file(output_key, ctx.facts["output_path"])
        if "plan_path" in ctx.facts:
            storage.put_file(plan_key(job_id), ctx.facts["plan_path"])
        if "repair_path" in ctx.facts:
            storage.put_file(repair_key(job_id), ctx.facts["repair_path"])
        if "form_path" in ctx.facts:
            storage.put_file(forms_key(job_id), ctx.facts["form_path"])
        if "ocr_text_path" in ctx.facts:
            storage.put_file(ocr_key(job_id), ctx.facts["ocr_text_path"])
        store.update(
            job_id,
            status="awaiting_review",
            output_key=output_key,
            report_key=rkey,
            pages=pages,
        )
        return "awaiting_review"
    finally:
        shutil.rmtree(work, ignore_errors=True)
