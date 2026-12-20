"""Evaluate the font step (engine pdf/embed_fonts.py): before and after, from the engine runs.

Reads the results of retag_eval.py (files that already have tags) and structure_eval.py
(untagged files), compares them with the results from before the font step
(eval/results/fonts-before.json) and writes eval/results/fonts.json:
- veraPDF rule 7.21.4.1-1 (fonts not embedded) and the other font rules (7.21.*), before and
  after, and how many files are now clean;
- what was embedded, what was left alone and why, what was put back after the letter check;
- pages that look different (must be 0), pages where only letter outlines changed, letters
  checked;
- time: the settings step (font fixes, embedding and the letter check) per file.

    python3 eval/scripts/font_eval.py
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "eval" / "results"
RULE = "7.21.4.1-1"


def _reason_kind(reason: str) -> str:
    """Group the engine's reasons into a few kinds for the table."""
    if "no free font" in reason:
        return "no same-width free font known (rare or symbol font)"
    if " wide in the file" in reason:
        return "a letter's width differs from the free font"
    if "has no '" in reason:
        return "a letter is missing from the free font"
    if "composite" in reason:
        return "composite font (letters addressed by number)"
    if "symbol font" in reason or "Type3" in reason:
        return "symbol or Type 3 font"
    if "looked different" in reason or "page " in reason or "check" in reason:
        return "put back: the page looked different"
    return reason


def _part(name: str, before: dict[str, dict], rows: list[dict]) -> dict[str, object]:
    done = [r for r in rows if r.get("failed_after") is not None]
    had = [r for r in done if RULE in (before.get(r["id"], {}).get("failed_after") or [])]
    still = [r for r in had if RULE in r["failed_after"]]
    # Font rules failing after that failed neither in the file as it came in, nor after the
    # engine before the font step, nor were exposed by tagging (veraPDF checks fonts only for
    # content in the tree).
    other_font_rules_new = Counter(
        x
        for r in done
        for x in r["failed_after"]
        if x.startswith("7.21.")
        and x not in (before.get(r["id"], {}).get("failed_after") or [])
        and x not in r.get("failed_before", [])
        and x not in r.get("unmasked", [])
    )
    clean_before = sum(1 for r in done if before.get(r["id"], {}).get("clean"))
    clean_after = sum(1 for r in done if r.get("clean"))
    embedded = [x for r in rows for x in r.get("fonts_we_embedded", [])]
    left = Counter(_reason_kind(x["reason"]) for r in rows for x in r.get("fonts_left_alone", []))
    put_back = Counter(_reason_kind(x["reason"]) for r in rows for x in r.get("fonts_put_back", []))
    secs = [float(r["settings_seconds"]) for r in rows if r.get("settings_seconds") is not None]
    totals = [float(r["seconds"]) for r in rows if r.get("seconds") is not None]
    return {
        "set": name,
        "files": len(rows),
        "files_with_results": len(done),
        "fonts_not_embedded_before": len(had),
        "fonts_not_embedded_after": len(still),
        "files_now_passing_the_font_rule": len(had) - len(still),
        "now_clean_of_those": sum(1 for r in had if r.get("clean")),
        "clean_before": clean_before,
        "clean_after": clean_after,
        "new_font_rule_failures": dict(other_font_rules_new),
        "fonts_embedded": len(embedded),
        "files_with_a_font_embedded": sum(1 for r in rows if r.get("fonts_we_embedded")),
        "embedded_as": dict(Counter(x.split(" as ")[-1] for x in embedded).most_common()),
        "fonts_left_alone": dict(left.most_common()),
        "fonts_put_back": dict(put_back.most_common()),
        "letters_checked": sum(int(r.get("letters_checked", 0)) for r in rows),
        "pages_with_new_letter_outlines": sum(
            len(r.get("pages_new_letter_outlines", [])) for r in rows
        ),
        "pages_looking_different": sum(len(r.get("pages_rendering_differently", [])) for r in rows),
        "pages_with_changed_content": sum(len(r.get("pages_changed", [])) for r in rows),
        "settings_seconds_median": round(statistics.median(secs), 2) if secs else None,
        "settings_seconds_p90": round(sorted(secs)[int(0.9 * (len(secs) - 1))], 2)
        if secs
        else None,
        "settings_seconds_max": round(max(secs), 2) if secs else None,
        "file_seconds_median": round(statistics.median(totals), 2) if totals else None,
    }


def markdown(out: dict) -> str:
    lines = [
        "| Set | Fonts not embedded (files, before to after) | Clean files (before to after) | "
        "Fonts embedded | Pages looking different | Pages with new letter outlines |",
        "|---|---|---|---|---|---|",
    ]
    for p in out["parts"]:
        lines.append(
            f"| {p['set']} | {p['fonts_not_embedded_before']} to {p['fonts_not_embedded_after']} | "
            f"{p['clean_before']} to {p['clean_after']} | {p['fonts_embedded']} in "
            f"{p['files_with_a_font_embedded']} files | {p['pages_looking_different']} | "
            f"{p['pages_with_new_letter_outlines']} |"
        )
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--small", action="store_true")
    args = ap.parse_args()
    sfx = "-small" if args.small else ""
    before = json.loads((RESULTS / "fonts-before.json").read_text())
    parts = []
    for key, name in (("retag", "files that already have tags"), ("structure", "untagged files")):
        path = RESULTS / f"{key}{sfx}.json"
        if not path.exists():
            continue
        rows = json.loads(path.read_text())["files"]
        parts.append(_part(name, before[key], rows))
    out = {"parts": parts}
    (RESULTS / f"fonts{sfx}.json").write_text(json.dumps(out, indent=1))
    print(markdown(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
