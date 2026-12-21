"""The online flow for pilot clients: sign in with an access link, send PDFs (or a ZIP of PDFs) as
a batch, follow each file through the queue and the review, and download the fixed files with a
plain-language report.

Every route needs `Authorization: Bearer <access token>` and only ever touches the caller's own
batches. Files move through signed, expiring links (the same `Storage` interface the rest of the
API uses), so a Supabase Storage backend can take over without changing these routes.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
import tempfile
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from a11y_engine import client_report
from a11y_engine.clients import ClientAuth
from a11y_engine.config import Settings
from a11y_engine.jobs import Batch, Client, Job, JobStore
from a11y_engine.models import (
    BatchDetail,
    BatchSummary,
    ClientFile,
    ClientLimits,
    ClientMe,
    LinkResponse,
    RegisterRequest,
    RegisterResponse,
    Skipped,
    SlotRequest,
    SlotResponse,
)
from a11y_engine.ratelimit import RateLimiter
from a11y_engine.storage import Storage
from a11y_engine.uploads import (
    ZipLimits,
    ZipRejected,
    display_name,
    download_name,
    expand_zip,
    sniff,
)
from a11y_engine.word.package import ole_kind, sniff_word
from a11y_engine.worker import docx_output_key, plan_key, repair_key, word_key

Enqueue = Callable[[str, str], None]

_FINAL = {"approved", "rejected", "failed", "expired"}

_STATUS: dict[str, tuple[str, str]] = {
    "queued": ("waiting", "Waiting in line"),
    "running": ("fixing", "Being fixed"),
    "awaiting_review": ("in_review", "A person is checking the fixed file"),
    "approved": ("ready", "Ready to download"),
    "rejected": ("not_released", "Not released. We will contact you about this file."),
    "failed": ("failed", "Could not be fixed."),
    "expired": ("deleted", "Deleted after the storage period"),
}

# What the engine is doing, by the last stage it finished (stages the online flow doesn't know
# yet simply show "Being fixed").
_NEXT_STEP = {
    "intake": "Running the automated checks",
    "baseline": "Finding headings, lists, tables and pictures",
    "text_layer": "Finding headings, lists, tables and pictures",
    "layout": "Adding tags",
    "judgment": "Adding tags",
    "structure": "Fixing document settings",
    "settings": "Checking that nothing on the pages changed",
    "validate": "Preparing the file for review",
}

_FAILED_WORDS = {
    "empty": "The file is empty.",
    "not_pdf": "The file is not a PDF.",
    "password": "The PDF needs a password to open. Please send it without a password.",
    "damaged": "The PDF is damaged and could not be opened.",
    "no_pages": "The PDF has no pages we could read.",
    "page_too_large": "A page in the PDF is larger than 200 inches, more than we can fix.",
    "too_complex": "The PDF is too complex to fix automatically within our limits. "
    "We will look at it and contact you.",
    "too_slow": "The PDF took too long to fix automatically. We will look at it and contact you.",
    "unreadable": "The PDF could not be read safely. We will look at it and contact you.",
    # Word files (ADR 22)
    "macros": "The Word file contains macros. Save it as a regular Word Document (.docx) and "
    "send it again.",
    "old_word_format": "This is an older Word file (.doc). Save it as a Word Document (.docx) "
    "and send it again.",
    "strict_format": "The Word file is saved as Strict Open XML. Save it as a Word Document "
    "(.docx) and send it again.",
    "odt": "This is an OpenDocument file named .docx. Save it as a Word Document (.docx).",
    "not_word": "The file is not a Word document.",
    "convert_failed": "The Word file could not be turned into a PDF. We will look at it and "
    "contact you.",
    "word_damaged": "The Word file is damaged and could not be opened.",
    "word_password": "The Word file needs a password to open. Please send it without one.",
    "too_complex_word": "The Word file is too complex to fix automatically. We will look at it "
    "and contact you.",
}


_WEB_TAG = re.compile(rb"<(?:!doctype\s+html|html|head|body|script|meta|title|link|style|div)\b")


def looks_like_web_page(head: bytes) -> bool:
    """A web page (often a site's error, login or tracking page) saved with a .pdf name."""
    text = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    return text.startswith(b"<?xml") or (text.startswith(b"<") and bool(_WEB_TAG.search(text)))


def client_report_key(job_id: str) -> str:
    return f"reports/{job_id.replace('-', '')}-summary.html"


def bundle_key(batch_id: str) -> str:
    return f"bundles/{batch_id.replace('-', '')}.zip"


def read_json(storage: Storage, key: str | None) -> dict[str, Any] | None:
    if not key or not storage.exists(key):
        return None
    data: dict[str, Any] = json.loads(storage.path(key).read_text())
    return data


def report_data(storage: Storage, job: Job) -> dict[str, Any]:
    return client_report.build(
        job,
        read_json(storage, job.report_key) or {},
        read_json(storage, plan_key(job.id)),
        read_json(storage, repair_key(job.id)),
        read_json(storage, word_key(job.id)),
    )


def client_router(
    settings: Settings,
    store: JobStore,
    storage: Storage,
    enqueue: Enqueue,
    auth: ClientAuth,
    limiter: RateLimiter,
) -> APIRouter:
    router = APIRouter(prefix="/v1/client", tags=["client"])
    day = timedelta(days=1)

    def address(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    def current_client(request: Request, authorization: str = Header(default="")) -> Client:
        ip = address(request)
        scheme, _, credential = authorization.partition(" ")
        client = auth.authenticate(credential.strip()) if scheme.lower() == "bearer" else None
        if client is None:
            # count wrong codes per address, so access links can't be guessed
            if not limiter.hit(f"authfail:{ip}", settings.auth_failures_per_minute):
                raise HTTPException(429, "Too many attempts. Please wait a minute.")
            raise HTTPException(401, "This access link is not valid or has expired.")
        if not limiter.hit(f"client:{client.id}", settings.rate_per_minute):
            raise HTTPException(429, "Too many requests. Please wait a minute.")
        return client

    def own_batch(batch_id: str, client: Client = Depends(current_client)) -> Batch:  # noqa: B008
        batch = store.batch(batch_id)
        if batch is None or batch.client_id != client.id:
            raise HTTPException(404, "Batch not found")
        return batch

    def own_job(job_id: str, client: Client = Depends(current_client)) -> Job:  # noqa: B008
        job = store.get(job_id)
        if job is None or job.client_id != client.id:
            raise HTTPException(404, "File not found")
        return job

    def open_batch(batch: Batch) -> None:
        if not settings.accepting_orders:
            raise HTTPException(503, settings.pause_message)
        if batch.deleted_at is not None or batch.expires_at < datetime.now(UTC):
            raise HTTPException(410, "This batch has been deleted. Please start a new one.")

    def to_file(job: Job, with_report: bool = False) -> ClientFile:
        status, words = _STATUS.get(job.status, ("fixing", "Being fixed"))
        step = None
        if job.status == "running":
            last = job.stages[-1]["stage"] if job.stages else ""
            step = _NEXT_STEP.get(last, "Reading the file") if job.stages else "Reading the file"
        if job.status == "failed":
            first = job.stages[0] if job.stages else {}
            if job.error_code == "too_many_pages" or job.error_code == "too_large":
                words = str(first.get("summary") or words)
            else:
                words = _FAILED_WORDS.get(
                    job.error_code or "",
                    "The file could not be fixed automatically. We will look at it and "
                    "contact you.",
                )
        report = report_data(storage, job) if with_report and job.status == "approved" else None
        word = job.status == "approved" and storage.exists(docx_output_key(job.id))
        return ClientFile(
            word=word,
            id=job.id,
            name=job.file_name or "document.pdf",
            status=status,  # type: ignore[arg-type]
            status_text=words,
            pages=job.pages,
            queue_position=store.queue_position(job),
            step=step,
            report=report,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )

    def summary(batch: Batch, jobs: list[Job]) -> dict[str, Any]:
        return {
            "id": batch.id,
            "created_at": batch.created_at,
            "expires_at": batch.expires_at,
            "deleted": batch.deleted_at is not None,
            "file_count": len(jobs),
            "ready": sum(j.status == "approved" for j in jobs),
            "in_progress": sum(j.status not in _FINAL for j in jobs),
        }

    @router.get("/me", response_model=ClientMe)
    def me(client: Client = Depends(current_client)) -> ClientMe:  # noqa: B008
        return ClientMe(
            name=client.name,
            accepting=settings.accepting_orders,
            message="" if settings.accepting_orders else settings.pause_message,
            limits=ClientLimits(
                max_file_mb=settings.max_upload_bytes // (1024 * 1024),
                max_zip_mb=settings.max_zip_bytes // (1024 * 1024),
                max_pages=settings.max_pages,
                max_files_per_batch=settings.max_files_per_batch,
                retention_days=settings.output_retention_days,
            ),
        )

    @router.post("/batches", response_model=BatchSummary, status_code=201)
    def create_batch(client: Client = Depends(current_client)) -> BatchSummary:  # noqa: B008
        if not settings.accepting_orders:
            raise HTTPException(503, settings.pause_message)
        now = datetime.now(UTC)
        if store.batches_since(client.id, now - day) >= settings.batches_per_day:
            raise HTTPException(429, "You have started the most batches allowed in one day.")
        batch = store.create_batch(client.id, now + timedelta(days=settings.output_retention_days))
        return BatchSummary(**summary(batch, []))

    @router.get("/batches", response_model=list[BatchSummary])
    def list_batches(client: Client = Depends(current_client)) -> list[BatchSummary]:  # noqa: B008
        batches = store.batches_of(client.id)
        return [BatchSummary(**summary(b, store.in_batch(b.id))) for b in batches]

    @router.get("/batches/{batch_id}", response_model=BatchDetail)
    def batch_detail(batch: Batch = Depends(own_batch)) -> BatchDetail:  # noqa: B008
        jobs = store.in_batch(batch.id)
        return BatchDetail(
            **summary(batch, jobs), files=[to_file(j, with_report=True) for j in jobs]
        )

    @router.post("/batches/{batch_id}/uploads", response_model=SlotResponse)
    def create_slot(body: SlotRequest, batch: Batch = Depends(own_batch)) -> SlotResponse:  # noqa: B008
        open_batch(batch)
        lower = body.file_name.lower()
        if lower.endswith(".pdf"):
            ext, cap = "pdf", settings.max_upload_bytes
        elif lower.endswith(".docx"):
            ext, cap = "docx", settings.max_upload_bytes
        elif lower.endswith(".zip"):
            ext, cap = "zip", settings.max_zip_bytes
        elif lower.endswith(".doc"):
            raise HTTPException(
                415,
                "This is an older Word file (.doc). Save it as a Word Document (.docx) and send "
                "it again.",
            )
        else:
            raise HTTPException(
                415, "Only PDF and Word (.docx) files, or a ZIP of them, are accepted."
            )
        if body.size_bytes > cap:
            raise HTTPException(413, f"The file is larger than {cap // (1024 * 1024)} MB.")
        if len(store.in_batch(batch.id)) >= settings.max_files_per_batch:
            raise HTTPException(409, f"A batch holds at most {settings.max_files_per_batch} files.")
        key = f"uploads/{secrets.token_urlsafe(18)}.{ext}"
        store.add_slot(key, batch.id)
        url, expires = storage.signed_url(key, "PUT", settings.upload_url_ttl_s)
        return SlotResponse(upload_key=key, upload_url=url, expires_at=expires, max_bytes=cap)

    @router.post("/batches/{batch_id}/files", response_model=RegisterResponse, status_code=201)
    def register(
        body: RegisterRequest,
        batch: Batch = Depends(own_batch),  # noqa: B008
        client: Client = Depends(current_client),  # noqa: B008
    ) -> RegisterResponse:
        open_batch(batch)
        key = body.upload_key
        if not store.has_slot(key):
            raise HTTPException(404, "Upload not found")
        if not storage.exists(key):
            # checked before the slot is taken, so the client can register again once done
            raise HTTPException(409, "The file has not finished uploading.")
        if not store.take_slot(key, batch.id):
            raise HTTPException(404, "Upload not found")
        path = storage.path(key)
        word = sniff_word(path)
        kind = "docx" if word == "docx" else sniff(path)
        name = display_name(body.file_name)
        room = settings.max_files_per_batch - len(store.in_batch(batch.id))
        per_day = client.files_per_day or settings.files_per_day
        room = min(room, per_day - store.files_since(client.id, datetime.now(UTC) - day))
        created: list[Job] = []
        skipped: list[Skipped] = []

        def add(upload_key: str, file_name: str) -> None:
            job = store.create(
                upload_key,
                client_id=client.id,
                batch_id=batch.id,
                file_name=file_name,
                expires_at=batch.expires_at,
            )
            created.append(job)

        if kind == "pdf":
            if room <= 0:
                storage.delete(key)
                raise HTTPException(429, "You have reached the number of files allowed for now.")
            add(key, name if name.lower().endswith(".pdf") else f"{name}.pdf")
        elif kind == "docx":
            if room <= 0:
                storage.delete(key)
                raise HTTPException(429, "You have reached the number of files allowed for now.")
            add(key, name if name.lower().endswith(".docx") else f"{name}.docx")
        elif word == "ole":
            locked = ole_kind(path) == "password"
            storage.delete(key)
            if locked:
                raise HTTPException(
                    415, "The Word file needs a password to open. Please send it without one."
                )
            raise HTTPException(
                415,
                "This is an older Word file (.doc). Save it as a Word Document (.docx) and send "
                "it again.",
            )
        elif kind == "zip":
            work = Path(tempfile.mkdtemp(prefix="zip-", dir=settings.data_dir))
            try:
                res = expand_zip(
                    path,
                    work,
                    ZipLimits(
                        max_entries=settings.max_zip_entries,
                        max_file_bytes=settings.max_upload_bytes,
                        max_total_bytes=settings.max_zip_uncompressed_bytes,
                        max_ratio=settings.max_zip_ratio,
                        max_pdfs=max(room, 0),
                    ),
                )
                for entry_name, entry_path in res.pdfs:
                    new_key = f"uploads/{secrets.token_urlsafe(18)}{entry_path.suffix}"
                    storage.put_file(new_key, entry_path)
                    add(new_key, entry_name)
                skipped = [Skipped(name=n, reason=r) for n, r in res.skipped]
            except ZipRejected as exc:
                raise HTTPException(422, exc.reason) from exc
            finally:
                shutil.rmtree(work, ignore_errors=True)
                storage.delete(key)
            if not created and not skipped:
                skipped.append(
                    Skipped(name=name, reason="The ZIP holds no PDF or Word (.docx) files.")
                )
        else:
            head = path.read_bytes()[:2048]
            storage.delete(key)
            if looks_like_web_page(head):
                # a web page saved with a .pdf name, often a website's error or login page
                raise HTTPException(
                    415,
                    "This file is a web page saved with a .pdf name, not a PDF. Open the "
                    "document on the website again and use its download or Save as PDF button.",
                )
            raise HTTPException(415, "The file is not a PDF, a Word file (.docx) or a ZIP of them.")

        for job in created:
            enqueue(job.id, job.file_name or "document.pdf")
        fresh = [j for j in (store.get(job.id) for job in created) if j is not None]
        return RegisterResponse(files=[to_file(j) for j in fresh], skipped=skipped)

    def ready(job: Job) -> None:
        if job.status != "approved" or not job.output_key or not storage.exists(job.output_key):
            raise HTTPException(409, "The file is available after a person approves it.")

    def write_report(job: Job) -> str:
        key = client_report_key(job.id)
        if not storage.exists(key):
            work = Path(tempfile.mkdtemp(prefix="report-", dir=settings.data_dir))
            try:
                f = work / "report.html"
                f.write_text(client_report.render_html(report_data(storage, job)))
                storage.put_file(key, f)
            finally:
                shutil.rmtree(work, ignore_errors=True)
        return key

    @router.get("/files/{job_id}/download", response_model=LinkResponse)
    def download(
        job: Job = Depends(own_job),  # noqa: B008
        format: str = Query("pdf", pattern="^(pdf|docx)$"),
    ) -> LinkResponse:
        ready(job)
        assert job.output_key
        key = job.output_key
        if format == "docx":
            key = docx_output_key(job.id)
            if not storage.exists(key):
                raise HTTPException(404, "This file has no Word version.")
        url, expires = storage.signed_url(key, "GET", settings.download_url_ttl_s)
        return LinkResponse(url=url, expires_at=expires)

    @router.get("/files/{job_id}/report", response_model=LinkResponse)
    def report(job: Job = Depends(own_job)) -> LinkResponse:  # noqa: B008
        ready(job)
        url, expires = storage.signed_url(write_report(job), "GET", settings.download_url_ttl_s)
        return LinkResponse(url=url, expires_at=expires)

    @router.get("/batches/{batch_id}/archive", response_model=LinkResponse)
    def archive(batch: Batch = Depends(own_batch)) -> LinkResponse:  # noqa: B008
        jobs = [
            j
            for j in store.in_batch(batch.id)
            if j.status == "approved" and j.output_key and storage.exists(j.output_key)
        ]
        if not jobs:
            raise HTTPException(409, "No file in this batch is ready yet.")
        work = Path(tempfile.mkdtemp(prefix="bundle-", dir=settings.data_dir))
        try:
            out = work / "bundle.zip"
            used: set[str] = set()
            rows: list[dict[str, Any]] = []

            def unique(name: str) -> str:
                stem, dot, ext = name.rpartition(".")
                candidate, n = name, 2
                while candidate.lower() in used:
                    candidate, n = f"{stem} ({n}){dot}{ext}", n + 1
                used.add(candidate.lower())
                return candidate

            with zipfile.ZipFile(out, "w") as zf:
                for job in jobs:
                    assert job.output_key
                    pdf_name = unique(download_name(job.file_name, "-accessible.pdf"))
                    zf.write(storage.path(job.output_key), pdf_name, zipfile.ZIP_STORED)
                    if storage.exists(docx_output_key(job.id)):
                        zf.write(
                            storage.path(docx_output_key(job.id)),
                            unique(download_name(job.file_name, "-accessible.docx")),
                            zipfile.ZIP_STORED,
                        )
                    data = report_data(storage, job)
                    rows.append(data)
                    zf.writestr(
                        unique(download_name(job.file_name, "-report.html")),
                        client_report.render_html(data),
                        zipfile.ZIP_DEFLATED,
                    )
                zf.writestr(
                    "summary.html",
                    client_report.render_summary_html(rows, batch.expires_at.date().isoformat()),
                    zipfile.ZIP_DEFLATED,
                )
            key = bundle_key(batch.id)
            storage.put_file(key, out)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        url, expires = storage.signed_url(key, "GET", settings.download_url_ttl_s)
        return LinkResponse(url=url, expires_at=expires)

    return router
