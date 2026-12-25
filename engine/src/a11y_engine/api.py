"""FastAPI app: quote, signed upload URL, job create, job status, review, download, and the online
flow for pilot clients (`client_api`)."""

from __future__ import annotations

import hmac
import json
import secrets
import shutil
import tempfile
import uuid
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from a11y_engine import __version__, logs, sandbox
from a11y_engine.client_api import client_router
from a11y_engine.clients import ClientAuth, TokenAuth
from a11y_engine.config import Settings, get_settings
from a11y_engine.forms import FormPlan
from a11y_engine.jobqueue import rq_enqueue
from a11y_engine.jobs import Job, JobStore
from a11y_engine.models import (
    AttentionItem,
    BlockLine,
    BlockLines,
    DownloadResponse,
    JobCreate,
    JobResponse,
    QueueItem,
    QuoteRequest,
    QuoteResponse,
    ReadAloud,
    ReviewPayload,
    ReviewRequest,
    SamePicture,
    SamePictureCopied,
    SamePictureCopy,
    SamePictureMatch,
    SamePictureTarget,
    SplitRequest,
    StageSummary,
    UploadRequest,
    UploadResponse,
)
from a11y_engine.pictures import Picture, crop, fingerprint_regions, plan_pictures, same
from a11y_engine.pricing import quote
from a11y_engine.ratelimit import RateLimiter
from a11y_engine.review import (
    BlockEdit,
    EditError,
    FormEdits,
    PlanEdits,
    RepairEdits,
    TextLine,
    apply_edits,
    apply_form_edits,
    apply_repair_edits,
    block_lines,
    can_split_after,
    results_in,
    rewrite,
    rewrite_forms,
    rewrite_repair,
    split_block,
)
from a11y_engine.storage import LocalStorage, Storage
from a11y_engine.structure.plan import StructurePlan
from a11y_engine.structure.readaloud import read_aloud
from a11y_engine.structure.retag import RepairPlan
from a11y_engine.structure.verify import render_png
from a11y_engine.uploads import download_name
from a11y_engine.word.check import open_items_of
from a11y_engine.word.edit import WordEdits, edit_word_in_child
from a11y_engine.worker import (
    docx_output_key,
    forms_key,
    ocr_key,
    pictures_key,
    plan_key,
    repair_key,
    report_key,
    word_key,
    word_source_key,
)

Enqueue = Callable[[str, str], None]
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
ANONYMOUS_SLOT = "anonymous"  # upload slots of the plain /v1/uploads route (local use only)


