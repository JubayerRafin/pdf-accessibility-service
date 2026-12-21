"""Job records. SQLAlchemy Core works with SQLite (tests, local) and Postgres (Supabase).

The tables hold status, counts, stage summaries and the name a client gave a file only: no file
contents, no extracted text, and no before/after values (those live in the per-job report object,
which follows the file retention rules).

Clients and batches belong to the online flow: a pilot client signs in with an access link (only a
hash of it is stored), sends one or more files as a batch, and sees only its own batches.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    delete,
    func,
    inspect,
    select,
    text,
    update,
)
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, OperationalError, ProgrammingError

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
    # online flow (all nullable, so jobs made through the plain API keep working)
    Column("client_id", String(36), index=True),
    Column("batch_id", String(36), index=True),
    Column("file_name", String(160)),
    Column("expires_at", DateTime(timezone=True)),
    # how many times a worker has taken the job (a worker that dies mid-job leaves it running)
    Column("attempts", Integer),
    # fair turns between clients: when a worker took the job, and which RQ job carried it
    Column("started_at", DateTime(timezone=True)),
    Column("runner", String(36)),
)

clients_table = Table(
    "clients",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("name", String(120), nullable=False),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True)),
    Column("revoked", Boolean, nullable=False, default=False),
    Column("files_per_day", Integer),  # None: the setting's default
    Column("email", String(254)),  # where "your files are ready" goes; None: no message
)

batches_table = Table(
    "batches",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("client_id", String(36), nullable=False, index=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("deleted_at", DateTime(timezone=True)),
    Column("notified_at", DateTime(timezone=True)),  # the client was told the batch is done
)

# An upload link handed to a client, until the file is registered. Lets the API check that a
# client registers only its own uploads, and lets the purge find files nobody registered.
upload_slots_table = Table(
    "upload_slots",
    metadata,
    Column("key", String(128), primary_key=True),
    Column("batch_id", String(36), nullable=False, index=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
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
    client_id: str | None = None
    batch_id: str | None = None
    file_name: str | None = None
    expires_at: datetime | None = None
    attempts: int | None = None
    started_at: datetime | None = None
    runner: str | None = None  # the RQ job that carried it (its own id unless lines were swapped)


def fair_order(
    queued: list[tuple[str, str | None, datetime]],
    last_start: dict[str | None, datetime | None],
) -> list[str]:
    """Queued job ids in the order workers take them: one file per client in turn.

    Clients take turns, the one served longest ago first (never served counts as earliest;
    a tie goes to the client whose file has waited longest); each client's files go oldest
    first. One client's batch of 200 files can't hold back another client's single file.
    Files sent without an access link count as one client.
    """
    by_client: dict[str | None, list[tuple[datetime, str]]] = {}
    for job_id, client, created in queued:
        by_client.setdefault(client, []).append((created, job_id))
    for jobs in by_client.values():
        jobs.sort()
    floor = datetime.min.replace(tzinfo=UTC)
    turn = sorted(
        by_client,
        key=lambda c: (_aware(last_start.get(c)) or floor, by_client[c][0][0]),
    )
    out: list[str] = []
    for i in range(max((len(v) for v in by_client.values()), default=0)):
        out.extend(by_client[c][i][1] for c in turn if i < len(by_client[c]))
    return out


@dataclass
class Client:
    id: str
    name: str
    token_hash: str
    created_at: datetime
    expires_at: datetime | None
    revoked: bool
    files_per_day: int | None
    email: str | None = None


@dataclass
class Batch:
    id: str
    client_id: str
    created_at: datetime
    expires_at: datetime
    deleted_at: datetime | None
    notified_at: datetime | None = None


def _aware(value: datetime | None) -> datetime | None:
    """SQLite gives back naive datetimes; everything here is UTC."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


