"""The online flow: access links, batches, uploads (PDF and ZIP), status, review gate, downloads,
limits and automatic deletion."""

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

import pytest
from fastapi.testclient import TestClient

from a11y_engine import cli
from a11y_engine.api import create_app
from a11y_engine.clients import hash_token, new_token
from a11y_engine.jobs import JobStore, batches_table, jobs_table, upload_slots_table
from a11y_engine.ratelimit import RateLimiter
from a11y_engine.storage import LocalStorage
from a11y_engine.worker import process_job

H = {"X-Reviewer-Token": "review-token-123"}


def rel(url: str) -> str:
    u = urlparse(url)
    return f"{u.path}?{u.query}"


class Env:
    def __init__(self, settings, inline: bool) -> None:
        self.settings = settings
        self.store = JobStore(settings.database_url)
        self.storage = LocalStorage(
            settings.data_dir, settings.signing_secret, settings.public_base_url
        )
        self.queued: list[str] = []

        def enqueue(job_id: str, name: str) -> None:
            self.queued.append(job_id)
            if inline:
                process_job(job_id, name, settings=settings, store=self.store, storage=self.storage)

        self.app = create_app(settings, self.store, self.storage, enqueue)
        self.http = TestClient(self.app)

    def pilot(self, name: str = "Riverside Library", **kw) -> dict[str, str]:
        token = new_token()
        self.store.create_client(name, hash_token(token), kw.get("expires"), kw.get("per_day"))
        return {"Authorization": f"Bearer {token}"}

    def batch(self, auth: dict[str, str]) -> str:
        r = self.http.post("/v1/client/batches", headers=auth)
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def send(self, auth, batch: str, data: bytes, name: str):
        r = self.http.post(
            f"/v1/client/batches/{batch}/uploads",
            json={"file_name": name, "size_bytes": len(data)},
            headers=auth,
        )
        assert r.status_code == 200, r.text
        slot = r.json()
        assert self.http.put(rel(slot["upload_url"]), content=data).status_code == 204
        return self.http.post(
            f"/v1/client/batches/{batch}/files",
            json={"upload_key": slot["upload_key"], "file_name": name},
            headers=auth,
        )


@pytest.fixture
def env(settings) -> Env:
    return Env(settings, inline=False)


@pytest.fixture
def live(settings) -> Env:
    return Env(settings, inline=True)


def make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_access_link_is_required(env: Env) -> None:
    assert env.http.get("/v1/client/me").status_code == 401
    assert (
        env.http.get("/v1/client/me", headers={"Authorization": "Bearer pk_wrong"}).status_code
        == 401
    )
    auth = env.pilot()
    me = env.http.get("/v1/client/me", headers=auth).json()
    assert me["name"] == "Riverside Library" and me["accepting"]
    assert me["limits"]["retention_days"] == 7 and me["limits"]["max_file_mb"] == 50


def test_expired_and_revoked_links(env: Env) -> None:
    old = env.pilot(expires=datetime.now(UTC) - timedelta(days=1))
    assert env.http.get("/v1/client/me", headers=old).status_code == 401
    auth = env.pilot("Town")
    client = next(c for c in env.store.clients() if c.name == "Town")
    env.store.update_client(client.id, revoked=True)
    assert env.http.get("/v1/client/me", headers=auth).status_code == 401
    # only the hash is stored
    token = auth["Authorization"].split()[1]
    assert token not in json.dumps([c.__dict__ for c in env.store.clients()], default=str)


def test_wrong_codes_are_rate_limited(settings) -> None:
    settings.auth_failures_per_minute = 3
    env = Env(settings, inline=False)
    bad = {"Authorization": "Bearer pk_" + "x" * 30}
    codes = [env.http.get("/v1/client/me", headers=bad).status_code for _ in range(5)]
    assert codes == [401, 401, 401, 429, 429]


