"""Private-use symbol characters before and after the engine's font step.

Windows gives Symbol and Wingdings characters private-use code points (U+F020 to U+F0FF),
which a screen reader skips or reads as "private use". This counts them in each file's text,
runs `fix_fonts`, and counts again.

    engine/.venv/bin/python eval/scripts/symbol_eval.py --out eval/results/symbols.json DIR...
"""

from __future__ import annotations

import argparse
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from a11y_engine.pdf.fonts import fix_fonts
from a11y_engine.pdf.text import extract_text


def private(text: str) -> int:
    return sum(1 for c in text if 0xF020 <= ord(c) <= 0xF0FF)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    rows = []
    checked = 0
    for root in args.dirs:
        for path in sorted(Path(root).rglob("*.pdf")):
            try:
                before = private("".join(extract_text(path, max_pages=60)))
            except Exception as exc:  # noqa: BLE001 - a file the reader can't open is skipped
                print(f"skipped {path.name}: {exc}")
                continue
            checked += 1
            if not before:
                continue
            out = Path(tempfile.mkdtemp()) / "out.pdf"
            report = fix_fonts(path, out)
            after = private("".join(extract_text(out, max_pages=60)))
            rows.append(
                {
                    "file": path.name,
                    "before": before,
                    "after": after,
                    "fonts": report.symbols_mapped,
                }
            )
    summary = {
        "files_checked": checked,
        "files_with_private_symbols": len(rows),
        "characters_before": sum(r["before"] for r in rows),
        "characters_after": sum(r["after"] for r in rows),
        "files_left": [r["file"] for r in rows if r["after"]],
    }
    Path(args.out).write_text(
        json.dumps(
            {
                "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "summary": summary,
                "files": rows,
            },
            indent=1,
            ensure_ascii=False,
        )
    )
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
