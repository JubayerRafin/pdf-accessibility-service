#!/usr/bin/env python3
"""End-to-end check of a running stack, through its HTTP API only (standard library, no deps).

    python3 deploy/smoke_test.py --api http://127.0.0.1:8000 --access-link "<link>" \
        --reviewer-token "$A11Y_REVIEWER_TOKEN" file1.pdf file2.pdf ... [--zip a.pdf b.pdf]

It does what a pilot client and the reviewer do: sends the files as one batch (and, with --zip,
a second batch as one ZIP), waits for the queue and the fix engine, approves each file the way a
reviewer would (writing a placeholder description for each picture and confirming the flagged
items), then downloads every fixed file, its report and the batch ZIP and checks them. It prints
the time each file took on the worker, and writes a JSON summary with --out.

Deletion is checked separately (see deploy/README.md): set the deletion date in the past and run
`a11y-engine purge`, then `--check-deleted BATCH_ID`.
"""

from __future__ import annotations

import argparse
import io
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

FINAL = {"in_review", "ready", "failed", "not_released", "deleted"}


class Api:
    def __init__(self, base: str, token: str, reviewer: str) -> None:
        self.base = base.rstrip("/")
        self.token = token
        self.reviewer = reviewer

    def _req(self, method: str, url: str, body: bytes | None, headers: dict[str, str]) -> bytes:
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=120) as res:  # noqa: S310 (our own URL)
                return bytes(res.read())
        except urllib.error.HTTPError as exc:
            raise SystemExit(f"{method} {url} -> {exc.code}: {exc.read()[:300]!r}") from exc

    def client(self, method: str, path: str, data: object | None = None) -> object:
        body = json.dumps(data).encode() if data is not None else None
        h = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}
        return json.loads(self._req(method, self.base + path, body, h))

    def review(self, method: str, path: str, data: object | None = None) -> object:
        body = json.dumps(data).encode() if data is not None else None
        h = {"X-Reviewer-Token": self.reviewer, "Content-Type": "application/json"}
        return json.loads(self._req(method, self.base + path, body, h))

    def put(self, url: str, data: bytes) -> None:
        # signed links carry the public address; send them to the address we were given
        u = urlsplit(url)
        self._req("PUT", f"{self.base}{u.path}?{u.query}", data, {"Content-Type": "application/pdf"})

    def get(self, url: str) -> bytes:
        u = urlsplit(url)
        return self._req("GET", f"{self.base}{u.path}?{u.query}", None, {})


def send(api: Api, batch: str, path: Path) -> list[dict[str, object]]:
    data = path.read_bytes()
    slot = api.client(
        "POST",
        f"/v1/client/batches/{batch}/uploads",
        {"file_name": path.name, "size_bytes": len(data)},
    )
    assert isinstance(slot, dict)
    api.put(str(slot["upload_url"]), data)
    res = api.client(
        "POST",
        f"/v1/client/batches/{batch}/files",
        {"upload_key": slot["upload_key"], "file_name": path.name},
    )
    assert isinstance(res, dict)
    for s in res["skipped"]:
        print(f"  skipped {s['name']}: {s['reason']}")
    return list(res["files"])


def approve(api: Api, job_id: str) -> None:
    payload = api.review("GET", f"/v1/review/jobs/{job_id}")
    assert isinstance(payload, dict)
    if payload["plan"]:
        figures = [
            {"id": b["id"], "alt": "Picture described during the end-to-end check"}
            for p in payload["plan"]["pages"]
            for b in p["blocks"]
            if b["role"] == "figure"
        ]
        api.review(
            "PUT", f"/v1/review/jobs/{job_id}/plan", {"blocks": figures, "confirm_all": True}
        )
    elif payload["repair"]:
        alts = {
            i["id"]: "Picture described during the end-to-end check"
            for i in payload["repair"]["items"]
            if i["kind"] in ("figure_alt", "new_figure") and i["alt_source"] in ("", "placeholder")
        }
        api.review("PUT", f"/v1/review/jobs/{job_id}/repair", {"alts": alts, "confirm_all": True})
    forms = payload.get("forms")
    if forms and forms["fields"]:
        # a field with no name gets one; every name the engine found is confirmed
        names = {
            f["id"]: f"Field named during the end-to-end check ({f['id']})"
            for f in forms["fields"]
            if not f["label"]
        }
        api.review("PUT", f"/v1/review/jobs/{job_id}/forms", {"names": names, "confirm_all": True})
    api.review(
        "POST",
        f"/v1/jobs/{job_id}/review",
        {"approved": True, "reviewer": "end-to-end check", "note": ""},
    )


