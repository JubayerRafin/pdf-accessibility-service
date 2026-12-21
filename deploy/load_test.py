#!/usr/bin/env python3
"""Load test of a running stack, through its HTTP API only (standard library, no deps).

    python3 deploy/load_test.py --api http://127.0.0.1:8000 \
        --access-link "<link 1>" --access-link "<link 2>" ... \
        --reviewer-token "$A11Y_REVIEWER_TOKEN" --out load.json [--watch] files/*.pdf

Several pilot clients (one per access link) send their share of the files at the same time, each
as one batch, one file after another as fast as the API takes them. While the worker works through
the line, every client polls its batch every two seconds, as the upload page does, and a visitor
thread calls /healthz; the latency of both is recorded. When every file has left the queue
(waiting for review, or failed), the script reads each file's stage times from the review API and
prints throughput, time per file, how long files waited, API latency and every failure with its
plain-language reason.

With --watch, run on the server itself, it also samples the resident memory of the API, the worker
(with the child running the current file and veraPDF's Java) and Redis from /proc.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

DONE = {"in_review", "ready", "failed", "not_released", "deleted"}


def call(
    method: str, url: str, body: bytes | None = None, headers: dict[str, str] | None = None
) -> tuple[int, bytes, float]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=300) as res:  # noqa: S310 (our own URL)
            return res.status, bytes(res.read()), time.perf_counter() - t0
    except urllib.error.HTTPError as exc:
        return exc.code, bytes(exc.read()), time.perf_counter() - t0


def token_of(link: str) -> str:
    return link.split("#access=", 1)[1] if "#access=" in link else link


def pct(xs: list[float], p: float) -> float:
    if not xs:
        return 0.0
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


class Client(threading.Thread):
    def __init__(self, api: str, token: str, files: list[Path], latencies: list[float]) -> None:
        super().__init__(daemon=True)
        self.api, self.files, self.latencies = api.rstrip("/"), files, latencies
        self.h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        self.sent: dict[str, dict[str, object]] = {}
        self.errors: list[str] = []
        self.batch = ""

    def j(self, method: str, path: str, data: object | None = None) -> tuple[int, object]:
        body = json.dumps(data).encode() if data is not None else None
        code, raw, dt = call(method, self.api + path, body, self.h)
        self.latencies.append(dt)
        try:
            return code, json.loads(raw)
        except ValueError:
            return code, raw.decode("utf-8", "replace")

    def run(self) -> None:
        code, b = self.j("POST", "/v1/client/batches")
        if code != 201 or not isinstance(b, dict):
            self.errors.append(f"batch: {code} {b}")
            return
        self.batch = str(b["id"])
        for path in self.files:
            data = path.read_bytes()
            code, slot = self.j(
                "POST",
                f"/v1/client/batches/{self.batch}/uploads",
                {"file_name": path.name, "size_bytes": len(data)},
            )
            if code != 200 or not isinstance(slot, dict):
                self.errors.append(f"{path.name}: slot {code} {slot}")
                continue
            u = urlsplit(str(slot["upload_url"]))
            t0 = time.time()
            code, raw, _ = call(
                "PUT", f"{self.api}{u.path}?{u.query}", data, {"Content-Type": "application/pdf"}
            )
            if code != 204:
                self.errors.append(f"{path.name}: upload {code} {raw[:200]!r}")
                continue
            code, res = self.j(
                "POST",
                f"/v1/client/batches/{self.batch}/files",
                {"upload_key": slot["upload_key"], "file_name": path.name},
            )
            if code != 201 or not isinstance(res, dict):
                self.errors.append(f"{path.name}: register {code} {res}")
                continue
            for f in res["files"]:
                self.sent[str(f["id"])] = {"name": path.name, "sent": t0, "bytes": len(data)}

    def poll(self) -> bool:
        """One status call, as the upload page makes it. True when every file has left the line."""
        if not self.batch:
            return True
        code, b = self.j("GET", f"/v1/client/batches/{self.batch}")
        if code != 200 or not isinstance(b, dict):
            self.errors.append(f"status {code}")
            return False
        now = time.time()
        for f in b["files"]:
            rec = self.sent.setdefault(str(f["id"]), {"name": f["name"], "sent": now})
            if f["status"] == "fixing" and "started" not in rec:
                rec["started"] = now
            if f["status"] in DONE and "ended" not in rec:
                rec["ended"] = now
                rec["status"] = f["status"]
                rec["status_text"] = f["status_text"]
                rec["pages"] = f.get("pages")
        return all("ended" in r for r in self.sent.values())


def watch_memory(stop: threading.Event, out: dict[str, list[int]]) -> None:
    """Resident MB of the API, the worker tree (worker, its job child, Java) and Redis."""
    page = os.sysconf("SC_PAGE_SIZE")
    groups = {"api": ("uvicorn",), "worker": ("rq worker", "a11y_engine.sandbox", "verapdf", "java"),
              "redis": ("redis-server",)}  # fmt: skip
    while not stop.is_set():
        totals = dict.fromkeys(groups, 0)
        for pid in (p for p in os.listdir("/proc") if p.isdigit()):
            try:
                cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode()
                rss = int(Path(f"/proc/{pid}/statm").read_text().split()[1]) * page
            except (OSError, ValueError, IndexError):
                continue
            for g, needles in groups.items():
                if any(n in cmd for n in needles):
                    totals[g] += rss
                    break
        for g, v in totals.items():
            out.setdefault(g, []).append(v // (1024 * 1024))
        stop.wait(0.5)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--api", required=True)
    ap.add_argument("--access-link", action="append", required=True)
    ap.add_argument("--reviewer-token", required=True)
    ap.add_argument("--out")
    ap.add_argument("--watch", action="store_true", help="sample memory from /proc (on the server)")
    ap.add_argument("--max-minutes", type=float, default=180)
    ap.add_argument("files", nargs="+")
    a = ap.parse_args()
    files = [Path(f) for f in a.files]
    links = a.access_link
    shares = [files[i :: len(links)] for i in range(len(links))]
    latencies: list[float] = []
    clients = [Client(a.api, token_of(link), share, latencies) for link, share in zip(links, shares)]
    health: list[float] = []
    stop = threading.Event()
    mem: dict[str, list[int]] = {}
    if a.watch:
        threading.Thread(target=watch_memory, args=(stop, mem), daemon=True).start()

    def visitor() -> None:
        while not stop.is_set():
            code, _, dt = call("GET", a.api.rstrip("/") + "/healthz")
            health.append(dt if code == 200 else float("inf"))
            stop.wait(1.0)

    threading.Thread(target=visitor, daemon=True).start()
    t0 = time.time()
    for c in clients:
        c.start()
    for c in clients:
        c.join()
    sent_s = time.time() - t0
    print(f"sent {sum(len(c.sent) for c in clients)} file(s) in {sent_s:.1f} s", flush=True)
    while time.time() - t0 < a.max_minutes * 60:
        done = [c.poll() for c in clients]
        left = sum(1 for c in clients for r in c.sent.values() if "ended" not in r)
        print(f"\r{left} file(s) still in line or being fixed   ", end="", flush=True)
        if all(done):
            break
        time.sleep(2)
    print()
    stop.set()
    wall = time.time() - t0

    rows = []
    h = {"X-Reviewer-Token": a.reviewer_token}
    for c in clients:
        for jid, r in c.sent.items():
            code, raw, _ = call("GET", f"{a.api.rstrip('/')}/v1/review/jobs/{jid}", None, h)
            stages = json.loads(raw)["stages"] if code == 200 else []
            rows.append(
                {
                    **{k: v for k, v in r.items() if k not in ("sent", "started", "ended")},
                    "id": jid,
                    "waited_s": round(float(r.get("started", r.get("ended", 0))) - float(r["sent"]), 1)  # type: ignore[arg-type]
                    if "ended" in r
                    else None,
                    "engine_s": round(sum(float(s["seconds"]) for s in stages), 1),
                    "stages": {s["stage"]: s["seconds"] for s in stages},
                }
            )
    finished = [r for r in rows if r.get("status")]
    ok = [r for r in finished if r["status"] in ("in_review", "ready")]
    failed = [r for r in finished if r["status"] == "failed"]
    eng = [float(r["engine_s"]) for r in ok]
    pages = sum(int(r.get("pages") or 0) for r in ok)
    summary = {
        "clients": len(clients),
        "files": len(rows),
        "finished": len(finished),
        "fixed": len(ok),
        "failed": len(failed),
        "unfinished": len(rows) - len(finished),
        "wall_s": round(wall, 1),
        "files_per_hour": round(len(finished) / wall * 3600, 1) if wall else 0,
        "fixed_pages": pages,
        "pages_per_hour": round(pages / wall * 3600, 1) if wall else 0,
        "engine_s_per_fixed_file": {
            "median": round(statistics.median(eng), 1) if eng else None,
            "p95": round(pct(eng, 95), 1),
            "max": round(max(eng), 1) if eng else None,
        },
        "api_ms": {
            "calls": len(latencies),
            "p50": round(pct(latencies, 50) * 1000),
            "p95": round(pct(latencies, 95) * 1000),
            "max": round(max(latencies) * 1000) if latencies else None,
        },
        "healthz_ms": {
            "calls": len(health),
            "p50": round(pct(health, 50) * 1000),
            "p95": round(pct(health, 95) * 1000),
            "failed": sum(1 for x in health if x == float("inf")),
        },
        "peak_mb": {g: max(v) for g, v in mem.items() if v},
        "errors": [e for c in clients for e in c.errors],
        "failures": [{"name": r["name"], "said": r.get("status_text")} for r in failed],
    }
    print(json.dumps(summary, indent=1))
    if a.out:
        Path(a.out).write_text(json.dumps({"summary": summary, "files": rows}, indent=1))
    return 0 if not summary["errors"] and not summary["unfinished"] else 1


if __name__ == "__main__":
    sys.exit(main())
