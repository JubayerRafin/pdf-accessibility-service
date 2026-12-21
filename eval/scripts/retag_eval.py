"""Evaluate the engine on files that already have tags.

Runs the whole pipeline (without Claude) on every already-tagged file and records:
- veraPDF PDF/UA-1 failed rules before, and after the engine;
- the route the engine took (repair in place, rebuild, or settings only) and why;
- zero-change evidence: pages whose drawing operators, rendered pixels or text differ;
- structure kept: the author's tables, headings, lists and figure descriptions before and
  after, so a lost table or description shows up as a number, not a hunch.

Sets: the benchmark's already-tagged files (mostly InDesign, Word and LaTeX papers), and the
tagged files in the wide test set's public sources (US government documents from Word and
InDesign, and a few others). Numbers are reported per set.

    engine/.venv/bin/python eval/scripts/retag_eval.py --verapdf eval/.cache/verapdf/verapdf
    engine/.venv/bin/python eval/scripts/retag_eval.py --small ...   # CI subset
"""

from __future__ import annotations

import argparse
import json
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

CORPUS = ROOT / "eval" / "datasets" / "corpus"
CORPUS_SOURCES = ("usgpo-innovation", "py-pdf-sample-files", "pdf20examples")
SHOWCASE = ROOT / "docs" / "showcase" / "before"
# Kinds of author structure that must survive: a drop in any of these is a loss.
KEPT = ("Table", "TR", "TH", "TD", "H", "L", "LI", "Figure", "Formula", "Note", "Link", "Caption")
SMALL = ("Clerk-Initial-Unique-ID.pdf", "Excerpt-DataGovernance.pdf")


def _has_tags(path: Path) -> bool:
    """Has a structure tree, or marked content with MCIDs (tags whose tree was lost)."""
    try:
        with pikepdf.open(path) as pdf:
            if "/StructTreeRoot" in pdf.Root:
                return True
            for page in pdf.pages[:20]:
                for item in pikepdf.parse_content_stream(page, "BDC"):
                    ops = item.operands
                    if len(ops) > 1 and isinstance(ops[1], pikepdf.Dictionary) and "/MCID" in ops[1]:
                        return True
    except Exception:
        return False
    return False


def _files(small: bool) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if small:
        for name in SMALL:
            out.append({"id": name, "path": str(SHOWCASE / name), "set": "showcase", "split": "dev"})
        return out
    for f in list_files(("benchmark", "samples")):
        p = abs_path(f)
        if _has_tags(p):
            out.append({"id": f.id, "path": str(p), "set": "benchmark" if f.source == "benchmark"
                        else "prototype samples", "split": f.split})
    if CORPUS.is_dir():
        manifest = json.loads((ROOT / "eval" / "corpus" / "manifest.json").read_text())
        for f in manifest["files"]:
            if f.get("source") not in CORPUS_SOURCES:
                continue
            p = CORPUS / f["path"]
            if p.is_file() and _has_tags(p):
                split = "test" if int(f["sha256"][:8], 16) % 5 == 0 else "dev"
                out.append({"id": f["id"], "path": str(p), "set": "wide set: public documents",
                            "split": split})
    return out


def structure_census(path: Path) -> dict[str, object]:
    """Count structure elements by standard type (role map applied) and collect alt texts."""
    from a11y_engine.structure.tree import read_tree

    try:
        tree = read_tree(path)
    except Exception:
        return {"types": {}, "alts": []}
    types: Counter[str] = Counter()
    alts: list[str] = []
    for el in tree.elements:
        std = el.std
        types["H" if std in {"H1", "H2", "H3", "H4", "H5", "H6", "H"} else std] += 1
        if el.alt.strip():
            alts.append(el.alt.strip())
    return {"types": dict(types), "alts": sorted(alts)}


