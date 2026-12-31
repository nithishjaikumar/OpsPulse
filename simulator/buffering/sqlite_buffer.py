"""Persistent SQLite offline buffer for simulated IoT devices.

Guarantees:
- Buffered events survive simulator process restarts.
- Events are NOT deleted until the server confirms durable acceptance or duplicate ack.
- Enforces configurable max buffer size with documented overflow policy ('drop_oldest').
- Permanently rejected (4xx non-429) events are moved to a dead-letter table instead of retrying forever.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class SQLiteEventBuffer:
    def __init__(
        self,
        db_path: str | Path,
        max_buffer_size: int = 1000,
        overflow_policy: str = "drop_oldest",
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.max_buffer_size = max_buffer_size
        self.overflow_policy = overflow_policy
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS buffered_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id TEXT NOT NULL,
                    event_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    enqueued_at TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    UNIQUE(device_id, event_id)
                );
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rejected_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id TEXT NOT NULL,
                    event_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    error TEXT NOT NULL,
                    rejected_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def enqueue(self, device_id: str, event: dict[str, Any]) -> bool:
        """Persist event locally. Returns True if newly buffered, False if already present or rejected by policy."""
        now = datetime.now(UTC).isoformat()
        raw = json.dumps(event, separators=(",", ":"), ensure_ascii=False)
        with self._lock:
            cur = self._conn.execute("SELECT COUNT(*) AS cnt FROM buffered_events")
            count = int(cur.fetchone()["cnt"])
            if count >= self.max_buffer_size:
                if self.overflow_policy == "drop_newest":
                    return False
                # Documented default: drop oldest buffered event to stay bounded on edge devices
                self._conn.execute(
                    "DELETE FROM buffered_events WHERE id IN (SELECT id FROM buffered_events ORDER BY id ASC LIMIT 1)"
                )
            try:
                self._conn.execute(
                    "INSERT INTO buffered_events (device_id, event_id, payload_json, enqueued_at) VALUES (?, ?, ?, ?)",
                    (device_id, event["event_id"], raw, now),
                )
                self._conn.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def peek_batch(self, device_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            if device_id:
                rows = self._conn.execute(
                    "SELECT id, device_id, event_id, payload_json, attempts FROM buffered_events WHERE device_id = ? ORDER BY id ASC LIMIT ?",
                    (device_id, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT id, device_id, event_id, payload_json, attempts FROM buffered_events ORDER BY id ASC LIMIT ?",
                    (limit,),
                ).fetchall()
            out = []
            for r in rows:
                evt = json.loads(r["payload_json"])
                evt["is_buffered_replay"] = True
                out.append(
                    {
                        "row_id": r["id"],
                        "device_id": r["device_id"],
                        "event_id": r["event_id"],
                        "attempts": r["attempts"],
                        "event": evt,
                    }
                )
            return out

    def ack_events(self, device_id: str, event_ids: list[str]) -> int:
        if not event_ids:
            return 0
        with self._lock:
            placeholders = ",".join("?" for _ in event_ids)
            cur = self._conn.execute(
                f"DELETE FROM buffered_events WHERE device_id = ? AND event_id IN ({placeholders})",
                [device_id, *event_ids],
            )
            self._conn.commit()
            return cur.rowcount

    def move_to_rejected(self, device_id: str, event_id: str, event: dict[str, Any], error: str) -> None:
        now = datetime.now(UTC).isoformat()
        with self._lock:
            self._conn.execute(
                "INSERT INTO rejected_events (device_id, event_id, payload_json, error, rejected_at) VALUES (?, ?, ?, ?, ?)",
                (device_id, event_id, json.dumps(event), error[:500], now),
            )
            self._conn.execute(
                "DELETE FROM buffered_events WHERE device_id = ? AND event_id = ?",
                (device_id, event_id),
            )
            self._conn.commit()

    def mark_retry_attempt(self, device_id: str, event_ids: list[str], error: str) -> None:
        if not event_ids:
            return
        with self._lock:
            placeholders = ",".join("?" for _ in event_ids)
            self._conn.execute(
                f"UPDATE buffered_events SET attempts = attempts + 1, last_error = ? WHERE device_id = ? AND event_id IN ({placeholders})",
                [error[:500], device_id, *event_ids],
            )
            self._conn.commit()

    def count(self, device_id: str | None = None) -> int:
        with self._lock:
            if device_id:
                row = self._conn.execute(
                    "SELECT COUNT(*) AS cnt FROM buffered_events WHERE device_id = ?", (device_id,)
                ).fetchone()
            else:
                row = self._conn.execute("SELECT COUNT(*) AS cnt FROM buffered_events").fetchone()
            return int(row["cnt"])

    def rejected_count(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS cnt FROM rejected_events").fetchone()
            return int(row["cnt"])

    def close(self) -> None:
        with self._lock:
            self._conn.close()
