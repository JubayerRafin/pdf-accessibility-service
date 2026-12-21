"""Repair the same tagged files with two versions of the engine and compare them.

For each tagged file (60 pages or fewer) in the given folders, runs the tag repair of the
`--before` checkout and of the `--after` checkout, then veraPDF PDF/UA-1 on each repaired
file (repair only, before settings and fonts), and the drawing and pixel checks against the
original. Records the review items, the picture items, the blank paragraphs and picture pieces
handled, and every rule that fails after one version and not the other.

    git worktree add /tmp/before origin/main
    engine/.venv/bin/python eval/scripts/repair_compare.py --before /tmp/before --after . \
        --out /tmp/compare.json DIR...
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VERAPDF = ROOT / "eval" / ".cache" / "verapdf" / "verapdf"
PYTHON = ROOT / "engine" / ".venv" / "bin" / "python"

_RUN = """
import json, sys
from pathlib import Path
from a11y_engine.structure.retag import assess, repair
from a11y_engine.structure.verify import drawing_equivalent, visual_diff
src, dst = Path(sys.argv[1]), Path(sys.argv[2])
a = assess(src)
r = {"route": a.route}
if a.route == "repair":
    p = repair(src, dst, a)
    r.update(
        items=len(p.items),
        figs=sum(1 for i in p.items if i.kind == "figure_alt"),
        changes={k: v for k, v in p.changes.items() if "blank" in k or "piece" in k},
        pages_differing=len(drawing_equivalent(src, dst)) + len(visual_diff(src, dst)),
    )
print(json.dumps(r))
"""


def failing(path: Path) -> list[str]:
    out = subprocess.run(
        [str(VERAPDF), "--flavour", "ua1", "--format", "xml", str(path)],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    ).stdout
    found = re.findall(r'clause="([^"]*)" testNumber="([^"]*)" status="failed"', out)
    return sorted({f"{a}-{b}" for a, b in found})


def run(job: tuple[Path, Path]) -> dict:
    src, code = job
    dst = Path(tempfile.mkdtemp()) / "out.pdf"
    env = dict(os.environ, PYTHONPATH=str(code / "engine" / "src"))
    res = subprocess.run(
        [str(PYTHON), "-c", _RUN, str(src), str(dst)],
        capture_output=True,
        text=True,
        env=env,
        timeout=900,
        check=False,
    )
    try:
        row = json.loads(res.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        return {"file": str(src), "code": str(code), "error": res.stderr[-300:]}
    if row["route"] == "repair":
        row["fails"] = failing(dst)
    row.update(file=str(src), code=str(code))
    return row


def main() -> int:
    import pikepdf

    ap = argparse.ArgumentParser()
    ap.add_argument("--before", required=True, type=Path)
    ap.add_argument("--after", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("dirs", nargs="+", type=Path)
    args = ap.parse_args()
    files = []
    for root in args.dirs:
        for p in sorted(root.rglob("*.pdf")):
            try:
                with pikepdf.open(p) as pdf:
                    if "/StructTreeRoot" in pdf.Root and len(pdf.pages) <= 60:
                        files.append(p)
            except pikepdf.PdfError:
                continue
    print(len(files), "tagged files", file=sys.stderr)
    jobs = [(f, c.resolve()) for f in files for c in (args.before, args.after)]
    with ProcessPoolExecutor(args.workers) as ex:
        rows = list(ex.map(run, jobs))
    args.out.write_text(json.dumps(rows, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
