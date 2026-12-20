"""veraPDF agreement on the wide test set's files that needed the backup reader.

Runs veraPDF (PDF/UA-1) on every file in eval/results/corpus.json that pdf-lib could not read
alone (read by pdf.js, or by pdf-lib with strings from pdf.js) and compares, using the same
check-to-rule mapping as agreement.py. Writes eval/results/corpus-agreement.json.
Usage: python3 eval/scripts/corpus_agreement.py --verapdf eval/.cache/verapdf/verapdf
"""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
from pathlib import Path

from agreement import MAPPING

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "eval/datasets/corpus"


def verapdf(cmd: str, paths: list[Path]) -> dict[str, set[str] | None]:
    proc = subprocess.run([*shlex.split(cmd), "-f", "ua1", "--format", "json", *map(str, paths)],
                          capture_output=True, timeout=60 * len(paths) + 60, check=False)
    out = proc.stdout.decode("utf-8", "replace")
    raw = json.loads(out[out.find("{"):])
    res: dict[str, set[str] | None] = {}
    for job in raw["report"]["jobs"]:
        name = str(Path(job.get("itemDetails", {}).get("name", "")).resolve())
        vr = job.get("validationResult")
        if not vr or job.get("taskException"):
            res[name] = None
            continue
        vr = vr[0] if isinstance(vr, list) else vr
        res[name] = {f"{r['clause']}-{r['testNumber']}" for r in vr["details"].get("ruleSummaries", [])
                     if r.get("status", "failed") == "failed"}
    return res


def compare(files: list[dict], vera: dict[str, set[str] | None], key: str) -> dict:
    n = agree = 0
    per: dict[str, list[int]] = {}
    for f in files:
        v = vera.get(str((DATA / f["path"]).resolve()))
        checks = f.get(key) or {}
        if v is None or not checks:
            continue
        for check, (rules, tagged_only) in MAPPING.items():
            ours = checks.get(check)
            if ours not in ("pass", "warn", "fail"):
                continue
            if tagged_only and checks.get("tagged") != "pass":
                continue
            ok = (ours != "pass") == any(r in v for r in rules)
            n += 1
            agree += ok
            per.setdefault(check, [0, 0])
            per[check][0] += ok
            per[check][1] += 1
    return {"pairs": n, "agreement": round(agree / n, 4) if n else None,
            "by_check": {k: {"pairs": b, "agreement": round(a / b, 4)} for k, (a, b) in per.items()}}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verapdf", required=True)
    args = ap.parse_args()
    after = json.loads((ROOT / "eval/results/corpus.json").read_text())["files"]
    before = {f["id"]: f for f in json.loads((ROOT / "eval/results/corpus-before.json").read_text())["files"]}
    files = [f for f in after if f.get("reader") in ("pdf.js", "pdf-lib+pdf.js")]
    vera: dict[str, set[str] | None] = {}
    for i in range(0, len(files), 25):
        vera.update(verapdf(args.verapdf, [DATA / f["path"] for f in files[i:i + 25]]))
    out = {
        "files": len(files),
        "verapdf_validated": sum(1 for f in files if vera.get(str((DATA / f["path"]).resolve())) is not None),
        "before": compare([{**f, "checks": before[f["id"]].get("checks")} for f in files], vera, "checks"),
        "after": compare(files, vera, "checks"),
    }
    (ROOT / "eval/results/corpus-agreement.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({k: (v if not isinstance(v, dict) else {kk: vv for kk, vv in v.items() if kk != "by_check"})
                      for k, v in out.items()}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
