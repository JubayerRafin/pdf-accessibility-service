"""Measure the AI picture descriptions: how many pictures, how much money, what the caps do.

Two modes:

- dry (default, no key, no network): runs the engine's real code path (layout or repair, the
  judgment stage, the picture crops, the context, the duplicate check) with a stand-in for
  the API that answers at once. It counts the calls and the exact input tokens each call
  would send (text plus picture size), and prices them for a range of answer lengths. This
  tells us what a file costs and how often the per-file cap would cut drafting short.
- live (needs ANTHROPIC_API_KEY and --live): sends the pictures to Claude for real, with a
  hard total cap (--max-usd), and writes every draft next to its context to a JSON file for a
  person to grade. This spends money on the key in the environment, so it never runs in CI.

    engine/.venv/bin/python eval/scripts/alt_text_eval.py                  # dry, all sets
    engine/.venv/bin/python eval/scripts/alt_text_eval.py --small          # dry, CI subset
    ANTHROPIC_API_KEY=... engine/.venv/bin/python eval/scripts/alt_text_eval.py --live \\
        --max-usd 2 --limit 10 --out eval/results/alt-text-live.json
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from dataset import ROOT

BENCH = ROOT / "eval" / "datasets" / "pdf-accessibility-benchmark" / "inputs"
SETS = {
    "benchmark": lambda: sorted(BENCH.rglob("*.pdf")) if BENCH.is_dir() else [],
    "showcase": lambda: sorted((ROOT / "docs" / "showcase" / "before").glob("*.pdf")),
    "synthetic": lambda: sorted((ROOT / "eval" / "datasets" / "synthetic").glob("*.pdf")),
    "seeds": lambda: sorted((ROOT / "eval" / "corpus" / "seeds").glob("*.pdf")),
}
SMALL = ("Agenda-03-19-2024.pdf", "Clerk-Initial-Unique-ID.pdf", "06-newsletter.pdf")
OUTPUT_TOKENS = (800, 1500, 3000)  # answer + thinking, low / typical / high guesses
DRY_ANSWER = {
    "image_type": "photo",
    "decorative": False,
    "alt_text": "dry run",
    "long_description": "",
    "text_in_image": "",
    "confidence": "high",
    "reviewer_note": "",
}


class DryMessages:
    """Stands in for the API: counts the input tokens a call would send, answers at once."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def create(self, **kw: Any) -> Any:
        import base64

        from a11y_engine.llm.client import image_tokens

        content = kw["messages"][0]["content"]
        text = kw["system"]
        pics = 0
        tokens = 0
        for block in content if isinstance(content, list) else [{"type": "text", "text": content}]:
            if block["type"] == "text":
                text += block["text"]
            else:
                pics += 1
                tokens += image_tokens(base64.b64decode(block["source"]["data"]))
        tokens += len(text) // 4
        step = "alt_text" if "alternative text" in kw["system"] else "reading_order"
        self.sent.append({"step": step, "input_tokens": tokens, "pictures": pics})
        body = (
            DRY_ANSWER
            if step == "alt_text"
            else {"order_ok": True, "problem_block_ids": [], "reason": "dry"}
        )
        return SimpleNamespace(
            model=kw["model"],
            stop_reason="end_turn",
            usage=SimpleNamespace(input_tokens=tokens, output_tokens=0),
            content=[SimpleNamespace(type="text", text=json.dumps(body))],
        )


def run_file(path: str, live: bool, max_usd: float, ledger: str) -> dict[str, Any]:
    from a11y_engine.config import Settings
    from a11y_engine.llm.budget import Budget
    from a11y_engine.llm.client import JudgmentClient
    from a11y_engine.pipeline import JobContext
    from a11y_engine.pipeline.runner import run_pipeline
    from a11y_engine.pipeline.stages import (
        IntakeStage,
        JudgmentStage,
        LayoutStage,
        StructureStage,
    )

    src = Path(path)
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        settings = Settings(
            data_dir=work / "var",
            claude_enabled=True,
            tables_enabled=False,  # pictures only: keep the run fast
            claude_order_check_below=-2.0,  # the reading-order check is not measured here
        )
        dry = DryMessages()
        if live:
            budget = Budget(settings.claude_max_usd_per_file, max_usd, Path(ledger))
            client = JudgmentClient(settings, budget=budget)
        else:
            fake = SimpleNamespace(messages=dry, beta=SimpleNamespace(messages=dry))
            budget = Budget(1e9)
            client = JudgmentClient(settings, client=fake, budget=budget)
        ctx = JobContext("eval", src.name, src, work, settings)
        ctx.facts["judgment_client"] = client
        stages = [IntakeStage(), LayoutStage(), JudgmentStage(client), StructureStage(client)]
        try:
            results = run_pipeline(ctx, stages=stages)
        except Exception as exc:  # one bad file must not stop the measurement
            return {"file": src.name, "error": type(exc).__name__}
        by = {r.stage: r for r in results}
        route = (by.get("layout").data or {}).get("route", "rebuild") if "layout" in by else ""
        report = (by["judgment"].data if "judgment" in by else {}) or {}
        if not report.get("calls") and "structure" in by:
            report = (by["structure"].data or {}).get("judgment") or report
        out: dict[str, Any] = {
            "file": src.name,
            "route": route or "rebuild",
            "calls": len(dry.sent) if not live else len(client.calls),
            "drafted": report.get("alt_drafted", 0),
            "reused": report.get("reused", 0),
            "not_drafted": report.get("not_drafted", 0),
            "input_tokens": [c["input_tokens"] for c in dry.sent if c["step"] == "alt_text"],
            "seconds": round(time.perf_counter() - t0, 1),
        }
        if live:
            out["cost_usd"] = round(client.budget.spent, 6)
            out["stopped"] = report.get("stopped", "")
            out["drafts"] = _drafts(ctx)
        return out


