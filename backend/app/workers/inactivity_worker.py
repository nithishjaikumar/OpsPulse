"""Periodic device inactivity monitor worker."""

from __future__ import annotations

import asyncio
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.logging import get_logger
from app.models.entities import Device, Incident, Rule, RuleEvaluation, utcnow
from app.rules.evaluator import RuleSpec, evaluate_inactivity_rule
from app.services.incident_service import create_or_correlate_incident, touch_device_offline
from app.workers.event_worker import upsert_heartbeat

logger = get_logger(__name__)


async def run_inactivity_scan_once(
    session: AsyncSession,
    *,
    respect_startup_grace: bool = True,
    worker_started_at=None,
    workspace_id: str | None = None,
) -> int:
    """Scan enabled devices against enabled inactivity rules strictly within each workspace."""
    settings = get_settings()
    now = utcnow()
    if respect_startup_grace and worker_started_at is not None:
        uptime_s = (now - worker_started_at).total_seconds()
        if uptime_s < settings.startup_grace_seconds:
            return 0

    rule_filters = [Rule.is_enabled.is_(True), Rule.category == "inactivity"]
    dev_filters = [Device.is_enabled.is_(True)]
    if workspace_id is not None:
        rule_filters.append(Rule.workspace_id == workspace_id)
        dev_filters.append(Device.workspace_id == workspace_id)
    else:
        from datetime import timedelta

        from sqlalchemy import or_

        from app.models.entities import EvaluationWorkspace

        idle_cutoff = now - timedelta(minutes=settings.admin_demo_idle_expire_minutes)
        expired_ws_sq = select(EvaluationWorkspace.id).where(
            or_(
                EvaluationWorkspace.status != "active",
                EvaluationWorkspace.expires_at <= now,
                EvaluationWorkspace.last_active_at <= idle_cutoff,
            )
        )
        rule_filters.append(~Rule.workspace_id.in_(expired_ws_sq))
        dev_filters.append(~Device.workspace_id.in_(expired_ws_sq))

    rules = list((await session.execute(select(Rule).where(*rule_filters))).scalars().all())
    if not rules:
        return 0

    rules_by_ws: dict[str, list[Rule]] = {}
    for r in rules:
        rules_by_ws.setdefault(r.workspace_id, []).append(r)

    devices = list((await session.execute(select(Device).where(*dev_filters))).scalars().all())
    if not devices:
        return 0

    # Preload already-active inactivity incidents in ONE query so already-offline devices
    # do NOT trigger redundant cross-region writes/locks every 5 seconds.
    inact_rule_ids = [r.id for r in rules]
    existing_active = set(
        (
            await session.execute(
                select(Incident.workspace_id, Incident.device_id, Incident.rule_id).where(
                    Incident.rule_id.in_(inact_rule_ids),
                    Incident.status.in_(("open", "acknowledged")),
                    Incident.is_historical.is_(False),
                )
            )
        ).all()
    )
    triggered = 0

    for device in devices:
        ws_rules = rules_by_ws.get(device.workspace_id)
        if not ws_rules:
            continue
        has_ever_connected = device.last_contact_at is not None
        elapsed = (now - device.last_contact_at).total_seconds() if has_ever_connected else None

        for rule in ws_rules:
            spec = RuleSpec(
                category=rule.category,
                event_type=rule.event_type,
                field_path=rule.field_path,
                operator=rule.operator,
                threshold_value=rule.threshold_value,
                inactivity_seconds=rule.inactivity_seconds,
                severity=rule.severity,
                device_scope=rule.device_scope,
                location_scope=rule.location_scope,
                is_enabled=rule.is_enabled,
                version=rule.version,
                name=rule.name,
            )
            decision = evaluate_inactivity_rule(
                spec,
                device_id=device.device_id,
                location=device.location,
                seconds_since_last_contact=elapsed,
                has_ever_connected=has_ever_connected,
            )
            if not decision.in_scope or not decision.matched:
                continue

            # Fast path: device is already marked offline AND has an active incident for this rule
            if (
                device.connection_status == "offline"
                and (device.workspace_id, device.device_id, rule.id) in existing_active
            ):
                continue

            triggered += 1
            await touch_device_offline(
                session, device.device_id, decision.reason, workspace_id=device.workspace_id
            )
            corr_id = str(uuid.uuid4())
            incident, action_taken = await create_or_correlate_incident(
                session,
                device=device,
                rule=rule,
                event_row_id=None,
                event_id=None,
                occurred_at=now,
                reason=decision.reason,
                correlation_id=corr_id,
                is_historical=False,
            )
            existing_active.add((device.workspace_id, device.device_id, rule.id))
            if action_taken == "incident_created":
                session.add(
                    RuleEvaluation(
                        id=uuid.uuid4(),
                        workspace_id=device.workspace_id,
                        rule_id=rule.id,
                        rule_version=rule.version,
                        event_row_id=None,
                        device_id=device.device_id,
                        event_id=None,
                        correlation_id=corr_id,
                        field_name=decision.field_name,
                        actual_value=decision.actual_value,
                        expected_condition=decision.expected_condition,
                        matched=True,
                        is_historical=False,
                        reason=decision.reason,
                        action_taken=action_taken,
                        incident_id=incident.id,
                        evaluated_at=now,
                    )
                )

    await session.flush()
    return triggered


async def run_inactivity_worker_loop(stop_event: asyncio.Event, worker_id: str | None = None) -> None:
    from app.services.workspace_service import cleanup_expired_workspaces

    settings = get_settings()
    wid = f"{worker_id or settings.worker_id}-inactivity"
    started_at = utcnow()
    factory = get_session_factory()
    logger.info("Inactivity monitor started", extra={"extra_fields": {"worker_id": wid}})

    ticks = 0
    while not stop_event.is_set():
        try:
            async with factory() as session:
                count = await run_inactivity_scan_once(
                    session, respect_startup_grace=True, worker_started_at=started_at
                )
                ticks += 1
                # Periodically purge expired evaluation workspaces (~every 60s)
                if ticks % 12 == 0:
                    await cleanup_expired_workspaces(session)
                await upsert_heartbeat(
                    session,
                    wid,
                    "inactivity",
                    status="running",
                    inc_processed=count,
                    started_at=started_at,
                )
                await session.commit()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("Inactivity monitor error", extra={"extra_fields": {"error": str(exc)}})

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=settings.inactivity_check_interval_seconds)
        except TimeoutError:
            pass