def create_app(
    settings: Settings | None = None,
    store: JobStore | None = None,
    storage: Storage | None = None,
    enqueue: Enqueue | None = None,
    auth: ClientAuth | None = None,
    limiter: RateLimiter | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    settings.check_production()  # refuse to start with a laptop's secrets on a server
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    store = store or JobStore(settings.database_url)
    storage = storage or LocalStorage(
        settings.data_dir, settings.signing_secret, settings.public_base_url
    )
    enqueue = enqueue or rq_enqueue(settings)
    auth = auth or TokenAuth(store)
    limiter = limiter or RateLimiter()

    logs.install()  # signed links never reach a log line (ADR 17)
    app = FastAPI(title="PDF accessibility engine", version=__version__)
    origins = sorted(set(settings.review_origins) | set(settings.site_origins))
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST", "PUT"],
            allow_headers=["Content-Type", "X-Reviewer-Token", "Authorization"],
            max_age=600,
        )
    app.include_router(client_router(settings, store, storage, enqueue, auth, limiter))

    def anonymous_jobs() -> None:
        """The plain upload and job endpoints, for local use and tests only."""
        if not settings.anonymous_jobs:
            raise HTTPException(404, "Not found")

    def reviewer(x_reviewer_token: str = Header(default="")) -> None:
        """Only the reviewer may read plans, edit them or record a decision."""
        if not settings.reviewer_token:
            raise HTTPException(503, "Review is turned off (no reviewer token configured)")
        if not hmac.compare_digest(x_reviewer_token.encode(), settings.reviewer_token.encode()):
            raise HTTPException(401, "Reviewer token missing or wrong")

    def source(job: Job) -> Path:
        """The PDF the console's PDF steps start from: the client's PDF, or for a Word file the
        PDF made from the fixed Word file (ADR 22)."""
        key = word_source_key(job.id)
        return storage.path(key if storage.exists(key) else job.upload_key)

    def has_source(job: Job) -> bool:
        return storage.exists(word_source_key(job.id)) or storage.exists(job.upload_key)

    def load_word(job: Job) -> dict[str, Any] | None:
        key = word_key(job.id)
        if not storage.exists(key):
            return None
        data: dict[str, Any] = json.loads(storage.path(key).read_text())
        return data

    def load_plan(job: Job) -> StructurePlan | None:
        key = plan_key(job.id)
        if not storage.exists(key):
            return None
        return StructurePlan.model_validate_json(storage.path(key).read_text())

    def load_repair(job: Job) -> RepairPlan | None:
        key = repair_key(job.id)
        if not storage.exists(key):
            return None
        return RepairPlan.model_validate_json(storage.path(key).read_text())

    def load_forms(job: Job) -> FormPlan | None:
        key = forms_key(job.id)
        if not storage.exists(key):
            return None
        return FormPlan.model_validate_json(storage.path(key).read_text())

    def load_ocr_text(job: Job) -> list[dict[str, object]] | None:
        """The words OCR put on a scan's pages, to put back as they were (ADR 16)."""
        key = ocr_key(job.id)
        if not storage.exists(key):
            return None
        return list(json.loads(storage.path(key).read_text()))

    def store_forms(job: Job, work: Path) -> None:
        if (work / "forms.json").exists():
            storage.put_file(forms_key(job.id), work / "forms.json")

    def open_items(job: Job) -> list[str]:
        plan = load_plan(job)
        rp = load_repair(job)
        fp = load_forms(job)
        return (
            open_items_of(load_word(job))
            + (plan.open_items() if plan else [])
            + (rp.open_items() if rp else [])
            + (fp.open_items() if fp else [])
        )

    def load_report(job: Job) -> dict[str, object]:
        if not job.report_key or not storage.exists(job.report_key):
            return {}
        data: dict[str, object] = json.loads(storage.path(job.report_key).read_text())
        return data

    def get_job(job_id: str) -> Job:
        job = store.get(job_id)
        if job is None:
            raise HTTPException(404, "Job not found")
        return job

    def anonymous_job(job: Job = Depends(get_job)) -> Job:  # noqa: B008
        """A client's files are reached only through /v1/client with its access link."""
        if job.client_id is not None:
            raise HTTPException(404, "Job not found")
        return job

    def to_response(job: Job) -> JobResponse:
        return JobResponse(
            id=job.id,
            status=job.status,
            file_name=job.file_name,
            pages=job.pages,
            error_code=job.error_code,
            stages=[StageSummary(**s) for s in job.stages],
            review=job.review,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    def child_settings() -> str:
        return settings.model_dump_json(exclude={"signing_secret", "reviewer_token"})

    def in_sandbox(target: str, args: dict[str, Any], wall_s: int, memory_mb: int) -> Any:
        """Run a step on a client's file in a limited child; a stopped child is a 422 in plain
        words, never a dead API process."""
        box = Path(tempfile.mkdtemp(prefix="sandbox-", dir=settings.data_dir))
        try:
            outcome = sandbox.run(
                target, args, sandbox.Limits(wall_s=wall_s, memory_mb=memory_mb), box
            )
        finally:
            shutil.rmtree(box, ignore_errors=True)
        if not outcome.ok:
            raise HTTPException(422, outcome.failure_words)
        return outcome.value

    def forms_json(job: Job) -> str | None:
        fp = load_forms(job)
        return fp.model_dump_json() if fp else None

    def do_rewrite(job: Job, plan: StructurePlan) -> tuple[list[Any], Path | None, Path]:
        if not settings.sandbox:
            return rewrite(
                source(job),
                "document.pdf",
                plan,
                settings,
                load_forms(job),
                load_ocr_text(job),
            )
        v = in_sandbox(
            "a11y_engine.review:rewrite_in_child",
            {
                "original": str(source(job)),
                "original_name": "document.pdf",
                "plan_json": plan.model_dump_json(),
                "settings_json": child_settings(),
                "forms_json": forms_json(job),
                "ocr_text": load_ocr_text(job),
            },
            settings.review_timeout_s,
            settings.review_memory_mb,
        )
        out = Path(v["output"]) if v["output"] else None
        return results_in(v["results"]), out, Path(v["work"])

    def do_rewrite_repair(
        job: Job, rp: RepairPlan
    ) -> tuple[list[Any], Path | None, Path, RepairPlan | None]:
        if not settings.sandbox:
            return rewrite_repair(source(job), "document.pdf", rp, settings, load_forms(job))
        v = in_sandbox(
            "a11y_engine.review:rewrite_repair_in_child",
            {
                "original": str(source(job)),
                "original_name": "document.pdf",
                "plan_json": rp.model_dump_json(),
                "settings_json": child_settings(),
                "forms_json": forms_json(job),
            },
            settings.review_timeout_s,
            settings.review_memory_mb,
        )
        out = Path(v["output"]) if v["output"] else None
        written = RepairPlan.model_validate_json(v["written"]) if v["written"] else None
        return results_in(v["results"]), out, Path(v["work"]), written

    def do_rewrite_forms(job: Job, fp: FormPlan) -> tuple[list[Any], Path | None, Path]:
        plan, rp = load_plan(job), load_repair(job)
        if not settings.sandbox:
            return rewrite_forms(
                source(job),
                "document.pdf",
                fp,
                settings,
                plan=plan,
                repair=rp,
                ocr_text=load_ocr_text(job),
            )
        v = in_sandbox(
            "a11y_engine.review:rewrite_forms_in_child",
            {
                "original": str(source(job)),
                "original_name": "document.pdf",
                "forms_json": fp.model_dump_json(),
                "settings_json": child_settings(),
                "plan_json": plan.model_dump_json() if plan else None,
                "repair_json": rp.model_dump_json() if rp else None,
                "ocr_text": load_ocr_text(job),
            },
            settings.review_timeout_s,
            settings.review_memory_mb,
        )
        out = Path(v["output"]) if v["output"] else None
        return results_in(v["results"]), out, Path(v["work"])

    def page_png(path: Path, page: int) -> bytes:
        if not settings.sandbox:
            return render_png(path, page - 1, scale=1.5)
        box = Path(tempfile.mkdtemp(prefix="render-", dir=settings.data_dir))
        try:
            out = box / "page.png"
            outcome = sandbox.run(
                "a11y_engine.structure.verify:render_png_in_child",
                {"path": str(path), "page_index": page - 1, "out": str(out), "scale": 1.5},
                sandbox.Limits(
                    wall_s=settings.render_timeout_s, memory_mb=settings.render_memory_mb
                ),
                box,
            )
            if not outcome.ok:
                raise HTTPException(422, outcome.failure_words)
            return out.read_bytes()
        finally:
            shutil.rmtree(box, ignore_errors=True)

    def picture_prints(path: Path, pics: list[Picture]) -> list[str]:
        """Fingerprints of pictures in a client's file; in a limited child when sandboxed. A file
        that can't be read this way just gets no fingerprints, so nothing is offered for it."""
        regions = [(p.page, p.bbox, p.height) for p in pics]
        if not settings.sandbox:
            return fingerprint_regions(path, regions)
        try:
            prints = in_sandbox(
                "a11y_engine.pictures:fingerprints_in_child",
                {"path": str(path), "regions": [[p, list(b), h] for p, b, h in regions]},
                settings.review_timeout_s,
                settings.render_memory_mb,
            )
        except HTTPException:
            return [""] * len(pics)
        return [str(x) for x in prints]

    def picture_png(path: Path, pic: Picture) -> bytes:
        if not settings.sandbox:
            return crop(path, pic)
        box = Path(tempfile.mkdtemp(prefix="picture-", dir=settings.data_dir))
        try:
            out = box / "picture.png"
            outcome = sandbox.run(
                "a11y_engine.pictures:crop_in_child",
                {
                    "path": str(path),
                    "page": pic.page,
                    "bbox": list(pic.bbox),
                    "height": pic.height,
                    "out": str(out),
                },
                sandbox.Limits(
                    wall_s=settings.render_timeout_s, memory_mb=settings.render_memory_mb
                ),
                box,
            )
            if not outcome.ok:
                raise HTTPException(422, outcome.failure_words)
            return out.read_bytes()
        finally:
            shutil.rmtree(box, ignore_errors=True)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.post("/v1/quote", response_model=QuoteResponse)
    def post_quote(body: QuoteRequest) -> QuoteResponse:
        return QuoteResponse(pages=body.pages, price_usd=quote(body.pages, settings))

    @app.post("/v1/uploads", response_model=UploadResponse, dependencies=[Depends(anonymous_jobs)])
    def create_upload(body: UploadRequest) -> UploadResponse:
        if body.size_bytes > settings.max_upload_bytes:
            raise HTTPException(413, "File is too large")
        if not body.file_name.lower().endswith(".pdf"):
            raise HTTPException(415, "Only PDF files are accepted")
        key = f"uploads/{secrets.token_urlsafe(18)}.pdf"
        store.add_slot(key, ANONYMOUS_SLOT)
        url, expires = storage.signed_url(key, "PUT", settings.upload_url_ttl_s)
        return UploadResponse(
            upload_key=key, upload_url=url, expires_at=expires, max_bytes=settings.max_upload_bytes
        )

    @app.put("/v1/uploads/{prefix}/{name}", status_code=204)
    async def put_upload(
        prefix: str, name: str, request: Request, expires: int = Query(), sig: str = Query()
    ) -> Response:
        key = f"{prefix}/{name}"
        if prefix != "uploads" or not storage.verify(key, "PUT", expires, sig):
            raise HTTPException(403, "Upload link is invalid or expired")
        if storage.exists(key):
            raise HTTPException(409, "Already uploaded")
        if not store.has_slot(key):
            # a link stays valid for its whole lifetime; once its file is registered (or
            # expanded from a ZIP and deleted), the same link must not bring a file back
            raise HTTPException(409, "This upload link has already been used")
        ip = request.client.host if request.client else "unknown"
        if not limiter.hit(f"put:{ip}", settings.rate_per_minute):
            raise HTTPException(429, "Too many uploads. Please wait a minute.")
        cap = settings.max_zip_bytes if key.endswith(".zip") else settings.max_upload_bytes
        size = 0
        dst = storage.path(key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(f"{dst.name}.{secrets.token_hex(6)}.part")  # one per request
        try:
            with tmp.open("wb") as fh:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > cap:
                        raise HTTPException(413, "File is too large")
                    fh.write(chunk)
            if storage.exists(key):  # a second request for the same link finished first
                raise HTTPException(409, "Already uploaded")
            tmp.replace(dst)
        finally:
            tmp.unlink(missing_ok=True)
        return Response(status_code=204)

    @app.post(
        "/v1/jobs",
        response_model=JobResponse,
        status_code=202,
        dependencies=[Depends(anonymous_jobs)],
    )
    def create_job(body: JobCreate) -> JobResponse:
        try:
            LocalStorage.check_key(body.upload_key)
        except Exception as exc:
            raise HTTPException(400, "Invalid upload key") from exc
        if not body.upload_key.startswith("uploads/") or not storage.exists(body.upload_key):
            raise HTTPException(404, "Upload not found")
        if not store.take_slot(body.upload_key, ANONYMOUS_SLOT):
            raise HTTPException(404, "Upload not found")
        job = store.create(
            body.upload_key,
            expires_at=datetime.now(UTC) + timedelta(days=settings.output_retention_days),
        )
        enqueue(job.id, Path(body.file_name).name)
        fresh = store.get(job.id)
        assert fresh is not None
        return to_response(fresh)

    @app.get("/v1/jobs/{job_id}", response_model=JobResponse)
    def job_status(job: Job = Depends(anonymous_job)) -> JobResponse:  # noqa: B008
        return to_response(job)

    @app.post(
        "/v1/jobs/{job_id}/review", response_model=JobResponse, dependencies=[Depends(reviewer)]
    )
    def review(body: ReviewRequest, job: Job = Depends(get_job)) -> JobResponse:  # noqa: B008
        if job.status != "awaiting_review":
            raise HTTPException(409, f"Job is {job.status}, not awaiting review")
        items = open_items(job)
        if body.approved and items:
            raise HTTPException(
                409, {"message": "Some items still need a check", "open_items": items}
            )
        decision = {
            "decision": "approved" if body.approved else "rejected",
            "reviewer": body.reviewer,
            "note": body.note,
            "at": datetime.now(UTC).isoformat(),
        }
        store.update(job.id, status=decision["decision"], review=decision)
        storage.delete(job.upload_key)  # originals are deleted once the review is done
        storage.delete(word_source_key(job.id))
        if not body.approved and job.output_key:
            storage.delete(job.output_key)
            storage.delete(docx_output_key(job.id))
        fresh = store.get(job.id)
        assert fresh is not None
        return to_response(fresh)

    @app.get("/v1/review/queue", response_model=list[QueueItem], dependencies=[Depends(reviewer)])
    def review_queue() -> list[QueueItem]:
        out: list[QueueItem] = []
        for job in store.with_status("awaiting_review"):
            plan = load_plan(job)
            out.append(
                QueueItem(
                    id=job.id,
                    file_name=job.file_name,
                    pages=job.pages,
                    created_at=job.created_at,
                    tagged=plan is not None
                    or storage.exists(repair_key(job.id))
                    or storage.exists(forms_key(job.id)),
                    open_items=len(open_items(job)),
                )
            )
        return out

    @app.get(
        "/v1/review/attention", response_model=list[AttentionItem], dependencies=[Depends(reviewer)]
    )
    def review_attention() -> list[AttentionItem]:
        """Files whose clients were told "we will look at it and contact you": every failed
        run and every file a reviewer did not release, until they are deleted. Without this
        list, a failed run was only visible in the worker's log."""
        names = {c.id: c.name for c in store.clients()}
        out: list[AttentionItem] = []
        for status in ("failed", "rejected"):
            for job in store.with_status(status, limit=500):
                if status == "failed":
                    stage = next(
                        (s for s in reversed(job.stages) if s.get("status") == "failed"),
                        job.stages[-1] if job.stages else {},
                    )
                    what = str(stage.get("summary") or "")
                    reason = f"{stage.get('stage', 'run')}: {what}" if what else "the run failed"
                    if job.error_code:
                        reason = f"{reason} ({job.error_code})"
                else:
                    note = str((job.review or {}).get("note") or "").strip()
                    reason = "Not released by the reviewer" + (f": {note}" if note else "")
                out.append(
                    AttentionItem(
                        id=job.id,
                        file_name=job.file_name,
                        client=names.get(job.client_id or ""),
                        pages=job.pages,
                        status=status,
                        reason=reason,
                        updated_at=job.updated_at,
                        expires_at=job.expires_at,
                    )
                )
        return sorted(out, key=lambda a: a.updated_at, reverse=True)

    def safety_notes(intake: dict[str, Any]) -> list[str]:
        out = []
        active = (intake.get("safety") or {}).get("active_content") or []
        if active:
            out.append(
                "This file holds "
                + ", ".join(active)
                + ". The engine ran none of it and left it in. Don't open the file in a desktop "
                "reader with scripts allowed; the console's page pictures run nothing."
            )
        if intake.get("repaired"):
            out.append(
                "The file arrived damaged and was repaired first: check every page is there."
            )
        return out

    def save_plan(job: Job, new_plan: StructurePlan) -> None:
        """Write the file again from the original with an edited plan, and store both."""
        results, output, work = do_rewrite(job, new_plan)
        try:
            if output is None:
                failed = next(r for r in results if r.status.value == "failed")
                raise HTTPException(422, f"The edited file did not pass: {failed.summary}")
            plan_file = work / "plan.json"
            plan_file.write_text(new_plan.model_dump_json(indent=1))
            report_file = work / "report.json"
            report_file.write_text(
                json.dumps({"job_id": job.id, "stages": [r.__dict__ for r in results]}, default=str)
            )
            assert job.output_key
            storage.put_file(job.output_key, output)
            storage.put_file(plan_key(job.id), plan_file)
            storage.put_file(job.report_key or report_key(job.id), report_file)
            store_forms(job, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def save_repair(job: Job, new_rp: RepairPlan) -> None:
        """Write a repaired file again with the reviewer's descriptions, and store both."""
        results, output, work, written = do_rewrite_repair(job, new_rp)
        try:
            if output is None or written is None:
                failed = next((r for r in results if r.status.value == "failed"), None)
                why = failed.summary if failed else "the repair could not be written again"
                raise HTTPException(422, f"The edited file did not pass: {why}")
            repair_file = work / "repair-reviewed.json"
            repair_file.write_text(written.model_dump_json(indent=1))
            report_file = work / "report.json"
            report_file.write_text(
                json.dumps({"job_id": job.id, "stages": [r.__dict__ for r in results]}, default=str)
            )
            assert job.output_key
            storage.put_file(job.output_key, output)
            storage.put_file(repair_key(job.id), repair_file)
            storage.put_file(job.report_key or report_key(job.id), report_file)
            store_forms(job, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def pictures_of(job: Job) -> list[Picture]:
        """The pictures of a file under review, with fingerprints from its original (cached)."""
        pics = plan_pictures(load_plan(job), load_repair(job))
        if not pics or not has_source(job):
            return pics
        key = pictures_key(job.id)
        cached: dict[str, str] = {}
        if storage.exists(key):
            try:
                cached = dict(json.loads(storage.path(key).read_text()).get("prints", {}))
            except (ValueError, AttributeError):
                cached = {}
        todo = [p for p in pics if f"{p.kind}:{p.id}" not in cached]
        if todo:
            prints = picture_prints(source(job), todo)
            cached.update({f"{p.kind}:{p.id}": fp for p, fp in zip(todo, prints, strict=True)})
            work = Path(settings.data_dir) / f"pictures-{uuid.uuid4().hex}.json"
            try:
                work.write_text(json.dumps({"version": 1, "prints": cached}))
                storage.put_file(key, work)
            finally:
                work.unlink(missing_ok=True)
        for p in pics:
            p.print = cached.get(f"{p.kind}:{p.id}", "")
        return pics

    def neighbours(job: Job) -> list[Job]:
        """Files whose pictures may repeat this file's: the same client's, still stored."""
        if not job.client_id:
            return [job]
        others = store.of_client(job.client_id, ("awaiting_review", "approved"), limit=300)
        return [job] + [j for j in others if j.id != job.id]

    def same_pictures(job: Job) -> list[SamePicture]:
        mine = [p for p in pictures_of(job) if p.print]
        if not mine:
            return []
        out: list[SamePicture] = []
        found: dict[str, list[SamePictureMatch]] = {p.id: [] for p in mine}
        for other in neighbours(job):
            theirs = mine if other.id == job.id else [p for p in pictures_of(other) if p.print]
            for a in mine:
                for b in theirs:
                    if other.id == job.id and a.id == b.id:
                        continue
                    if same(a, b):
                        found[a.id].append(
                            SamePictureMatch(
                                job_id=other.id,
                                file_name=other.file_name,
                                id=b.id,
                                page=b.page,
                                editable=other.status == "awaiting_review",
                                described=b.described,
                                alt=b.alt,
                                alt_long=b.alt_long,
                                decorative=b.decorative,
                            )
                        )
        for p in mine:
            if found[p.id]:
                out.append(SamePicture(id=p.id, described=p.described, matches=found[p.id]))
        return out

    def payload(job: Job) -> ReviewPayload:
        plan = load_plan(job)
        report = load_report(job)
        raw_stages: list[dict[str, Any]] = report.get("stages", [])  # type: ignore[assignment]
        stages = {s["stage"]: s for s in raw_stages}
        validate = stages.get("validate", {}).get("data", {})
        baseline = stages.get("baseline", {}).get("data", {})
        rp = load_repair(job)
        fp = load_forms(job)
        return ReviewPayload(
            job=to_response(job),
            plan=plan.model_dump() if plan else None,
            repair=rp.model_dump() if rp else None,
            forms=fp.model_dump() if fp else None,
            open_items=open_items(job),
            notes=safety_notes(stages.get("intake", {}).get("data", {}))
            + list(stages.get("review", {}).get("data", {}).get("notes", [])),
            verapdf_before=baseline or None,
            verapdf_after=validate.get("after"),
            integrity=validate.get("integrity"),
            identifier=validate.get("identifier"),
            stages=[
                StageSummary(
                    stage=s["stage"], status=s["status"], summary=s["summary"], seconds=s["seconds"]
                )
                for s in stages.values()
            ],
            same_pictures=same_pictures(job) if job.status == "awaiting_review" else [],
            word=load_word(job),
        )

    @app.get(
        "/v1/review/jobs/{job_id}", response_model=ReviewPayload, dependencies=[Depends(reviewer)]
    )
    def review_job(job: Job = Depends(get_job)) -> ReviewPayload:  # noqa: B008
        return payload(job)

    @app.get("/v1/review/jobs/{job_id}/pages/{page}", dependencies=[Depends(reviewer)])
    def review_page(
        page: int,
        version: str = Query("fixed", pattern="^(fixed|original)$"),
        job: Job = Depends(get_job),  # noqa: B008
    ) -> Response:
        if version == "original" and storage.exists(word_source_key(job.id)):
            key: str | None = word_source_key(job.id)
        else:
            key = job.output_key if version == "fixed" else job.upload_key
        if not key or not storage.exists(key):
            raise HTTPException(404, "File not available")
        if not 1 <= page <= (job.pages or 0):
            raise HTTPException(404, "No such page")
        png = page_png(storage.path(key), page)
        return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})

    @app.get("/v1/review/jobs/{job_id}/pictures/{picture_id}", dependencies=[Depends(reviewer)])
    def review_picture(picture_id: str, job: Job = Depends(get_job)) -> Response:  # noqa: B008
        """One picture of a file, so the reviewer can compare it with its copies."""
        pic = next(
            (p for p in plan_pictures(load_plan(job), load_repair(job)) if p.id == picture_id), None
        )
        if pic is None:
            raise HTTPException(404, "No such picture")
        path = source(job) if has_source(job) else None
        if path is None and job.output_key and storage.exists(job.output_key):
            path = storage.path(job.output_key)
        if path is None:
            raise HTTPException(404, "File not available")
        png = picture_png(path, pic)
        return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})

    @app.get(
        "/v1/review/jobs/{job_id}/read-aloud",
        response_model=ReadAloud,
        dependencies=[Depends(reviewer)],
    )
    def review_read_aloud(job: Job = Depends(get_job)) -> ReadAloud:  # noqa: B008
        """The fixed file's tagged text in reading order, as a screen reader will read it."""
        if not job.output_key or not storage.exists(job.output_key):
            raise HTTPException(404, "No fixed file yet")
        path = storage.path(job.output_key)
        if not settings.sandbox:
            return ReadAloud.model_validate(read_aloud(path))
        value = in_sandbox(
            "a11y_engine.structure.readaloud:read_aloud_in_child",
            {"path": str(path)},
            settings.render_timeout_s * 2,
            settings.render_memory_mb,
        )
        return ReadAloud.model_validate(value)

    def lines_of(job: Job, plan: StructurePlan, block_id: str) -> list[TextLine]:
        """The lines of one block, read from the client's file (in a limited child)."""
        for page in plan.pages:
            b = page.block(block_id)
            if b is None:
                continue
            if not settings.sandbox:
                return block_lines(source(job), settings, page.index, b.ops, load_ocr_text(job))
            rows = in_sandbox(
                "a11y_engine.review:block_lines_in_child",
                {
                    "original": str(source(job)),
                    "settings_json": child_settings(),
                    "page": page.index,
                    "ops": b.ops,
                    "ocr_text": load_ocr_text(job),
                },
                settings.review_timeout_s,
                settings.review_memory_mb,
            )
            return [TextLine.model_validate(r) for r in rows]
        raise HTTPException(404, "No such part of the page")

    def plan_in_review(job: Job) -> StructurePlan:
        if job.status != "awaiting_review":
            raise HTTPException(409, f"Job is {job.status}, not awaiting review")
        plan = load_plan(job)
        if plan is None:
            raise HTTPException(409, "This file has no structure plan to edit")
        return plan

    @app.get(
        "/v1/review/jobs/{job_id}/blocks/{block_id}/lines",
        response_model=BlockLines,
        dependencies=[Depends(reviewer)],
    )
    def review_block_lines(block_id: str, job: Job = Depends(get_job)) -> BlockLines:  # noqa: B008
        """Where one part of a page can be split: its lines, top to bottom."""
        plan = plan_in_review(job)
        try:
            lines = lines_of(job, plan, block_id)
        except EditError as exc:
            raise HTTPException(422, str(exc)) from exc
        return BlockLines(
            lines=[
                BlockLine(text=ln.text[:300], can_split_after=can_split_after(lines, n))
                for n, ln in enumerate(lines, 1)
            ]
        )

    @app.post(
        "/v1/review/jobs/{job_id}/split",
        response_model=ReviewPayload,
        dependencies=[Depends(reviewer)],
    )
    def split_part(body: SplitRequest, job: Job = Depends(get_job)) -> ReviewPayload:  # noqa: B008
        """Split one part of a page in two, such as a heading joined to the text below it."""
        plan = plan_in_review(job)
        try:
            lines = lines_of(job, plan, body.block)
            new_plan = split_block(plan, body.block, lines, body.after, body.role)
        except EditError as exc:
            raise HTTPException(422, str(exc)) from exc
        save_plan(job, new_plan)
        fresh = store.get(job.id)
        assert fresh is not None
        return payload(fresh)

    @app.put(
        "/v1/review/jobs/{job_id}/plan",
        response_model=ReviewPayload,
        dependencies=[Depends(reviewer)],
    )
    def edit_plan(edits: PlanEdits, job: Job = Depends(get_job)) -> ReviewPayload:  # noqa: B008
        plan = plan_in_review(job)
        try:
            new_plan = apply_edits(plan, edits)
        except EditError as exc:
            raise HTTPException(422, str(exc)) from exc
        save_plan(job, new_plan)
        fresh = store.get(job.id)
        assert fresh is not None
        return payload(fresh)

    @app.put(
        "/v1/review/jobs/{job_id}/repair",
        response_model=ReviewPayload,
        dependencies=[Depends(reviewer)],
    )
    def edit_repair(edits: RepairEdits, job: Job = Depends(get_job)) -> ReviewPayload:  # noqa: B008
        if job.status != "awaiting_review":
            raise HTTPException(409, f"Job is {job.status}, not awaiting review")
        rp = load_repair(job)
        if rp is None:
            raise HTTPException(409, "This file had no tags to repair")
        try:
            new_rp = apply_repair_edits(rp, edits)
        except EditError as exc:
            raise HTTPException(422, str(exc)) from exc
        save_repair(job, new_rp)
        fresh = store.get(job.id)
        assert fresh is not None
        return payload(fresh)

    @app.post(
        "/v1/review/jobs/{job_id}/same-pictures",
        response_model=SamePictureCopied,
        dependencies=[Depends(reviewer)],
    )
    def copy_description(
        body: SamePictureCopy,
        job: Job = Depends(get_job),  # noqa: B008
    ) -> SamePictureCopied:
        """Give copies of a picture the description a person wrote for it here (ADR 18).

        The reviewer picks the copies; each one is checked again here (same client, still
        waiting for review, the same picture, not described yet) before its file is written.
        """
        if job.status not in ("awaiting_review", "approved"):
            raise HTTPException(409, f"Job is {job.status}")
        source = next((p for p in pictures_of(job) if p.id == body.id), None)
        if source is None:
            raise HTTPException(404, "No such picture in this file")
        if not source.described:
            raise HTTPException(409, "Describe this picture, or confirm its description, first")
        copied: list[SamePictureTarget] = []
        skipped: list[str] = []
        by_job: dict[str, list[str]] = {}
        for t in body.targets:
            by_job.setdefault(t.job_id, [])
            if t.id not in by_job[t.job_id]:
                by_job[t.job_id].append(t.id)
        for job_id, ids in by_job.items():
            target_job = store.get(job_id)
            name = (target_job.file_name if target_job else None) or job_id
            if target_job is None or (
                target_job.id != job.id
                and (not job.client_id or target_job.client_id != job.client_id)
            ):
                skipped.append(f"{name}: not a file of the same client")
                continue
            if target_job.status != "awaiting_review":
                skipped.append(f"{name}: no longer waiting for review")
                continue
            pics = {p.id: p for p in pictures_of(target_job)}
            block_edits: list[BlockEdit] = []
            alts: dict[str, str] = {}
            for pid in ids:
                pic = pics.get(pid)
                if pic is None or (target_job.id == job.id and pid == source.id):
                    skipped.append(f"{name}, {pid}: no such picture")
                elif not same(source, pic):
                    skipped.append(f"{name}, {pid}: not the same picture")
                elif pic.described:
                    skipped.append(f"{name}, {pid}: already described")
                elif pic.kind == "plan":
                    block_edits.append(
                        BlockEdit(id=pid, decorative=True, confirmed=True)
                        if source.decorative
                        else BlockEdit(
                            id=pid,
                            alt=source.alt,
                            alt_long=source.alt_long,
                            decorative=False,
                            confirmed=True,
                        )
                    )
                elif source.decorative:
                    skipped.append(f"{name}, {pid}: decoration can't be set in a repaired file")
                else:
                    text = " ".join(t for t in (source.alt, source.alt_long) if t.strip())
                    if len(text) > 1000:
                        skipped.append(f"{name}, {pid}: the description is too long here")
                    else:
                        alts[pid] = text
            try:
                if block_edits:
                    plan = load_plan(target_job)
                    assert plan is not None
                    save_plan(target_job, apply_edits(plan, PlanEdits(blocks=block_edits)))
                if alts:
                    rp = load_repair(target_job)
                    assert rp is not None
                    save_repair(target_job, apply_repair_edits(rp, RepairEdits(alts=alts)))
            except (HTTPException, EditError) as exc:
                why = exc.detail if isinstance(exc, HTTPException) else str(exc)
                skipped.append(f"{name}: {why}")
                continue
            copied += [SamePictureTarget(job_id=target_job.id, id=e.id) for e in block_edits] + [
                SamePictureTarget(job_id=target_job.id, id=i) for i in alts
            ]
        fresh = store.get(job.id)
        assert fresh is not None
        return SamePictureCopied(copied=copied, skipped=skipped, review=payload(fresh))

    @app.put(
        "/v1/review/jobs/{job_id}/forms",
        response_model=ReviewPayload,
        dependencies=[Depends(reviewer)],
    )
    def edit_forms(edits: FormEdits, job: Job = Depends(get_job)) -> ReviewPayload:  # noqa: B008
        if job.status != "awaiting_review":
            raise HTTPException(409, f"Job is {job.status}, not awaiting review")
        fp = load_forms(job)
        if fp is None:
            raise HTTPException(409, "This file has no form fields")
        try:
            new_fp = apply_form_edits(fp, edits)
        except EditError as exc:
            raise HTTPException(422, str(exc)) from exc
        results, output, work = do_rewrite_forms(job, new_fp)
        try:
            if output is None:
                failed = next((r for r in results if r.status.value == "failed"), None)
                why = failed.summary if failed else "the file could not be written again"
                raise HTTPException(422, f"The edited file did not pass: {why}")
            report_file = work / "report.json"
            report_file.write_text(
                json.dumps({"job_id": job.id, "stages": [r.__dict__ for r in results]}, default=str)
            )
            assert job.output_key
            storage.put_file(job.output_key, output)
            storage.put_file(job.report_key or report_key(job.id), report_file)
            store_forms(job, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        fresh = store.get(job.id)
        assert fresh is not None
        return payload(fresh)

    @app.put(
        "/v1/review/jobs/{job_id}/word",
        response_model=ReviewPayload,
        dependencies=[Depends(reviewer)],
    )
    def edit_word(edits: WordEdits, job: Job = Depends(get_job)) -> ReviewPayload:  # noqa: B008
        """Reviewer edits to a Word file (ADR 22): they go into the fixed .docx, and the tagged
        PDF is made again from it, so both files say the same. Confirmations only touch the
        stored report."""
        if job.status != "awaiting_review":
            raise HTTPException(409, f"Job is {job.status}, not awaiting review")
        data = load_word(job)
        dkey = docx_output_key(job.id)
        if data is None or not storage.exists(dkey):
            raise HTTPException(409, "This file did not come from a Word file")
        args = {
            "docx": str(storage.path(dkey)),
            "word_json": json.dumps(data),
            "edits_json": edits.model_dump_json(),
            "settings_json": child_settings(),
        }
        if settings.sandbox:
            v = in_sandbox(
                "a11y_engine.word.edit:edit_word_in_child",
                args,
                settings.review_timeout_s + settings.word_timeout_s,
                settings.review_memory_mb,
            )
        else:
            v = edit_word_in_child(**args)
        works = [str(w) for w in (v.get("work"), (v.get("rewrite") or {}).get("work")) if w]
        try:
            if "error" in v:
                raise HTTPException(422, str(v["error"]))
            rw = v.get("rewrite")
            if rw:
                results = results_in(rw["results"])
                if not rw.get("output"):
                    failed = next((r for r in results if r.status.value == "failed"), None)
                    why = failed.summary if failed else "the file could not be made again"
                    raise HTTPException(422, f"The edited file did not pass: {why}")
                rwork = Path(rw["work"])
                report_file = rwork / "report.json"
                report_file.write_text(
                    json.dumps(
                        {"job_id": job.id, "stages": [r.__dict__ for r in results]}, default=str
                    )
                )
                assert job.output_key
                storage.put_file(job.output_key, Path(rw["output"]))
                storage.put_file(job.report_key or report_key(job.id), report_file)
                if rw.get("source"):
                    storage.put_file(word_source_key(job.id), Path(rw["source"]))
                for name, key in (
                    ("plan.json", plan_key(job.id)),
                    ("repair.json", repair_key(job.id)),
                    ("forms.json", forms_key(job.id)),
                ):
                    if (rwork / name).exists():
                        storage.put_file(key, rwork / name)
                    else:
                        storage.delete(key)
                storage.delete(pictures_key(job.id))
                pages = next(
                    (r.data.get("pages") for r in results if r.stage == "intake"), job.pages
                )
                store.update(job.id, pages=pages if isinstance(pages, int) else job.pages)
            storage.put_file(dkey, Path(str(v["docx"])))
            word_file = Path(works[0]) / "word.json"
            word_file.write_text(json.dumps(v["word"], indent=1))
            storage.put_file(word_key(job.id), word_file)
        finally:
            for w in works:
                shutil.rmtree(w, ignore_errors=True)
        fresh = store.get(job.id)
        assert fresh is not None
        return payload(fresh)

    @app.get("/v1/review/jobs/{job_id}/word/pictures/{index}", dependencies=[Depends(reviewer)])
    def review_word_picture(index: int, job: Job = Depends(get_job)) -> Response:  # noqa: B008
        """A picture of a Word file as the author put it in, for writing its description. Only
        PNG, JPEG and GIF are sent; other kinds (EMF, SVG) are seen on the page instead."""
        data = load_word(job)
        dkey = docx_output_key(job.id)
        pics = (data or {}).get("pictures") or []
        pic = next((p for p in pics if p.get("index") == index), None)
        part = pic.get("image_part") if pic else None
        if not part or not storage.exists(dkey):
            raise HTTPException(404, "No such picture")
        try:
            with zipfile.ZipFile(storage.path(dkey)) as zf:
                info = zf.getinfo(str(part))
                if info.file_size > 20 * 1024 * 1024:
                    raise HTTPException(404, "The picture is too large to show")
                raw = zf.read(info)
        except (KeyError, zipfile.BadZipFile, OSError) as exc:
            raise HTTPException(404, "No such picture") from exc
        kind = (
            "image/png"
            if raw.startswith(b"\x89PNG\r\n\x1a\n")
            else "image/jpeg"
            if raw.startswith(b"\xff\xd8\xff")
            else "image/gif"
            if raw[:6] in (b"GIF87a", b"GIF89a")
            else None
        )
        if kind is None:
            raise HTTPException(415, "This kind of picture is shown on the page only")
        return Response(
            raw,
            media_type=kind,
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    @app.get("/v1/jobs/{job_id}/download", response_model=DownloadResponse)
    def download(job: Job = Depends(anonymous_job)) -> DownloadResponse:  # noqa: B008
        if job.status != "approved" or not job.output_key:
            raise HTTPException(409, "The file is available after a person approves it")
        url, expires = storage.signed_url(job.output_key, "GET", settings.download_url_ttl_s)
        return DownloadResponse(download_url=url, expires_at=expires)

    def job_from_key(name: str) -> Job | None:
        hexid = name.split(".")[0].split("-")[0]
        try:
            return store.get(str(uuid.UUID(hex=hexid)))
        except ValueError:
            return None

    @app.get("/v1/files/{prefix}/{name}")
    def get_file(
        prefix: str, name: str, expires: int = Query(), sig: str = Query()
    ) -> FileResponse:
        key = f"{prefix}/{name}"
        # Only what a client may take away: fixed PDFs and Word files, client reports and batch
        # ZIPs. Plans, internal reports and the PDF made for the console are never served.
        servable = (
            (prefix == "outputs" and name.endswith((".pdf", ".docx")) and "-source" not in name)
            or (prefix == "reports" and name.endswith("-summary.html"))
            or (prefix == "bundles" and name.endswith(".zip"))
        )
        if not servable or not storage.verify(key, "GET", expires, sig):
            raise HTTPException(403, "Download link is invalid or expired")
        if not storage.exists(key):
            raise HTTPException(404, "File not found")
        headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
        if prefix == "bundles":
            return FileResponse(
                storage.path(key),
                media_type="application/zip",
                filename="fixed-files.zip",
                headers=headers,
            )
        job = job_from_key(name)
        file_name = job.file_name if job else None
        if prefix == "reports":
            # served as a download, with a policy that lets the page run nothing
            headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'"
            return FileResponse(
                storage.path(key),
                media_type="text/html; charset=utf-8",
                filename=download_name(file_name, "-report.html"),
                headers=headers,
            )
        if name.endswith(".docx"):
            return FileResponse(
                storage.path(key),
                media_type=DOCX_TYPE,
                filename=download_name(file_name, "-accessible.docx") if job else "accessible.docx",
                headers=headers,
            )
        return FileResponse(
            storage.path(key),
            media_type="application/pdf",
            filename=download_name(file_name, "-accessible.pdf") if job else "accessible.pdf",
            headers=headers,
        )

    return app
