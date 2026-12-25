"""Request and response models for the API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class QuoteRequest(BaseModel):
    pages: int = Field(ge=1, le=100_000)


class QuoteResponse(BaseModel):
    pages: int
    price_usd: float
    currency: Literal["USD"] = "USD"
    note: str = "Estimate. Pages that need manual work may be priced separately."


class UploadRequest(BaseModel):
    file_name: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1)


class UploadResponse(BaseModel):
    upload_key: str
    upload_url: str
    expires_at: int
    max_bytes: int


class JobCreate(BaseModel):
    upload_key: str
    file_name: str = Field(default="document.pdf", max_length=255)


class StageSummary(BaseModel):
    stage: str
    status: str
    summary: str
    seconds: float


class JobResponse(BaseModel):
    id: str
    status: str
    file_name: str | None = None  # the client's name for the file (online orders)
    pages: int | None
    error_code: str | None
    stages: list[StageSummary]
    review: dict[str, str] | None
    created_at: datetime
    updated_at: datetime


class ReviewRequest(BaseModel):
    approved: bool
    reviewer: str = Field(min_length=1, max_length=80)
    note: str = Field(default="", max_length=1000)


class DownloadResponse(BaseModel):
    download_url: str
    expires_at: int


class QueueItem(BaseModel):
    id: str
    file_name: str | None = None
    pages: int | None
    created_at: datetime
    tagged: bool
    open_items: int


class AttentionItem(BaseModel):
    """A file the client was told someone would look at: it failed, or was not released."""

    id: str
    file_name: str | None = None
    client: str | None = None
    pages: int | None
    status: str  # failed | rejected
    reason: str
    updated_at: datetime
    expires_at: datetime | None = None


class SamePictureMatch(BaseModel):
    """A copy of a picture: in this file or in another file of the same client."""

    job_id: str
    file_name: str | None = None
    id: str  # block or item id in that file
    page: int  # 0-based
    editable: bool  # that file still waits for review
    described: bool  # a person wrote or confirmed its description
    alt: str = ""
    alt_long: str = ""
    decorative: bool = False


class SamePicture(BaseModel):
    """A picture of this file and every copy of it the engine found (ADR 18)."""

    id: str
    described: bool
    matches: list[SamePictureMatch]


class SamePictureTarget(BaseModel):
    job_id: str = Field(max_length=40)
    id: str = Field(max_length=40)


class SamePictureCopy(BaseModel):
    """Copy the description of one picture of this file to copies the reviewer picked."""

    id: str = Field(max_length=40)
    targets: list[SamePictureTarget] = Field(min_length=1, max_length=500)


class ReadAloudLine(BaseModel):
    kind: str  # H1..H6, P, LI, TR, Figure, Caption, ...
    page: int | None
    text: str
    header: bool = False
    empty: bool = False
    depth: int = 0
    odd: bool = False


class ReadAloud(BaseModel):
    """The fixed file's tagged text in the order a screen reader reads it (pilot review #7)."""

    lines: list[ReadAloudLine]
    truncated: bool
    tagged: bool


class BlockLine(BaseModel):
    text: str
    can_split_after: bool


class BlockLines(BaseModel):
    """The lines of one block, for the reviewer to choose where to split it."""

    lines: list[BlockLine]


class SplitRequest(BaseModel):
    block: str = Field(max_length=40)
    after: int = Field(ge=1, le=10_000)  # the first part ends with this line, counted from 1
    role: Literal["heading", "paragraph"] = "heading"  # what the first part is


class ReviewPayload(BaseModel):
    """Everything the review console shows for one file. Holds text snippets: reviewer only."""

    job: JobResponse
    plan: dict[str, Any] | None
    repair: dict[str, Any] | None = None  # a file that already had tags: what was repaired
    forms: dict[str, Any] | None = None  # form fields and the names they were given
    open_items: list[str]
    # Things a person should know that the console cannot fix (fonts left not embedded).
    notes: list[str] = []
    verapdf_before: dict[str, Any] | None
    verapdf_after: dict[str, Any] | None
    integrity: dict[str, Any] | None
    identifier: str | None
    stages: list[StageSummary]
    same_pictures: list[SamePicture] = []
    # A Word file (ADR 22): what the Word checks found and fixed, its pictures and tables
    word: dict[str, Any] | None = None


class SamePictureCopied(BaseModel):
    copied: list[SamePictureTarget]
    skipped: list[str]  # why a target was left as it was, one line each
    review: ReviewPayload


# Online flow for pilot clients ---------------------------------------------------------------


class ClientLimits(BaseModel):
    max_file_mb: int
    max_zip_mb: int
    max_pages: int
    max_files_per_batch: int
    retention_days: int


class ClientMe(BaseModel):
    name: str
    accepting: bool
    message: str = ""
    limits: ClientLimits


class ClientFile(BaseModel):
    """One file as the client sees it: no stage internals, no page text."""

    id: str
    name: str
    status: Literal["waiting", "fixing", "in_review", "ready", "not_released", "failed", "deleted"]
    status_text: str
    pages: int | None
    queue_position: int | None = None
    step: str | None = None
    report: dict[str, Any] | None = None  # the plain-language report, once ready
    word: bool = False  # a fixed Word file is ready too (format=docx on the download)
    created_at: datetime
    updated_at: datetime


class BatchSummary(BaseModel):
    id: str
    created_at: datetime
    expires_at: datetime
    deleted: bool
    file_count: int
    ready: int
    in_progress: int


class BatchDetail(BatchSummary):
    files: list[ClientFile]


class SlotRequest(BaseModel):
    file_name: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=1)


class SlotResponse(BaseModel):
    upload_key: str
    upload_url: str
    expires_at: int
    max_bytes: int


class RegisterRequest(BaseModel):
    upload_key: str = Field(max_length=128)
    file_name: str = Field(min_length=1, max_length=255)


class Skipped(BaseModel):
    name: str
    reason: str


class RegisterResponse(BaseModel):
    files: list[ClientFile]
    skipped: list[Skipped]


class LinkResponse(BaseModel):
    url: str
    expires_at: int
