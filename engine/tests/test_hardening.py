"""Safety and reliability: hostile PDFs, per-file limits, crash recovery, upload links, cleanup and
unsafe server settings. Each case in docs/security.md has a test here."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pikepdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from a11y_engine import cli, sandbox
from a11y_engine.api import create_app
from a11y_engine.config import Settings
from a11y_engine.jobs import JobStore, jobs_table
from a11y_engine.pdf.intake import IntakeError, inspect
from a11y_engine.pdf.safety import SafetyLimits, active_content, decoded_size
from a11y_engine.storage import LocalStorage
from a11y_engine.worker import process_job

from . import hostile
from .test_client_api import Env, rel

LIMITS = SafetyLimits(
    max_page_side_pt=14400,
    max_content_mb_per_page=64,
    max_content_mb_total=512,
    max_image_mb=1024,
    max_objects=1_000_000,
)


@pytest.fixture(scope="module")
def files(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The hostile set, made once (the bombs are small on disk). many-objects is made smaller
    here; the evaluation uses the full 1.5 million."""
    d = tmp_path_factory.mktemp("hostile")
    for name, make in hostile.HOSTILE.items():
        if name == "many-objects":
            hostile.many_objects(d / f"{name}.pdf", count=30_000)
        elif name == "flate-bomb":
            hostile.flate_bomb(d / f"{name}.pdf", inflated_mb=1024)
        else:
            make(d / f"{name}.pdf")
    return d


# --- the sandbox ----------------------------------------------------------------------------------


def _box(tmp_path: Path, mode: str, limits: sandbox.Limits, **kw: object) -> sandbox.Outcome:
    return sandbox.run(
        "a11y_engine.sandbox:_selftest", {"mode": mode, **kw}, limits, tmp_path / "box"
    )


def test_sandbox_returns_the_result(tmp_path: Path) -> None:
    out = _box(tmp_path, "ok", sandbox.Limits(wall_s=30, memory_mb=500), mb=7)
    assert out.ok and out.value == {"echo": 7}
    assert not list((tmp_path / "box").iterdir())  # request, result and log are removed


def test_sandbox_stops_a_child_past_its_memory(tmp_path: Path) -> None:
    t0 = time.monotonic()
    out = _box(tmp_path, "memory", sandbox.Limits(wall_s=60, memory_mb=250), mb=2000)
    assert not out.ok and out.code == "memory"
    assert out.peak_mb < 600  # stopped soon after the limit, not at 2 GB
    assert time.monotonic() - t0 < 30
    assert "memory" in out.failure_words


def test_sandbox_stops_a_child_past_its_time(tmp_path: Path) -> None:
    out = _box(tmp_path, "sleep", sandbox.Limits(wall_s=1.5, memory_mb=500), seconds=60)
    assert not out.ok and out.code == "timeout"
    assert out.seconds < 10


def test_sandbox_kills_what_the_child_started(tmp_path: Path) -> None:
    out = _box(tmp_path, "grandchild-sleep", sandbox.Limits(wall_s=1.5, memory_mb=500), seconds=60)
    assert out.code == "timeout"
    time.sleep(0.3)
    left = [
        p
        for p in os.listdir("/proc")
        if p.isdigit() and b"time.sleep(60" in _cmdline(p) and int(p) != os.getpid()
    ]
    assert left == []


def _cmdline(pid: str) -> bytes:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            return fh.read()
    except OSError:
        return b""


def test_sandbox_reports_a_crash(tmp_path: Path) -> None:
    out = _box(tmp_path, "crash", sandbox.Limits(wall_s=30, memory_mb=500))
    assert not out.ok and out.code == "crashed"
    assert "could not be read safely" in out.failure_words


def test_sandbox_caps_the_size_of_files_it_writes(tmp_path: Path) -> None:
    big = tmp_path / "big.bin"
    out = _box(
        tmp_path,
        "big-file",
        sandbox.Limits(wall_s=30, memory_mb=500, file_mb=5),
        mb=50,
        seconds_or_path=str(big),
    )
    assert not out.ok
    assert big.stat().st_size <= 5 * 1024 * 1024


