"""RQ job function: runs the pipeline for one job, in a limited child process, and records the
outcome. Whatever happens to the child (a time or memory limit, a crash), the job ends in a state
the client and the reviewer can see, never stuck at "running"."""

from __future__ import annotations

import json
import logging
import shutil
import tempfile
from dataclasses import asdict
from pathlib import Path

from a11y_engine import sandbox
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


def pictures_key(job_id: str) -> str:
    """Fingerprints of the file's pictures, to find the same picture in other files (ADR 18)."""
    return f"plans/{job_id.replace('-', '')}-pictures.json"


def word_key(job_id: str) -> str:
    """What the Word checks found and fixed (ADR 22); lives and expires with the plan."""
    return f"plans/{job_id.replace('-', '')}-word.json"


def docx_output_key(job_id: str) -> str:
    """The fixed Word file, next to the tagged PDF made from it."""
    return f"outputs/{job_id.replace('-', '')}.docx"


def word_source_key(job_id: str) -> str:
    """The PDF LibreOffice made from the fixed Word file: the "original" for the console's PDF
    steps, deleted with the client's original once the review is done."""
    return f"outputs/{job_id.replace('-', '')}-source.pdf"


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


# Error codes the client status maps to plain words (client_api._FAILED_WORDS).
SANDBOX_CODES = {"timeout": "too_slow", "memory": "too_complex", "crashed": "unreadable"}


def run_job_in_child(
    job_id: str, original_name: str, input_path: str, work_dir: str, settings_json: str
) -> dict[str, object]:
    """The pipeline, inside the sandbox. Records each stage as it ends, writes the report and
    returns where the outputs are (paths inside `work_dir`)."""
    settings = Settings.model_validate_json(settings_json)
    store = JobStore(settings.database_url)
    return _run_pipeline(job_id, original_name, Path(input_path), Path(work_dir), settings, store)


def _run_pipeline(
    job_id: str,
    original_name: str,
    local_in: Path,
    work: Path,
    settings: Settings,
    store: JobStore,
) -> dict[str, object]:
    ctx = JobContext(job_id, original_name, local_in, work, settings)
    summaries: list[dict[str, object]] = []

    def on_stage(res: StageResult) -> None:
        summaries.append(_summary(res))
        store.update(job_id, stages=summaries)
        log.info("stage %s", json.dumps(_summary(res)))

    results = run_pipeline(ctx, on_stage=on_stage)
    report_file = work / "report.json"
    report_file.write_text(
        json.dumps(
            {"job_id": job_id, "stages": [asdict(r) for r in results]}, default=str, indent=2
        )
    )
    failed = next((r for r in results if r.status is StageStatus.FAILED), None)
    out: dict[str, object] = {
        "report": str(report_file),
        "pages": ctx.facts["intake"].pages if "intake" in ctx.facts else None,
        "failed_code": (
            str(failed.data.get("code", f"{failed.stage}_failed")) if failed is not None else None
        ),
    }
    for key in (
        "output_path",
        "plan_path",
        "repair_path",
        "form_path",
        "ocr_text_path",
        "docx_output_path",
        "word_path",
        "word_source_path",
    ):
        if key in ctx.facts:
            out[key] = str(ctx.facts[key])
    return out


def _child_settings(settings: Settings) -> str:
    """What the child needs, minus the secrets it doesn't (it signs nothing, reviews nothing)."""
    return settings.model_dump_json(exclude={"signing_secret", "reviewer_token"})