def evaluate(item: dict[str, str], verapdf: str) -> dict[str, object]:
    from a11y_engine.config import Settings
    from a11y_engine.pipeline import JobContext, run_pipeline
    from a11y_engine.pipeline.stages import (
        BaselineStage,
        DeliverStage,
        IntakeStage,
        JudgmentStage,
        LayoutStage,
        ReviewStage,
        SettingsStage,
        StructureStage,
        ValidateStage,
    )

    src = Path(item["path"])
    row: dict[str, object] = {"id": item["id"], "set": item["set"], "split": item["split"],
                              "path": str(src.relative_to(ROOT)) if src.is_relative_to(ROOT) else
                              str(src)}
    work = Path(tempfile.mkdtemp(prefix="reval-"))
    try:
        with pikepdf.open(src) as pdf:
            row["pages"] = len(pdf.pages)
        settings = Settings(verapdf_cmd=verapdf, claude_enabled=False, data_dir=work)
        ctx = JobContext("eval", src.name, src, work, settings)
        stages = [IntakeStage(), BaselineStage(), LayoutStage(), JudgmentStage(),
                  StructureStage(), SettingsStage(), ValidateStage(), ReviewStage(),
                  DeliverStage()]
        t0 = time.perf_counter()
        results = {r.stage: r for r in run_pipeline(ctx, stages=stages)}
        row["seconds"] = round(time.perf_counter() - t0, 2)
        intake = results.get("intake")
        if intake is None or intake.status.value != "done":
            row["status"] = "intake: " + (intake.summary if intake else "?")
            return row
        base = results.get("baseline")
        if base is None or base.status.value != "done":
            row["status"] = "baseline failed"
            return row
        row["failed_before"] = sorted(r["rule_id"] for r in base.data["failed"])
        layout = results["layout"]
        row["route"] = str(layout.data.get("route") or layout.data.get("code") or
                           ("tagged" if layout.status.value == "done" else layout.status.value))
        row["layout"] = layout.summary
        st = results.get("structure")
        row["structure"] = st.summary if st else ""
        v = results.get("validate")
        if v is None or v.status.value != "done":
            row["status"] = "validate failed: " + (v.summary if v else "?")
            if v is not None:
                integ = v.data.get("integrity", {})
                row["pages_changed"] = integ.get("pages_with_changed_content", [])
                row["pages_rendering_differently"] = integ.get("pages_rendering_differently", [])
                row["newly_failing"] = v.data.get("rules_newly_failing", [])
            row.update(font_row(results))
            return row
        after = v.data["after"]
        row["status"] = "done"
        row["failed_after"] = sorted(r["rule_id"] for r in after["failed"])
        # rules veraPDF only runs once content is in the tree (see ValidateStage)
        row["unmasked"] = sorted(v.data.get("rules_unmasked", []))
        if v.data.get("repair_undone"):
            row["repair_undone"] = v.data["repair_undone"]
        row["clean"] = after["failed_rules"] == 0
        integ = v.data["integrity"]
        row["pages_changed"] = integ["pages_with_changed_content"]
        row["pages_rendering_differently"] = integ["pages_rendering_differently"]
        row["text"] = "identical" if integ["text_identical"] else "improved by font maps"
        row.update(font_row(results))
        review = results.get("review")
        row["open_items"] = len(review.data.get("open_items", [])) if review else 0
        before_c = structure_census(src)
        after_c = structure_census(ctx.current_path)
        bt, at = before_c["types"], after_c["types"]
        # elements the repair takes out on purpose: blank paragraphs, pieces of one picture
        plan = ctx.facts.get("repair_plan")
        for k, n in (getattr(plan, "removed", None) or {}).items():
            key = "H" if k in {"H1", "H2", "H3", "H4", "H5", "H6", "H"} else k
            bt[key] = int(bt.get(key, 0)) - int(n)  # type: ignore[index,union-attr]
        lost = {k: int(bt.get(k, 0)) - int(at.get(k, 0)) for k in KEPT  # type: ignore[union-attr]
                if int(at.get(k, 0)) < int(bt.get(k, 0))}  # type: ignore[union-attr]
        row["structure_lost"] = lost
        kept_alts = set(after_c["alts"])  # type: ignore[arg-type]
        row["alts_before"] = len(before_c["alts"])  # type: ignore[arg-type]
        row["alts_lost"] = sum(1 for a in before_c["alts"] if a not in kept_alts)  # type: ignore[union-attr]
        row["tables_before"] = int(bt.get("Table", 0))  # type: ignore[union-attr]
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
        done = [r for r in rs if r.get("status") == "done"]
        fonts_ok = [r for r in done if "7.21.4.1-1" not in r.get("failed_before", [])]
        before_counts = [len(r.get("failed_before", [])) for r in done]
        after_counts = [len(r.get("failed_after", [])) for r in done]
        sets[name] = {
            "files": len(rs),
            "processed": len(done),
            "clean_before": sum(1 for r in done if not r.get("failed_before")),
            "clean_after": sum(1 for r in done if r.get("clean")),
            "fonts_embedded": len(fonts_ok),
            "fonts_embedded_clean_after": sum(1 for r in fonts_ok if r.get("clean")),
            "median_rules_failing_before": statistics.median(before_counts) if done else None,
            "median_rules_failing_after": statistics.median(after_counts) if done else None,
            "routes": dict(Counter(str(r.get("route")) for r in rs)),
            "not_processed": dict(Counter(str(r["status"]) for r in rs if r.get("status") != "done")),
            "pages_changed": sum(len(r.get("pages_changed", [])) for r in rs),  # type: ignore[arg-type]
            "pages_rendering_differently": sum(
                len(r.get("pages_rendering_differently", [])) for r in rs),  # type: ignore[arg-type]
            "files_losing_structure": sum(1 for r in done if r.get("structure_lost")),
            "descriptions_before": sum(int(r.get("alts_before", 0)) for r in done),  # type: ignore[call-overload]
            "descriptions_lost": sum(int(r.get("alts_lost", 0)) for r in done),  # type: ignore[call-overload]
            "files_with_tables": sum(1 for r in done if r.get("tables_before")),
            "open_review_items_median": statistics.median(
                int(r.get("open_items", 0)) for r in done) if done else None,  # type: ignore[call-overload]
        }
    done_all = [r for r in rows if r.get("status") == "done"]
    rules_before = Counter(x for r in done_all for x in r.get("failed_before", []))  # type: ignore[union-attr]
    rules_after = Counter(x for r in done_all for x in r.get("failed_after", []))  # type: ignore[union-attr]
    new_after = Counter(
        x for r in done_all for x in r.get("failed_after", [])  # type: ignore[union-attr]
        if x not in r.get("failed_before", []) and x not in r.get("unmasked", [])  # type: ignore[operator]
    )
    unmasked = Counter(x for r in done_all for x in r.get("unmasked", []))  # type: ignore[union-attr]
    return {
        "sets": sets,
        "files": len(rows),
        "clean_before": sum(1 for r in done_all if not r.get("failed_before")),
        "clean_after": sum(1 for r in done_all if r.get("clean")),
        "visual_changes": sum(len(r.get("pages_rendering_differently", [])) +  # type: ignore[arg-type]
                              len(r.get("pages_changed", [])) for r in rows),  # type: ignore[arg-type]
        "files_losing_structure": sum(1 for r in done_all if r.get("structure_lost")),
        "rules": {k: {"before": rules_before[k], "after": rules_after.get(k, 0)}
                  for k, _ in rules_before.most_common()},
        "rules_new_after": dict(new_after),
        "rules_unmasked": dict(unmasked),
        "repairs_undone": sum(1 for r in done_all if r.get("repair_undone")),
    }