def test_sandbox_runs_only_allowed_functions(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        sandbox.run("os:system", {"command": "true"}, sandbox.Limits(5, 100), tmp_path)


# --- intake: limits and active content ------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("flate-bomb", "too_complex"),
        ("operator-flood", "too_complex"),
        ("image-bomb", "too_complex"),
        ("giant-page", "page_too_large"),
        ("deep-array-nesting", "no_pages"),
        ("deep-dict-nesting", "no_pages"),
        ("page-tree-loop", "damaged"),
        ("garbage-after-header", "damaged"),
        ("user-password", "password"),
    ],
)
def test_intake_refuses_hostile_files_fast(files: Path, name: str, code: str) -> None:
    t0 = time.monotonic()
    with pytest.raises(IntakeError) as exc:
        inspect(files / f"{name}.pdf", 500, 50 * 1024 * 1024, limits=LIMITS)
    assert exc.value.code == code
    assert time.monotonic() - t0 < 20  # the 1 GB bomb is measured, never held in memory
    assert "/" not in exc.value.message  # no paths or library words for the client


def test_intake_counts_objects(files: Path) -> None:
    few = SafetyLimits(14400, 64, 512, 1024, max_objects=10_000)
    with pytest.raises(IntakeError) as exc:
        inspect(files / "many-objects.pdf", 500, 50 * 1024 * 1024, limits=few)
    assert exc.value.code == "too_complex"


@pytest.mark.parametrize("name", ["truncated", "xref-loop"])
def test_damaged_files_are_repaired_first(files: Path, tmp_path: Path, name: str) -> None:
    out = tmp_path / "repaired.pdf"
    info = inspect(files / f"{name}.pdf", 500, 50 * 1024 * 1024, limits=LIMITS, repaired_out=out)
    assert info.repaired and out.is_file()
    with pikepdf.open(out) as pdf:
        assert len(pdf.pages) == 1
        assert not pdf.get_warnings()


@pytest.mark.parametrize(
    "name", ["owner-password-only", "form-xobject-loop", "html-polyglot", "active-content"]
)
def test_unusual_but_harmless_files_go_through(files: Path, name: str) -> None:
    info = inspect(files / f"{name}.pdf", 500, 50 * 1024 * 1024, limits=LIMITS)
    assert info.pages == 1 and not info.repaired


def test_active_content_is_found_and_named(files: Path) -> None:
    with pikepdf.open(files / "active-content.pdf") as pdf:
        found = active_content(pdf)
    assert "scripts" in found
    assert "attached files" in found
    assert "actions that open other programs or files" in found
    assert any(w.startswith("an XFA form") for w in found)
    with pikepdf.open(files / "owner-password-only.pdf") as pdf:
        assert active_content(pdf) == []


def test_decoded_size_stops_at_the_cap(files: Path) -> None:
    with pikepdf.open(files / "flate-bomb.pdf") as pdf:
        bomb = pdf.pages[0].obj.Contents[1]
        size = decoded_size(bomb, 10 * 1024 * 1024)
    assert size is not None and 10 * 1024 * 1024 < size < 12 * 1024 * 1024


# --- the worker: every file ends in a state people can see ----------------------------------------


def _live(settings: Settings) -> Env:
    return Env(settings, inline=True)


def _send_file(env: Env, path: Path) -> dict:
    auth = env.pilot()
    batch = env.batch(auth)
    r = env.send(auth, batch, path.read_bytes(), path.name)
    assert r.status_code == 201, r.text
    return {"auth": auth, "batch": batch, "file": r.json()["files"][0]}


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("flate-bomb", "too complex"),
        ("giant-page", "larger than 200 inches"),
        ("deep-array-nesting", "no pages"),
    ],
)
def test_hostile_upload_fails_plainly(
    settings: Settings, files: Path, name: str, words: str
) -> None:
    env = _live(settings)
    sent = _send_file(env, files / f"{name}.pdf")
    f = sent["file"]
    assert f["status"] == "failed"
    assert words in f["status_text"]
    job = env.store.get(f["id"])
    assert job is not None and not env.storage.exists(job.upload_key)  # original dropped


