"""Incident correlation, lifecycle state transitions, and atomic notification outbox creation."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models.entities import (
    Device,
    Incident,
    IncidentEvent,
    NotificationOutbox,
    Operator,
    Rule,
    utcnow,
)
from app.realtime.broker import publish_realtime
from app.services.audit_service import record_activity

logger = get_logger(__name__)

# Permitted state transitions validated strictly on the backend
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "open": {"acknowledged", "resolved"},
    "acknowledged": {"resolved"},
    "resolved": set(),
}


def build_rule_snapshot(rule: Rule) -> dict[str, Any]:
    return {
        "name": rule.name,
        "category": rule.category,
        "version": rule.version,
        "event_type": rule.event_type,
        "field_path": rule.field_path,
        "operator": rule.operator,
        "threshold_value": rule.threshold_value,
        "inactivity_seconds": rule.inactivity_seconds,
        "severity": rule.severity,
        "device_scope": rule.device_scope,
        "location_scope": rule.location_scope,
    }


async def _resolve_notification_recipients(
    session: AsyncSession, rule: Rule
) -> list[Operator]:
    """Return target operators strictly inside rule.workspace_id."""
    ws = rule.workspace_id
    if rule.notify_operator_ids:
        uuids: list[uuid.UUID] = []
        for raw in rule.notify_operator_ids:
            try:
                uuids.append(uuid.UUID(str(raw)))
            except ValueError:
                continue
        if uuids:
            res = await session.execute(
                select(Operator).where(
                    Operator.workspace_id == ws,
                    Operator.id.in_(uuids),
                    Operator.is_active.is_(True),
                )
            )
            found = list(res.scalars().all())
            if found:
                return found

    allowed_roles = ["admin_demo"] if ws != "default" else ["admin", "operator"]
    res = await session.execute(
        select(Operator)
        .where(
            Operator.workspace_id == ws,
            Operator.is_active.is_(True),
            Operator.role.in_(allowed_roles),
        )
        .order_by(Operator.created_at.asc())
        .limit(5)
    )
    return list(res.scalars().all())


async def create_or_correlate_incident(
    session: AsyncSession,
    *,
    device: Device,
    rule: Rule,
    event_row_id: uuid.UUID | None,
    event_id: str | None,
    occurred_at: datetime,
    reason: str,
    correlation_id: str,
    is_historical: bool = False,
    publish_notify: bool = True,
) -> tuple[Incident, str]:
    """Atomically create or correlate an active incident for (device_id, rule_id).

    Returns (incident, action_taken) where action_taken is one of:
    - 'incident_created'
    - 'incident_correlated'
    - 'historical_incident_created'

    Uses PostgreSQL partial unique index:
    uq_active_incident_device_rule ON incidents (device_id, rule_id)
      WHERE status IN ('open', 'acknowledged') AND is_historical = FALSE
    """
    now = utcnow()
    ws = device.workspace_id
    title = f"{rule.name} — {device.device_id}"
    if is_historical:
        title = f"[Historical] {title}"

    # Historical delayed readings are recorded separately for audit purposes so they never
    # reopen or pollute an active live incident.
    if is_historical:
        incident = Incident(
            id=uuid.uuid4(),
            workspace_id=ws,
            device_id=device.device_id,
            rule_id=rule.id,
            rule_version=rule.version,
            rule_snapshot=build_rule_snapshot(rule),
            title=title,
            description=f"Delayed/replayed historical event violation: {reason}",
            severity=rule.severity,
            status="resolved",
            is_historical=True,
            first_occurred_at=occurred_at,
            last_occurred_at=occurred_at,
            created_at=now,
            resolved_at=now,
            occurrence_count=1,
            resolution_notes="Auto-archived as historical violation from delayed/replayed event.",
            last_event_id=event_id,
        )
        session.add(incident)
        await session.flush()
        if event_row_id and event_id:
            await session.execute(
                pg_insert(IncidentEvent)
                .values(
                    id=uuid.uuid4(),
                    workspace_id=ws,
                    incident_id=incident.id,
                    event_row_id=event_row_id,
                    device_id=device.device_id,
                    event_id=event_id,
                    linked_at=now,
                )
                .on_conflict_do_nothing(index_elements=["incident_id", "event_row_id"])
            )
        await record_activity(
            session,
            workspace_id=ws,
            actor_type="worker",
            actor_name="rules-engine",
            action="incident.historical_recorded",
            resource_type="incident",
            resource_id=str(incident.id),
            details={"device_id": device.device_id, "rule_name": rule.name, "reason": reason},
            correlation_id=correlation_id,
        )
        return incident, "historical_incident_created"

    # Attempt conflict-safe active incident insert
    candidate_id = uuid.uuid4()
    insert_stmt = (
        pg_insert(Incident)
        .values(
            id=candidate_id,
            workspace_id=ws,
            device_id=device.device_id,
            rule_id=rule.id,
            rule_version=rule.version,
            rule_snapshot=build_rule_snapshot(rule),
            title=title,
            description=reason,
            severity=rule.severity,
            status="open",
            is_historical=False,
            first_occurred_at=occurred_at,
            last_occurred_at=occurred_at,
            created_at=now,
            occurrence_count=1,
            last_event_id=event_id,
        )
        .on_conflict_do_nothing(
            index_elements=["workspace_id", "device_id", "rule_id"],
            index_where=text("status IN ('open', 'acknowledged') AND is_historical = FALSE"),
        )
        .returning(Incident.id)
    )
    created_id = (await session.execute(insert_stmt)).scalar_one_or_none()

    if created_id is not None:
        incident = (
            await session.execute(select(Incident).where(Incident.id == created_id))
        ).scalar_one()

        if event_row_id and event_id:
            await session.execute(
                pg_insert(IncidentEvent)
                .values(
                    id=uuid.uuid4(),
                    workspace_id=ws,
                    incident_id=incident.id,
                    event_row_id=event_row_id,
                    device_id=device.device_id,
                    event_id=event_id,
                    linked_at=now,
                )
                .on_conflict_do_nothing(index_elements=["incident_id", "event_row_id"])
            )

        await record_activity(
            session,
            workspace_id=ws,
            actor_type="worker",
            actor_name="rules-engine",
            action="incident.created",
            resource_type="incident",
            resource_id=str(incident.id),
            details={
                "device_id": device.device_id,
                "rule_name": rule.name,
                "severity": rule.severity,
                "reason": reason,
            },
            correlation_id=correlation_id,
        )

        # Atomic notification outbox insertion in the same transaction
        if rule.notify_on_trigger:
            recipients = await _resolve_notification_recipients(session, rule)
            for op_user in recipients:
                session.add(
                    NotificationOutbox(
                        id=uuid.uuid4(),
                        workspace_id=ws,
                        incident_id=incident.id,
                        recipient_operator_id=op_user.id,
                        destination=op_user.email,
                        channel="in_app",
                        title=f"[{rule.severity.upper()}] {title}",
                        message=f"{reason} (Location: {device.location})",
                        severity=rule.severity,
                        status="pending",
                        attempt_count=0,
                        max_attempts=5,
                        next_retry_at=now,
                        created_at=now,
                        metadata_json={"device_id": device.device_id, "rule_id": str(rule.id)},
                    )
                )

        if publish_notify:
            await publish_realtime(
                session,
                "incident.created",
                {
                    "id": str(incident.id),
                    "device_id": incident.device_id,
                    "rule_id": str(incident.rule_id),
                    "title": incident.title,
                    "severity": incident.severity,
                    "status": incident.status,
                    "occurrence_count": incident.occurrence_count,
                    "last_occurred_at": incident.last_occurred_at.isoformat(),
                },
                workspace_id=ws,
            )
        return incident, "incident_created"

    # Existing active incident — lock and correlate idempotently
    existing = (
        await session.execute(
            select(Incident)
            .where(
                Incident.workspace_id == ws,
                Incident.device_id == device.device_id,
                Incident.rule_id == rule.id,
                Incident.status.in_(["open", "acknowledged"]),
                Incident.is_historical.is_(False),
            )
            .with_for_update()
        )
    ).scalar_one()

    newly_linked = False
    if event_row_id and event_id:
        link_stmt = (
            pg_insert(IncidentEvent)
            .values(
                id=uuid.uuid4(),
                workspace_id=ws,
                incident_id=existing.id,
                event_row_id=event_row_id,
                device_id=device.device_id,
                event_id=event_id,
                linked_at=now,
            )
            .on_conflict_do_nothing(index_elements=["incident_id", "event_row_id"])
            .returning(IncidentEvent.id)
        )
        newly_linked = (await session.execute(link_stmt)).scalar_one_or_none() is not None
    else:
        # Inactivity monitor periodic re-match
        newly_linked = True

    if newly_linked:
        existing.occurrence_count = existing.occurrence_count + 1
        if occurred_at < existing.first_occurred_at:
            existing.first_occurred_at = occurred_at
        if occurred_at >= existing.last_occurred_at:
            existing.last_occurred_at = occurred_at
            existing.description = reason
            if event_id:
                existing.last_event_id = event_id
        await session.flush()

        if publish_notify:
            await publish_realtime(
                session,
                "incident.updated",
                {
                    "id": str(existing.id),
                    "device_id": existing.device_id,
                    "status": existing.status,
                    "severity": existing.severity,
                    "occurrence_count": existing.occurrence_count,
                    "last_occurred_at": existing.last_occurred_at.isoformat(),
                },
                workspace_id=ws,
            )

    return existing, "incident_correlated"


async def acknowledge_incident(
    session: AsyncSession,
    incident_id: uuid.UUID,
    operator: Operator,
    notes: str | None = None,
) -> tuple[Incident | None, str | None]:
    """Acknowledge an open incident strictly within operator.workspace_id."""
    stmt = (
        select(Incident)
        .where(Incident.id == incident_id, Incident.workspace_id == operator.workspace_id)
        .with_for_update()
    )
    incident = (await session.execute(stmt)).scalar_one_or_none()
    if incident is None:
        return None, "Incident not found"

    if incident.status == "acknowledged":
        return incident, None  # Idempotent no-op

    if incident.status == "resolved":
        return incident, "Cannot acknowledge an already resolved incident."

    now = utcnow()
    incident.status = "acknowledged"
    incident.acknowledged_at = now
    incident.acknowledged_by_id = operator.id
    await session.flush()

    await record_activity(
        session,
        workspace_id=operator.workspace_id,
        actor_type="operator",
        actor_id=str(operator.id),
        actor_name=operator.full_name,
        action="incident.acknowledged",
        resource_type="incident",
        resource_id=str(incident.id),
        details={"notes": notes or "", "device_id": incident.device_id},
    )
    await publish_realtime(
        session,
        "incident.updated",
        {
            "id": str(incident.id),
            "device_id": incident.device_id,
            "status": incident.status,
            "acknowledged_at": now.isoformat(),
            "acknowledged_by_name": operator.full_name,
        },
        workspace_id=operator.workspace_id,
    )
    return incident, None


async def resolve_incident(
    session: AsyncSession,
    incident_id: uuid.UUID,
    operator: Operator,
    notes: str | None = None,
) -> tuple[Incident | None, str | None]:
    """Resolve an open or acknowledged incident strictly within operator.workspace_id."""
    stmt = (
        select(Incident)
        .where(Incident.id == incident_id, Incident.workspace_id == operator.workspace_id)
        .with_for_update()
    )
    incident = (await session.execute(stmt)).scalar_one_or_none()
    if incident is None:
        return None, "Incident not found"

    if incident.status == "resolved":
        if notes and not incident.resolution_notes:
            incident.resolution_notes = notes
            await session.flush()
        return incident, None  # Idempotent no-op

    now = utcnow()
    incident.status = "resolved"
    incident.resolved_at = now
    incident.resolved_by_id = operator.id
    if notes:
        incident.resolution_notes = notes
    await session.flush()

    await record_activity(
        session,
        workspace_id=operator.workspace_id,
        actor_type="operator",
        actor_id=str(operator.id),
        actor_name=operator.full_name,
        action="incident.resolved",
        resource_type="incident",
        resource_id=str(incident.id),
        details={"notes": notes or "", "device_id": incident.device_id},
    )
    await publish_realtime(
        session,
        "incident.resolved",
        {
            "id": str(incident.id),
            "device_id": incident.device_id,
            "status": incident.status,
            "resolved_at": now.isoformat(),
            "resolved_by_name": operator.full_name,
        },
        workspace_id=operator.workspace_id,
    )
    return incident, None


async def touch_device_offline(
    session: AsyncSession,
    device_id: str,
    reason: str,
    *,
    workspace_id: str = "default",
) -> None:
    """Safely mark an online device offline and log connection transition."""
    res = await session.execute(
        update(Device)
        .where(
            Device.workspace_id == workspace_id,
            Device.device_id == device_id,
            Device.connection_status != "offline",
        )
        .values(connection_status="offline", last_status_change_at=utcnow())
        .returning(Device.connection_status)
    )
    if res.scalar_one_or_none() is not None:
        from app.models.entities import DeviceConnectionHistory

        now = utcnow()
        session.add(
            DeviceConnectionHistory(
                workspace_id=workspace_id,
                device_id=device_id,
                previous_status="online",
                new_status="offline",
                reason=reason,
                changed_at=now,
            )
        )
        await publish_realtime(
            session,
            "device.status_changed",
            {
                "device_id": device_id,
                "previous_status": "online",
                "connection_status": "offline",
                "changed_at": now.isoformat(),
                "reason": reason,
            },
            workspace_id=workspace_id,
        )
