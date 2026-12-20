from pathlib import Path
from urllib.parse import urlparse

import pikepdf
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


H = {"X-Reviewer-Token": "review-token-123"}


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

    # approval waits until the picture has a description and every flagged item is checked
    r = client.post(f"/v1/jobs/{jid}/review", json={"approved": True, "reviewer": "J"}, headers=H)
    assert r.status_code == 409 and r.json()["detail"]["open_items"]

    review = client.get(f"/v1/review/jobs/{jid}", headers=H).json()
    assert review["verapdf_after"]["failed_rules"] == 0  # the fake CLI is clean for tagged files
    assert review["integrity"]["pages_rendering_differently"] == []
    plan = review["plan"]
    fig = next(b for p in plan["pages"] for b in p["blocks"] if b["role"] == "figure")
    page = client.get(f"/v1/review/jobs/{jid}/pages/1", headers=H)
    assert page.status_code == 200 and page.content.startswith(b"\x89PNG")

    edits = {
        "blocks": [{"id": fig["id"], "alt": "Line chart: visits rose from 2023 to 2026"}],
        "title": "Riverside Library Annual Report 2026",
        "confirm_all": True,
    }
    r = client.put(f"/v1/review/jobs/{jid}/plan", json=edits, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["open_items"] == []
    with pikepdf.open(storage.path(f"outputs/{jid.replace('-', '')}.pdf")) as pdf:
        assert str(pdf.docinfo.Title) == "Riverside Library Annual Report 2026"
        doc = pdf.Root.StructTreeRoot.K[0]
        figure = next(k for k in doc.K if pikepdf.Name.Figure == k.S)
        assert str(figure.Alt).startswith("Line chart")

    r = client.post(f"/v1/jobs/{jid}/review", json={"approved": True, "reviewer": "J"}, headers=H)
    assert r.json()["status"] == "approved"
    assert not storage.exists(key)  # original deleted after review
    assert (
        client.post(
            f"/v1/jobs/{jid}/review", json={"approved": True, "reviewer": "x"}, headers=H
        ).status_code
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

    from a11y_engine import jobqueue

    fake = fakeredis.FakeRedis()
    monkeypatch.setattr(redis.Redis, "from_url", staticmethod(lambda url: fake))
    jobqueue.rq_enqueue(settings)("job-1", "a.pdf")
    from rq import Queue

    jobs = Queue("pdf", connection=fake).jobs
    assert jobs[0].func_name == "a11y_engine.worker.process_job"
    assert jobs[0].args == ("job-1", "a.pdf")
    # the RQ job carries the engine job's id, and RQ's own limit sits behind the sandbox's
    assert jobs[0].id == "job-1"
    assert jobs[0].timeout == settings.job_timeout_s + 300
    assert jobqueue.rq_waiting(settings)("job-1")
    assert not jobqueue.rq_waiting(settings)("job-2")
    # putting the same job in line again replaces the old RQ job instead of failing
    jobqueue.rq_enqueue(settings)("job-1", "a.pdf")
    assert Queue("pdf", connection=fake).job_ids == ["job-1"]


def _job(client: TestClient, pdf: Path) -> str:
    key = upload(client, pdf.read_bytes())
    return client.post("/v1/jobs", json={"upload_key": key, "file_name": "r.pdf"}).json()["id"]


def test_review_needs_the_token(env, untagged_pdf: Path, settings) -> None:
    client, *_ = env
    jid = _job(client, untagged_pdf)
    assert client.get(f"/v1/review/jobs/{jid}").status_code == 401
    bad = {"X-Reviewer-Token": "nope"}
    assert client.get("/v1/review/queue", headers=bad).status_code == 401
    r = client.post(f"/v1/jobs/{jid}/review", json={"approved": False, "reviewer": "J"})
    assert r.status_code == 401
    settings.reviewer_token = ""
    assert client.get("/v1/review/queue", headers=H).status_code == 503


def test_queue_and_rejecting(env, untagged_pdf: Path) -> None:
    client, *_ = env
    jid = _job(client, untagged_pdf)
    queue = client.get("/v1/review/queue", headers=H).json()
    assert [q["id"] for q in queue] == [jid] and queue[0]["tagged"] and queue[0]["open_items"]
    r = client.post(f"/v1/jobs/{jid}/review", json={"approved": False, "reviewer": "J"}, headers=H)
    assert r.json()["status"] == "rejected"  # rejecting never waits for open items
    assert client.get("/v1/review/queue", headers=H).json() == []


def test_bad_edits_are_refused(env, untagged_pdf: Path) -> None:
    client, *_ = env
    jid = _job(client, untagged_pdf)
    plan = client.get(f"/v1/review/jobs/{jid}", headers=H).json()["plan"]
    page = plan["pages"][0]
    para = next(b for b in page["blocks"] if b["role"] == "paragraph")
    url = f"/v1/review/jobs/{jid}/plan"
    assert client.put(url, json={"blocks": [{"id": "zz"}]}, headers=H).status_code == 422
    r = client.put(url, json={"blocks": [{"id": para["id"], "alt": "x"}]}, headers=H)
    assert r.status_code == 422 and "only figures" in r.json()["detail"]
    r = client.put(url, json={"order": {"0": page["order"][:-1]}}, headers=H)
    assert r.status_code == 422
    assert client.put(url, json={"lang": "not a tag"}, headers=H).status_code == 422
    assert client.get(f"/v1/review/jobs/{jid}/pages/9", headers=H).status_code == 404


def test_reordering_and_roles(env, untagged_pdf: Path) -> None:
    client, *_ = env
    jid = _job(client, untagged_pdf)
    page = client.get(f"/v1/review/jobs/{jid}", headers=H).json()["plan"]["pages"][0]
    order = page["order"]
    swapped = [order[1], order[0], *order[2:]]
    url = f"/v1/review/jobs/{jid}/plan"
    r = client.put(url, json={"order": {"0": swapped}}, headers=H)
    assert r.status_code == 200, r.text
    new = r.json()["plan"]["pages"][0]
    assert new["order"][:2] == swapped[:2]
    # the first heading in the new order becomes H1 again by the PDF/UA rule
    heads = [b for b in new["blocks"] if b["role"] == "heading"]
    first = next(b for i in new["order"] for b in heads if b["id"] == i)
    assert first["level"] == 1
    para = next(b for b in new["blocks"] if b["role"] == "paragraph")
    r = client.put(url, json={"blocks": [{"id": para["id"], "role": "artifact"}]}, headers=H)
    assert para["id"] not in r.json()["plan"]["pages"][0]["order"]
    r = client.put(url, json={"blocks": [{"id": para["id"], "role": "paragraph"}]}, headers=H)
    assert para["id"] in r.json()["plan"]["pages"][0]["order"]


def test_review_a_repaired_tagged_file(env, samples: Path) -> None:
    """An already-tagged file: its repair is reviewed, and a description unblocks it."""
    client, *_ = env
    jid = _job(client, samples / "2-tagged-picture-missing-description.pdf")
    queue = client.get("/v1/review/queue", headers=H).json()
    assert queue[0]["tagged"] and queue[0]["open_items"]
    data = client.get(f"/v1/review/jobs/{jid}", headers=H).json()
    assert data["plan"] is None and data["repair"]["route"] == "repair"
    fig = next(i for i in data["repair"]["items"] if i["kind"] == "figure_alt")
    assert any("has no description" in i for i in data["open_items"])
    review = {"approved": True, "reviewer": "J"}
    assert client.post(f"/v1/jobs/{jid}/review", json=review, headers=H).status_code == 409
    url = f"/v1/review/jobs/{jid}/repair"
    assert client.put(url, json={"alts": {"zz": "x"}}, headers=H).status_code == 422
    r = client.put(
        url, json={"alts": {fig["id"]: "Chart of sales"}, "confirm_all": True}, headers=H
    )
    assert r.status_code == 200, r.text
    assert r.json()["open_items"] == []
    assert r.json()["repair"]["reviewed_alts"] == {fig["id"]: "Chart of sales"}
    assert client.post(f"/v1/jobs/{jid}/review", json=review, headers=H).json()["status"] == (
        "approved"
    )


def test_review_form_field_names(env, settings, tmp_path: Path) -> None:
    """A form field with no visible label blocks approval until the reviewer names it."""
    from tests.test_forms import make_form

    settings.tables_enabled = False
    src = make_form(tmp_path / "form.pdf")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        w = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Annot,
                Subtype=pikepdf.Name.Widget,
                Rect=pikepdf.Array([400, 100, 500, 120]),
                FT=pikepdf.Name.Tx,
                T=pikepdf.String("Text9"),
                F=4,
                P=pdf.pages[0].obj,
            )
        )
        pdf.pages[0].obj.Annots.append(w)
        pdf.Root.AcroForm.Fields.append(w)
        pdf.save(src)
    client, *_ = env
    jid = _job(client, src)
    data = client.get(f"/v1/review/jobs/{jid}", headers=H).json()
    fields = {f["name"]: f for f in data["forms"]["fields"]}
    assert fields["name"]["label"] == "Full name"
    bare = fields["Text9"]
    assert bare["source"] == "none"
    assert any("has no name" in i for i in data["open_items"])
    url = f"/v1/review/jobs/{jid}/forms"
    assert client.put(url, json={"names": {"f99": "x"}}, headers=H).status_code == 422
    r = client.put(url, json={"names": {bare["id"]: "Notes"}}, headers=H)
    assert r.status_code == 200, r.text
    after = {f["name"]: f for f in r.json()["forms"]["fields"]}
    assert after["Text9"]["label"] == "Notes" and after["Text9"]["source"] == "reviewer"
    assert not any("form field" in i for i in r.json()["open_items"])
