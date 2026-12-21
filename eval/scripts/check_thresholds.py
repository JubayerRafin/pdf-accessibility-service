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
    structure_file = ROOT / f"eval/results/structure{sfx}.json"
    if structure_file.exists():
        st = json.loads(structure_file.read_text())["summary"]
        if st["visual_changes"]:
            problems.append(f"tagging changed {st['visual_changes']} page(s)")
        gate = st["gate"]
        if gate["files"] and gate["rate"] < 0.80:
            problems.append(f"clean veraPDF rate {gate['rate']:.1%} on simple files is below 80%")
        synth = st["sets"].get("synthetic (Word-style)", {})
        if synth.get("heading_f1", 1.0) < 0.85 or synth.get("order_tau", 1.0) < 0.90:
            problems.append("heading F1 or reading order on the synthetic set is below target")
    retag_file = ROOT / f"eval/results/retag{sfx}.json"
    if retag_file.exists():
        rt = json.loads(retag_file.read_text())["summary"]
        if rt["visual_changes"]:
            problems.append(f"repairing existing tags changed {rt['visual_changes']} page(s)")
        if rt["files_losing_structure"]:
            problems.append(f"{rt['files_losing_structure']} file(s) lost author structure")
        lost = sum(s["descriptions_lost"] for s in rt["sets"].values())
        if lost:
            problems.append(f"{lost} author description(s) lost")
        if rt["rules_new_after"]:
            problems.append(f"repair made new rules fail: {sorted(rt['rules_new_after'])}")
        if rt["clean_after"] < rt["clean_before"]:
            problems.append("fewer already-tagged files are clean after the engine than before")
    word_file = ROOT / "eval/results/word.json"
    if word_file.exists() and "labeled" in json.loads(word_file.read_text()):
        wd = json.loads(word_file.read_text())["labeled"]
        for rule, sc in wd["checks"].items():
            if (sc["precision"] or 0) < 0.95 or (sc["recall"] or 0) < 0.95:
                problems.append(f"Word check {rule} is below 95% precision or recall on the key")
        fx = wd["fixes"]
        for what in ("table", "language", "title", "headings"):
            if fx.get(f"{what}_right", 0) != fx.get(f"{what}_total", 0):
                problems.append(f"Word fixes: {what} right in fewer files than the key")
        if fx.get("table_wrongly_marked") or fx.get("labels_made_headings") or fx.get("skips_left"):
            problems.append("Word fixes marked a header row or heading that the key says is not one")
    headings_file = ROOT / "eval/results/headings.json"
    if headings_file.exists():
        hd = json.loads(headings_file.read_text())["summary"].get("all")
        if hd is None:
            problems.append("the heading evaluation ran on no file")
        else:
            if hd["pages_changed"] or hd["pages_rendering_differently"]:
                problems.append("adding headings inside author tags changed a page")
            if hd["recall_after"] < 0.90:
                problems.append(f"headings found {hd['recall_after']:.1%} of the key, below 90%")
            if hd["precision_added"] is not None and hd["precision_added"] < 0.90:
                problems.append(f"headings added {hd['precision_added']:.1%} right, below 90%")
            if hd["heading_rules_failing_after"]:
                problems.append("a heading rule (7.4) fails after adding headings")
    fonts_file = ROOT / f"eval/results/fonts{sfx}.json"
    if fonts_file.exists():
        for part in json.loads(fonts_file.read_text())["parts"]:
            if part["pages_looking_different"]:
                problems.append(f"embedding fonts changed {part['pages_looking_different']} page(s)")
            if part["new_font_rule_failures"]:
                problems.append(f"new font rule failures: {sorted(part['new_font_rule_failures'])}")
    for p in problems:
        print("FAIL:", p)
    if not problems:
        print(f"OK: agreement {agreement['agreement']:.1%}, {fixes['files_fixed']} files fixed with no regressions")
        if structure_file.exists():
            g = json.loads(structure_file.read_text())["summary"]["gate"]
            print(f"OK: structure {g['clean']}/{g['files']} simple files clean, no page changed")
        if retag_file.exists():
            rt = json.loads(retag_file.read_text())["summary"]
            print(f"OK: existing tags {rt['clean_after']}/{rt['files']} files clean "
                  f"(was {rt['clean_before']}), no page changed, no author structure lost")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
