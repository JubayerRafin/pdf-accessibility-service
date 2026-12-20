"""Command line: run the pipeline on a local file, purge expired files, fetch table models."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from a11y_engine.config import get_settings
from a11y_engine.jobs import JobStore
from a11y_engine.pipeline import JobContext, run_pipeline
from a11y_engine.storage import LocalStorage
from a11y_engine.worker import plan_key, repair_key


def cmd_run(args: argparse.Namespace) -> int:
    settings = get_settings()
    src = Path(args.pdf)
    work = Path(tempfile.mkdtemp(prefix="cli-"))
    try:
        ctx = JobContext("cli", src.name, src, work, settings)
        results = run_pipeline(ctx)
        if args.out and "output_path" in ctx.facts:
            shutil.copyfile(ctx.facts["output_path"], args.out)
        if args.plan_out and "plan_path" in ctx.facts:
            shutil.copyfile(ctx.facts["plan_path"], args.plan_out)
        elif args.plan_out and "repair_path" in ctx.facts:
            shutil.copyfile(ctx.facts["repair_path"], args.plan_out)
        print(json.dumps([asdict(r) for r in results], default=str, indent=2))
        return 1 if any(r.status.value == "failed" for r in results) else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


def cmd_purge(_: argparse.Namespace) -> int:
    s = get_settings()
    store = JobStore(s.database_url)
    storage = LocalStorage(s.data_dir, s.signing_secret, s.public_base_url)
    cutoff = datetime.now(UTC) - timedelta(days=s.output_retention_days)
    n = 0
    for job in store.older_than(cutoff, ("approved", "rejected", "awaiting_review", "failed")):
        for key in (
            job.upload_key,
            job.output_key,
            job.report_key,
            plan_key(job.id),
            repair_key(job.id),
        ):
            if key:
                storage.delete(key)
        store.update(job.id, status="expired")
        n += 1
    print(f"expired {n} job(s)")
    return 0


def cmd_fetch_table_models(args: argparse.Namespace) -> int:
    from a11y_engine.tables.docling_reader import fetch_models

    print(fetch_models(Path(args.dir)))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="a11y-engine")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run the pipeline on one PDF")
    r.add_argument("pdf")
    r.add_argument("--out", help="where to write the fixed PDF")
    r.add_argument(
        "--plan-out",
        help="where to write the structure plan, or the repair report for a tagged file (JSON)",
    )
    r.set_defaults(fn=cmd_run)
    pu = sub.add_parser("purge", help="delete files past the retention period")
    pu.set_defaults(fn=cmd_purge)
    fm = sub.add_parser(
        "fetch-table-models",
        help="download Docling's table models into a folder (then set A11Y_TABLE_MODELS_DIR)",
    )
    fm.add_argument("dir")
    fm.set_defaults(fn=cmd_fetch_table_models)
    args = p.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
