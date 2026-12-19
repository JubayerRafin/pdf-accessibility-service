"""Run veraPDF (PDF/UA-1) on every evaluation file and write eval/results/baseline.json.

Usage: python eval/scripts/verapdf_baseline.py --verapdf "<command>" [--small] [--out path]
veraPDF is called with many files per run, so the JVM starts once per batch.
"""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from dataset import ROOT, EvalFile, abs_path, list_files  # noqa: E402

SMALL_SOURCES = ("samples",)


def run_batch(cmd: str, files: list[EvalFile], timeout: int) -> dict[str, dict]:
    args = [*shlex.split(cmd), "-f", "ua1", "--format", "json", *[str(abs_path(f)) for f in files]]
    proc = subprocess.run(args, capture_output=True, timeout=timeout, check=False)
    out = proc.stdout.decode("utf-8", "replace")
    raw = json.loads(out[out.find("{") :])
    by_path = {str(abs_path(f).resolve()): f for f in files}
    results: dict[str, dict] = {}
    for job in raw["report"]["jobs"]:
        name = str(Path(job.get("itemDetails", {}).get("name", "")).resolve())
        f = by_path.get(name)
        if f is None:
            continue
        vr = job.get("validationResult")
        if not vr or job.get("taskException"):
            results[f.id] = {"error": "veraPDF could not validate the file"}
            continue
        vr = vr[0] if isinstance(vr, list) else vr
        failed = {
            f"{r['clause']}-{r['testNumber']}": {
                "failed_checks": r.get("failedChecks", 0),
                "description": r.get("description", ""),
            }
            for r in vr["details"].get("ruleSummaries", [])
            if r.get("status", "failed") == "failed"
        }
        results[f.id] = {
            "passed_all": bool(vr.get("compliant")),
            "passed_rules": vr["details"].get("passedRules", 0),
            "failed_rules": vr["details"].get("failedRules", len(failed)),
            "failed": failed,
        }
    return results


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verapdf", required=True)
    ap.add_argument("--small", action="store_true", help="prototype samples only (CI)")
    ap.add_argument("--batch", type=int, default=20)
    ap.add_argument("--out", default=str(ROOT / "eval" / "results" / "baseline.json"))
    args = ap.parse_args()

    files = list_files(SMALL_SOURCES if args.small else ("benchmark", "samples", "real-world"))
    t0 = time.time()
    results: dict[str, dict] = {}
    for i in range(0, len(files), args.batch):
        batch = files[i : i + args.batch]
        try:
            results.update(run_batch(args.verapdf, batch, timeout=60 * len(batch)))
        except Exception as exc:  # retry one by one so a bad file can't sink the batch
            print(f"batch {i} failed ({type(exc).__name__}); retrying singly", file=sys.stderr)
            for f in batch:
                try:
                    results.update(run_batch(args.verapdf, [f], timeout=120))
                except Exception:
                    results[f.id] = {"error": "veraPDF failed or timed out"}
        print(f"{min(i + args.batch, len(files))}/{len(files)}", file=sys.stderr)

    rules: dict[str, str] = {}
    for r in results.values():
        for rid, info in r.get("failed", {}).items():
            rules.setdefault(rid, info["description"])
    out = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "verapdf_profile": "PDF/UA-1",
        "dataset": "PDF-Accessibility-Benchmark@9f176e08 + prototype samples",
        "seconds": round(time.time() - t0, 1),
        "files": [
            {**f.__dict__, "verapdf": results.get(f.id, {"error": "missing"})} for f in files
        ],
        "rules_seen": dict(sorted(rules.items())),
    }
    Path(args.out).write_text(json.dumps(out, indent=1))
    ok = sum(1 for f in out["files"] if "error" not in f["verapdf"])
    print(f"validated {ok}/{len(files)} files in {out['seconds']} s -> {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
