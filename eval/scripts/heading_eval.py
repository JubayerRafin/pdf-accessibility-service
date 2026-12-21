"""Measure the headings added inside the author's tags against a hand-made key.

City agendas, staff reports and notices that Acrobat or Word tagged with every line as a
plain paragraph (see docs/pilot-review.md, gap 2). eval/headings/key.json lists, per file,
the headings a sighted reader sees, written by hand from the rendered pages. This script runs
the whole pipeline (without Claude) on each file and reports:

- recall: key headings that are headings in the output (before: in the author's tags);
- precision: headings the engine added that are in the key (optional lines count for
  neither side);
- level agreement: matched headings at the key's level;
- veraPDF PDF/UA-1 rules failing before and after, the heading rules (7.4.x) on their own,
  and pages whose drawing changed (must be 0).

    engine/.venv/bin/python eval/scripts/heading_eval.py fetch
    engine/.venv/bin/python eval/scripts/heading_eval.py run --verapdf eval/.cache/verapdf/verapdf
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KEY = ROOT / "eval" / "headings" / "key.json"
DATA = ROOT / "eval" / "datasets" / "headings"
OUT = ROOT / "eval" / "results" / "headings.json"
PREFIX = 28  # characters of a heading compared with the key (the key holds the start)


def norm(text: str) -> str:
    return " ".join(text.replace("’", "'").lower().split())


def fetch() -> int:
    key = json.loads(KEY.read_text())
    src = key["source"]
    if all((DATA / Path(f["path"]).name).is_file() for f in key["files"]):
        print(f"already present: {DATA}")
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "src"
        run = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True)  # noqa: E731
        repo.mkdir()
        run("init", "-q")
        run("remote", "add", "origin", src["repo"])
        run("config", "core.sparseCheckout", "true")
        (repo / ".git" / "info" / "sparse-checkout").write_text(
            "\n".join(f["path"] for f in key["files"]) + "\n"
        )
        run("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", src["commit"])
        run("checkout", "-q", "FETCH_HEAD")
        DATA.mkdir(parents=True, exist_ok=True)
        for f in key["files"]:
            shutil.copyfile(repo / f["path"], DATA / Path(f["path"]).name)
    print(f"{len(key['files'])} files at {src['commit'][:10]} in {DATA}")
    return 0


def headings_of(path: Path) -> list[tuple[int, str]]:
    """(level, text) of every numbered heading in the file's tag tree, in tree order."""
    import pikepdf
    from a11y_engine.structure.retag import _page_infos, _page_text_by_mcid
    from a11y_engine.structure.tree import read_from

    infos = _page_infos(path)
    texts = [_page_text_by_mcid(i) for i in infos]
    out: list[tuple[int, str]] = []
    with pikepdf.open(path) as pdf:
        index = {p.obj.objgen: i for i, p in enumerate(pdf.pages)}
        tree = read_from(pdf)

        def text(el) -> str:  # type: ignore[no-untyped-def]
            parts = []
            for r in el.mcrs:
                pi = index.get(r.page)
                if pi is not None and r.stream is None and pi < len(texts):
                    parts.append(texts[pi].get(r.mcid, ""))
            parts += [text(c) for c in el.children]
            return " ".join(" ".join(parts).split())

        for el in tree.elements:
            if len(el.std) == 2 and el.std[0] == "H" and el.std[1].isdigit():
                out.append((int(el.std[1]), text(el)))
    return out


def match(found: list[tuple[int, str]], key: list[list], optional: list[str]):  # type: ignore[no-untyped-def]
    """Pair output headings with key headings by their start, in order."""
    want = [(lvl, norm(t)) for lvl, t in key]
    opt = [norm(t) for t in optional]
    used: set[int] = set()
    pairs, extra, opt_hits = [], [], 0
    for lvl, text in found:
        t = norm(text)
        hit = next(
            (i for i, (_, k) in enumerate(want) if i not in used and t.startswith(k[:PREFIX])),
            None,
        )
        if hit is not None:
            used.add(hit)
            pairs.append((want[hit][0], lvl, text))
        elif any(t.startswith(o[:PREFIX]) for o in opt):
            opt_hits += 1
        else:
            extra.append((lvl, text))
    missed = [key[i][1] for i in range(len(key)) if i not in used]
    return pairs, extra, missed, opt_hits


