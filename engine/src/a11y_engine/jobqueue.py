"""The RQ queue: put a job in line, and see whether a job is still in line.

Each RQ job carries the same id as the engine job, so the janitor can tell a file that is waiting
from one that Redis has lost (a restart without its append-only file, a flushed database) and put
it back in line.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable

from a11y_engine.config import Settings

QUEUE = "pdf"
Enqueue = Callable[[str, str], None]


def _queue(settings: Settings):  # type: ignore[no-untyped-def]
    from redis import Redis
    from rq import Queue

    return Queue(QUEUE, connection=Redis.from_url(settings.redis_url))


def rq_timeout(settings: Settings) -> int:
    """RQ's own limit, a backstop behind the sandbox's: the sandbox stops the file first."""
    return settings.job_timeout_s + 300


def rq_enqueue(settings: Settings) -> Enqueue:
    def enqueue(job_id: str, file_name: str) -> None:
        from rq.job import Job as RQJob

        q = _queue(settings)
        # a finished or failed RQ job with this id (a retry) is replaced
        with contextlib.suppress(Exception):  # NoSuchJobError, or removed meanwhile
            RQJob.fetch(job_id, connection=q.connection).delete()
        q.enqueue(
            "a11y_engine.worker.process_job",
            job_id,
            file_name,
            job_id=job_id,
            job_timeout=rq_timeout(settings),
            result_ttl=3600,
            failure_ttl=7 * 24 * 3600,
        )

    return enqueue


def rq_waiting(settings: Settings) -> Callable[[str], bool]:
    """A test: is this job id in line or being worked on, as far as Redis knows?"""

    def waiting(job_id: str) -> bool:
        from rq.job import Job as RQJob
        from rq.job import JobStatus

        q = _queue(settings)
        try:
            status = RQJob.fetch(job_id, connection=q.connection).get_status()
        except Exception:
            return False
        return status in (
            JobStatus.QUEUED,
            JobStatus.STARTED,
            JobStatus.DEFERRED,
            JobStatus.SCHEDULED,
        )

    return waiting
