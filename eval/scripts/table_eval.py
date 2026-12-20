"""Measure table finding and structure against the hand-checked answer key.

  engine/.venv/bin/python eval/scripts/table_eval.py [--out eval/results/tables.json]

Key: eval/datasets/tables/made/key.json (our own made files, exact) and
eval/datasets/tables/papers-key.json (research-paper pages from the CC0 benchmark, checked by
hand; fetch them with eval/scripts/fetch_benchmark.sh, or they are skipped).

Files that already have tags are measured on a copy with the tags taken out, so the engine
sees them as an untagged file. Scores, all on text normalised to lower-case words:
- found: key tables matched by a table the engine made (half or more of the key's cell text)
- false tables: tables the engine made with under 30% of their text in any key table
- structure: adjacency F1 (ICDAR 2013): is each filled cell's right and lower neighbour right
- exact shape: same number of rows and columns
- column / row headers: F1 of the key's header cells against the engine's TH Scope Column / Row
  (row headers judged on tables whose key has them; first columns marked as headers where the
  key has plain cells are counted as "extra row headers")
- merged cells: share of the key's filled merged cells found with the same row and column span
- seconds per page (tables found and the layout read) and the process's peak memory
"""

from __future__ import annotations

import argparse
import json
import re
import resource
import statistics
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1].parent
KEYS = ROOT / "eval/datasets/tables"


def norm(s: str) -> str:
    return " ".join(sorted(re.findall(r"[a-z0-9]+", (s or "").lower())))


