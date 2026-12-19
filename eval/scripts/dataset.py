"""List evaluation files with a stable id, its source and its split.

Split: 20% of files (by SHA-256) form a frozen test split that is never used for tuning.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / "eval" / "datasets" / "pdf-accessibility-benchmark" / "data" / "inputs"
SAMPLES = ROOT / "reference" / "pdf-a11y-prototype" / "samples"
REAL = ROOT / "eval" / "datasets" / "real-world"


@dataclass(frozen=True)
class EvalFile:
    id: str
    path: str
    source: str  # benchmark | samples | real-world
    criterion: str
    label: str
    split: str  # dev | test


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def list_files(include: tuple[str, ...] = ("benchmark", "samples", "real-world")) -> list[EvalFile]:
    seen: set[str] = set()
    out: list[EvalFile] = []

    def add(p: Path, source: str, criterion: str, label: str) -> None:
        digest = _sha(p)
        if digest in seen:  # the benchmark repeats some files across criteria
            return
        seen.add(digest)
        split = "test" if int(digest[:8], 16) % 5 == 0 else "dev"
        rel = p.relative_to(ROOT) if p.is_relative_to(ROOT) else p
        out.append(EvalFile(digest[:16], str(rel), source, criterion, label, split))

    if "benchmark" in include and BENCH.is_dir():
        for p in sorted(BENCH.rglob("*.pdf")):
            rel = p.relative_to(BENCH).parts
            add(p, "benchmark", rel[0], rel[1] if len(rel) > 2 else "")
    if "samples" in include:
        for p in sorted(SAMPLES.glob("*.pdf")):
            add(p, "samples", "prototype", p.stem)
    if "real-world" in include and REAL.is_dir():
        for p in sorted(REAL.glob("*.pdf")):
            add(p, "real-world", "public", p.stem)
    return out


def abs_path(f: EvalFile) -> Path:
    p = Path(f.path)
    return p if p.is_absolute() else ROOT / p


if __name__ == "__main__":
    files = list_files()
    print(json.dumps({"count": len(files), "first": [asdict(f) for f in files[:3]]}, indent=2))
