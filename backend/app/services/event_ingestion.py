"""Event ingestion with DB-enforced idempotency, conflict checks, and atomic job creation.

Guarantee:
- At-least-once network delivery with idempotent storage & processing effects.
- UNIQUE(device_id, event_id) enforced by PostgreSQL prevents races under concurrent duplicates.
- Reusing an event_id with a materially different payload_hash returns status='conflict' (409).
- Event row and its processing EventJob row are committed atomically in one transaction.
- Delayed / out-of-order events NEVER overwrite newer device telemetry state.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.metrics import metrics
from app.models.entities import Device, DeviceConnectionHistory, Event, EventJob, utcnow
from app.realtime.broker import publish_realtime
from app.schemas.event import EventIn, EventIngestResult

logger = get_logger(__name__)


def compute_payload_hash(event: EventIn) -> str:
    canonical = json.dumps(
        {
            "event_type": event.event_type,
            "occurred_at": event.occurred_at.astimezone(UTC).isoformat(),
            "schema_version": event.schema_version,
            "payload": event.payload,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _is_newer_reading(
    incoming_occurred_at: datetime,
    incoming_seq: int | None,
    incoming_event_id: str,
    device: Device,
) -> bool:
    """Deterministic ordering: (occurred_at, COALESCE(device_seq, -1), event_id)."""
    if device.last_event_occurred_at is None:
        return True
    cur_tuple = (
        device.last_event_occurred_at.astimezone(UTC),
        device.last_event_seq if device.last_event_seq is not None else -1,
        device.last_event_id or "",
    )
    new_tuple = (
        incoming_occurred_at.astimezone(UTC),
        incoming_seq if incoming_seq is not None else -1,
        incoming_event_id,
    )
    return new_tuple > cur_tuple


async def ingest_single_event(
    session: AsyncSession,
    event_in: EventIn,
    *,
    device: Device,
    correlation_id: str | None = None,
    publish_notify: bool = True,
) -> EventIngestResult:
    settings = get_settings()
    now = utcnow()
    corr_id = correlation_id or str(uuid.uuid4())
    payload_hash = compute_payload_hash(event_in)

    # Acquire device row lock FIRST (strict lock ordering before INSERT INTO events)
    # strictly within the device's workspace_id.
    ws = device.workspace_id
    locked_dev = (
        await session.execute(
            select(Device)
            .where(Device.workspace_id == ws, Device.device_id == device.device_id)
            .with_for_update()
        )
    ).scalar_one()

    # Determine if event is delayed relative to server receipt OR older than device's latest reading
    age_seconds = (now - event_in.occurred_at.astimezone(UTC)).total_seconds()
    older_than_latest = (
        locked_dev.last_event_occurred_at is not None
        and event_in.occurred_at.astimezone(UTC) < locked_dev.last_event_occurred_at.astimezone(UTC)
    )
    is_delayed = (
        age_seconds > settings.delayed_event_threshold_seconds
        or older_than_latest
        or event_in.is_buffered_replay
    )

    new_row_id = uuid.uuid4()
    stmt = (
        pg_insert(Event)
        .values(
            id=new_row_id,
            workspace_id=ws,
            event_id=event_in.event_id,
            device_id=event_in.device_id,
            event_type=event_in.event_type,
            occurred_at=event_in.occurred_at.astimezone(UTC),
            received_at=now,
            schema_version=event_in.schema_version,
            payload=event_in.payload,
            payload_hash=payload_hash,
            device_seq=event_in.device_seq,
            is_delayed=is_delayed,
            is_buffered_replay=event_in.is_buffered_replay,
            simulation_meta=event_in.simulation_meta,
            correlation_id=corr_id,
            processing_status="pending",
        )
        .on_conflict_do_nothing(index_elements=["workspace_id", "device_id", "event_id"])
        .returning(Event.id)
    )
    inserted_id = (await session.execute(stmt)).scalar_one_or_none()

    if inserted_id is None:
        # Conflict: verify whether identical duplicate or materially different payload
        existing_res = await session.execute(
            select(Event).where(
                Event.workspace_id == ws,
                Event.device_id == event_in.device_id,
                Event.event_id == event_in.event_id,
            )
        )
        existing = existing_res.scalar_one()
        if existing.payload_hash == payload_hash:
            metrics.record_duplicate()
            logger.info(
                "Duplicate event acknowledged idempotently",
                extra={"device_id": event_in.device_id, "event_id": event_in.event_id, "request_id": corr_id},
            )
            return EventIngestResult(
                event_id=existing.event_id,
                device_id=existing.device_id,
                status="duplicate",
                row_id=existing.id,
                received_at=existing.received_at,
                is_delayed=existing.is_delayed,
                correlation_id=existing.correlation_id,
            )
        metrics.record_conflict()
        logger.warning(
            "Event ID conflict detected with differing payload hash",
            extra={"device_id": event_in.device_id, "event_id": event_in.event_id, "request_id": corr_id},
        )
        return EventIngestResult(
            event_id=event_in.event_id,
            device_id=event_in.device_id,
            status="conflict",
            row_id=existing.id,
            received_at=existing.received_at,
            is_delayed=existing.is_delayed,
            correlation_id=corr_id,
            error="event_id was already accepted for this device with a different payload.",
            error_code="EVENT_ID_CONFLICT",
        )

    # Atomic job creation in the SAME transaction as event insertion
    job_id = uuid.uuid4()
    job = EventJob(
        id=job_id,
        workspace_id=ws,
        event_row_id=inserted_id,
        device_id=event_in.device_id,
        event_id=event_in.event_id,
        status="pending",
        attempt_count=0,
        max_attempts=settings.job_max_attempts,
        created_at=now,
        next_retry_at=now,
        lease_token=0,
    )
    session.add(job)

    prev_status = locked_dev.connection_status
    locked_dev.last_contact_at = now
    if event_in.event_type == "heartbeat":
        locked_dev.last_heartbeat_at = now

    status_changed = False
    if prev_status != "online":
        locked_dev.connection_status = "online"
        locked_dev.last_status_change_at = now
        status_changed = True
        session.add(
            DeviceConnectionHistory(
                workspace_id=ws,
                device_id=locked_dev.device_id,
                previous_status=prev_status,
                new_status="online",
                reason=f"Received event '{event_in.event_type}' ({event_in.event_id})",
                changed_at=now,
            )
        )

    # Only update latest_telemetry when the reading is strictly newer by deterministic ordering
    if _is_newer_reading(event_in.occurred_at, event_in.device_seq, event_in.event_id, locked_dev):
        merged = dict(locked_dev.latest_telemetry or {})
        for k, v in event_in.payload.items():
            merged[k] = v
        merged["last_event_type"] = event_in.event_type
        merged["last_event_occurred_at"] = event_in.occurred_at.astimezone(UTC).isoformat()
        locked_dev.latest_telemetry = merged
        locked_dev.last_event_occurred_at = event_in.occurred_at.astimezone(UTC)
        locked_dev.last_event_seq = event_in.device_seq
        locked_dev.last_event_id = event_in.event_id

    await session.flush()
    metrics.record_accepted()

    if publish_notify:
        await publish_realtime(
            session,
            "event.accepted",
            {
                "id": str(inserted_id),
                "event_id": event_in.event_id,
                "device_id": event_in.device_id,
                "event_type": event_in.event_type,
                "occurred_at": event_in.occurred_at.astimezone(UTC).isoformat(),
                "received_at": now.isoformat(),
                "payload": event_in.payload,
                "is_delayed": is_delayed,
                "is_buffered_replay": event_in.is_buffered_replay,
                "processing_status": "pending",
                "correlation_id": corr_id,
            },
            workspace_id=ws,
        )
        if status_changed:
            await publish_realtime(
                session,
                "device.status_changed",
                {
                    "device_id": locked_dev.device_id,
                    "previous_status": prev_status,
                    "connection_status": "online",
                    "last_contact_at": now.isoformat(),
                },
                workspace_id=ws,
            )

    return EventIngestResult(
        event_id=event_in.event_id,
        device_id=event_in.device_id,
        status="accepted",
        row_id=inserted_id,
        job_id=job_id,
        received_at=now,
        is_delayed=is_delayed,
        correlation_id=corr_id,
    )
