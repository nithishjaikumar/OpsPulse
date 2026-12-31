"""Bounded in-process operational metrics collector.

Note: Counters here track in-process runtime metrics and reset on process restart;
authoritative totals (events, incidents, jobs, DLQ, notifications) are always read
from PostgreSQL on /api/v1/system/metrics.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    idx = min(len(sorted_vals) - 1, max(0, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return round(sorted_vals[idx], 2)


@dataclass
class MetricsCollector:
    started_at: float = field(default_factory=time.time)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    accepted_events: int = 0
    duplicate_events: int = 0
    conflict_events: int = 0
    rejected_events: int = 0
    sse_clients: int = 0
    _ingest_latencies_ms: deque[float] = field(default_factory=lambda: deque(maxlen=500))
    _api_latencies_ms: deque[float] = field(default_factory=lambda: deque(maxlen=500))
    _ingest_timestamps: deque[float] = field(default_factory=lambda: deque(maxlen=2000))

    def record_accepted(self, count: int = 1) -> None:
        now = time.time()
        with self._lock:
            self.accepted_events += count
            for _ in range(min(count, 200)):
                self._ingest_timestamps.append(now)

    def record_duplicate(self, count: int = 1) -> None:
        with self._lock:
            self.duplicate_events += count

    def record_conflict(self, count: int = 1) -> None:
        with self._lock:
            self.conflict_events += count

    def record_rejected(self, count: int = 1) -> None:
        with self._lock:
            self.rejected_events += count

    def record_ingest_latency(self, ms: float) -> None:
        with self._lock:
            self._ingest_latencies_ms.append(ms)

    def record_api_latency(self, ms: float) -> None:
        with self._lock:
            self._api_latencies_ms.append(ms)

    def inc_sse_clients(self) -> None:
        with self._lock:
            self.sse_clients += 1

    def dec_sse_clients(self) -> None:
        with self._lock:
            self.sse_clients = max(0, self.sse_clients - 1)

    def snapshot(self) -> dict:
        now = time.time()
        cutoff_60s = now - 60.0
        with self._lock:
            while self._ingest_timestamps and self._ingest_timestamps[0] < cutoff_60s:
                self._ingest_timestamps.popleft()
            recent_ingest_count = len(self._ingest_timestamps)
            ingest_lats = list(self._ingest_latencies_ms)
            api_lats = list(self._api_latencies_ms)
            return {
                "uptime_seconds": round(now - self.started_at, 1),
                "process_accepted_events": self.accepted_events,
                "process_duplicate_events": self.duplicate_events,
                "process_conflict_events": self.conflict_events,
                "process_rejected_events": self.rejected_events,
                "ingestion_rate_per_sec_1m": round(recent_ingest_count / 60.0, 2),
                "ingest_latency_p50_ms": _percentile(ingest_lats, 50),
                "ingest_latency_p95_ms": _percentile(ingest_lats, 95),
                "api_latency_p50_ms": _percentile(api_lats, 50),
                "api_latency_p95_ms": _percentile(api_lats, 95),
                "connected_sse_clients": self.sse_clients,
                "metrics_persistence_note": "Process counters reset on restart; totals come from PostgreSQL.",
            }


metrics = MetricsCollector()