def _fail(
    job_id: str,
    store: JobStore,
    storage: Storage,
    upload_key: str,
    code: str,
    words: str,
    stages: list[dict[str, object]],
    work: Path,
    pages: int | None = None,
) -> str:
    """End a job as failed with a stage the reviewer and client can read; drop the original."""
    summaries = [*stages, {"stage": "limits", "status": "failed", "summary": words, "seconds": 0}]
    rkey = report_key(job_id)
    report_file = work / "report-failed.json"
    report_file.write_text(json.dumps({"job_id": job_id, "stages": summaries}, default=str))
    storage.put_file(rkey, report_file)
    store.update(
        job_id, status="failed", error_code=code, stages=summaries, report_key=rkey, pages=pages
    )
    storage.delete(upload_key)
    return "failed"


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
    # The RQ job `job_id` runs whichever file's turn it is (fair turns between clients); each
    # file put one RQ job in line, so every file gets one. Files the purge took are passed over.
    picked = store.claim_next(job_id, ready=lambda j: storage.exists(j.upload_key))
    if picked is None:
        # nothing left in line: another RQ job already ran the file this one was made for
        log.info("skip RQ job %s: no file waiting", job_id)
        return "skipped"
    job, job_id = picked, picked.id
    original_name = picked.file_name or original_name
    work = Path(tempfile.mkdtemp(prefix="job-", dir=settings.data_dir))
    try:
        local_in = work / "input.pdf"
        shutil.copyfile(storage.path(job.upload_key), local_in)
        if settings.sandbox:
            outcome = sandbox.run(
                "a11y_engine.worker:run_job_in_child",
                {
                    "job_id": job_id,
                    "original_name": original_name,
                    "input_path": str(local_in),
                    "work_dir": str(work),
                    "settings_json": _child_settings(settings),
                },
                sandbox.Limits(wall_s=settings.job_timeout_s, memory_mb=settings.job_memory_mb),
                work / "sandbox",
            )
            if not outcome.ok:
                fresh = store.get(job_id)
                return _fail(
                    job_id,
                    store,
                    storage,
                    job.upload_key,
                    SANDBOX_CODES.get(outcome.code or "", "unreadable"),
                    outcome.failure_words,
                    list(fresh.stages) if fresh else [],
                    work,
                )
            facts: dict[str, object] = outcome.value
        else:
            facts = _run_pipeline(job_id, original_name, local_in, work, settings, store)
        return _store_outcome(job_id, job.upload_key, facts, store, storage)
    except Exception:
        # A bug here must not leave the job running forever, nor show the client a trace.
        log.exception("job %s failed outside the pipeline", job_id)
        fresh = store.get(job_id)
        return _fail(
            job_id,
            store,
            storage,
            job.upload_key,
            "engine_error",
            "The engine stopped on this file.",
            list(fresh.stages) if fresh else [],
            work,
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _store_outcome(
    job_id: str, upload_key: str, facts: dict[str, object], store: JobStore, storage: Storage
) -> str:
    rkey = report_key(job_id)
    storage.put_file(rkey, Path(str(facts["report"])))
    pages = facts.get("pages")
    pages = int(pages) if isinstance(pages, int) else None
    code = facts.get("failed_code")
    if code:
        store.update(job_id, status="failed", error_code=str(code), report_key=rkey, pages=pages)
        storage.delete(upload_key)  # nothing to deliver: drop the original now
        return "failed"
    output_key = f"outputs/{job_id.replace('-', '')}.pdf"
    storage.put_file(output_key, Path(str(facts["output_path"])))
    if "plan_path" in facts:
        storage.put_file(plan_key(job_id), Path(str(facts["plan_path"])))
    if "repair_path" in facts:
        storage.put_file(repair_key(job_id), Path(str(facts["repair_path"])))
    if "form_path" in facts:
        storage.put_file(forms_key(job_id), Path(str(facts["form_path"])))
    if "ocr_text_path" in facts:
        storage.put_file(ocr_key(job_id), Path(str(facts["ocr_text_path"])))
    if "docx_output_path" in facts:
        storage.put_file(docx_output_key(job_id), Path(str(facts["docx_output_path"])))
    if "word_path" in facts:
        storage.put_file(word_key(job_id), Path(str(facts["word_path"])))
    if "word_source_path" in facts:
        storage.put_file(word_source_key(job_id), Path(str(facts["word_source_path"])))
    store.update(
        job_id, status="awaiting_review", output_key=output_key, report_key=rkey, pages=pages
    )
    return "awaiting_review"
