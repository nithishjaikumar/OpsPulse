"""Bounded in-memory sliding-window rate limiter for login and ingestion endpoints."""

from __future__ import annotations

import threading
import time
from collections import deque


class BoundedRateLimiter:
    """Lightweight per-key sliding-window limiter with bounded key cardinality."""

    def __init__(self, max_requests: int, window_seconds: int = 60, max_keys: int = 5000) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def allow(self, key: str) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            if key not in self._buckets:
                if len(self._buckets) >= self.max_keys:
                    # Evict oldest idle bucket to bound memory
                    stale_key = next(iter(self._buckets))
                    self._buckets.pop(stale_key, None)
                self._buckets[key] = deque()

            dq = self._buckets[key]
            while dq and dq[0] <= cutoff:
                dq.popleft()

            if len(dq) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (now - dq[0])) + 1)
                return False, retry_after

            dq.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