class JobStore:
    def __init__(self, url: str) -> None:
        kwargs: dict[str, Any] = {}
        if url.startswith("sqlite"):
            # the API, the worker and the purge may write at the same time
            kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
        self.engine: Engine = create_engine(url, **kwargs)
        # The API, the worker and the janitor start together on a fresh database; two of them
        # creating the same table (or adding the same column) at once is an error for the loser,
        # which then finds the work done on its next try.
        for attempt in range(5):
            try:
                metadata.create_all(self.engine)
                self._add_missing_columns()
                break
            except (IntegrityError, ProgrammingError, OperationalError):
                if attempt == 4:
                    raise
                time.sleep(0.5 + attempt)

    def _add_missing_columns(self) -> None:
        """Databases made by an older version get the newer columns (all nullable)."""
        for table in (jobs_table, clients_table, batches_table):
            have = {c["name"] for c in inspect(self.engine).get_columns(table.name)}
            with self.engine.begin() as conn:
                for col in table.columns:
                    if col.name not in have:
                        kind = col.type.compile(dialect=self.engine.dialect)
                        conn.execute(
                            text(f'ALTER TABLE {table.name} ADD COLUMN "{col.name}" {kind}')
                        )

    def create(
        self,
        upload_key: str,
        *,
        client_id: str | None = None,
        batch_id: str | None = None,
        file_name: str | None = None,
        expires_at: datetime | None = None,
    ) -> Job:
        now = _now()
        job_id = str(uuid.uuid4())
        row = {
            "id": job_id,
            "status": "queued",
            "upload_key": upload_key,
            "stages": [],
            "created_at": now,
            "updated_at": now,
            "client_id": client_id,
            "batch_id": batch_id,
            "file_name": file_name,
            "expires_at": expires_at,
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
        return self._job(dict(r))

    @staticmethod
    def _job(r: dict[str, Any]) -> Job:
        stages = r["stages"]
        if isinstance(stages, str):
            stages = json.loads(stages)
        review = r["review"]
        if isinstance(review, str):
            review = json.loads(review)
        for k in ("created_at", "updated_at", "expires_at", "started_at"):
            r[k] = _aware(r[k])
        return Job(**{**r, "stages": stages or [], "review": review})

    def update(self, job_id: str, **values: Any) -> None:
        if "status" in values and values["status"] not in STATUSES:
            raise ValueError(f"unknown status {values['status']}")
        values["updated_at"] = _now()
        with self.engine.begin() as conn:
            conn.execute(update(jobs_table).where(jobs_table.c.id == job_id).values(**values))

    def claim(self, job_id: str, runner: str | None = None) -> bool:
        """Move a queued job to running, once: two workers can't both take it."""
        now = _now()
        with self.engine.begin() as conn:
            res = conn.execute(
                update(jobs_table)
                .where(jobs_table.c.id == job_id, jobs_table.c.status == "queued")
                .values(
                    status="running",
                    updated_at=now,
                    started_at=now,
                    runner=runner or job_id,
                    attempts=func.coalesce(jobs_table.c.attempts, 0) + 1,
                )
            )
        return bool(res.rowcount)

    def _line(self, limit: int = 5000) -> list[str]:
        with self.engine.connect() as conn:
            queued = [
                (r.id, r.client_id, _aware(r.created_at) or _now())
                for r in conn.execute(
                    select(jobs_table.c.id, jobs_table.c.client_id, jobs_table.c.created_at)
                    .where(jobs_table.c.status == "queued")
                    .order_by(jobs_table.c.created_at)
                    .limit(limit)
                )
            ]
            clients = {c for _, c, _ in queued}
            last: dict[str | None, datetime | None] = dict.fromkeys(clients)
            for r in conn.execute(
                select(jobs_table.c.client_id, func.max(jobs_table.c.started_at))
                .where(jobs_table.c.started_at.is_not(None))
                .group_by(jobs_table.c.client_id)
            ):
                if r[0] in clients:
                    last[r[0]] = _aware(r[1])
        return fair_order(queued, last)

    def claim_next(self, runner: str, ready: Callable[[Job], bool] | None = None) -> Job | None:
        """Take the next file in fair order (see `fair_order`) for the RQ job `runner`.

        Each file puts one RQ job in line, so there are as many RQ jobs as files; whichever RQ
        job a worker picks up runs the file whose turn it is. A file whose upload is gone (the
        purge took it while it waited) is passed over.
        """
        for job_id in self._line():
            job = self.get(job_id)
            if job is None or (ready is not None and not ready(job)):
                continue
            if self.claim(job_id, runner):
                return self.get(job_id)
        return None

    def requeue(self, job_id: str) -> bool:
        """Put a job a dead worker left running back in line (its stage list starts again)."""
        with self.engine.begin() as conn:
            res = conn.execute(
                update(jobs_table)
                .where(jobs_table.c.id == job_id, jobs_table.c.status == "running")
                .values(status="queued", stages=[], updated_at=_now())
            )
        return bool(res.rowcount)

    def untouched_since(self, status: str, cutoff: datetime) -> list[Job]:
        """Jobs in `status` with no update since `cutoff` (stuck or forgotten)."""
        with self.engine.connect() as conn:
            ids = list(
                conn.execute(
                    select(jobs_table.c.id).where(
                        jobs_table.c.status == status, jobs_table.c.updated_at < cutoff
                    )
                ).scalars()
            )
        return [j for j in (self.get(i) for i in ids) if j is not None]

    def all_keys(self) -> set[str]:
        """Every storage key a job, batch or upload slot still points at."""
        keys: set[str] = set()
        with self.engine.connect() as conn:
            for row in conn.execute(
                select(jobs_table.c.upload_key, jobs_table.c.output_key, jobs_table.c.report_key)
            ):
                keys.update(k for k in row if k)
            keys.update(conn.execute(select(upload_slots_table.c.key)).scalars())
        return keys

    def has_slot(self, key: str) -> bool:
        with self.engine.connect() as conn:
            row = conn.execute(
                select(upload_slots_table.c.key).where(upload_slots_table.c.key == key)
            ).first()
        return row is not None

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
        """Jobs with no deletion date of their own, untouched since `cutoff`."""
        with self.engine.connect() as conn:
            ids = conn.execute(
                select(jobs_table.c.id).where(
                    jobs_table.c.updated_at < cutoff,
                    jobs_table.c.status.in_(statuses),
                    jobs_table.c.expires_at.is_(None),
                )
            ).scalars()
            id_list = list(ids)
        return [j for j in (self.get(i) for i in id_list) if j is not None]

    def past_expiry(self, now: datetime, statuses: tuple[str, ...]) -> list[Job]:
        """Jobs whose own deletion date has passed."""
        with self.engine.connect() as conn:
            id_list = list(
                conn.execute(
                    select(jobs_table.c.id).where(
                        jobs_table.c.expires_at < now, jobs_table.c.status.in_(statuses)
                    )
                ).scalars()
            )
        return [j for j in (self.get(i) for i in id_list) if j is not None]

    def queue_position(self, job: Job) -> int | None:
        """1 for the next file a worker takes, in fair order between clients."""
        if job.status != "queued":
            return None
        line = self._line()
        return line.index(job.id) + 1 if job.id in line else len(line) + 1

    def in_batch(self, batch_id: str) -> list[Job]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(jobs_table)
                .where(jobs_table.c.batch_id == batch_id)
                .order_by(jobs_table.c.created_at, jobs_table.c.file_name)
            ).mappings()
            return [self._job(dict(r)) for r in rows]

    def of_client(self, client_id: str, statuses: tuple[str, ...], limit: int = 300) -> list[Job]:
        """A client's newest files in these states, newest first."""
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(jobs_table)
                .where(jobs_table.c.client_id == client_id, jobs_table.c.status.in_(statuses))
                .order_by(jobs_table.c.created_at.desc())
                .limit(limit)
            ).mappings()
            return [self._job(dict(r)) for r in rows]

    def files_since(self, client_id: str, since: datetime) -> int:
        with self.engine.connect() as conn:
            n = conn.execute(
                select(func.count())
                .select_from(jobs_table)
                .where(jobs_table.c.client_id == client_id, jobs_table.c.created_at >= since)
            ).scalar_one()
        return int(n)

    # Clients -----------------------------------------------------------------------------

    def create_client(
        self,
        name: str,
        token_hash: str,
        expires_at: datetime | None,
        files_per_day: int | None,
        email: str | None = None,
    ) -> Client:
        row = {
            "id": str(uuid.uuid4()),
            "name": name,
            "token_hash": token_hash,
            "created_at": _now(),
            "expires_at": expires_at,
            "revoked": False,
            "files_per_day": files_per_day,
            "email": email,
        }
        with self.engine.begin() as conn:
            conn.execute(clients_table.insert().values(**row))
        client = self.client_by_hash(token_hash)
        assert client is not None
        return client

    @staticmethod
    def _client(r: dict[str, Any]) -> Client:
        r["created_at"] = _aware(r["created_at"])
        r["expires_at"] = _aware(r["expires_at"])
        return Client(**r)

    def client_by_hash(self, token_hash: str) -> Client | None:
        with self.engine.connect() as conn:
            r = (
                conn.execute(select(clients_table).where(clients_table.c.token_hash == token_hash))
                .mappings()
                .first()
            )
        return self._client(dict(r)) if r else None

    def clients(self) -> list[Client]:
        with self.engine.connect() as conn:
            rows = conn.execute(select(clients_table).order_by(clients_table.c.created_at))
            return [self._client(dict(r)) for r in rows.mappings()]

    def update_client(self, client_id: str, **values: Any) -> bool:
        with self.engine.begin() as conn:
            res = conn.execute(
                update(clients_table).where(clients_table.c.id == client_id).values(**values)
            )
        return bool(res.rowcount)

    # Batches -----------------------------------------------------------------------------

    def create_batch(self, client_id: str, expires_at: datetime) -> Batch:
        batch_id = str(uuid.uuid4())
        row = {
            "id": batch_id,
            "client_id": client_id,
            "created_at": _now(),
            "expires_at": expires_at,
        }
        with self.engine.begin() as conn:
            conn.execute(batches_table.insert().values(**row))
        batch = self.batch(batch_id)
        assert batch is not None
        return batch

    def client(self, client_id: str) -> Client | None:
        with self.engine.connect() as conn:
            r = (
                conn.execute(select(clients_table).where(clients_table.c.id == client_id))
                .mappings()
                .first()
            )
        return self._client(dict(r)) if r else None

    @staticmethod
    def _batch(r: dict[str, Any]) -> Batch:
        for k in ("created_at", "expires_at", "deleted_at", "notified_at"):
            r[k] = _aware(r[k])
        return Batch(**r)

    def batch(self, batch_id: str) -> Batch | None:
        with self.engine.connect() as conn:
            r = (
                conn.execute(select(batches_table).where(batches_table.c.id == batch_id))
                .mappings()
                .first()
            )
        return self._batch(dict(r)) if r else None

    def batches_of(self, client_id: str, limit: int = 50) -> list[Batch]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(batches_table)
                .where(batches_table.c.client_id == client_id)
                .order_by(batches_table.c.created_at.desc())
                .limit(limit)
            ).mappings()
            return [self._batch(dict(r)) for r in rows]

    def batches_since(self, client_id: str, since: datetime) -> int:
        with self.engine.connect() as conn:
            n = conn.execute(
                select(func.count())
                .select_from(batches_table)
                .where(batches_table.c.client_id == client_id, batches_table.c.created_at >= since)
            ).scalar_one()
        return int(n)

    def expired_batches(self, now: datetime) -> list[Batch]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(batches_table).where(
                    batches_table.c.expires_at < now, batches_table.c.deleted_at.is_(None)
                )
            ).mappings()
            return [self._batch(dict(r)) for r in rows]

    def mark_batch_deleted(self, batch_id: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                update(batches_table)
                .where(batches_table.c.id == batch_id)
                .values(deleted_at=_now())
            )

    def batches_to_notify(self, limit: int = 200) -> list[Batch]:
        """Batches not yet notified or deleted, of clients with an email address."""
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(batches_table)
                .join(clients_table, clients_table.c.id == batches_table.c.client_id)
                .where(
                    batches_table.c.notified_at.is_(None),
                    batches_table.c.deleted_at.is_(None),
                    clients_table.c.email.is_not(None),
                    clients_table.c.email != "",
                )
                .order_by(batches_table.c.created_at)
                .limit(limit)
            ).mappings()
            return [self._batch(dict(r)) for r in rows]

    def claim_notice(self, batch_id: str) -> bool:
        """Mark a batch notified; False when another process got there first."""
        with self.engine.begin() as conn:
            res = conn.execute(
                update(batches_table)
                .where(batches_table.c.id == batch_id, batches_table.c.notified_at.is_(None))
                .values(notified_at=_now())
            )
        return bool(res.rowcount)

    def release_notice(self, batch_id: str) -> None:
        """The message could not be sent: try again on the next pass."""
        with self.engine.begin() as conn:
            conn.execute(
                update(batches_table).where(batches_table.c.id == batch_id).values(notified_at=None)
            )

    # Upload slots ------------------------------------------------------------------------

    def add_slot(self, key: str, batch_id: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                upload_slots_table.insert().values(key=key, batch_id=batch_id, created_at=_now())
            )

    def take_slot(self, key: str, batch_id: str) -> bool:
        """Remove the slot if this batch was given it. True when it was."""
        with self.engine.begin() as conn:
            res = conn.execute(
                delete(upload_slots_table).where(
                    upload_slots_table.c.key == key, upload_slots_table.c.batch_id == batch_id
                )
            )
        return bool(res.rowcount)

    def stale_slots(self, cutoff: datetime) -> list[str]:
        with self.engine.connect() as conn:
            return list(
                conn.execute(
                    select(upload_slots_table.c.key).where(upload_slots_table.c.created_at < cutoff)
                ).scalars()
            )

    def drop_slot(self, key: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(delete(upload_slots_table).where(upload_slots_table.c.key == key))
