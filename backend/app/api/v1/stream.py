"""Authenticated Server-Sent Events (SSE) endpoint for real-time dashboard updates."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.api.deps import get_current_operator
from app.core.config import get_settings
from app.models.entities import Operator
from app.realtime.broker import broker

router = APIRouter(prefix="/stream", tags=["stream"])


@router.get("")
async def event_stream(
    request: Request,
    operator: Operator = Depends(get_current_operator),
) -> StreamingResponse:
    """Stream workspace-isolated real-time events, devices, incidents, and notifications."""
    settings = get_settings()
    queue = broker.subscribe(operator.workspace_id)

    async def generator() -> AsyncGenerator[str, None]:
        try:
            hello = json.dumps(
                {
                    "topic": "stream.connected",
                    "ts": datetime.now(UTC).isoformat(),
                    "data": {"operator": operator.username},
                }
            )
            yield f"event: message\ndata: {hello}\n\n"

            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=settings.sse_heartbeat_seconds)
                    yield f"event: message\ndata: {msg}\n\n"
                except TimeoutError:
                    hb = json.dumps(
                        {"topic": "heartbeat", "ts": datetime.now(UTC).isoformat(), "data": {}}
                    )
                    yield f": heartbeat {hb}\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            broker.unsubscribe(queue)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