def test_a_file_past_the_memory_limit_fails_and_the_worker_lives(
    settings: Settings, untagged_pdf: Path
) -> None:
    settings.job_memory_mb = 60  # far below what the pipeline needs
    env = _live(settings)
    f = _send_file(env, untagged_pdf)["file"]
    assert f["status"] == "failed"
    assert "too complex" in f["status_text"]
    job = env.store.get(f["id"])
    assert job is not None and job.error_code == "too_complex"
    assert job.stages[-1]["stage"] == "limits"


def test_a_file_past_the_time_limit_fails(settings: Settings, untagged_pdf: Path) -> None:
    settings.job_timeout_s = 1
    env = _live(settings)
    f = _send_file(env, untagged_pdf)["file"]
    assert f["status"] == "failed" and "took too long" in f["status_text"]
    assert env.store.get(f["id"]).error_code == "too_slow"  # type: ignore[union-attr]


def test_a_bug_outside_the_pipeline_never_leaves_a_job_running(
    settings: Settings, untagged_pdf: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from a11y_engine import worker

    def broken(*a: object, **k: object) -> str:
        raise RuntimeError("disk full at /data/objects/outputs")

    monkeypatch.setattr(worker, "_store_outcome", broken)
    env = _live(settings)
    f = _send_file(env, untagged_pdf)["file"]
    job = env.store.get(f["id"])
    assert job is not None and job.status == "failed" and job.error_code == "engine_error"
    assert "/data" not in f["status_text"] and "disk" not in f["status_text"]


def test_hostile_report_shows_active_content(settings: Settings, files: Path) -> None:
    env = _live(settings)
    f = _send_file(env, files / "active-content.pdf")["file"]
    job = env.store.get(f["id"])
    assert job is not None
    assert "scripts" in job.stages[0]["summary"] and "left as they are" in job.stages[0]["summary"]
    # the reviewer is told before opening it, and the client's report says it too
    r = env.http.get(f"/v1/review/jobs/{job.id}", headers={"X-Reviewer-Token": "review-token-123"})
    assert any("scripts" in n and "ran none" in n for n in r.json()["notes"])
    from a11y_engine.client_api import report_data

    data = report_data(env.storage, job)
    assert any("We left them as they are" in line for line in data["still_to_check"])


def test_report_says_a_damaged_file_was_repaired(settings: Settings, files: Path) -> None:
    env = _live(settings)
    f = _send_file(env, files / "xref-loop.pdf")["file"]
    job = env.store.get(f["id"])
    assert job is not None and "repaired first" in job.stages[0]["summary"]
    from a11y_engine.client_api import report_data

    data = report_data(env.storage, job)
    assert any("damaged" in line for line in data["changes"] + data["still_to_check"])


def test_a_job_is_taken_once(settings: Settings) -> None:
    store = JobStore(settings.database_url)
    job = store.create("uploads/abcdefghijkl.pdf")
    assert store.claim(job.id)
    assert not store.claim(job.id)
    fresh = store.get(job.id)
    assert fresh is not None and fresh.status == "running" and fresh.attempts == 1


# --- recovery after a crash, and a lost queue -----------------------------------------------------


def _age(store: JobStore, job_id: str, seconds: int) -> None:
    with store.engine.begin() as conn:
        conn.execute(
            update(jobs_table)
            .where(jobs_table.c.id == job_id)
            .values(updated_at=datetime.now(UTC) - timedelta(seconds=seconds))
        )


def _stored(storage: LocalStorage, src: Path) -> str:
    key = f"uploads/{os.urandom(9).hex()}.pdf"
    storage.put_file(key, src)
    return key


def test_recovery_puts_a_dead_workers_job_back_then_stops(
    settings: Settings, untagged_pdf: Path
) -> None:
    store = JobStore(settings.database_url)
    storage = LocalStorage(settings.data_dir, settings.signing_secret, settings.public_base_url)
    job = store.create(_stored(storage, untagged_pdf), file_name="a.pdf")
    queued: list[str] = []

    def enqueue(job_id: str, name: str) -> None:
        queued.append(job_id)

    def nothing_waiting(job_id: str) -> bool:
        return False

    assert store.claim(job.id)  # a worker took it, then died
    _age(store, job.id, settings.stuck_after_s + 60)
    r = cli.recover_once(settings, store, storage, enqueue, nothing_waiting)
    assert r["requeued"] == 1 and queued == [job.id]
    assert store.get(job.id).status == "queued"  # type: ignore[union-attr]

    assert store.claim(job.id)  # second try, died again
    _age(store, job.id, settings.stuck_after_s + 60)
    r = cli.recover_once(settings, store, storage, enqueue, nothing_waiting)
    fresh = store.get(job.id)
    assert r["failed"] == 1 and fresh is not None
    assert fresh.status == "failed" and fresh.error_code == "interrupted"
    assert not storage.exists(job.upload_key)


def test_recovery_leaves_a_slow_job_alone(settings: Settings, untagged_pdf: Path) -> None:
    store = JobStore(settings.database_url)
    storage = LocalStorage(settings.data_dir, settings.signing_secret, settings.public_base_url)
    job = store.create(_stored(storage, untagged_pdf))
    store.claim(job.id)
    _age(store, job.id, settings.stuck_after_s + 60)
    r = cli.recover_once(settings, store, storage, lambda *a: None, lambda job_id: True)
    assert r == {"requeued": 0, "failed": 0, "relined": 0}
    assert store.get(job.id).status == "running"  # type: ignore[union-attr]


def test_recovery_puts_back_what_redis_lost(settings: Settings, untagged_pdf: Path) -> None:
    store = JobStore(settings.database_url)
    storage = LocalStorage(settings.data_dir, settings.signing_secret, settings.public_base_url)
    lost = store.create(_stored(storage, untagged_pdf))
    fresh = store.create(_stored(storage, untagged_pdf))
    _age(store, lost.id, 900)
    queued: list[str] = []
    r = cli.recover_once(
        settings, store, storage, lambda j, n: queued.append(j), lambda job_id: False
    )
    assert r["relined"] == 1 and queued == [lost.id]  # the one queued a minute ago waits
    assert fresh.id not in queued
    r = cli.recover_once(
        settings, store, storage, lambda j, n: queued.append(j), lambda job_id: False
    )
    assert r["relined"] == 0  # not again within 10 minutes


def test_a_requeued_job_runs(settings: Settings, untagged_pdf: Path) -> None:
    store = JobStore(settings.database_url)
    storage = LocalStorage(settings.data_dir, settings.signing_secret, settings.public_base_url)
    job = store.create(_stored(storage, untagged_pdf))
    store.claim(job.id)
    store.requeue(job.id)
    assert process_job(job.id, settings=settings, store=store, storage=storage) == "awaiting_review"
    assert store.get(job.id).attempts == 2  # type: ignore[union-attr]


# --- cleanup --------------------------------------------------------------------------------------


def test_sweep_removes_orphans_and_left_work_folders(
    settings: Settings, untagged_pdf: Path
) -> None:
    store = JobStore(settings.database_url)
    storage = LocalStorage(settings.data_dir, settings.signing_secret, settings.public_base_url)
    kept = store.create(_stored(storage, untagged_pdf))
    orphan = _stored(storage, untagged_pdf)
    recent_orphan = _stored(storage, untagged_pdf)
    old = time.time() - (settings.output_retention_days + 2) * 86400
    for key in (kept.upload_key, orphan):
        os.utime(storage.path(key), (old, old))
    left = settings.data_dir / "job-abc123"
    left.mkdir()
    (left / "input.pdf").write_bytes(b"%PDF-")
    os.utime(left, (time.time() - 2 * 86400,) * 2)
    fresh_work = settings.data_dir / "zip-def456"
    fresh_work.mkdir()

    r = cli.sweep_once(settings, store, storage)
    assert r == {"orphans": 1, "work_folders": 1}
    assert storage.exists(kept.upload_key)  # a job still names it
    assert not storage.exists(orphan)
    assert storage.exists(recent_orphan)  # too new to be sure
    assert not left.exists() and fresh_work.exists()
    assert "orphans" in (settings.data_dir / "deletion-log.jsonl").read_text()


# --- upload links ---------------------------------------------------------------------------------


def test_an_upload_link_works_once(settings: Settings, untagged_pdf: Path) -> None:
    env = Env(settings, inline=False)
    auth = env.pilot()
    batch = env.batch(auth)
    data = untagged_pdf.read_bytes()
    slot = env.http.post(
        f"/v1/client/batches/{batch}/uploads",
        json={"file_name": "a.zip", "size_bytes": 100},
        headers=auth,
    ).json()
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.pdf", data)
    assert env.http.put(rel(slot["upload_url"]), content=buf.getvalue()).status_code == 204
    r = env.http.post(
        f"/v1/client/batches/{batch}/files",
        json={"upload_key": slot["upload_key"], "file_name": "a.zip"},
        headers=auth,
    )
    assert r.status_code == 201
    assert not env.storage.exists(slot["upload_key"])  # the ZIP is gone once read
    # the same link, still within its time, can't put a file back
    again = env.http.put(rel(slot["upload_url"]), content=b"%PDF-1.4 x")
    assert again.status_code == 409
    assert not env.storage.exists(slot["upload_key"])


def test_register_before_the_upload_ends_can_be_retried(
    settings: Settings, untagged_pdf: Path
) -> None:
    env = Env(settings, inline=False)
    auth = env.pilot()
    batch = env.batch(auth)
    data = untagged_pdf.read_bytes()
    slot = env.http.post(
        f"/v1/client/batches/{batch}/uploads",
        json={"file_name": "a.pdf", "size_bytes": len(data)},
        headers=auth,
    ).json()
    body = {"upload_key": slot["upload_key"], "file_name": "a.pdf"}
    early = env.http.post(f"/v1/client/batches/{batch}/files", json=body, headers=auth)
    assert early.status_code == 409
    assert env.http.put(rel(slot["upload_url"]), content=data).status_code == 204
    late = env.http.post(f"/v1/client/batches/{batch}/files", json=body, headers=auth)
    assert late.status_code == 201


def test_an_upload_past_the_limit_leaves_nothing(settings: Settings) -> None:
    settings.max_upload_bytes = 1000
    env = Env(settings, inline=False)
    auth = env.pilot()
    batch = env.batch(auth)
    slot = env.http.post(
        f"/v1/client/batches/{batch}/uploads",
        json={"file_name": "a.pdf", "size_bytes": 500},  # says 500, sends 5000
        headers=auth,
    ).json()
    r = env.http.put(rel(slot["upload_url"]), content=b"%PDF-" + b"x" * 5000)
    assert r.status_code == 413
    folder = env.storage.path(slot["upload_key"]).parent
    assert list(folder.iterdir()) == []  # no part file left behind


# --- review console steps run limited too ---------------------------------------------------------


def test_review_page_picture_of_a_giant_page_is_refused_not_fatal(
    settings: Settings, files: Path
) -> None:
    settings.render_memory_mb = 300
    store = JobStore(settings.database_url)
    storage = LocalStorage(settings.data_dir, settings.signing_secret, settings.public_base_url)
    giant = settings.data_dir / "giant.pdf"
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(14000, 14000))  # within the format, 2.6 GB as a picture
    pdf.save(giant)
    job = store.create(_stored(storage, giant))
    store.update(job.id, status="awaiting_review", pages=1)
    app = create_app(settings, store, storage, lambda *a: None)
    http = TestClient(app)
    r = http.get(
        f"/v1/review/jobs/{job.id}/pages/1?version=original",
        headers={"X-Reviewer-Token": "review-token-123"},
    )
    assert r.status_code == 422
    assert "memory" in r.json()["detail"]
    assert http.get("/healthz").status_code == 200  # the API is still there


