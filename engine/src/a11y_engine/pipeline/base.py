"""Stage interface. Code decides the flow; each stage does one job and reports what it did."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from a11y_engine.config import Settings


class StageStatus(StrEnum):
    DONE = "done"
    SKIPPED = "skipped"  # not needed for this file
    NOT_IMPLEMENTED = "not_implemented"  # phase 1 stub
    FAILED = "failed"


@dataclass
class JobContext:
    """Everything a stage may read or write. Holds paths and facts, never file contents."""

    job_id: str
    original_name: str
    input_path: Path
    work_dir: Path
    settings: Settings
    current_path: Path = field(init=False)
    facts: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.current_path = self.input_path

    def next_path(self, stage: str) -> Path:
        return self.work_dir / f"{stage}.pdf"


@dataclass
class StageResult:
    stage: str
    status: StageStatus
    summary: str
    data: dict[str, Any] = field(default_factory=dict)
    seconds: float = 0.0


class Stage(Protocol):
    name: str

    def run(self, ctx: JobContext) -> StageResult: ...
