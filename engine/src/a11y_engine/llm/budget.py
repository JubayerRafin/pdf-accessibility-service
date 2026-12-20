"""Spending caps for Claude calls: one per file and one per day for the whole server.

A call is priced before it is sent (see JudgmentClient.estimate). The estimate is reserved
against both caps, and once the answer comes back the reservation is replaced by the real
cost from the usage the API reports. A call whose estimate would pass a cap is not sent.

The daily total lives in a small JSON file per UTC day under data_dir/claude-spend, guarded
by a file lock, so every worker process on the machine shares it. Reserving before the call
means two workers can never both slip under the cap with the same last dollar. A call that
fails without usage keeps its estimate charged: the money may have been spent.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

try:  # Linux and macOS (the engine image); on Windows the ledger works without a lock
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]


class BudgetExceeded(RuntimeError):
    """Sending this call would pass a cap. `scope` is "file" or "day"."""

    def __init__(self, scope: str, needed: float, left: float) -> None:
        super().__init__(f"{scope} cap: call needs about ${needed:.4f}, ${max(left, 0):.4f} left")
        self.scope = scope


class Budget:
    def __init__(
        self,
        per_file_usd: float,
        per_day_usd: float = 0.0,
        ledger_dir: Path | None = None,
        clock: datetime | None = None,
    ) -> None:
        self.per_file_usd = per_file_usd
        self.per_day_usd = per_day_usd
        self.ledger_dir = ledger_dir
        self._clock = clock
        self.spent = 0.0  # real cost of this file's calls so far
        self._reserved = 0.0

    # -- daily ledger ------------------------------------------------------------------

    def _day_file(self) -> Path | None:
        if self.per_day_usd <= 0 or self.ledger_dir is None:
            return None
        day = (self._clock or datetime.now(UTC)).strftime("%Y-%m-%d")
        return self.ledger_dir / f"{day}.json"

    @contextmanager
    def _locked_day(self) -> Iterator[tuple[Path, float] | None]:
        path = self._day_file()
        if path is None:
            yield None
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path.with_suffix(".lock"), "a+") as lock:
            if fcntl is not None:
                fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                total = 0.0
                if path.exists():
                    try:
                        total = float(json.loads(path.read_text())["usd"])
                    except (ValueError, KeyError, TypeError):
                        total = self.per_day_usd  # unreadable ledger: assume the day is spent
                yield path, total
            finally:
                if fcntl is not None:
                    fcntl.flock(lock, fcntl.LOCK_UN)

    @staticmethod
    def _write(path: Path, total: float) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"usd": round(max(total, 0.0), 6)}))
        os.replace(tmp, path)

    def day_spent(self) -> float | None:
        with self._locked_day() as day:
            return None if day is None else day[1]

    # -- reserve and settle ------------------------------------------------------------

    def reserve(self, estimate: float) -> None:
        left_file = self.per_file_usd - self.spent - self._reserved
        if estimate > left_file:
            raise BudgetExceeded("file", estimate, left_file)
        with self._locked_day() as day:
            if day is not None:
                path, total = day
                if total + estimate > self.per_day_usd:
                    raise BudgetExceeded("day", estimate, self.per_day_usd - total)
                self._write(path, total + estimate)
        self._reserved += estimate

    def settle(self, estimate: float, actual: float) -> None:
        self._reserved = max(self._reserved - estimate, 0.0)
        self.spent += actual
        with self._locked_day() as day:
            if day is not None:
                path, total = day
                self._write(path, total - estimate + actual)

    def as_dict(self) -> dict[str, float | None]:
        return {
            "spent_usd": round(self.spent, 6),
            "cap_per_file_usd": self.per_file_usd,
            "cap_per_day_usd": self.per_day_usd or None,
        }