# --- settings that are unsafe on a server ---------------------------------------------------------


def test_server_refuses_laptop_secrets(tmp_path: Path) -> None:
    s = Settings(
        data_dir=tmp_path / "var",
        database_url=f"sqlite:///{tmp_path / 'j.db'}",
        public_base_url="https://pdf.example.org",
        reviewer_token="short",
    )
    problems = s.production_problems()
    assert any("A11Y_SIGNING_SECRET" in p for p in problems)
    assert any("A11Y_REVIEWER_TOKEN" in p for p in problems)
    with pytest.raises(RuntimeError, match="Unsafe settings"):
        create_app(s, lambda_store(s), None, lambda *a: None)
    good = s.model_copy(
        update={"signing_secret": "x" * 40, "reviewer_token": "y" * 30, "anonymous_jobs": False}
    )
    assert good.production_problems() == []


def lambda_store(s: Settings) -> JobStore:
    return JobStore(s.database_url)


def test_local_settings_pass(settings: Settings) -> None:
    assert settings.production_problems() == []


def test_hostile_set_is_small_on_disk(files: Path) -> None:
    total = sum(p.stat().st_size for p in files.iterdir())
    assert total < 20 * 1024 * 1024


def test_services_starting_together_create_tables_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a fresh database the API, the worker and the janitor all create the tables; the loser
    of that race gets an error from the database and must simply try again."""
    from sqlalchemy.exc import IntegrityError

    from a11y_engine import jobs

    real = jobs.metadata.create_all
    calls = {"n": 0}

    def racing(engine: object, *a: object, **k: object) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            real(engine, *a, **k)  # the other service got there first...
            raise IntegrityError("CREATE TABLE jobs", {}, Exception("duplicate key"))
        real(engine, *a, **k)

    monkeypatch.setattr(jobs.metadata, "create_all", racing)
    monkeypatch.setattr(jobs.time, "sleep", lambda s: None)
    store = JobStore(f"sqlite:///{tmp_path / 'race.db'}")
    assert calls["n"] == 2
    assert store.create("uploads/abcdefghijkl.pdf").status == "queued"


def test_a_started_job_counts_as_waiting_only_while_its_worker_lives(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    import fakeredis
    import redis
    from rq.job import Job as RQJob
    from rq.job import JobStatus

    from a11y_engine import jobqueue

    fake = fakeredis.FakeRedis()
    monkeypatch.setattr(redis.Redis, "from_url", staticmethod(lambda url: fake))
    jobqueue.rq_enqueue(settings)("job-9", "a.pdf")
    waiting = jobqueue.rq_waiting(settings)
    assert waiting("job-9")  # in line
    job = RQJob.fetch("job-9", connection=fake)
    job.set_status(JobStatus.STARTED)
    job.worker_name = "w1"
    job.save()
    assert not waiting("job-9")  # started by a worker with no heartbeat: lost
    fake.hset("rq:worker:w1", "state", "busy")
    assert waiting("job-9")  # its worker is alive: leave it
    job.set_status(JobStatus.FAILED)
    assert not waiting("job-9")


def test_each_docling_run_is_released(monkeypatch: pytest.MonkeyPatch) -> None:
    """Docling keeps each run's parsed pages until told; the reader must let go of every run
    (a 50-page file grew to 4 GB otherwise)."""
    from a11y_engine.tables import docling_reader

    unloaded: list[int] = []

    class Backend:
        def __init__(self, n: int) -> None:
            self.n = n

        def unload(self) -> None:
            unloaded.append(self.n)

    class Res:
        def __init__(self, n: int) -> None:
            self.input = type("Input", (), {"_backend": Backend(n)})()

    class Conv:
        def convert(self, path: str, page_range: tuple[int, int], raises_on_error: bool) -> Res:
            return Res(page_range[0])

    monkeypatch.setattr(docling_reader, "RUN", 8)
    reader = docling_reader.DoclingReader.__new__(docling_reader.DoclingReader)
    reader._conv = Conv()
    monkeypatch.setattr(reader, "_tables", lambda res, run, frames: {})
    found, left = reader.read("x.pdf", list(range(20)), {}, budget_s=60)
    assert unloaded == [1, 9, 17]  # every 8-page run, even the last short one
    assert sorted(found) == list(range(20)) and left == []


def test_layout_reads_pages_without_keeping_operators(untagged_pdf: Path) -> None:
    """Tagging untagged pages never rewrites operators, so the layout step drops pikepdf's operator
    list (most of a long file's memory) and must see exactly the same page content."""
    from a11y_engine.structure.content import read_pages

    full = read_pages(untagged_pdf)
    lean = read_pages(untagged_pdf, keep_raw=False)
    assert all(p.raw_ops for p in full if p.supported)
    assert all(not p.raw_ops for p in lean)
    for a, b in zip(full, lean, strict=True):
        assert a.ops == b.ops and a.chars == b.chars and a.visuals == b.visuals


def test_docling_hands_the_rest_to_the_light_reader_when_memory_runs_low(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from a11y_engine.tables import docling_reader

    converted: list[int] = []

    class Res:
        input = type("Input", (), {"_backend": None})()

    class Conv:
        def convert(self, path: str, page_range: tuple[int, int], raises_on_error: bool) -> Res:
            converted.append(page_range[0])
            return Res()

    monkeypatch.setattr(docling_reader, "RUN", 8)
    rooms = iter([2000.0, 1500.0, 500.0])  # room before each run: the third is too little
    monkeypatch.setattr(docling_reader, "memory_room_mb", lambda: next(rooms))
    released: list[bool] = []
    monkeypatch.setattr(docling_reader, "release_models", lambda: released.append(True))
    reader = docling_reader.DoclingReader.__new__(docling_reader.DoclingReader)
    reader._conv = Conv()
    reader.threads = 3
    monkeypatch.setattr(reader, "_tables", lambda res, run, frames: {})
    found, left = reader.read("x.pdf", list(range(40)), {}, budget_s=600)
    assert converted == [1, 9]  # two runs, then out of room
    assert sorted(found) == list(range(16))
    assert left == list(range(16, 40))  # the light reader takes these
    assert released and reader._conv is None


def test_a_sandbox_child_knows_its_room(tmp_path: Path) -> None:
    out = sandbox.run(
        "a11y_engine.sandbox:_selftest",
        {"mode": "room"},
        sandbox.Limits(wall_s=30, memory_mb=900),
        tmp_path / "box",
    )
    assert out.ok
    assert 500 < out.value["room"] < 900  # the limit minus what the child itself uses
    assert sandbox.memory_room_mb() is None  # outside a sandbox


def test_layout_in_its_own_process_gets_the_ocr_report(
    settings: Settings, untagged_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Inside a sandbox child the layout step runs in a process of its own; what OCR found on
    scanned pages must reach it, or scans would be laid out without their reading."""
    from a11y_engine.ocr.read import OcrReport
    from a11y_engine.pipeline import JobContext
    from a11y_engine.pipeline.stages import analyse_file

    ctx = JobContext("j", "a.pdf", untagged_pdf, tmp_path, settings)
    ctx.facts["ocr"] = OcrReport(scanned=[0], not_read={0: "test reason"})
    direct, _ = analyse_file(ctx, untagged_pdf)  # in this process
    monkeypatch.setenv(sandbox.BUDGET_ENV, "100000")  # as inside a sandbox child
    nested, _ = analyse_file(ctx, untagged_pdf)
    assert (tmp_path / "ocr-report.pickle").is_file()
    assert nested.model_dump() == direct.model_dump()
    assert nested.pages[0].reason == "scanned page not read (test reason)"


def test_pillow_imagemath_cannot_be_loaded() -> None:
    """CVE-2026-137940: a crafted picture can crash ImageMath, and no fixed Pillow exists yet."""
    code = "import a11y_engine, PIL.Image\nimport PIL.ImageMath"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 1 and "PIL.ImageMath" in done.stderr