def test_calls_per_client_are_rate_limited(settings) -> None:
    settings.rate_per_minute = 2
    env = Env(settings, inline=False)
    auth = env.pilot()
    codes = [env.http.get("/v1/client/me", headers=auth).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_full_online_flow(live: Env, untagged_pdf: Path) -> None:
    """Upload, queue, fix, review, download, report, ZIP: the path a pilot client takes."""
    auth = live.pilot()
    batch = live.batch(auth)
    r = live.send(auth, batch, untagged_pdf.read_bytes(), "Annual report 2026.pdf")
    assert r.status_code == 201, r.text
    f = r.json()["files"][0]
    assert f["name"] == "Annual report 2026.pdf"
    assert f["status"] == "in_review" and f["pages"] == 1
    jid = f["id"]

    # nothing to take away before a person approves
    assert live.http.get(f"/v1/client/files/{jid}/download", headers=auth).status_code == 409
    assert live.http.get(f"/v1/client/batches/{batch}/archive", headers=auth).status_code == 409
    # the reviewer sees the client's file name in the queue
    queue = live.http.get("/v1/review/queue", headers=H).json()
    assert queue[0]["file_name"] == "Annual report 2026.pdf"

    plan = live.http.get(f"/v1/review/jobs/{jid}", headers=H).json()["plan"]
    fig = next(b for p in plan["pages"] for b in p["blocks"] if b["role"] == "figure")
    edits = {"blocks": [{"id": fig["id"], "alt": "Bar chart of sites tested"}], "confirm_all": True}
    assert live.http.put(f"/v1/review/jobs/{jid}/plan", json=edits, headers=H).status_code == 200
    r = live.http.post(
        f"/v1/jobs/{jid}/review", json={"approved": True, "reviewer": "J"}, headers=H
    )
    assert r.json()["status"] == "approved"

    detail = live.http.get(f"/v1/client/batches/{batch}", headers=auth).json()
    assert detail["ready"] == 1 and detail["in_progress"] == 0
    f = detail["files"][0]
    assert f["status"] == "ready" and f["status_text"] == "Ready to download"
    rep = f["report"]
    assert rep["looks_the_same"] is True
    assert any("Added tags" in c for c in rep["changes"])
    assert any("picture descriptions" in s for s in rep["still_to_check"])
    assert rep["deleted_on"] == (datetime.now(UTC) + timedelta(days=7)).date().isoformat()

    link = live.http.get(f"/v1/client/files/{jid}/download", headers=auth).json()
    pdf = live.http.get(rel(link["url"]))
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert "Annual%20report%202026-accessible.pdf" in pdf.headers["content-disposition"] or (
        "Annual report 2026-accessible.pdf" in pdf.headers["content-disposition"]
    )

    link = live.http.get(f"/v1/client/files/{jid}/report", headers=auth).json()
    page = live.http.get(rel(link["url"]))
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert page.headers["content-security-policy"].startswith("default-src 'none'")
    assert "What a person still has to check" in page.text
    assert "compliant" not in page.text.lower()

    link = live.http.get(f"/v1/client/batches/{batch}/archive", headers=auth).json()
    z = zipfile.ZipFile(io.BytesIO(live.http.get(rel(link["url"])).content))
    assert sorted(z.namelist()) == [
        "Annual report 2026-accessible.pdf",
        "Annual report 2026-report.html",
        "summary.html",
    ]
    # internal plans and reports are never served, even with a valid signature
    for key in (f"reports/{jid.replace('-', '')}.json", f"plans/{jid.replace('-', '')}.json"):
        url, _ = live.storage.signed_url(key, "GET", 60)
        assert live.http.get(rel(url)).status_code == 403


def test_clients_see_only_their_own_files(env: Env, untagged_pdf: Path) -> None:
    a, b = env.pilot("A"), env.pilot("B")
    batch = env.batch(a)
    jid = env.send(a, batch, untagged_pdf.read_bytes(), "a.pdf").json()["files"][0]["id"]
    assert env.http.get(f"/v1/client/batches/{batch}", headers=b).status_code == 404
    assert env.http.get(f"/v1/client/files/{jid}/download", headers=b).status_code == 404
    assert env.http.get("/v1/client/batches", headers=b).json() == []
    assert len(env.http.get("/v1/client/batches", headers=a).json()) == 1
    # the plain job endpoints don't open a client's files either
    assert env.http.get(f"/v1/jobs/{jid}").status_code == 404
    assert env.http.get(f"/v1/jobs/{jid}/download").status_code == 404


def test_an_upload_belongs_to_its_batch(env: Env, untagged_pdf: Path) -> None:
    auth = env.pilot()
    b1, b2 = env.batch(auth), env.batch(auth)
    data = untagged_pdf.read_bytes()
    slot = env.http.post(
        f"/v1/client/batches/{b1}/uploads",
        json={"file_name": "a.pdf", "size_bytes": len(data)},
        headers=auth,
    ).json()
    env.http.put(rel(slot["upload_url"]), content=data)
    body = {"upload_key": slot["upload_key"], "file_name": "a.pdf"}
    assert (
        env.http.post(f"/v1/client/batches/{b2}/files", json=body, headers=auth).status_code == 404
    )
    assert (
        env.http.post(f"/v1/client/batches/{b1}/files", json=body, headers=auth).status_code == 201
    )
    # a slot is used once
    assert (
        env.http.post(f"/v1/client/batches/{b1}/files", json=body, headers=auth).status_code == 404
    )


def test_zip_of_pdfs(env: Env, untagged_pdf: Path) -> None:
    auth = env.pilot()
    batch = env.batch(auth)
    pdf = untagged_pdf.read_bytes()
    data = make_zip(
        {
            "minutes/January.pdf": pdf,
            "minutes/February.PDF": pdf,
            "notes.txt": b"hello",
            "fake.pdf": b"MZ not a pdf",
            "fake.docx": b"PK\x03\x04 not a word file",
            "__MACOSX/minutes/._January.pdf": b"junk",
            ".DS_Store": b"junk",
        }
    )
    r = env.send(auth, batch, data, "minutes.zip")
    assert r.status_code == 201, r.text
    body = r.json()
    assert [f["name"] for f in body["files"]] == ["January.pdf", "February.PDF"]
    assert all(f["status"] == "waiting" for f in body["files"])
    assert [f["queue_position"] for f in body["files"]] == [1, 2]
    assert {s["name"]: s["reason"] for s in body["skipped"]} == {
        "notes.txt": "Not a PDF or Word (.docx) file.",
        "fake.pdf": "The file is named .pdf but is not a PDF.",
        "fake.docx": "The file is named .docx but is not a Word file.",
    }
    assert len(env.queued) == 2
    assert not list((env.settings.data_dir / "objects" / "uploads").glob("*.zip"))  # zip removed


def test_zip_bomb_is_refused(env: Env) -> None:
    auth = env.pilot()
    batch = env.batch(auth)
    bomb = make_zip({"big.pdf": b"%PDF-1.7\n" + b"0" * (20 * 1024 * 1024)})
    r = env.send(auth, batch, bomb, "big.zip")
    assert r.status_code == 422 and "unsafe" in r.json()["detail"]
    assert env.queued == []


def test_only_pdf_and_zip(env: Env) -> None:
    auth = env.pilot()
    batch = env.batch(auth)
    slot = lambda name, size=10: env.http.post(  # noqa: E731
        f"/v1/client/batches/{batch}/uploads",
        json={"file_name": name, "size_bytes": size},
        headers=auth,
    )
    assert slot("letter.docx").status_code == 200  # Word files are taken (ADR 22)
    assert slot("old letter.doc").status_code == 415
    assert slot("notes.txt").status_code == 415
    assert slot("big.pdf", 51 * 1024 * 1024).status_code == 413
    assert slot("big.zip", 51 * 1024 * 1024).status_code == 200  # ZIPs may be larger
    # the content decides, not the name
    r = env.send(auth, batch, b"<html><script>alert(1)</script></html>", "page.pdf")
    assert r.status_code == 415
    assert "web page saved with a .pdf name" in r.json()["detail"]
    r = env.send(auth, batch, b"PK\x05\x06not really", "minutes.pdf")
    assert r.status_code == 415
    assert r.json()["detail"] == "The file is not a PDF, a Word file (.docx) or a ZIP of them."
    r = env.send(auth, batch, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600, "letter.docx")
    assert r.status_code == 415 and "older Word file" in r.json()["detail"]
    assert env.queued == []


def test_files_per_batch_and_per_day(settings, untagged_pdf: Path) -> None:
    settings.max_files_per_batch = 2
    env = Env(settings, inline=False)
    auth = env.pilot()
    batch = env.batch(auth)
    pdf = untagged_pdf.read_bytes()
    r = env.send(auth, batch, make_zip({f"{i}.pdf": pdf for i in range(3)}), "three.zip")
    assert len(r.json()["files"]) == 2
    assert r.json()["skipped"][0]["reason"] == "Only 2 files fit in one batch."
    r = env.http.post(
        f"/v1/client/batches/{batch}/uploads",
        json={"file_name": "x.pdf", "size_bytes": 10},
        headers=auth,
    )
    assert r.status_code == 409

    small = env.pilot("Small", per_day=1)
    b = env.batch(small)
    assert env.send(small, b, pdf, "1.pdf").status_code == 201
    assert env.send(small, env.batch(small), pdf, "2.pdf").status_code == 429


def test_pause_switch(settings) -> None:
    settings.accepting_orders = False
    env = Env(settings, inline=False)
    auth = env.pilot()
    me = env.http.get("/v1/client/me", headers=auth).json()
    assert me["accepting"] is False and "not taking new files" in me["message"]
    assert env.http.post("/v1/client/batches", headers=auth).status_code == 503


def test_plain_job_endpoints_are_off_by_default(settings) -> None:
    settings.anonymous_jobs = False
    env = Env(settings, inline=False)
    assert (
        env.http.post("/v1/uploads", json={"file_name": "a.pdf", "size_bytes": 9}).status_code
        == 404
    )
    assert env.http.post("/v1/jobs", json={"upload_key": "uploads/abcdefgh.pdf"}).status_code == 404


def test_failed_file_says_why(live: Env, samples: Path) -> None:
    auth = live.pilot()
    batch = live.batch(auth)
    r = live.send(auth, batch, (samples / "6-password-protected.pdf").read_bytes(), "locked.pdf")
    f = r.json()["files"][0]
    assert f["status"] == "failed"
    assert "password" in f["status_text"]


def test_failed_and_held_back_files_reach_the_reviewer(
    live: Env, samples: Path, untagged_pdf: Path
) -> None:
    """The client is told "we will look at it and contact you"; the review console must show
    the file, or nobody sees it (found in a pilot run: a failed scan was only in the log)."""
    auth = live.pilot()
    batch = live.batch(auth)
    live.send(auth, batch, (samples / "6-password-protected.pdf").read_bytes(), "locked.pdf")
    held = live.send(auth, batch, untagged_pdf.read_bytes(), "minutes.pdf").json()["files"][0]
    note = {"approved": False, "reviewer": "J", "note": "Wrong file, asked the clerk"}
    assert live.http.post(f"/v1/jobs/{held['id']}/review", json=note, headers=H).status_code == 200

    assert live.http.get("/v1/review/attention").status_code in (401, 403)
    items = live.http.get("/v1/review/attention", headers=H).json()
    by_name = {i["file_name"]: i for i in items}
    assert by_name["locked.pdf"]["status"] == "failed"
    assert "password" in by_name["locked.pdf"]["reason"]
    assert by_name["locked.pdf"]["client"]  # who to contact
    assert by_name["minutes.pdf"]["status"] == "rejected"
    assert "Wrong file" in by_name["minutes.pdf"]["reason"]


def test_files_are_deleted_after_the_storage_period(
    live: Env, untagged_pdf: Path, monkeypatch
) -> None:
    auth = live.pilot()
    batch = live.batch(auth)
    jid = live.send(auth, batch, untagged_pdf.read_bytes(), "secret.pdf").json()["files"][0]["id"]
    # an upload link that was never used, and a file still waiting in the queue
    stale = live.http.post(
        f"/v1/client/batches/{batch}/uploads",
        json={"file_name": "never.pdf", "size_bytes": 10},
        headers=auth,
    ).json()
    live.http.put(rel(stale["upload_url"]), content=b"%PDF-1.7")
    job = live.store.get(jid)
    assert job is not None and job.output_key and live.storage.exists(job.output_key)
    assert any(live.settings.data_dir.joinpath("objects").rglob("*.*"))

    past = datetime.now(UTC) - timedelta(minutes=1)
    with live.store.engine.begin() as conn:
        conn.execute(jobs_table.update().values(expires_at=past))
        conn.execute(batches_table.update().values(expires_at=past))
        conn.execute(upload_slots_table.update().values(created_at=past - timedelta(hours=3)))
    monkeypatch.setattr(cli, "get_settings", lambda: live.settings)
    assert cli.main(["purge"]) == 0

    assert live.store.get(jid).status == "expired"
    left = [p for p in live.settings.data_dir.joinpath("objects").rglob("*") if p.is_file()]
    assert left == []
    detail = live.http.get(f"/v1/client/batches/{batch}", headers=auth).json()
    assert detail["deleted"] is True and detail["files"][0]["status"] == "deleted"
    log = (live.settings.data_dir / "deletion-log.jsonl").read_text()
    assert jid in log and "secret" not in log  # the log names no files
    # a deleted batch takes no more files
    r = live.http.post(
        f"/v1/client/batches/{batch}/uploads",
        json={"file_name": "x.pdf", "size_bytes": 10},
        headers=auth,
    )
    assert r.status_code == 410


def test_worker_skips_a_job_deleted_while_it_waited(env: Env, untagged_pdf: Path) -> None:
    auth = env.pilot()
    batch = env.batch(auth)
    jid = env.send(auth, batch, untagged_pdf.read_bytes(), "a.pdf").json()["files"][0]["id"]
    env.store.update(jid, status="expired")
    assert process_job(jid, settings=env.settings, store=env.store, storage=env.storage) == (
        "skipped"
    )


def test_pilot_command(settings, monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    assert cli.main(["pilot", "add", "Town of Riverside", "--days", "30"]) == 0
    out = capsys.readouterr().out
    link = next(line for line in out.splitlines() if "Access link" in line)
    token = link.split("#access=")[1].strip()
    env = Env(settings, inline=False)
    auth = {"Authorization": f"Bearer {token}"}
    assert env.http.get("/v1/client/me", headers=auth).json()["name"] == "Town of Riverside"
    assert cli.main(["pilot", "list"]) == 0
    cid = capsys.readouterr().out.split()[0]
    assert cli.main(["pilot", "revoke", cid]) == 0
    assert env.http.get("/v1/client/me", headers=auth).status_code == 401


def test_rate_limiter_window() -> None:
    now = [0.0]
    rl = RateLimiter(clock=lambda: now[0])
    assert [rl.hit("k", 2) for _ in range(3)] == [True, True, False]
    now[0] = 61.0
    assert rl.hit("k", 2)


def test_old_databases_get_the_new_columns(tmp_path: Path) -> None:
    import sqlite3

    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE jobs (id VARCHAR(36) PRIMARY KEY, status VARCHAR(32) NOT NULL, "
        "upload_key VARCHAR(128) NOT NULL, output_key VARCHAR(128), report_key VARCHAR(128), "
        "pages INTEGER, error_code VARCHAR(64), stages JSON NOT NULL, review JSON, "
        "created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"
    )
    con.commit()
    con.close()
    store = JobStore(f"sqlite:///{db}")
    job = store.create("uploads/abcdefgh.pdf", file_name="x.pdf")
    assert store.get(job.id).file_name == "x.pdf"


def test_names_are_cleaned() -> None:
    from a11y_engine.uploads import display_name, download_name

    assert display_name("../../etc/passwd") == "passwd"
    assert display_name("C:\\Users\\me\\Report\x00\x1b.pdf") == "Report.pdf"
    assert display_name("   ") == "document.pdf"
    assert len(display_name("a" * 300 + ".pdf")) == 150
    assert display_name("a" * 300 + ".pdf").endswith(".pdf")
    assert download_name("Minutes.PDF", "-accessible.pdf") == "Minutes-accessible.pdf"


def test_report_escapes_what_it_shows() -> None:
    from a11y_engine import client_report
    from a11y_engine.jobs import Job

    now = datetime.now(UTC)
    job = Job(
        id="x", status="approved", upload_key="u", output_key="o", report_key="r", pages=1,
        error_code=None, stages=[], review={"at": now.isoformat()}, created_at=now,
        updated_at=now, file_name="<script>alert(1)</script>.pdf", expires_at=now,
    )  # fmt: skip
    page = client_report.render_html(client_report.build(job, {}, None, None))
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "could not add tags" in page  # no plan: says what was and wasn't done


def _report_job():
    from a11y_engine.jobs import Job

    now = datetime.now(UTC)
    return Job(
        id="x", status="approved", upload_key="u", output_key="o", report_key="r", pages=2,
        error_code=None, stages=[], review={"at": now.isoformat()}, created_at=now,
        updated_at=now, file_name="ordinance.pdf", expires_at=now,
    )  # fmt: skip


def test_report_lists_settings_and_plain_checks() -> None:
    """Found in a pilot run: title and language fixes were missing from the report, and the
    checks that still failed were quoted in the standard's own wording."""
    from a11y_engine import client_report

    report = {
        "stages": [
            {"stage": "baseline", "data": {"failed_rules": 6}},
            {"stage": "structure", "status": "done", "data": {}},
            {
                "stage": "settings",
                "data": {
                    "changes": [
                        {"rule": "title", "before": "", "after": "Ordinance 6"},
                        {"rule": "lang", "before": "", "after": "en"},
                    ]
                },
            },
            {
                "stage": "validate",
                "data": {
                    "after": {
                        "failed_rules": 2,
                        "failed": [
                            {"rule_id": "5-1", "description": "The PDF/UA version shall..."},
                            {"rule_id": "7.1-3", "description": "Content shall be marked..."},
                        ],
                    }
                },
            },
        ]
    }
    plan = {"pages": [{"index": 0, "supported": True, "blocks": [{"role": "paragraph"}]}]}
    data = client_report.build(_report_job(), report, plan, None)
    assert any("title that screen readers announce" in c for c in data["changes"])
    assert any("document language" in c for c in data["changes"])
    # no header, footer or page number was found, so none is claimed
    assert not any("page numbers as decoration" in c for c in data["changes"])
    assert data["remaining_checks"][0].startswith("Some text or pictures are neither tagged")
    assert "shall" not in " ".join(data["remaining_checks"])
    assert "PDF/UA" in data["remaining_checks"][-1]  # the identifier, explained, not a failure
    assert any("1 machine check still fails" in s for s in data["still_to_check"])


@pytest.mark.parametrize(
    ("summary", "words"),
    [
        ("Not tagged: no readable content found", "picture of paper pages"),
        ("Not tagged: 2 page(s) not supported: scanned page (invisible text layer)", "hidden"),
    ],
)
def test_report_says_plainly_why_a_scan_was_not_tagged(summary: str, words: str) -> None:
    from a11y_engine import client_report

    report = {"stages": [{"stage": "layout", "status": "skipped", "summary": summary}]}
    data = client_report.build(_report_job(), report, None, None)
    assert words in data["still_to_check"][0]
    assert "The engine said" not in data["still_to_check"][0]
    assert "talk to us before you publish" in data["still_to_check"][0]