def markdown(summary: dict) -> str:
    lines = ["| Set | Files | Clean before | Clean after | Fonts embedded: clean after | "
             "Median rules failing (before, after) | Pages changed | Structure lost |",
             "|---|---|---|---|---|---|---|---|"]
    for name, s in summary["sets"].items():
        lines.append(
            f"| {name} | {s['files']} | {s['clean_before']} | {s['clean_after']} | "
            f"{s['fonts_embedded_clean_after']} / {s['fonts_embedded']} | "
            f"{s['median_rules_failing_before']} to {s['median_rules_failing_after']} | "
            f"{s['pages_changed'] + s['pages_rendering_differently']} | "
            f"{s['files_losing_structure']} files, {s['descriptions_lost']} descriptions |")
    lines.append("")
    lines.append("| Rule | Files failing before | After |")
    lines.append("|---|---|---|")
    for k, v in list(summary["rules"].items())[:25]:
        lines.append(f"| {k} | {v['before']} | {v['after']} |")
    return "\n".join(lines)


def redo(args: argparse.Namespace) -> int:
    """Run some files again (after a fix) and recompute the summary of the stored results."""
    verapdf = str(Path(args.verapdf).resolve()) if Path(args.verapdf).exists() else args.verapdf
    out = Path(args.out) if args.out else ROOT / "eval" / "results" / (
        "retag-small.json" if args.small else "retag.json")
    data = json.loads(out.read_text())
    want = set(args.redo)
    for i, row in enumerate(data["files"]):
        if row["id"] in want:
            item = {k: str(row[k]) for k in ("id", "set", "split")}
            item["path"] = str(ROOT / str(row["path"]))
            data["files"][i] = evaluate(item, verapdf)
    data["summary"] = summarise(data["files"])
    out.write_text(json.dumps(data, indent=1))
    print(markdown(data["summary"]))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verapdf", required=True)
    ap.add_argument("--small", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-pages", type=int, default=60, help="skip longer files (time)")
    ap.add_argument("--redo", nargs="*", default=None,
                    help="run only these file ids again and update the stored results")
    args = ap.parse_args()
    if args.redo is not None:
        return redo(args)
    verapdf = str(Path(args.verapdf).resolve()) if Path(args.verapdf).exists() else args.verapdf
    items = _files(args.small)
    kept = []
    for it in items:
        try:
            with pikepdf.open(it["path"]) as pdf:
                if len(pdf.pages) > args.max_pages:
                    continue
        except Exception:
            pass
        kept.append(it)
    t0 = time.perf_counter()
    with ProcessPoolExecutor(args.workers) as ex:
        rows = list(ex.map(evaluate, kept, [verapdf] * len(kept)))
    summary = summarise(rows)
    out = Path(args.out) if args.out else ROOT / "eval" / "results" / (
        "retag-small.json" if args.small else "retag.json")
    out.write_text(json.dumps({
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "engine": "repair or rebuild of existing tags, no Claude (descriptions left to the reviewer)",
        "seconds": round(time.perf_counter() - t0, 1),
        "skipped_over_max_pages": len(items) - len(kept),
        "summary": summary,
        "files": rows,
    }, indent=1))
    print(markdown(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