def run_batch(api: Api, files: list[Path], as_zip: bool, timeout_s: float) -> dict[str, object]:
    batch = api.client("POST", "/v1/client/batches")
    assert isinstance(batch, dict)
    bid = str(batch["id"])
    t0 = time.monotonic()
    if as_zip:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in files:
                zf.writestr(f"files/{f.name}", f.read_bytes())
        tmp = Path(f"/tmp/smoke-{bid}.zip")
        tmp.write_bytes(buf.getvalue())
        sent = send(api, bid, tmp)
        tmp.unlink()
    else:
        sent = [x for f in files for x in send(api, bid, f)]
    print(f"batch {bid}: {len(sent)} file(s) queued in {time.monotonic() - t0:.1f} s")

    # wait for the worker; one job runs at a time
    seen: dict[str, str] = {}
    while True:
        detail = api.client("GET", f"/v1/client/batches/{bid}")
        assert isinstance(detail, dict)
        for f in detail["files"]:
            if seen.get(f["id"]) != f["status"]:
                where = f" (queue {f['queue_position']})" if f["queue_position"] else ""
                print(f"  {f['name']}: {f['status_text']}{where}")
                seen[f["id"]] = f["status"]
        if all(f["status"] in FINAL for f in detail["files"]):
            break
        if time.monotonic() - t0 > timeout_s:
            raise SystemExit("timed out waiting for the worker")
        time.sleep(2)
    wall = time.monotonic() - t0

    timings = []
    for f in detail["files"]:
        if f["status"] != "in_review":
            print(f"  {f['name']} ended as {f['status']}: {f['status_text']}")
            continue
        payload = api.review("GET", f"/v1/review/jobs/{f['id']}")
        assert isinstance(payload, dict)
        secs = sum(float(s["seconds"]) for s in payload["stages"])
        timings.append(
            {
                "file": f["name"],
                "pages": f["pages"],
                "seconds": round(secs, 1),
                "stages": {s["stage"]: round(float(s["seconds"]), 1) for s in payload["stages"]},
                "verapdf_failed_before": (payload["verapdf_before"] or {}).get("failed_rules"),
                "verapdf_failed_after": (payload["verapdf_after"] or {}).get("failed_rules"),
            }
        )
        approve(api, str(f["id"]))

    detail = api.client("GET", f"/v1/client/batches/{bid}")
    assert isinstance(detail, dict)
    ready = [f for f in detail["files"] if f["status"] == "ready"]
    for f in ready:
        link = api.client("GET", f"/v1/client/files/{f['id']}/download")
        assert isinstance(link, dict)
        assert api.get(str(link["url"])).startswith(b"%PDF"), f["name"]
        link = api.client("GET", f"/v1/client/files/{f['id']}/report")
        assert isinstance(link, dict)
        page = api.get(str(link["url"])).decode()
        assert "What a person still has to check" in page and "compliant" not in page.lower()
    if ready:
        link = api.client("GET", f"/v1/client/batches/{bid}/archive")
        assert isinstance(link, dict)
        names = zipfile.ZipFile(io.BytesIO(api.get(str(link["url"])))).namelist()
        assert "summary.html" in names and len(names) == 2 * len(ready) + 1, names
    print(f"batch {bid}: {len(ready)} of {len(sent)} downloaded with reports in {wall:.0f} s")
    return {"batch": bid, "files": len(sent), "ready": len(ready), "wall_s": round(wall, 1),
            "jobs": timings}  # fmt: skip


def check_deleted(api: Api, batch: str) -> None:
    detail = api.client("GET", f"/v1/client/batches/{batch}")
    assert isinstance(detail, dict)
    assert detail["deleted"], "the batch is not marked deleted"
    for f in detail["files"]:
        assert f["status"] == "deleted", f
        try:
            api.client("GET", f"/v1/client/files/{f['id']}/download")
        except SystemExit as exc:
            assert "409" in str(exc)
        else:
            raise SystemExit("a deleted file could still be downloaded")
    print(f"batch {batch}: every file deleted and no longer downloadable")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--api", required=True)
    p.add_argument("--access-link", required=True, help="the link or the pk_ code")
    p.add_argument("--reviewer-token", default="")
    p.add_argument("--zip", nargs="*", default=[], help="files to send as one ZIP")
    p.add_argument("--timeout", type=float, default=1800)
    p.add_argument("--out")
    p.add_argument("--check-deleted")
    p.add_argument("files", nargs="*")
    a = p.parse_args()
    token = a.access_link.split("#access=")[-1].strip()
    api = Api(a.api, token, a.reviewer_token)
    if a.check_deleted:
        check_deleted(api, a.check_deleted)
        return 0
    me = api.client("GET", "/v1/client/me")
    assert isinstance(me, dict)
    print(f"signed in as {me['name']}")
    results = []
    if a.files:
        results.append(run_batch(api, [Path(f) for f in a.files], False, a.timeout))
    if a.zip:
        results.append(run_batch(api, [Path(f) for f in a.zip], True, a.timeout))
    jobs = [j for r in results for j in r["jobs"]]  # type: ignore[attr-defined]
    if jobs:
        per_page = [j["seconds"] / max(j["pages"] or 1, 1) for j in jobs]
        print(
            f"worker time per file: median {statistics.median(j['seconds'] for j in jobs):.1f} s, "
            f"max {max(j['seconds'] for j in jobs):.1f} s; per page median "
            f"{statistics.median(per_page):.2f} s"
        )
    if a.out:
        Path(a.out).write_text(json.dumps(results, indent=2))
    ok = all(r["ready"] == r["files"] for r in results)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