def _drafts(ctx: Any) -> list[dict[str, str]]:
    """What a person grades: each draft with its kind and note (no page text)."""
    from a11y_engine.structure.plan import StructurePlan
    from a11y_engine.structure.retag import RepairPlan

    plan = ctx.facts.get("plan")
    rows: list[dict[str, str]] = []
    if isinstance(plan, StructurePlan):
        for p in plan.pages:
            for b in p.blocks:
                if b.role == "figure" and b.alt_source == "claude":
                    rows.append(
                        {
                            "page": str(p.index + 1),
                            "id": b.id,
                            "kind": b.alt_kind,
                            "decorative": str("decorative" in b.flags),
                            "alt": b.alt,
                            "long": b.alt_long,
                            "note": b.alt_note,
                        }
                    )
    rp_path = ctx.facts.get("repair_path")
    if rp_path is not None and Path(rp_path).exists():
        rp = RepairPlan.model_validate_json(Path(rp_path).read_text())
        for item_id, text in rp.drafted_alts.items():
            rows.append({"id": item_id, "alt": text, "note": rp.drafted_notes.get(item_id, "")})
    return rows


def price(tokens_in: int, tokens_out: int, model: str = "claude-opus-5-5") -> float:
    from a11y_engine.config import Settings

    p = Settings().claude_prices[model]
    return (tokens_in * p.input + tokens_out * p.output) / 1e6


def summarise(rows: list[dict[str, Any]], cap: float) -> dict[str, Any]:
    ok = [r for r in rows if "error" not in r]
    calls = [t for r in ok for t in r["input_tokens"]]
    files_with = [r for r in ok if r["calls"]]
    out: dict[str, Any] = {
        "files": len(rows),
        "files_failed": len(rows) - len(ok),
        "files_with_pictures_sent": len(files_with),
        "pictures_sent": len(calls),
        "pictures_reused": sum(r["reused"] for r in ok),
        "pictures_left_for_reviewer": sum(r["not_drafted"] for r in ok),
        "files_by_route": {
            route: sum(1 for r in files_with if r["route"] == route)
            for route in sorted({r["route"] for r in files_with})
        },
        "pictures_by_route": {
            route: sum(len(r["input_tokens"]) for r in files_with if r["route"] == route)
            for route in sorted({r["route"] for r in files_with})
        },
    }
    if calls:
        out["input_tokens_per_picture"] = {
            "median": int(statistics.median(calls)),
            "p90": int(sorted(calls)[int(0.9 * (len(calls) - 1))]),
            "max": max(calls),
        }
        per_file_calls = [r["calls"] for r in files_with]
        out["pictures_per_file"] = {
            "median": statistics.median(per_file_calls),
            "max": max(per_file_calls),
        }
        for out_tokens in OUTPUT_TOKENS:
            costs = [sum(price(t, out_tokens) for t in r["input_tokens"]) for r in files_with]
            out[f"usd_if_{out_tokens}_output_tokens"] = {
                "per_picture_median": round(
                    statistics.median(price(t, out_tokens) for t in calls), 4
                ),
                "per_file_median": round(statistics.median(costs), 4),
                "per_file_max": round(max(costs), 4),
                "files_over_cap": sum(c > cap for c in costs),
                "total": round(sum(costs), 2),
            }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--small", action="store_true", help="three files, for CI")
    ap.add_argument("--live", action="store_true", help="send to Claude (spends money)")
    ap.add_argument("--max-usd", type=float, default=1.0, help="live: total cap for the run")
    ap.add_argument("--limit", type=int, default=0, help="at most this many files")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--out", type=Path, default=ROOT / "eval" / "results" / "alt-text-dry.json")
    args = ap.parse_args()
    if args.live and not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("--live needs ANTHROPIC_API_KEY in the environment")

    files: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for name, lister in SETS.items():
        for p in lister():
            if p.name in seen or (args.small and p.name not in SMALL):
                continue
            seen.add(p.name)
            files.append((name, p))
    if args.limit:
        files = files[: args.limit]

    ledger = tempfile.mkdtemp(prefix="alt-eval-ledger-")
    rows: dict[str, list[dict[str, Any]]] = {}
    workers = 1 if args.live else args.workers
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futs = {
            pool.submit(run_file, str(p), args.live, args.max_usd, ledger): name
            for name, p in files
        }
        for fut in as_completed(futs):
            rows.setdefault(futs[fut], []).append(fut.result())

    from a11y_engine.config import Settings

    cap = Settings().claude_max_usd_per_file
    result = {
        "generated": datetime.now(UTC).isoformat(timespec="seconds"),
        "mode": "live" if args.live else "dry",
        "model": Settings().claude_default_model,
        "cap_per_file_usd": cap,
        "note": (
            "Dry: input tokens are measured from the real crops and context; output tokens "
            "are guesses, so costs are shown for three answer lengths."
        ),
        "sets": {name: summarise(r, cap) for name, r in sorted(rows.items())},
        "all": summarise([r for rs in rows.values() for r in rs], cap),
    }
    if args.live:
        result["files"] = [r for rs in rows.values() for r in rs]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["all"], indent=2))


if __name__ == "__main__":
    main()
