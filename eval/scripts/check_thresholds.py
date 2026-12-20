"""Fail (exit 1) when evaluation results drop below the targets in docs/architecture.md."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--small", action="store_true")
    sfx = "-small" if ap.parse_args().small else ""
    agreement = json.loads((ROOT / f"eval/results/agreement{sfx}.json").read_text())["summary"]
    fixes = json.loads((ROOT / f"eval/results/settings_fixes{sfx}.json").read_text())
    problems = []
    if agreement["agreement"] < 0.90:
        problems.append(f"checker/veraPDF agreement {agreement['agreement']:.1%} is below 90%")
    if fixes["content_unchanged"] != fixes["files_fixed"]:
        problems.append("a settings fix changed page content or text")
    if fixes["regressions"]:
        problems.append(f"settings fixes made new rules fail in {len(fixes['regressions'])} file(s)")
    for p in problems:
        print("FAIL:", p)
    if not problems:
        print(f"OK: agreement {agreement['agreement']:.1%}, {fixes['files_fixed']} files fixed with no regressions")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
