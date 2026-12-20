"""A small in-memory sliding-window limiter.

Enough for one API process (the single-server setup). With several API processes, swap in a
Redis-backed limiter with the same `hit` method.
"""

from __future__ import annotations

import threading
import time
from collections import deque


class RateLimiter:
    def __init__(self, clock: object = time.monotonic) -> None:
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_s: float = 60.0) -> bool:
        """Record one hit. False when the key is over its limit (the hit is not counted)."""
        now: float = self._clock()  # type: ignore[operator]
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= now - window_s:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            if len(self._hits) > 50_000:  # forget idle keys so memory stays bounded
                for k in [k for k, v in self._hits.items() if not v or v[-1] <= now - window_s]:
                    del self._hits[k]
            return True
