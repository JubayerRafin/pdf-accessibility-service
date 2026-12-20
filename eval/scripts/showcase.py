"""Measure the showcase PDFs before and after the fix engine and write docs/showcase/results.json.

For every file in docs/showcase/before it:
  1. runs the engine pipeline and saves the output to docs/showcase/after, with the structure plan
     of an untagged file (.plan.json) or the repair report of an already-tagged one (.repair.json),
  2. runs veraPDF (PDF/UA-1) on both versions,
  3. runs the browser checker (same code, in Node) on both versions,
  4. renders every page of both versions and counts pixels that differ, so a fix that moves or hides
     content shows up.

Usage (from the repository root, after `make install` and `make verapdf`):
    engine/.venv/bin/python eval/scripts/showcase.py --verapdf eval/.cache/verapdf/verapdf
Needs pdftoppm (poppler-utils) on PATH for the page comparison.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[2]
SHOW = ROOT / "docs" / "showcase"
BEFORE = SHOW / "before"
AFTER = SHOW / "after"


def verapdf(cmd: str, files: list[Path]) -> dict[str, dict]:
    args = [*shlex.split(cmd), "-f", "ua1", "--format", "json", *map(str, files)]
    out = subprocess.run(args, capture_output=True, timeout=600, check=False).stdout.decode(
        "utf-8", "replace"
    )
    raw = json.loads(out[out.find("{") :])
    res: dict[str, dict] = {}
    for job in raw["report"]["jobs"]:
        name = Path(job["itemDetails"]["name"]).name
        vr = job["validationResult"]
        vr = vr[0] if isinstance(vr, list) else vr
        failed = sorted(
            f"{r['clause']}-{r['testNumber']}"
            for r in vr["details"]["ruleSummaries"]
            if r.get("status", "failed") == "failed"
        )
        res[name] = {
            "passed_rules": vr["details"]["passedRules"],
            "failed_rules": vr["details"]["failedRules"],
            "failed": failed,
        }
    return res


def checker(files: list[Path]) -> dict[str, dict]:
    args = [
        "pnpm",
        "--silent",
        "--filter",
        "web",
        "exec",
        "tsx",
        "scripts/check-files.ts",
        *map(str, files),
    ]
    out = subprocess.run(
        args, cwd=ROOT, capture_output=True, timeout=600, check=True
    ).stdout.decode()
    res: dict[str, dict] = {}
    for r in json.loads(out[out.find("[") :]):
        checks = r.get("checks", {})
        res[r["file"]] = {
            "score": r.get("score"),
            "grade": r.get("grade"),
            "fail": sorted(k for k, v in checks.items() if v == "fail"),
            "warn": sorted(k for k, v in checks.items() if v == "warn"),
            "unknown": sorted(k for k, v in checks.items() if v == "unknown"),
        }
    return res


def engine(src: Path, dst: Path, verapdf_cmd: str) -> list[dict]:
    env = {**os.environ, "A11Y_VERAPDF_CMD": verapdf_cmd}
    exe = ROOT / "engine" / ".venv" / "bin" / "a11y-engine"
    out = subprocess.run(
        [
            str(exe),
            "run",
            str(src),
            "--out",
            str(dst),
            "--plan-out",
            str(dst.with_suffix(".plan.json")),
        ],
        capture_output=True,
        env=env,
        timeout=900,
        check=False,
    ).stdout.decode()
    stages: list[dict] = json.loads(out)
    plan = dst.with_suffix(".plan.json")
    if plan.exists() and '"route"' in plan.read_text()[:200]:
        # a file that already had tags: this is the repair report, not a structure plan
        plan.replace(dst.with_suffix(".repair.json"))
    return stages


def render(pdf: Path, folder: Path) -> list[Path]:
    args = ["pdftoppm", "-r", "72", "-png", str(pdf), str(folder / "p")]
    subprocess.run(args, check=True)  # pdftoppm comes from poppler-utils on PATH
    return sorted(folder.glob("p*.png"))


def page_diff(a: Path, b: Path) -> list[float]:
    """Share of pixels that differ on each page, 0.0 means the page looks the same."""
    with tempfile.TemporaryDirectory() as ta, tempfile.TemporaryDirectory() as tb:
        pa, pb = render(a, Path(ta)), render(b, Path(tb))
        if len(pa) != len(pb):
            return [1.0] * max(len(pa), len(pb))
        shares = []
        for x, y in zip(pa, pb, strict=True):
            ia, ib = Image.open(x).convert("RGB"), Image.open(y).convert("RGB")
            if ia.size != ib.size:
                shares.append(1.0)
                continue
            diff = ImageChops.difference(ia, ib).convert("L").point(lambda v: 255 if v > 8 else 0)
            hist = diff.histogram()
            shares.append(round(hist[255] / (ia.size[0] * ia.size[1]), 6))
        return shares


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--verapdf", required=True, help='veraPDF command, e.g. "eval/.cache/verapdf/verapdf"'
    )
    args = ap.parse_args()
    cmd = args.verapdf if os.path.isabs(args.verapdf) else str(ROOT / args.verapdf)

    sources = {s["file"]: s for s in json.loads((SHOW / "sources.json").read_text())["files"]}
    before = sorted(BEFORE.glob("*.pdf"))
    AFTER.mkdir(exist_ok=True)

    stages = {}
    for f in before:
        print(f"engine: {f.name}", file=sys.stderr)
        stages[f.name] = engine(f, AFTER / f.name, cmd)
    after = [AFTER / f.name for f in before if (AFTER / f.name).exists()]

    vb, va = verapdf(cmd, before), verapdf(cmd, after)
    cb, ca = checker(before), checker(after)

    files = []
    for f in before:
        n = f.name
        st = {s["stage"]: s for s in stages[n]}
        settings = st.get("settings", {}).get("data", {}).get("changes", [])
        integrity = st.get("validate", {}).get("data", {}).get("integrity", {})
        files.append(
            {
                "file": n,
                "source": sources.get(n, {}),
                "stages": {k: s["status"] for k, s in st.items()},
                "settings_changes": settings,
                "integrity": integrity,
                "page_pixels_changed": page_diff(f, AFTER / n) if n in va else None,
                "verapdf": {"before": vb.get(n), "after": va.get(n)},
                "checker": {"before": cb.get(n), "after": ca.get(n)},
            }
        )

    result = {"generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "files": files}
    (SHOW / "results.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")

    print("| File | Checker before | after | veraPDF rules failed before | after | Pages changed |")
    print("|---|---:|---:|---:|---:|---|")
    for r in files:
        px = r["page_pixels_changed"] or []
        print(
            f"| {r['file']} | {r['checker']['before']['score']} | {r['checker']['after']['score']} "
            f"| {r['verapdf']['before']['failed_rules']} | {r['verapdf']['after']['failed_rules']} "
            f"| {'none' if px and max(px) == 0 else px} |"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
