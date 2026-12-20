"""Measure the engine's document settings fixes with veraPDF.

For every evaluation file: apply the settings fixes, check page content and text are unchanged,
run veraPDF on the output and compare with eval/results/baseline.json. Writes
eval/results/settings_fixes.json and prints a Markdown table.

Usage (from the repo root): engine/.venv/bin/python eval/scripts/settings_fix_eval.py --verapdf "<cmd>"
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from dataset import ROOT, EvalFile, abs_path  # noqa: E402
from verapdf_baseline import run_batch  # noqa: E402

from a11y_engine.pdf import integrity  # noqa: E402
from a11y_engine.pdf.intake import IntakeError, inspect  # noqa: E402
from a11y_engine.pdf.settings_fix import apply_settings_fixes  # noqa: E402

# Rule groups for each fix. A file counts for a fix when at least one rule in the group failed
# before; it is fixed when none of them fails after.
GROUPS = {
    "title (7.1-8, 7.1-9)": ["7.1-8", "7.1-9"],
    "display title (7.1-10)": ["7.1-10"],
    "language of page text (7.2-34)": ["7.2-34"],
    "language of metadata (7.2-33)": ["7.2-33"],
    "tab order (7.18.3-1)": ["7.18.3-1"],
    "marked as tagged (6.2-1)": ["6.2-1"],
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verapdf", required=True)
    ap.add_argument("--small", action="store_true")
    args = ap.parse_args()
    sfx = "-small" if args.small else ""
    base = json.loads((ROOT / f"eval/results/baseline{sfx}.json").read_text())
    files = [EvalFile(**{k: f[k] for k in EvalFile.__dataclass_fields__}) for f in base["files"]]
    before = {f["id"]: f["verapdf"] for f in base["files"]}

    tmp = Path(tempfile.mkdtemp(prefix="fixeval-"))
    outputs: list[EvalFile] = []
    per_file: dict[str, dict] = {}
    t0 = time.time()
    for f in files:
        if "error" in before[f.id]:
            continue
        src = abs_path(f)
        try:
            inspect(src, max_pages=2000, max_bytes=200 * 1024 * 1024)
        except IntakeError as exc:
            per_file[f.id] = {"skipped": exc.code}
            continue
        dst = tmp / f"{f.id}.pdf"
        try:
            rep = apply_settings_fixes(src, dst, src.name)
            check = integrity.compare(src, dst)
        except Exception as exc:
            per_file[f.id] = {"error": type(exc).__name__}
            continue
        per_file[f.id] = {
            "changes": [c.rule for c in rep.changes],
            "needs_review": [c.rule for c in rep.changes if c.needs_review],
            "content_unchanged": bool(check["ok"]),
        }
        outputs.append(EvalFile(f.id, str(dst), f.source, f.criterion, f.label, f.split))
    fix_seconds = time.time() - t0

    after: dict[str, dict] = {}
    for i in range(0, len(outputs), 20):
        after.update(run_batch(args.verapdf, outputs[i : i + 20], timeout=1200))

    rows = []
    for name, rules in GROUPS.items():
        failing_before = [fid for fid in after if any(r in before[fid]["failed"] for r in rules)]
        fixed = [fid for fid in failing_before if not any(r in after[fid].get("failed", {}) for r in rules)]
        test_before = [fid for fid in failing_before if next(f for f in files if f.id == fid).split == "test"]
        test_fixed = [fid for fid in fixed if fid in test_before]
        rows.append(
            {
                "fix": name,
                "failing_before": len(failing_before),
                "pass_after": len(fixed),
                "share": round(len(fixed) / len(failing_before), 4) if failing_before else None,
                "test_failing_before": len(test_before),
                "test_pass_after": len(test_fixed),
            }
        )
    regressions = {
        fid: sorted(set(a.get("failed", {})) - set(before[fid]["failed"]) - {"5-1", "7.2-33"})
        for fid, a in after.items()
    }
    regressions = {k: v for k, v in regressions.items() if v}
    unchanged = sum(1 for v in per_file.values() if v.get("content_unchanged"))
    out = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "dataset": base["dataset"],
        "files_fixed": len(outputs),
        "content_unchanged": unchanged,
        "seconds_for_fixes": round(fix_seconds, 1),
        "rows": rows,
        "regressions": regressions,
        "files": per_file,
    }
    (ROOT / f"eval/results/settings_fixes{sfx}.json").write_text(json.dumps(out, indent=1))
    print(f"{len(outputs)} files fixed in {fix_seconds:.1f} s; page content and text unchanged in "
          f"{unchanged}; files with a new failing rule: {len(regressions)}\n")
    print("| Fix | Failing before | Passing after | Share |")
    print("|---|---:|---:|---:|")
    for r in rows:
        if r["failing_before"]:
            print(f"| {r['fix']} | {r['failing_before']} | {r['pass_after']} | {r['share']:.1%} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
