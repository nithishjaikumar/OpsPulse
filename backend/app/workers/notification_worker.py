"""Independent notification outbox delivery worker."""

from __future__ import annotations

import asyncio
from datetime import timedelta

from sqlalchemy import or_, select, update

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.logging import get_logger
from app.models.entities import NotificationOutbox, utcnow
from app.realtime.broker import publish_realtime
from app.services.notification_service import deliver_outbox_item
from app.workers.event_worker import compute_backoff_seconds, upsert_heartbeat

logger = get_logger(__name__)


async def process_outbox_batch(worker_id: str, limit: int = 10) -> tuple[int, int]:
    """Claim and deliver up to `limit` pending/retry-due notification outbox items."""
    factory = get_session_factory()
    now = utcnow()
    lease_until = now + timedelta(seconds=30)

    from app.models.entities import EvaluationWorkspace

    async with factory() as session:
        expired_ws_sq = select(EvaluationWorkspace.id).where(
            or_(EvaluationWorkspace.status != "active", EvaluationWorkspace.expires_at <= now)
        )
        stmt = (
            select(NotificationOutbox)
            .where(
                or_(
                    NotificationOutbox.status.in_(["pending", "retry_scheduled"])
                    & (NotificationOutbox.next_retry_at <= now),
                    (NotificationOutbox.status == "processing") & (NotificationOutbox.lease_expires_at < now),
                ),
                ~NotificationOutbox.workspace_id.in_(expired_ws_sq),
            )
            .order_by(NotificationOutbox.created_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        items = list((await session.execute(stmt)).scalars().all())
        claimed_ids = []
        for item in items:
            item.status = "processing"
            item.worker_id = worker_id
            item.attempt_count = (item.attempt_count or 0) + 1
            item.lease_expires_at = lease_until
            claimed_ids.append(item.id)
        await session.commit()

    delivered = 0
    failed = 0
    for item_id in claimed_ids:
        async with factory() as session:
            item = (
                await session.execute(
                    select(NotificationOutbox).where(NotificationOutbox.id == item_id).with_for_update()
                )
            ).scalar_one_or_none()
            if item is None:
                continue
            ok, err = await deliver_outbox_item(session, item)
            done_at = utcnow()
            if ok:
                item.status = "delivered"
                item.delivered_at = done_at
                item.last_error = None
                item.lease_expires_at = None
                delivered += 1
                await publish_realtime(
                    session,
                    "notification.created",
                    {
                        "outbox_id": str(item.id),
                        "incident_id": str(item.incident_id) if item.incident_id else None,
                        "recipient_operator_id": str(item.recipient_operator_id)
                        if item.recipient_operator_id
                        else None,
                        "title": item.title,
                        "severity": item.severity,
                    },
                    workspace_id=item.workspace_id,
                )
            else:
                failed += 1
                exhausted = item.attempt_count >= item.max_attempts
                delay = compute_backoff_seconds(item.attempt_count, base=1.5, cap=60.0)
                await session.execute(
                    update(NotificationOutbox)
                    .where(NotificationOutbox.id == item_id)
                    .values(
                        status="dead_letter" if exhausted else "retry_scheduled",
                        next_retry_at=done_at + timedelta(seconds=delay),
                        last_error=(err or "Unknown delivery error")[:1000],
                        lease_expires_at=None,
                    )
                )
            await session.commit()
    return delivered, failed


async def run_notification_worker_loop(stop_event: asyncio.Event, worker_id: str | None = None) -> None:
    settings = get_settings()
    wid = f"{worker_id or settings.worker_id}-notifier"
    started_at = utcnow()
    factory = get_session_factory()
    logger.info("Notification worker started", extra={"extra_fields": {"worker_id": wid}})

    last_hb = 0.0
    loop = asyncio.get_running_loop()
    while not stop_event.is_set():
        try:
            delivered, failed = await process_outbox_batch(wid, limit=10)
            now_mono = loop.time()
            if delivered or failed or (now_mono - last_hb >= 5.0):
                async with factory() as s:
                    await upsert_heartbeat(
                        s,
                        wid,
                        "notification",
                        status="running",
                        inc_processed=delivered,
                        inc_failed=failed,
                        started_at=started_at,
                    )
                    await s.commit()
                last_hb = now_mono
            if delivered == 0 and failed == 0:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=0.5)
                except TimeoutError:
                    pass
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("Notification worker error", extra={"extra_fields": {"error": str(exc)}})
            await asyncio.sleep(1.0)
