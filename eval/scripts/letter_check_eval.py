"""Calibrate and test the letter check (engine structure/verify.py, letter_check).

The font step embeds a free font with the same widths in place of a font the file does not
carry, then renders every changed page before and after and compares each letter. This
script measures how well that comparison tells "only the outlines changed" from a real
change, on every file of the evaluation sets that has a font to embed:

- real: the engine's own swaps. Every font that fails here is put back by the engine, so
  this row counts fonts given up, and the reasons say whether the difference is real;
- deliberately wrong swaps, which the check must catch: bold for regular (and back), italic
  for upright (and back), serif for sans (and back), letters "e" and "a" missing from the
  embedded font, and "e" and "a" drawn as "c" and "o" (look-alikes, the hardest case).

A font on a page is a "group"; groups of 5 or more letters get the group tests. Files that
already have tags (the 370 of retag_eval.py) are used. No veraPDF needed.

    engine/.venv/bin/python eval/scripts/letter_check_eval.py            # all modes
    engine/.venv/bin/python eval/scripts/letter_check_eval.py real       # one mode
"""

from __future__ import annotations

import json
import re
import statistics
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pikepdf

sys.path.insert(0, str(Path(__file__).parent))
from retag_eval import _files  # noqa: E402

from a11y_engine.pdf import embed_fonts as ef  # noqa: E402
from a11y_engine.structure import verify  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
MODES = ("real", "bold", "italic", "typeface", "missing", "lookalike")
_applied: list[str] = []


def _sabotage(mode: str) -> None:
    """Make the engine embed the wrong thing, once per worker process."""
    if _applied:
        return
    _applied.append(mode)
    subs = ef.SUBSTITUTES
    if mode == "bold":
        for k, v in list(subs.items()):
            subs[k] = (v[1], v[0], v[3], v[2])
    elif mode == "italic":
        for k, v in list(subs.items()):
            subs[k] = (v[2], v[3], v[0], v[1])
    elif mode == "typeface":
        subs["sans"], subs["serif"] = subs["serif"], subs["sans"]
    elif mode == "missing":
        real_subset = ef._subset

        def without(plan: ef._Plan) -> bytes:
            plan.unicodes = {c: u for c, u in plan.unicodes.items() if u not in (101, 97)}
            return real_subset(plan)

        ef._subset = without  # type: ignore[assignment]
    elif mode == "lookalike":
        real_subset = ef._subset

        def encoding(plan: ef._Plan) -> pikepdf.Object:
            swap = {"e": "c", "a": "o"}
            diffs: list[object] = []
            for code in sorted(plan.names):
                diffs += [code, pikepdf.Name("/" + swap.get(plan.names[code], plan.names[code]))]
            return pikepdf.Dictionary(
                BaseEncoding=pikepdf.Name.WinAnsiEncoding, Differences=pikepdf.Array(diffs)
            )

        def with_lookalikes(plan: ef._Plan) -> bytes:
            plan.unicodes = dict(plan.unicodes) | {-1: ord("c"), -2: ord("o")}
            return real_subset(plan)

        ef._encoding = encoding  # type: ignore[assignment]
        ef._subset = with_lookalikes  # type: ignore[assignment]
    if mode in ("bold", "italic", "typeface"):
        ef.WIDTH_TOLERANCE = 1e9  # the width gate would refuse most of these swaps


def _run(args: tuple[str, str]) -> dict[str, object]:
    mode, path = args
    _sabotage(mode)
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "out.pdf"
        rep = ef.embed_fonts(Path(path), out)
        pages = rep.pages_changed()
        check = (
            verify.letter_check(Path(path), out, pages, rep.font_names())
            if pages
            else verify.LetterCheck([], {})
        )
    sizes = Counter((x.page, x.font) for x in check.letters)
    if mode in ("missing", "lookalike"):  # only groups that draw an "e" or an "a" can change
        sizes = Counter(
            {k: n for k, n in sizes.items() if any(x.char in "ea" for x in check.letters
                                                    if (x.page, x.font) == k)}
        )
    failed = check.failures()
    return {
        "path": path,
        "groups": [{"key": list(k), "letters": n, "failed": failed.get(k, "")}
                   for k, n in sizes.items()],
        "outside_changed": sum(1 for v in check.outside.values() if v),
        "letters": len(check.letters),
        "seconds": round(time.perf_counter() - t0, 2),
    }


def evaluate(mode: str, paths: list[str]) -> dict[str, object]:
    with ProcessPoolExecutor(4) as ex:
        rows = list(ex.map(_run, [(mode, p) for p in paths]))
    out: dict[str, object] = {"mode": mode, "files": len(rows)}
    for label, lo, hi in (("groups of 1-4 letters", 1, 4), ("groups of 5+ letters", 5, 10**9)):
        gs = [g for r in rows for g in r["groups"] if lo <= g["letters"] <= hi]  # type: ignore[union-attr]
        caught = [g for g in gs if g["failed"]]
        out[label] = {"groups": len(gs), "flagged": len(caught),
                      "share": round(len(caught) / len(gs), 3) if gs else None}
    out["reasons"] = dict(Counter(
        re.sub(r"'.'", "'x'", str(g["failed"])) for r in rows for g in r["groups"] if g["failed"]  # type: ignore[union-attr]
    ).most_common())
    out["pages_changed_outside_letters"] = sum(int(r["outside_changed"]) for r in rows)  # type: ignore[call-overload]
    if mode == "real":
        secs = [float(r["seconds"]) for r in rows]  # type: ignore[arg-type]
        out["seconds_per_file"] = {"median": round(statistics.median(secs), 2),
                                   "p90": round(sorted(secs)[int(0.9 * (len(secs) - 1))], 2),
                                   "max": round(max(secs), 2)}
        out["letters_measured"] = sum(int(r["letters"]) for r in rows)  # type: ignore[call-overload]
        out["files_with_a_group_flagged"] = sorted(
            Path(str(r["path"])).name for r in rows if any(g["failed"] for g in r["groups"])  # type: ignore[union-attr]
        )
    return out


def main() -> int:
    modes = sys.argv[1:] or list(MODES)
    paths = []
    for f in _files(False):
        with pikepdf.open(f["path"]) as pdf:
            uses = ef.font_uses(pdf)
            fonts = [pdf.get_object(o) for o, u in uses.items() if u.codes]
            if any(str(f.get("/Subtype")) != "/Type3" and not ef._is_embedded(f) for f in fonts):
                paths.append(f["path"])
    results = [evaluate(m, paths) for m in modes]
    out = ROOT / "eval" / "results" / "letter-check.json"
    if len(modes) == len(MODES):
        out.write_text(json.dumps({"thresholds": {
            k: getattr(verify, k) for k in ("LETTER_SCALE", "SHAPE_RADIUS", "SHAPE_RADIUS_TIGHT",
                                            "LETTER_INK_LIMIT", "CHAR_SHAPE_LIMIT",
                                            "GROUP_INK_LIMIT", "GROUP_SHAPE_LIMIT",
                                            "GROUP_LEAN_LIMIT", "LETTER_SAMPLES")},
            "modes": results}, indent=1))
    for r in results:
        print(json.dumps(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
