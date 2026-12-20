"""Evaluate the structure engine against veraPDF, per document set.

For every untagged file it runs the engine without Claude (intake, baseline, layout, structure,
settings, validate) and records:
- whether the file could be tagged, and why not;
- veraPDF PDF/UA-1 failed rules before and after, and whether the output is clean;
- the zero-change evidence: pages whose drawing operators or rendered pixels differ;
- time per page;
- on the synthetic set, whose structure is known: heading detection F1, heading level
  accuracy, and reading order (Kendall tau against the source order).

Gate (blueprint phase 2b): 80% clean veraPDF rate on simple born-digital files, zero visual
change. "Simple born-digital" here means: untagged, no form fields, text on every page, and
every font embedded (the engine never embeds fonts, because that could change the look).
Scans now get an OCR text layer and are tagged too; they are counted per set but kept out
of the gate, and measured on their own by ocr_eval.py.
Numbers are reported per set, never as one blended score.

    engine/.venv/bin/python eval/scripts/structure_eval.py --verapdf eval/.cache/verapdf/verapdf
    engine/.venv/bin/python eval/scripts/structure_eval.py --small ...   # CI subset
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import statistics
import sys
import tempfile
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pikepdf

sys.path.insert(0, str(Path(__file__).parent))
from fontrow import font_row  # noqa: E402
from dataset import ROOT, abs_path, list_files  # noqa: E402

SYNTH = ROOT / "eval" / "datasets" / "synthetic"
FONT_EMBED_RULE = "7.21.4.1-1"


def _files(small: bool) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    include = ("samples",) if small else ("benchmark", "samples", "real-world")
    for f in list_files(include):
        out.append({"id": f.id, "path": str(abs_path(f)), "set": _set_name(f.source, f.criterion),
                    "split": f.split})
    labels = json.loads((SYNTH / "labels.json").read_text()) if SYNTH.is_dir() else {}
    names = sorted(labels)[:6] if small else sorted(labels)
    for name in names:
        out.append({"id": name, "path": str(SYNTH / name), "set": "synthetic (Word-style)",
                    "split": "test" if int(name[:2]) % 5 == 0 else "dev"})
    return out


def _set_name(source: str, criterion: str) -> str:
    if source == "benchmark":
        return f"benchmark: {criterion}"
    return {"samples": "prototype samples", "real-world": "real-world public"}.get(source, source)


def _norm(t: str) -> str:
    return re.sub(r"\W+", " ", t.lower()).strip()


def _structure_scores(plan: object, label: dict) -> dict[str, float]:
    """Heading F1, level accuracy and reading-order tau against the source document."""
    from a11y_engine.structure.order import kendall_tau

    blocks = []
    for page in plan.pages:  # type: ignore[attr-defined]
        by = {b.id: b for b in page.blocks}
        blocks.extend(by[i] for i in page.order)
    found = {_norm(b.text): b.level for b in blocks if b.role == "heading"}
    truth = {_norm(t): lvl for t, lvl in label["headings"]}
    hit = [t for t in truth if t in found]
    precision = len(hit) / len(found) if found else 0.0
    recall = len(hit) / len(truth) if truth else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    levels = sum(1 for t in hit if found[t] == truth[t]) / len(hit) if hit else 0.0
    # reading order: position of each labelled item's block in the engine order
    texts = [_norm(b.text) for b in blocks]
    positions: list[int] = []
    for item in label["order"]:
        key = _norm(item)[:40]
        pos = next((i for i, t in enumerate(texts) if key and key in t), None)
        if pos is not None and pos not in positions:
            positions.append(pos)
    tau = kendall_tau([str(p) for p in positions], [str(p) for p in sorted(positions)])
    return {"heading_f1": round(f1, 3), "heading_level_acc": round(levels, 3),
            "order_tau": round(tau, 3), "order_items_found": len(positions),
            "order_items": len(label["order"])}


def evaluate(item: dict[str, str], verapdf: str) -> dict[str, object]:
    from a11y_engine.config import Settings
    from a11y_engine.pipeline import JobContext, run_pipeline
    from a11y_engine.pipeline.stages import (
        BaselineStage,
        DeliverStage,
        IntakeStage,
        JudgmentStage,
        LayoutStage,
        SettingsStage,
        StructureStage,
        TextLayerStage,
        ValidateStage,
    )

    src = Path(item["path"])
    row: dict[str, object] = {"id": item["id"], "set": item["set"], "split": item["split"],
                              "path": str(src.relative_to(ROOT)) if src.is_relative_to(ROOT) else
                              str(src)}
    try:
        with pikepdf.open(src) as pdf:
            row["pages"] = len(pdf.pages)
            if "/StructTreeRoot" in pdf.Root:
                row["status"] = "already tagged"
                return row
    except Exception:  # password-protected or damaged: intake refuses these too
        row["status"] = "could not open"
        return row
    work = Path(tempfile.mkdtemp(prefix="seval-"))
    try:
        settings = Settings(verapdf_cmd=verapdf, claude_enabled=False, data_dir=work)
        ctx = JobContext("eval", src.name, src, work, settings)
        stages = [IntakeStage(), BaselineStage(), TextLayerStage(), LayoutStage(), JudgmentStage(),
                  StructureStage(), SettingsStage(), ValidateStage(), DeliverStage()]
        t0 = time.perf_counter()
        results = {r.stage: r for r in run_pipeline(ctx, stages=stages)}
        row["seconds"] = round(time.perf_counter() - t0, 2)
        engine_s = sum(results[k].seconds for k in ("layout", "structure", "settings")
                       if k in results)
        row["engine_seconds_per_page"] = round(engine_s / max(int(row.get("pages", 1)), 1), 3)
        base = results.get("baseline")
        if base is None or base.status.value != "done":
            row["status"] = "baseline failed"
            return row
        before = sorted(r["rule_id"] for r in base.data["failed"])
        row["failed_before"] = before
        row["fonts_embedded"] = FONT_EMBED_RULE not in before
        ocr = ctx.facts.get("ocr")
        if ocr is not None and ocr.scanned:
            # scans are measured by ocr_eval.py; here they are counted, outside the gate
            row["scanned_pages"] = len(ocr.scanned)
        layout = results["layout"]
        if layout.status.value != "done":
            row["status"] = "not tagged: " + layout.summary
            return row
        if layout.data.get("route") in ("repair", "rebuild") and "plan" not in ctx.facts:
            # tag marks without a structure tree: the repair route, measured by retag_eval.py
            row["status"] = "not tagged: repair route: " + layout.summary
            return row
        v = results.get("validate")
        if v is None or v.status.value != "done":
            row["status"] = "validate failed: " + (v.summary if v else "?")
            if v is not None:
                integ = v.data.get("integrity", {})
                row["pages_changed"] = integ.get("pages_with_changed_content", [])
                row["pages_rendering_differently"] = integ.get("pages_rendering_differently", [])
            row.update(font_row(results))
            return row
        after = v.data["after"]
        row["status"] = "tagged"
        row["failed_after"] = sorted(r["rule_id"] for r in after["failed"])
        row["clean"] = after["failed_rules"] == 0
        integ = v.data["integrity"]
        row["pages_changed"] = integ["pages_with_changed_content"]
        row["pages_rendering_differently"] = integ["pages_rendering_differently"]
        row["text"] = "identical" if integ["text_identical"] else "improved by font maps"
        row.update(font_row(results))
        row["seconds_per_page"] = round(float(row["seconds"]) / max(int(row["pages"]), 1), 3)
        plan = ctx.facts["plan"]
        row["counts"] = plan.counts()
        row["pages_flagged"] = sum(1 for p in plan.pages if p.flags)
        if item["set"].startswith("synthetic"):
            labels = json.loads((SYNTH / "labels.json").read_text())
            row["structure"] = _structure_scores(plan, labels[item["id"]])
        return row
    except Exception as exc:  # report, never hide
        row["status"] = f"error: {type(exc).__name__}"
        return row
    finally:
        shutil.rmtree(work, ignore_errors=True)


def summarise(rows: list[dict[str, object]]) -> dict[str, object]:
    by_set: dict[str, list[dict[str, object]]] = defaultdict(list)
    for r in rows:
        by_set[str(r["set"])].append(r)
    sets = {}
    for name, rs in sorted(by_set.items()):
        untagged = [r for r in rs if r.get("status") != "already tagged"]
        tagged = [r for r in untagged if r.get("status") == "tagged"]
        gate = [r for r in tagged if r.get("fonts_embedded") and not r.get("scanned_pages")]
        s = {
            "files": len(rs),
            "already_tagged": len(rs) - len(untagged),
            "untagged": len(untagged),
            "tagged_by_engine": len(tagged),
            "scans_tagged": sum(1 for r in tagged if r.get("scanned_pages")),
            "clean_after": sum(1 for r in tagged if r.get("clean")),
            "gate_files": len(gate),
            "gate_clean": sum(1 for r in gate if r.get("clean")),
            "pages_changed": sum(len(r.get("pages_changed", [])) for r in untagged),
            "pages_rendering_differently": sum(
                len(r.get("pages_rendering_differently", [])) for r in untagged),
            "not_tagged_reasons": dict(Counter(str(r["status"]) for r in untagged
                                               if r.get("status") != "tagged")),
        }
        if tagged:
            s["seconds_per_page_median"] = statistics.median(
                float(r["seconds_per_page"]) for r in tagged)
            s["engine_seconds_per_page_median"] = statistics.median(
                float(r["engine_seconds_per_page"]) for r in tagged)
        scores = [r["structure"] for r in tagged if "structure" in r]
        if scores:
            for k in ("heading_f1", "heading_level_acc", "order_tau"):
                s[k] = round(statistics.mean(float(x[k]) for x in scores), 3)  # type: ignore[index]
        sets[name] = s
    tagged_all = [r for r in rows if r.get("status") == "tagged"]
    gate_all = [r for r in tagged_all if r.get("fonts_embedded") and not r.get("scanned_pages")]
    remaining = Counter(rule for r in tagged_all for rule in r.get("failed_after", []))
    before_counts = [len(r.get("failed_before", [])) for r in tagged_all]
    after_counts = [len(r.get("failed_after", [])) for r in tagged_all]
    return {
        "sets": sets,
        "gate": {
            "files": len(gate_all),
            "clean": sum(1 for r in gate_all if r.get("clean")),
            "rate": round(sum(1 for r in gate_all if r.get("clean")) / len(gate_all), 4)
            if gate_all else None,
            "test_split_files": sum(1 for r in gate_all if r["split"] == "test"),
            "test_split_clean": sum(1 for r in gate_all if r["split"] == "test" and r.get("clean")),
        },
        "figures_waiting_for_reviewer_alt_text": sum(
            int(r.get("counts", {}).get("figure", 0)) for r in tagged_all  # type: ignore[union-attr]
        ),
        "visual_changes": sum(len(r.get("pages_rendering_differently", [])) +
                              len(r.get("pages_changed", [])) for r in rows),
        "median_failed_rules_before": statistics.median(before_counts) if before_counts else None,
        "median_failed_rules_after": statistics.median(after_counts) if after_counts else None,
        "rules_still_failing": dict(remaining.most_common()),
    }


def markdown(summary: dict) -> str:
    lines = ["| Set | Untagged | Tagged by engine | Clean in veraPDF | Gate set (fonts embedded) | "
             "Pages that changed |", "|---|---|---|---|---|---|"]
    for name, s in summary["sets"].items():
        if not s["untagged"]:
            continue
        gate = f"{s['gate_clean']} / {s['gate_files']}" if s["gate_files"] else "none"
        lines.append(f"| {name} | {s['untagged']} | {s['tagged_by_engine']} | "
                     f"{s['clean_after']} / {s['tagged_by_engine']} | {gate} | "
                     f"{s['pages_changed'] + s['pages_rendering_differently']} |")
    g = summary["gate"]
    lines.append("")
    lines.append(f"Gate: {g['clean']} of {g['files']} simple born-digital files clean "
                 f"({(g['rate'] or 0) * 100:.1f}%, target 80%); pages with any visual change: "
                 f"{summary['visual_changes']} (target 0).")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verapdf", required=True)
    ap.add_argument("--small", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--redo", nargs="*", default=None,
                    help="run only these file ids again and update the stored results")
    args = ap.parse_args()
    verapdf = str(Path(args.verapdf).resolve()) if Path(args.verapdf).exists() else args.verapdf
    if args.redo is not None:
        out = Path(args.out) if args.out else ROOT / "eval" / "results" / (
            "structure-small.json" if args.small else "structure.json")
        data = json.loads(out.read_text())
        by_id = {it["id"]: it for it in _files(args.small)}
        for i, row in enumerate(data["files"]):
            if row["id"] in set(args.redo) and row["id"] in by_id:
                data["files"][i] = evaluate(by_id[row["id"]], verapdf)
        data["summary"] = summarise(data["files"])
        out.write_text(json.dumps(data, indent=1))
        print(markdown(data["summary"]))
        return 0
    items = _files(args.small)
    t0 = time.perf_counter()
    with ProcessPoolExecutor(args.workers) as ex:
        rows = list(ex.map(evaluate, items, [verapdf] * len(items)))
    summary = summarise(rows)
    out = Path(args.out) if args.out else ROOT / "eval" / "results" / (
        "structure-small.json" if args.small else "structure.json")
    out.write_text(json.dumps({
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "engine": "layout from PDF text, no Claude (alt text left to the reviewer)",
        "seconds": round(time.perf_counter() - t0, 1),
        "summary": summary,
        "files": rows,
    }, indent=1))
    print(markdown(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