def evaluate(entry: dict, verapdf: str) -> dict:  # type: ignore[type-arg]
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
    from a11y_engine.structure.retag import RepairPlan

    src = DATA / Path(entry["path"]).name
    row: dict = {"id": entry["id"], "split": entry["split"], "pilot": entry["pilot"]}  # type: ignore[type-arg]
    work = Path(tempfile.mkdtemp(prefix="heval-"))
    try:
        settings = Settings(verapdf_cmd=verapdf, claude_enabled=False, data_dir=work)
        ctx = JobContext("eval", src.name, src, work, settings)
        stages = [IntakeStage(), BaselineStage(), LayoutStage(), JudgmentStage(),
                  StructureStage(), SettingsStage(), ValidateStage(), ReviewStage(),
                  DeliverStage()]  # fmt: skip
        results = {r.stage: r for r in run_pipeline(ctx, stages=stages)}
        v = results.get("validate")
        if v is None or v.status.value != "done":
            row["status"] = "validate failed: " + (v.summary if v else "?")
            return row
        before = sorted({r["rule_id"] for r in results["baseline"].data["failed"]})
        after = sorted({r["rule_id"] for r in v.data["after"]["failed"]})
        integ = v.data["integrity"]
        out = ctx.current_path
        plan = ctx.facts.get("repair_plan")
        added = [i for i in plan.items if i.kind == "new_heading"] if isinstance(
            plan, RepairPlan) else []  # fmt: skip
        found_before = headings_of(src)
        found_after = headings_of(out)
        b_pairs, _, _, _ = match(found_before, entry["headings"], entry["optional"])
        pairs, extra, missed, opt_hits = match(found_after, entry["headings"], entry["optional"])
        added_texts = {norm(i.text.split(": ", 1)[1]) for i in added if not i.undone}
        added_extra = [t for lvl, t in extra if norm(t)[:60] in {a[:60] for a in added_texts}]
        row.update(
            status="done",
            route=str(results["layout"].data.get("route", "")),
            key=len(entry["headings"]),
            author_headings=len(found_before),
            recall_before=len(b_pairs),
            recall_after=len(pairs),
            added=len(added),
            added_unsure=sum(not i.confirmed for i in added),
            added_wrong=len(added_extra),
            optional_added=opt_hits,
            same_level=sum(1 for k, got, _ in pairs if k == got),
            missed=missed,
            wrong=[t[:70] for t in added_extra],
            author_extra=[t[:70] for lvl, t in extra if t not in added_extra],
            rules_before=before,
            rules_after=after,
            heading_rules_after=[r for r in after if r.startswith("7.4")],
            pages_changed=integ["pages_with_changed_content"],
            pages_rendering_differently=integ["pages_rendering_differently"],
        )
        return row
    except Exception as exc:  # report, never hide
        row["status"] = f"error: {type(exc).__name__}: {exc}"
        return row
    finally:
        shutil.rmtree(work, ignore_errors=True)


def summarise(rows: list[dict]) -> dict:  # type: ignore[type-arg]
    out: dict = {}  # type: ignore[type-arg]
    for split in ("dev", "test", "all"):
        rs = [r for r in rows if r.get("status") == "done" and split in ("all", r["split"])]
        if not rs:
            continue
        key = sum(r["key"] for r in rs)
        added = sum(r["added"] for r in rs)
        wrong = sum(r["added_wrong"] for r in rs)
        matched = sum(r["recall_after"] for r in rs)
        out[split] = {
            "files": len(rs),
            "key_headings": key,
            "recall_before": round(sum(r["recall_before"] for r in rs) / key, 3),
            "recall_after": round(matched / key, 3),
            "added": added,
            "added_unsure": sum(r["added_unsure"] for r in rs),
            "precision_added": round((added - wrong) / added, 3) if added else None,
            "level_agreement": round(sum(r["same_level"] for r in rs) / matched, 3)
            if matched
            else None,
            "rules_failing_before": sum(len(r["rules_before"]) for r in rs),
            "rules_failing_after": sum(len(r["rules_after"]) for r in rs),
            "heading_rules_failing_after": sum(len(r["heading_rules_after"]) for r in rs),
            "pages_changed": sum(len(r["pages_changed"]) for r in rs),
            "pages_rendering_differently": sum(len(r["pages_rendering_differently"]) for r in rs),
        }
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "run"])
    ap.add_argument("--verapdf", default="verapdf")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    if args.cmd == "fetch":
        return fetch()
    key = json.loads(KEY.read_text())
    rows = []
    for entry in key["files"]:
        row = evaluate(entry, args.verapdf)
        rows.append(row)
        print(f"{row['id']:30} {row.get('status')}: key {row.get('key')}, before "
              f"{row.get('recall_before')}, after {row.get('recall_after')}, added "
              f"{row.get('added')} ({row.get('added_wrong')} wrong), rules "
              f"{len(row.get('rules_before', []))} -> {len(row.get('rules_after', []))}")  # fmt: skip
    from a11y_engine import __version__

    data = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "engine": __version__,
        "source_commit": key["source"]["commit"],
        "summary": summarise(rows),
        "files": rows,
    }
    Path(args.out).write_text(json.dumps(data, indent=1) + "\n")
    print(json.dumps(data["summary"], indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
