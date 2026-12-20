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
    pages: int | None
    created_at: datetime
    tagged: bool
    open_items: int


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
