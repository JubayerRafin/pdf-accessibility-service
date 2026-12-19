from pathlib import Path
from urllib.parse import urlparse

import pytest
from fastapi.testclient import TestClient

from a11y_engine.api import create_app
from a11y_engine.jobs import JobStore
from a11y_engine.storage import LocalStorage
from a11y_engine.worker import process_job


@pytest.fixture
def env(settings):
    store = JobStore(settings.database_url)
    storage = LocalStorage(settings.data_dir, settings.signing_secret, settings.public_base_url)

    def enqueue(job_id: str, name: str) -> None:  # run inline instead of through Redis
        process_job(job_id, name, settings=settings, store=store, storage=storage)

    app = create_app(settings, store, storage, enqueue)
    return TestClient(app), store, storage


def rel(url: str) -> str:
    u = urlparse(url)
    return f"{u.path}?{u.query}"


def upload(client: TestClient, data: bytes, name: str = "report.pdf") -> str:
    r = client.post("/v1/uploads", json={"file_name": name, "size_bytes": len(data)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert client.put(rel(body["upload_url"]), content=data).status_code == 204
    return body["upload_key"]


def test_quote(env) -> None:
    client, *_ = env
    assert client.post("/v1/quote", json={"pages": 2}).json()["price_usd"] == 9.0  # minimum order
    assert client.post("/v1/quote", json={"pages": 20}).json()["price_usd"] == 30.0
    assert client.post("/v1/quote", json={"pages": 0}).status_code == 422


def test_upload_rules(env) -> None:
    client, *_ = env
    assert (
        client.post("/v1/uploads", json={"file_name": "a.docx", "size_bytes": 10}).status_code
        == 415
    )
    assert (
        client.post("/v1/uploads", json={"file_name": "a.pdf", "size_bytes": 10**10}).status_code
        == 413
    )
    body = client.post("/v1/uploads", json={"file_name": "a.pdf", "size_bytes": 10}).json()
    bad = rel(body["upload_url"]).replace("sig=", "sig=0")
    assert client.put(bad, content=b"x").status_code == 403


def test_full_flow(env, untagged_pdf: Path) -> None:
    client, _, storage = env
    key = upload(client, untagged_pdf.read_bytes())
    r = client.post("/v1/jobs", json={"upload_key": key, "file_name": "report.pdf"})
    assert r.status_code == 202
    job = r.json()
    assert job["status"] == "awaiting_review"
    assert job["stages"][0]["stage"] == "intake"
    assert job["pages"] == 1
    jid = job["id"]
    assert client.get(f"/v1/jobs/{jid}/download").status_code == 409  # not reviewed yet

    r = client.post(f"/v1/jobs/{jid}/review", json={"approved": True, "reviewer": "Jubayer"})
    assert r.json()["status"] == "approved"
    assert not storage.exists(key)  # original deleted after review
    assert (
        client.post(f"/v1/jobs/{jid}/review", json={"approved": True, "reviewer": "x"}).status_code
        == 409
    )

    dl = client.get(f"/v1/jobs/{jid}/download").json()
    f = client.get(rel(dl["download_url"]))
    assert f.status_code == 200 and f.content.startswith(b"%PDF")
    assert client.get(rel(dl["download_url"]).replace("outputs", "uploads")).status_code == 403


def test_password_file_fails_cleanly(env, samples: Path) -> None:
    client, _, storage = env
    key = upload(client, (samples / "6-password-protected.pdf").read_bytes())
    job = client.post("/v1/jobs", json={"upload_key": key}).json()
    assert job["status"] == "failed" and job["error_code"] == "password"
    assert not storage.exists(key)


def test_unknown_job_and_upload(env) -> None:
    client, *_ = env
    assert client.get("/v1/jobs/nope").status_code == 404
    assert (
        client.post("/v1/jobs", json={"upload_key": "uploads/doesnotexist1.pdf"}).status_code == 404
    )
    assert client.post("/v1/jobs", json={"upload_key": "../../etc/passwd"}).status_code == 400


def test_database_holds_no_content(env, samples: Path) -> None:
    client, store, _ = env
    key = upload(client, (samples / "5-long-untagged-form.pdf").read_bytes())
    jid = client.post("/v1/jobs", json={"upload_key": key, "file_name": "Leave_policy.pdf"}).json()[
        "id"
    ]
    job = store.get(jid)
    blob = str(job.__dict__)
    assert "Page 1 of a long policy" not in blob  # no page text
    assert "Leave policy" not in blob  # no derived title either


def test_rq_enqueue(settings, monkeypatch) -> None:
    import fakeredis
    import redis

    from a11y_engine import api

    fake = fakeredis.FakeRedis()
    monkeypatch.setattr(redis.Redis, "from_url", staticmethod(lambda url: fake))
    api._rq_enqueue(settings)("job-1", "a.pdf")
    from rq import Queue

    jobs = Queue("pdf", connection=fake).jobs
    assert jobs[0].func_name == "a11y_engine.worker.process_job"
    assert jobs[0].args == ("job-1", "a.pdf")
