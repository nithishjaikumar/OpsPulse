"""Cross-process real-time broker backed by PostgreSQL LISTEN/NOTIFY.

Enables independent API and Worker processes to fan out SSE updates to browsers
without introducing Redis or Kafka. Bounded per-client queues protect memory.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import asyncpg
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.metrics import metrics

logger = get_logger(__name__)

CHANNEL_NAME = "opspulse_realtime"


async def publish_realtime(
    session: AsyncSession,
    topic: str,
    payload: dict[str, Any],
    *,
    workspace_id: str = "default",
) -> None:
    """Publish a compact workspace-scoped JSON notification over PostgreSQL NOTIFY.

    Because PostgreSQL delays NOTIFY delivery until COMMIT, clients only observe
    committed state — eliminating phantom updates on rolled-back transactions.
    """
    envelope = json.dumps(
        {
            "topic": topic,
            "workspace_id": workspace_id,
            "ts": datetime.now(UTC).isoformat(),
            "data": payload,
        },
        default=str,
        ensure_ascii=False,
    )
    # PostgreSQL NOTIFY payload limit is 8000 bytes; guard conservatively
    if len(envelope.encode("utf-8")) > 7500:
        envelope = json.dumps(
            {
                "topic": topic,
                "workspace_id": workspace_id,
                "ts": datetime.now(UTC).isoformat(),
                "data": {"id": payload.get("id"), "device_id": payload.get("device_id"), "truncated": True},
            },
            default=str,
        )
    await session.execute(
        text("SELECT pg_notify(:channel, :payload)"),
        {"channel": CHANNEL_NAME, "payload": envelope},
    )


class RealtimeBroker:
    """Manages one shared PostgreSQL LISTEN connection and workspace-isolated SSE queues."""

    def __init__(self) -> None:
        self._subscribers: dict[asyncio.Queue[str], str] = {}
        self._listener_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._conn: asyncpg.Connection | None = None

    def subscribe(self, workspace_id: str = "default") -> asyncio.Queue[str]:
        settings = get_settings()
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=settings.sse_client_queue_size)
        self._subscribers[queue] = workspace_id
        metrics.inc_sse_clients()
        return queue

    def unsubscribe(self, queue: asyncio.Queue[str]) -> None:
        if queue in self._subscribers:
            del self._subscribers[queue]
            metrics.dec_sse_clients()

    def broadcast_local(self, message: str) -> None:
        """Fan out ONLY to subscribers matching the message's workspace_id."""
        try:
            parsed = json.loads(message)
            target_ws = parsed.pop("workspace_id", "default")
            client_msg = json.dumps(parsed, default=str, ensure_ascii=False)
        except Exception:
            return
        for q, sub_ws in list(self._subscribers.items()):
            if sub_ws != target_ws:
                continue
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(client_msg)
            except asyncio.QueueFull:
                pass

    def _handle_pg_notify(
        self, connection: asyncpg.Connection, pid: int, channel: str, payload: str
    ) -> None:
        self.broadcast_local(payload)

    async def start(self) -> None:
        if self._listener_task is not None and not self._listener_task.done():
            return
        self._stop_event.clear()
        self._listener_task = asyncio.create_task(self._listen_loop(), name="pg-notify-listener")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._conn is not None and not self._conn.is_closed():
            try:
                await self._conn.close()
            except Exception:
                pass
            self._conn = None
        if self._listener_task is not None:
            self._listener_task.cancel()
            try:
                await self._listener_task
            except asyncio.CancelledError:
                pass
            self._listener_task = None

    async def _listen_loop(self) -> None:
        settings = get_settings()
        backoff = 1.0
        while not self._stop_event.is_set():
            try:
                conn = await asyncpg.connect(settings.raw_asyncpg_dsn)
                self._conn = conn
                await conn.add_listener(CHANNEL_NAME, self._handle_pg_notify)
                logger.info("PostgreSQL LISTEN broker connected", extra={"extra_fields": {"channel": CHANNEL_NAME}})
                backoff = 1.0
                # Wait until stopped or connection drops
                while not self._stop_event.is_set() and not conn.is_closed():
                    await asyncio.sleep(1.0)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "LISTEN broker disconnected; retrying",
                    extra={"extra_fields": {"error": str(exc), "retry_s": backoff}},
                )
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2.0, 15.0)
            finally:
                if self._conn is not None and not self._conn.is_closed():
                    try:
                        await self._conn.close()
                    except Exception:
                        pass
                self._conn = None


broker = RealtimeBroker()
