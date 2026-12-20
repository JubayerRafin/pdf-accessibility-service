"""Job records. SQLAlchemy Core works with SQLite (tests, local) and Postgres (Supabase).

The table holds status, counts and stage summaries only: no file contents, no extracted
text, and no before/after values (those live in the per-job report object, which follows
the file retention rules).
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    select,
    update,
)
from sqlalchemy.engine import Engine

metadata = MetaData()

jobs_table = Table(
    "jobs",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("status", String(32), nullable=False),
    Column("upload_key", String(128), nullable=False),
    Column("output_key", String(128)),
    Column("report_key", String(128)),
    Column("pages", Integer),
    Column("error_code", String(64)),
    Column("stages", JSON, nullable=False, default=list),
    Column("review", JSON),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

STATUSES = (
    "queued",
    "running",
    "awaiting_review",
    "approved",
    "rejected",
    "failed",
    "expired",
)


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Job:
    id: str
    status: str
    upload_key: str
    output_key: str | None
    report_key: str | None
    pages: int | None
    error_code: str | None
    stages: list[dict[str, Any]]
    review: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime


class JobStore:
    def __init__(self, url: str) -> None:
        kwargs: dict[str, Any] = {}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
        self.engine: Engine = create_engine(url, **kwargs)
        metadata.create_all(self.engine)

    def create(self, upload_key: str) -> Job:
        now = _now()
        job_id = str(uuid.uuid4())
        row = {
            "id": job_id,
            "status": "queued",
            "upload_key": upload_key,
            "stages": [],
            "created_at": now,
            "updated_at": now,
        }
        with self.engine.begin() as conn:
            conn.execute(jobs_table.insert().values(**row))
        job = self.get(job_id)
        assert job is not None
        return job

    def get(self, job_id: str) -> Job | None:
        with self.engine.connect() as conn:
            r = conn.execute(select(jobs_table).where(jobs_table.c.id == job_id)).mappings().first()
        if r is None:
            return None
        stages = r["stages"]
        if isinstance(stages, str):
            stages = json.loads(stages)
        return Job(**{**dict(r), "stages": stages or []})

    def update(self, job_id: str, **values: Any) -> None:
        if "status" in values and values["status"] not in STATUSES:
            raise ValueError(f"unknown status {values['status']}")
        values["updated_at"] = _now()
        with self.engine.begin() as conn:
            conn.execute(update(jobs_table).where(jobs_table.c.id == job_id).values(**values))

    def with_status(self, status: str, limit: int = 100) -> list[Job]:
        with self.engine.connect() as conn:
            ids = list(
                conn.execute(
                    select(jobs_table.c.id)
                    .where(jobs_table.c.status == status)
                    .order_by(jobs_table.c.created_at)
                    .limit(limit)
                ).scalars()
            )
        return [j for j in (self.get(i) for i in ids) if j is not None]

    def older_than(self, cutoff: datetime, statuses: tuple[str, ...]) -> list[Job]:
        with self.engine.connect() as conn:
            ids = conn.execute(
                select(jobs_table.c.id).where(
                    jobs_table.c.updated_at < cutoff, jobs_table.c.status.in_(statuses)
                )
            ).scalars()
            id_list = list(ids)
        return [j for j in (self.get(i) for i in id_list) if j is not None]