def key_cells(rows: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    taken: set[tuple[int, int]] = set()
    out = []
    for r, row in enumerate(rows):
        c = 0
        for x in row:
            while (r, c) in taken:
                c += 1
            out.append(
                {"r": r, "c": c, "rs": x["rs"], "cs": x["cs"], "text": x["text"], "th": x["th"]}
            )
            for i in range(x["rs"]):
                for j in range(x["cs"]):
                    taken.add((r + i, c + j))
            c += x["cs"]
    return out


def header_band(cells: list[dict[str, Any]]) -> int:
    rows: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for c in cells:
        rows[c["r"]].append(c)
    band = 0
    for r in sorted(rows):
        filled = [c for c in rows[r] if norm(c["text"])]
        if filled and all(c["th"] for c in filled) and len(filled) >= 2:
            band = r + 1
        elif not filled and r == band:
            band = r + 1
        else:
            break
    return band


def adjacency(cells: list[dict[str, Any]]) -> set[tuple[str, str, str]]:
    pos = {(c["r"], c["c"]): norm(c["text"]) for c in cells if norm(c["text"])}
    rels: set[tuple[str, str, str]] = set()
    if not pos:
        return rels
    maxr = max(r for r, _ in pos) + 1
    maxc = max(c for _, c in pos) + 1
    for (r, c), t in pos.items():
        for cc in range(c + 1, maxc + 1):
            if (r, cc) in pos:
                if pos[(r, cc)] != t:
                    rels.add((t, pos[(r, cc)], "h"))
                break
        for rr in range(r + 1, maxr + 1):
            if (rr, c) in pos:
                if pos[(rr, c)] != t:
                    rels.add((t, pos[(rr, c)], "v"))
                break
    return rels


def f1(pred: set[Any], gold: set[Any]) -> float | None:
    if not pred and not gold:
        return None
    tp = len(pred & gold)
    p = tp / len(pred) if pred else 0.0
    r = tp / len(gold) if gold else 0.0
    return 0.0 if p + r == 0 else 2 * p * r / (p + r)


def texts(cells: list[dict[str, Any]]) -> set[str]:
    return {norm(c["text"]) for c in cells if norm(c["text"])}


DETECTOR = {"name": "docling", "used": set()}  # set from --detector


def engine_tables(path: Path) -> tuple[list[dict[str, Any]], int, float]:
    import pikepdf

    from a11y_engine.structure.content import read_pages
    from a11y_engine.structure.layout import analyse
    from a11y_engine.structure.retag import strip_tags
    from a11y_engine.tables import find_tables

    with pikepdf.open(path) as pdf:
        tagged = "/StructTreeRoot" in pdf.Root
    with tempfile.TemporaryDirectory() as tmp:
        src = path
        if tagged:
            src = Path(tmp) / path.name
            strip_tags(path, src)
        t0 = time.perf_counter()
        pages = read_pages(src)
        found = find_tables(src, pages, name=str(DETECTOR["name"]))
        used = DETECTOR["used"]
        assert isinstance(used, set)
        used.add(found.detector + (f" ({found.fallback})" if found.fallback else ""))
        plan = analyse(pages, found)
        seconds = time.perf_counter() - t0
    out = []
    for pp in plan.pages:
        for b in pp.blocks:
            if b.role != "table" or b.table is None:
                continue
            out.append(
                {
                    "page": pp.index,
                    "id": b.id,
                    "flags": b.flags,
                    "header_source": b.table.header_source,
                    "cells": [
                        {
                            "r": c.row,
                            "c": c.col,
                            "rs": c.rowspan,
                            "cs": c.colspan,
                            "text": c.text,
                            "hc": c.header == "column",
                            "hr": c.header == "row",
                        }
                        for c in b.table.cells
                    ],
                }
            )
    return out, len(pages), seconds


def stack(tables: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out, off = [], 0
    for t in sorted(tables, key=lambda t: t["page"]):
        for c in t["cells"]:
            out.append({**c, "r": c["r"] + off})
        off += 1 + max((c["r"] + c["rs"] - 1 for c in t["cells"]), default=-1)
    return out


def score_file(
    keys: list[dict[str, Any]], found: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], int]:
    key_text: set[str] = set()
    for k in keys:
        key_text |= texts(key_cells(k["rows"]))
    false = 0
    for t in found:
        tx = texts(t["cells"])
        if not tx or len(tx & key_text) / len(tx) < 0.3:
            false += 1
    rows = []
    for k in keys:
        kc = key_cells(k["rows"])
        kt = texts(kc)
        parts = [
            t
            for t in found
            if texts(t["cells"]) and len(texts(t["cells"]) & kt) / len(texts(t["cells"])) >= 0.5
        ]
        got = stack(parts)
        cover = len(texts(got) & kt) / len(kt) if kt else 0.0
        row: dict[str, Any] = {
            "file": k["file"],
            "key_rows": max(c["r"] + c["rs"] for c in kc),
            "found": cover >= 0.5,
        }
        if row["found"]:
            band = header_band(kc)
            kr, kcols = max(c["r"] + c["rs"] for c in kc), max(c["c"] + c["cs"] for c in kc)
            pr, pcols = max(c["r"] + c["rs"] for c in got), max(c["c"] + c["cs"] for c in got)
            spans = [c for c in kc if (c["rs"] > 1 or c["cs"] > 1) and norm(c["text"])]
            got_spans = {(norm(c["text"]), c["rs"], c["cs"]) for c in got}
            krh = {norm(c["text"]) for c in kc if c["th"] and c["r"] >= band and norm(c["text"])}
            row.update(
                {
                    "pieces": len(parts),
                    "structure_f1": f1(adjacency(got), adjacency(kc)),
                    "exact_shape": (kr, kcols) == (pr, pcols),
                    "column_header_f1": f1(
                        {norm(c["text"]) for c in got if c["hc"] and norm(c["text"])},
                        {
                            norm(c["text"])
                            for c in kc
                            if c["th"] and c["r"] < band and norm(c["text"])
                        },
                    ),
                    # judged only where the key has row headers; a first column marked as
                    # headers where the key has plain cells is counted apart
                    "row_header_f1": f1(
                        {norm(c["text"]) for c in got if c["hr"] and norm(c["text"])},
                        krh,
                    )
                    if krh
                    else None,
                    "extra_row_headers": not krh and any(c["hr"] for c in got),
                    "merged_cells": (
                        sum((norm(c["text"]), c["rs"], c["cs"]) in got_spans for c in spans)
                        / len(spans)
                        if spans
                        else None
                    ),
                    "flags": sorted({f for t in parts for f in t["flags"]}),
                }
            )
        rows.append(row)
    return rows, false


def mean(xs: list[Any]) -> float | None:
    vals = [x for x in xs if x is not None]
    return round(statistics.mean(vals), 3) if vals else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "eval/results/tables.json"))
    ap.add_argument("--detector", default="docling", choices=["docling", "slanet-plus"])
    args = ap.parse_args()
    DETECTOR["name"] = args.detector
    sets: dict[str, tuple[list[dict[str, Any]], list[str]]] = {}
    made = json.loads((KEYS / "made/key.json").read_text())
    for t in made:
        t["file"] = str((KEYS / "made" / t["file"]).relative_to(ROOT))
    made_files = sorted({str(p.relative_to(ROOT)) for p in (KEYS / "made").glob("*.pdf")})
    sets["made files"] = (made, made_files)
    papers = json.loads((KEYS / "papers-key.json").read_text())
    paper_files = sorted({t["file"] for t in papers["tables"]} | set(papers["no_table_pages"]))
    if all((ROOT / f).exists() for f in paper_files):
        sets["research papers"] = (papers["tables"], paper_files)
    else:
        print(
            "research-paper pages not found: run eval/scripts/fetch_benchmark.sh", file=sys.stderr
        )

    summary: dict[str, Any] = {}
    detail: list[dict[str, Any]] = []
    all_rows: list[dict[str, Any]] = []
    total_pages = 0
    total_seconds = 0.0
    total_false = total_found = 0
    for name, (keys, files) in sets.items():
        by_file: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for k in keys:
            by_file[k["file"]].append(k)
        rows, false, made_tables, pages, seconds = [], 0, 0, 0, 0.0
        for f in files:
            found, n, s = engine_tables(ROOT / f)
            pages += n
            seconds += s
            made_tables += len(found)
            r, fa = score_file(by_file.get(f, []), found)
            rows.extend(r)
            false += fa
        all_rows.extend(rows)
        total_pages += pages
        total_seconds += seconds
        total_false += false
        total_found += made_tables
        summary[name] = summarise(rows, false, made_tables, pages, seconds)
        detail.extend({"set": name, **r} for r in rows)
    summary["all"] = summarise(all_rows, total_false, total_found, total_pages, total_seconds)
    summary["detector"] = sorted(DETECTOR["used"])  # type: ignore[arg-type]
    summary["peak_memory_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
    out = {"summary": summary, "tables": detail}
    Path(args.out).write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps(summary, indent=1))
    return 0


def summarise(
    rows: list[dict[str, Any]], false: int, made: int, pages: int, seconds: float
) -> dict[str, Any]:
    found = [r for r in rows if r["found"]]
    return {
        "key_tables": len(rows),
        "found": len(found),
        "tables_made": made,
        "false_tables": false,
        "structure_f1": mean(
            [r.get("structure_f1") for r in found] + [0.0] * (len(rows) - len(found))
        ),
        "exact_shape": sum(1 for r in found if r.get("exact_shape")),
        "column_header_f1": mean([r.get("column_header_f1") for r in found]),
        "row_header_f1": mean([r.get("row_header_f1") for r in found]),
        "extra_row_headers": sum(1 for r in found if r.get("extra_row_headers")),
        "merged_cells": mean([r.get("merged_cells") for r in found]),
        "sent_to_review": sum(1 for r in found if set(r.get("flags", [])) - {"table_continued"}),
        "pages": pages,
        "seconds_per_page": round(seconds / max(pages, 1), 3),
    }


if __name__ == "__main__":
    sys.exit(main())
