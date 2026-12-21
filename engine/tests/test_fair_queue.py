"""Fair turns between clients: one client's big batch can't hold back another client's file."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from a11y_engine.jobs import JobStore, fair_order
from a11y_engine.storage import LocalStorage
from a11y_engine.worker import process_job

T0 = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)


def at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


def test_clients_take_turns_oldest_files_first() -> None:
    queued = [(f"a{i}", "A", at(i)) for i in range(5)] + [("b0", "B", at(10)), ("b1", "B", at(11))]
    assert fair_order(queued, {"A": None, "B": None}) == ["a0", "b0", "a1", "b1", "a2", "a3", "a4"]
    # A was served a moment ago, B never: B goes first
    assert fair_order(queued, {"A": at(20), "B": None})[:3] == ["b0", "a0", "b1"]
    # files sent without an access link count as one client
    anon = [("x", None, at(0)), ("y", None, at(1)), ("c", "C", at(2))]
    assert fair_order(anon, {None: None, "C": None}) == ["x", "c", "y"]
    assert fair_order([], {}) == []


def test_claim_next_and_positions(settings) -> None:
    store = JobStore(settings.database_url)
    a = store.create_client("A", "hash-a", None, None).id
    b = store.create_client("B", "hash-b", None, None).id
    big = [store.create(f"uploads/a{i}.pdf", client_id=a) for i in range(4)]
    small = store.create("uploads/b.pdf", client_id=b)
    assert store.queue_position(small) == 2  # after A's first file, not after all four
    assert store.queue_position(big[3]) == 5
    first = store.claim_next("rq-1")
    assert first is not None and first.id == big[0].id and first.runner == "rq-1"
    second = store.claim_next("rq-2")
    assert second is not None and second.id == small.id  # B's turn, though rq-2 was made for A
    assert first.started_at is not None
    left = [store.claim_next(f"rq-{i}") for i in range(3, 6)]
    assert [j.id for j in left if j] == [j.id for j in big[1:]]
    assert store.claim_next("rq-6") is None
    assert store.queue_position(store.get(small.id)) is None  # running, not in line


def test_a_file_whose_upload_is_gone_is_passed_over(settings) -> None:
    store = JobStore(settings.database_url)
    gone = store.create("uploads/gone.pdf")
    here = store.create("uploads/here.pdf")
    picked = store.claim_next("rq", ready=lambda j: j.id != gone.id)
    assert picked is not None and picked.id == here.id
    assert store.get(gone.id).status == "queued"


def test_worker_runs_whichever_file_is_next(settings, untagged_pdf: Path) -> None:
    """A worker that picks up the RQ job made for A's second file runs B's file first."""
    store = JobStore(settings.database_url)
    storage = LocalStorage(settings.data_dir, settings.signing_secret, settings.public_base_url)
    a = store.create_client("A", "hash-a", None, None).id
    b = store.create_client("B", "hash-b", None, None).id
    jobs = []
    for name, client in (("a1", a), ("a2", a), ("b1", b)):
        key = f"uploads/{name}-fair-queue-test-upload.pdf"
        storage.put_file(key, untagged_pdf)
        jobs.append(store.create(key, client_id=client, file_name=f"{name}.pdf"))
    a1, a2, b1 = jobs
    kw = {"settings": settings, "store": store, "storage": storage}
    process_job(a1.id, **kw)
    process_job(a2.id, **kw)  # the RQ job made for a2 runs b1, whose turn it is
    assert store.get(b1.id).status == "awaiting_review"
    assert store.get(b1.id).runner == a2.id
    assert store.get(a2.id).status == "queued"
    process_job(b1.id, **kw)  # and b1's RQ job runs a2
    assert store.get(a2.id).status == "awaiting_review"
    assert process_job(a1.id, **kw) == "skipped"  # a stray RQ job finds nothing to do


def test_recovery_asks_about_the_rq_job_that_carried_the_file(settings) -> None:
    """A file run under another file's RQ job is alive while that RQ job's worker is alive."""
    from sqlalchemy import update

    from a11y_engine import cli
    from a11y_engine.jobs import jobs_table

    store = JobStore(settings.database_url)
    storage = LocalStorage(settings.data_dir, settings.signing_secret, settings.public_base_url)
    job = store.create("uploads/carried-by-another-rq-job.pdf")
    assert store.claim(job.id, runner="rq-of-another-file")
    with store.engine.begin() as conn:
        conn.execute(
            update(jobs_table)
            .where(jobs_table.c.id == job.id)
            .values(updated_at=datetime.now(UTC) - timedelta(seconds=settings.stuck_after_s + 60))
        )
    alive = {"rq-of-another-file"}
    r = cli.recover_once(settings, store, storage, lambda *a: None, lambda rq: rq in alive)
    assert r["requeued"] == 0 and store.get(job.id).status == "running"
    alive.clear()  # that worker died
    r = cli.recover_once(settings, store, storage, lambda *a: None, lambda rq: rq in alive)
    assert store.get(job.id).status in ("queued", "failed")
