"""FastAPI app: quote, signed upload URL, job create, job status, review, download."""

from __future__ import annotations

import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse

from a11y_engine import __version__
from a11y_engine.config import Settings, get_settings
from a11y_engine.jobs import Job, JobStore
from a11y_engine.models import (
    DownloadResponse,
    JobCreate,
    JobResponse,
    QuoteRequest,
    QuoteResponse,
    ReviewRequest,
    StageSummary,
    UploadRequest,
    UploadResponse,
)
from a11y_engine.pricing import quote
from a11y_engine.storage import LocalStorage, Storage

Enqueue = Callable[[str, str], None]


def _rq_enqueue(settings: Settings) -> Enqueue:
    def enqueue(job_id: str, file_name: str) -> None:
        from redis import Redis
        from rq import Queue

        q = Queue("pdf", connection=Redis.from_url(settings.redis_url))
        q.enqueue(
            "a11y_engine.worker.process_job",
            job_id,
            file_name,
            job_timeout=settings.job_timeout_s,
        )

    return enqueue


def create_app(
    settings: Settings | None = None,
    store: JobStore | None = None,
    storage: Storage | None = None,
    enqueue: Enqueue | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    store = store or JobStore(settings.database_url)
    storage = storage or LocalStorage(
        settings.data_dir, settings.signing_secret, settings.public_base_url
    )
    enqueue = enqueue or _rq_enqueue(settings)

    app = FastAPI(title="PDF accessibility engine", version=__version__)

    def get_job(job_id: str) -> Job:
        job = store.get(job_id)
        if job is None:
            raise HTTPException(404, "Job not found")
        return job

    def to_response(job: Job) -> JobResponse:
        return JobResponse(
            id=job.id,
            status=job.status,
            pages=job.pages,
            error_code=job.error_code,
            stages=[StageSummary(**s) for s in job.stages],
            review=job.review,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.post("/v1/quote", response_model=QuoteResponse)
    def post_quote(body: QuoteRequest) -> QuoteResponse:
        return QuoteResponse(pages=body.pages, price_usd=quote(body.pages, settings))

    @app.post("/v1/uploads", response_model=UploadResponse)
    def create_upload(body: UploadRequest) -> UploadResponse:
        if body.size_bytes > settings.max_upload_bytes:
            raise HTTPException(413, "File is too large")
        if not body.file_name.lower().endswith(".pdf"):
            raise HTTPException(415, "Only PDF files are accepted")
        key = f"uploads/{secrets.token_urlsafe(18)}.pdf"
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
        size = 0
        dst = storage.path(key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_suffix(".part")
        try:
            with tmp.open("wb") as fh:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > settings.max_upload_bytes:
                        raise HTTPException(413, "File is too large")
                    fh.write(chunk)
            tmp.replace(dst)
        finally:
            tmp.unlink(missing_ok=True)
        return Response(status_code=204)

    @app.post("/v1/jobs", response_model=JobResponse, status_code=202)
    def create_job(body: JobCreate) -> JobResponse:
        try:
            LocalStorage.check_key(body.upload_key)
        except Exception as exc:
            raise HTTPException(400, "Invalid upload key") from exc
        if not body.upload_key.startswith("uploads/") or not storage.exists(body.upload_key):
            raise HTTPException(404, "Upload not found")
        job = store.create(body.upload_key)
        enqueue(job.id, Path(body.file_name).name)
        fresh = store.get(job.id)
        assert fresh is not None
        return to_response(fresh)

    @app.get("/v1/jobs/{job_id}", response_model=JobResponse)
    def job_status(job: Job = Depends(get_job)) -> JobResponse:  # noqa: B008
        return to_response(job)

    @app.post("/v1/jobs/{job_id}/review", response_model=JobResponse)
    def review(body: ReviewRequest, job: Job = Depends(get_job)) -> JobResponse:  # noqa: B008
        if job.status != "awaiting_review":
            raise HTTPException(409, f"Job is {job.status}, not awaiting review")
        decision = {
            "decision": "approved" if body.approved else "rejected",
            "reviewer": body.reviewer,
            "note": body.note,
            "at": datetime.now(UTC).isoformat(),
        }
        store.update(job.id, status=decision["decision"], review=decision)
        storage.delete(job.upload_key)  # originals are deleted once the review is done
        if not body.approved and job.output_key:
            storage.delete(job.output_key)
        fresh = store.get(job.id)
        assert fresh is not None
        return to_response(fresh)

    @app.get("/v1/jobs/{job_id}/download", response_model=DownloadResponse)
    def download(job: Job = Depends(get_job)) -> DownloadResponse:  # noqa: B008
        if job.status != "approved" or not job.output_key:
            raise HTTPException(409, "The file is available after a person approves it")
        url, expires = storage.signed_url(job.output_key, "GET", settings.download_url_ttl_s)
        return DownloadResponse(download_url=url, expires_at=expires)

    @app.get("/v1/files/{prefix}/{name}")
    def get_file(
        prefix: str, name: str, expires: int = Query(), sig: str = Query()
    ) -> FileResponse:
        key = f"{prefix}/{name}"
        if prefix != "outputs" or not storage.verify(key, "GET", expires, sig):
            raise HTTPException(403, "Download link is invalid or expired")
        if not storage.exists(key):
            raise HTTPException(404, "File not found")
        return FileResponse(
            storage.path(key), media_type="application/pdf", filename="accessible.pdf"
        )

    return app
