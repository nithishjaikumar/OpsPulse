"""Periodic device inactivity monitor worker."""

from __future__ import annotations

import asyncio
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.logging import get_logger
from app.models.entities import Device, Rule, RuleEvaluation, utcnow
from app.rules.evaluator import RuleSpec, evaluate_inactivity_rule
from app.services.incident_service import create_or_correlate_incident, touch_device_offline
from app.workers.event_worker import upsert_heartbeat

logger = get_logger(__name__)


async def run_inactivity_scan_once(
    session: AsyncSession,
    *,
    respect_startup_grace: bool = True,
    worker_started_at=None,
) -> int:
    """Scan enabled devices against enabled inactivity rules. Returns triggered count."""
    settings = get_settings()
    now = utcnow()
    if respect_startup_grace and worker_started_at is not None:
        uptime_s = (now - worker_started_at).total_seconds()
        if uptime_s < settings.startup_grace_seconds:
            return 0

    rules_res = await session.execute(
        select(Rule).where(Rule.is_enabled.is_(True), Rule.category == "inactivity")
    )
    rules = list(rules_res.scalars().all())
    if not rules:
        return 0

    devices_res = await session.execute(select(Device).where(Device.is_enabled.is_(True)))
    devices = list(devices_res.scalars().all())
    triggered = 0

    for device in devices:
        has_ever_connected = device.last_contact_at is not None
        elapsed = (now - device.last_contact_at).total_seconds() if has_ever_connected else None

        for rule in rules:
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

            triggered += 1
            await touch_device_offline(session, device.device_id, decision.reason)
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
            if action_taken == "incident_created":
                session.add(
                    RuleEvaluation(
                        id=uuid.uuid4(),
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
    settings = get_settings()
    wid = f"{worker_id or settings.worker_id}-inactivity"
    started_at = utcnow()
    factory = get_session_factory()
    logger.info("Inactivity monitor started", extra={"extra_fields": {"worker_id": wid}})

    while not stop_event.is_set():
        try:
            async with factory() as session:
                count = await run_inactivity_scan_once(
                    session, respect_startup_grace=True, worker_started_at=started_at
                )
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
