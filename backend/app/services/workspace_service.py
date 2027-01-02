"""Server-owned evaluation workspace lifecycle: creation, seeding, reset, and expiry cleanup.

Security guarantees:
- All workspace IDs are generated server-side with cryptographic randomness ('eval-<12 hex>').
- The owner workspace ('default') can NEVER be reset or deleted by cleanup/reset helpers.
- Seeding reuses real device registration, event ingestion, incident correlation, and audit services.
- All notification rows created inside evaluation workspaces are strictly simulated in-app only.
"""

from __future__ import annotations

import hashlib
import json
import random
import secrets
import uuid
from datetime import timedelta

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import hash_password
from app.models.entities import (
    ActivityLog,
    Device,
    DeviceConnectionHistory,
    EvaluationWorkspace,
    Event,
    EventJob,
    Incident,
    IncidentCorrelation,
    IncidentEvent,
    Notification,
    NotificationOutbox,
    Operator,
    Rule,
    RuleEvaluation,
    utcnow,
)
from app.rules.evaluator import RuleSpec, evaluate_event_rule
from app.schemas.device import DeviceCreate
from app.schemas.event import EventIn
from app.services.audit_service import record_activity
from app.services.device_service import register_device
from app.services.event_ingestion import ingest_single_event
from app.services.incident_service import (
    acknowledge_incident,
    create_or_correlate_incident,
    resolve_incident,
)

logger = get_logger(__name__)

DEFAULT_WORKSPACE_ID = "default"

# Tables deleted strictly WHERE workspace_id = :wid during reset/expiry cleanup
_WORKSPACE_DELETE_ORDER = [
    Notification,
    NotificationOutbox,
    RuleEvaluation,
    IncidentEvent,
    Incident,
    IncidentCorrelation,
    EventJob,
    Event,
    DeviceConnectionHistory,
    Rule,
    Device,
    ActivityLog,
]

EVAL_DEVICES = [
    ("eval-amd-01", "Solar UPS Backup Node", "power_unit", "Ahmedabad", "gw-amd-eval"),
    ("eval-blr-01", "Server Rack A1 Thermal", "thermal_sensor", "Bengaluru DC1", "gw-blr-eval"),
    ("eval-blr-02", "Core Switch UPS Monitor", "power_unit", "Bengaluru DC1", "gw-blr-eval"),
    ("eval-chn-01", "DC Cooling Unit South-01", "hvac_controller", "Chennai", "gw-chn-eval"),
    ("eval-chn-02", "Harbor Relay Gateway 02", "edge_gateway", "Chennai", "gw-chn-eval"),
    ("eval-del-01", "Rooftop Relay Node 01", "edge_gateway", "Delhi North", "gw-del-eval"),
    ("eval-gur-01", "CyberHub Edge Node 01", "edge_gateway", "Gurugram", "gw-gur-eval"),
    ("eval-hyd-01", "Core Chiller Sensor 01", "thermal_sensor", "Hyderabad", "gw-hyd-eval"),
    ("eval-hyd-02", "HITEC Edge Gateway 02", "edge_gateway", "Hyderabad", "gw-hyd-eval"),
    ("eval-ind-01", "Indore Edge Relay 01", "edge_gateway", "Indore", "gw-ind-eval"),
    ("eval-jai-01", "Jaipur Substation UPS", "power_unit", "Jaipur", "gw-jai-eval"),
    ("eval-koc-01", "Coastal Humidity Thermal", "thermal_sensor", "Kochi", "gw-koc-eval"),
    ("eval-kol-01", "Rack Thermal Monitor K1", "thermal_sensor", "Kolkata", "gw-kol-eval"),
    ("eval-mum-01", "Edge Gateway West-01", "edge_gateway", "Mumbai Hub", "gw-mum-eval"),
    ("eval-mum-02", "HVAC Chiller Unit 02", "hvac_controller", "Mumbai Hub", "gw-mum-eval"),
    ("eval-noi-01", "Noida Campus HVAC-01", "hvac_controller", "Noida", "gw-noi-eval"),
    ("eval-pun-01", "Server Rack P1 Thermal", "thermal_sensor", "Pune", "gw-pun-eval"),
    ("eval-pun-02", "UPS Power Unit Pune-02", "power_unit", "Pune", "gw-pun-eval"),
]

# Offline evaluation devices (receive a real historical event 4m ago so inactivity rule marks them offline honestly)
EVAL_OFFLINE_DEVICE_IDS = {"eval-del-01", "eval-ind-01"}

EVAL_RULES = [
    {
        "name": "High Temperature Critical",
        "description": "Triggers a critical incident whenever temperature_c > 80°C.",
        "category": "threshold",
        "event_type": "temperature",
        "field_path": "temperature_c",
        "operator": "gt",
        "threshold_value": 80.0,
        "severity": "critical",
    },
    {
        "name": "Elevated Temperature Warning",
        "description": "Triggers a warning incident when temperature_c >= 70°C.",
        "category": "threshold",
        "event_type": "temperature",
        "field_path": "temperature_c",
        "operator": "gte",
        "threshold_value": 70.0,
        "severity": "warning",
    },
    {
        "name": "Low Battery Warning",
        "description": "Alerts when battery level drops below 20%.",
        "category": "threshold",
        "event_type": "battery",
        "field_path": "battery_pct",
        "operator": "lt",
        "threshold_value": 20.0,
        "severity": "warning",
    },
    {
        "name": "Device Inactivity (60s)",
        "description": "Marks a device offline and raises an incident after 60s without contact.",
        "category": "inactivity",
        "inactivity_seconds": 60,
        "severity": "warning",
    },
]


def _guard_non_default(workspace_id: str) -> None:
    if not workspace_id or workspace_id == DEFAULT_WORKSPACE_ID or not workspace_id.startswith("eval-"):
        raise ValueError("Refusing to mutate protected or invalid workspace.")


async def prune_workspace_events(
    session: AsyncSession,
    workspace_id: str,
    target_max: int,
) -> int:
    """Safely prune oldest processed synthetic events strictly within an evaluation workspace.

    Guarantees:
    - Never touches the owner workspace ('default') or any other workspace.
    - Never deletes pending/processing events, active/retry/DLQ jobs, incident-linked events,
      matched rule-evaluation evidence, or user-submitted/Chaos Lab events.
    - Deletes only oldest baseline_history or eval_workspace_simulator events.
    """
    _guard_non_default(workspace_id)
    total = int(
        (await session.execute(select(func.count(Event.id)).where(Event.workspace_id == workspace_id))).scalar_one()
    )
    if total <= target_max:
        return 0
    excess = total - target_max
    res = await session.execute(
        text(
            """
            DELETE FROM events
            WHERE workspace_id = :wid
              AND id IN (
                SELECT e.id
                FROM events e
                WHERE e.workspace_id = :wid
                  AND e.processing_status = 'processed'
                  AND (
                    e.simulation_meta->>'kind' = 'baseline_history'
                    OR e.simulation_meta->>'source' = 'eval_workspace_simulator'
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM incident_events ie
                    WHERE ie.workspace_id = :wid AND ie.event_row_id = e.id
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM rule_evaluations re
                    WHERE re.workspace_id = :wid AND re.event_row_id = e.id AND re.matched = true
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM event_jobs j
                    WHERE j.workspace_id = :wid
                      AND j.event_row_id = e.id
                      AND j.status IN ('pending', 'processing', 'retry_scheduled', 'dead_letter')
                  )
                ORDER BY e.received_at ASC
                LIMIT :lim
              )
            """
        ),
        {"wid": workspace_id, "lim": excess},
    )
    return int(res.rowcount or 0)


async def cleanup_expired_workspaces(session: AsyncSession) -> int:
    """Purge expired evaluation workspaces and their isolated rows. Never touches 'default'."""
    now = utcnow()
    expired_ids = list(
        (
            await session.execute(
                select(EvaluationWorkspace.id).where(
                    EvaluationWorkspace.id != DEFAULT_WORKSPACE_ID,
                    EvaluationWorkspace.id.like("eval-%"),
                    EvaluationWorkspace.expires_at <= now,
                )
            )
        )
        .scalars()
        .all()
    )
    if not expired_ids:
        return 0

    for wid in expired_ids:
        _guard_non_default(wid)
        for model in _WORKSPACE_DELETE_ORDER:
            await session.execute(delete(model).where(model.workspace_id == wid))
        await session.execute(
            delete(Operator).where(Operator.workspace_id == wid, Operator.role == "admin_demo")
        )
        await session.execute(delete(EvaluationWorkspace).where(EvaluationWorkspace.id == wid))

    await session.flush()
    logger.info("Cleaned up expired evaluation workspaces", extra={"extra_fields": {"count": len(expired_ids)}})
    return len(expired_ids)


async def count_active_workspaces(session: AsyncSession) -> int:
    now = utcnow()
    cnt = (
        await session.execute(
            select(func.count(EvaluationWorkspace.id)).where(
                EvaluationWorkspace.id != DEFAULT_WORKSPACE_ID,
                EvaluationWorkspace.status == "active",
                EvaluationWorkspace.expires_at > now,
            )
        )
    ).scalar_one()
    return int(cnt)


async def seed_evaluation_workspace(
    session: AsyncSession,
    workspace_id: str,
    operator: Operator,
) -> dict[str, int]:
    """Seed realistic bounded operational dataset inside an isolated evaluation workspace."""
    _guard_non_default(workspace_id)
    now = utcnow()

    # 1. Devices (16 active opt-in to bounded workspace simulation + 2 intentionally offline)
    devices: dict[str, Device] = {}
    for dev_id, name, dev_type, loc, gw in EVAL_DEVICES:
        dev, _raw_key = await register_device(
            session,
            DeviceCreate(
                device_id=dev_id,
                name=name,
                device_type=dev_type,
                location=loc,
                metadata_json={
                    "evaluation": True,
                    "firmware": "2.4.1",
                    "simulate_telemetry": dev_id not in EVAL_OFFLINE_DEVICE_IDS,
                },
            ),
            workspace_id=workspace_id,
        )
        dev.gateway_id = gw
        devices[dev_id] = dev

    # 2. Declarative rules
    rules: dict[str, Rule] = {}
    for rdata in EVAL_RULES:
        r = Rule(
            id=uuid.uuid4(),
            workspace_id=workspace_id,
            name=rdata["name"],
            description=rdata["description"],
            category=rdata["category"],
            version=1,
            event_type=rdata.get("event_type"),
            field_path=rdata.get("field_path"),
            operator=rdata.get("operator"),
            threshold_value=rdata.get("threshold_value"),
            inactivity_seconds=rdata.get("inactivity_seconds"),
            severity=rdata["severity"],
            is_enabled=True,
            notify_on_trigger=True,
            notify_operator_ids=[str(operator.id)],
            created_at=now,
            updated_at=now,
        )
        session.add(r)
        rules[r.name] = r
    await session.flush()

    # 3. Baseline & alerting telemetry via real ingestion service
    events_created = 0
    critical_rule = rules["High Temperature Critical"]
    warn_rule = rules["Elevated Temperature Warning"]
    batt_rule = rules["Low Battery Warning"]
    inact_rule = rules["Device Inactivity (60s)"]

    async def _ingest_and_eval(
        dev_id: str,
        event_id: str,
        event_type: str,
        occurred_at,
        payload: dict,
        seq: int,
        is_buffered: bool = False,
    ) -> Event | None:
        nonlocal events_created
        dev = devices[dev_id]
        res = await ingest_single_event(
            session,
            EventIn(
                event_id=event_id,
                device_id=dev_id,
                event_type=event_type,
                occurred_at=occurred_at,
                payload=payload,
                device_seq=seq,
                is_buffered_replay=is_buffered,
                simulation_meta={"evaluation_seed": True},
            ),
            device=dev,
            publish_notify=False,
        )
        if res.status != "accepted" or res.row_id is None:
            return None
        events_created += 1
        ev = (await session.execute(select(Event).where(Event.id == res.row_id))).scalar_one()
        # Preserve historical bucket placement so seeded events appear naturally along the 60m curve
        # instead of stacking into a single 'now' minute bucket.
        ev.received_at = occurred_at
        ev.processing_status = "processed"
        ev.processed_at = occurred_at + timedelta(milliseconds=350)
        await session.execute(
            update(EventJob)
            .where(EventJob.event_row_id == ev.id)
            .values(
                status="completed",
                created_at=occurred_at,
                completed_at=occurred_at + timedelta(milliseconds=350),
                attempt_count=1,
                worker_id="eval-seed-worker",
            )
        )
        # Evaluate non-inactivity rules using the real evaluator & incident service
        for rule in (critical_rule, warn_rule, batt_rule):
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
            dec = evaluate_event_rule(
                spec,
                device_id=dev.device_id,
                location=dev.location,
                event_type=ev.event_type,
                payload=ev.payload or {},
                is_delayed=ev.is_delayed,
            )
            action = "no_match"
            inc_id = None
            if dec.matched:
                inc, action = await create_or_correlate_incident(
                    session,
                    device=dev,
                    rule=rule,
                    event_row_id=ev.id,
                    event_id=ev.event_id,
                    occurred_at=ev.occurred_at,
                    reason=dec.reason,
                    correlation_id=ev.correlation_id,
                    is_historical=ev.is_delayed,
                    publish_notify=False,
                )
                inc_id = inc.id
            if dec.in_scope or dec.matched:
                session.add(
                    RuleEvaluation(
                        id=uuid.uuid4(),
                        workspace_id=workspace_id,
                        rule_id=rule.id,
                        rule_version=rule.version,
                        event_row_id=ev.id,
                        device_id=dev.device_id,
                        event_id=ev.event_id,
                        correlation_id=ev.correlation_id,
                        field_name=dec.field_name,
                        actual_value=dec.actual_value,
                        expected_condition=dec.expected_condition,
                        matched=dec.matched,
                        is_historical=dec.is_historical,
                        reason=dec.reason,
                        action_taken=action,
                        incident_id=inc_id,
                        evaluated_at=now,
                    )
                )
        return ev

    # Historical 60-minute fleet telemetry across 56 consecutive 1-minute buckets
    # Gives the Operations Overview throughput curve genuine PostgreSQL time-series data
    # across all 16 active devices with natural operational fluctuations & two brief dip moments
    # (zero frontend hardcoding, zero artificial online status without accepted events).
    rng = random.Random(f"eval-curve-{workspace_id}")
    online_devs = [d[0] for d in EVAL_DEVICES if d[0] not in EVAL_OFFLINE_DEVICE_IDS]
    dev_types = {d[0]: d[2] for d in EVAL_DEVICES}
    hist_events: list[Event] = []
    hist_jobs: list[EventJob] = []
    base_minute = now.replace(second=0, microsecond=0) - timedelta(minutes=56)
    hist_seq = 1
    for m_idx in range(56):
        bucket_ts = base_minute + timedelta(minutes=m_idx)
        # Keep realistic 8-12 events/min across the 16 active devices with brief dips & peaks matching the live minute
        if m_idx in (38, 49):
            count = rng.randint(4, 6)
        elif m_idx in (16, 31, 44):
            count = rng.randint(15, 19)
        else:
            count = rng.randint(8, 12)
        for j in range(count):
            dev_id = online_devs[(m_idx * 3 + j) % len(online_devs)]
            dtype = dev_types[dev_id]
            ev_ts = bucket_ts + timedelta(seconds=min(56, j * 4 + rng.randint(0, 3)))
            proc_ts = ev_ts + timedelta(milliseconds=rng.randint(180, 620))
            if dtype == "power_unit":
                etype = "battery"
                payload = {"battery_pct": round(rng.uniform(62.0, 94.0), 1), "voltage_v": round(rng.uniform(47.2, 48.6), 1)}
            elif dtype == "edge_gateway" or j % 3 == 2:
                etype = "heartbeat"
                payload = {"uptime_s": 3600 + hist_seq * 15, "rssi_dbm": int(rng.uniform(-72, -48))}
            else:
                etype = "temperature"
                temp_base = 46.5 if dev_id == "eval-blr-01" else (42.0 if dev_id == "eval-mum-02" else 43.5)
                payload = {"temperature_c": round(temp_base + rng.uniform(-2.5, 2.8), 1), "humidity_pct": round(rng.uniform(42.0, 68.0), 1)}
            eid = f"ev-hist-t-{m_idx:02d}-{j}"
            phash = hashlib.sha256(
                json.dumps(
                    {"event_type": etype, "occurred_at": ev_ts.isoformat(), "schema_version": "1.0", "payload": payload},
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest()
            row_id = uuid.uuid4()
            hist_events.append(
                Event(
                    id=row_id,
                    workspace_id=workspace_id,
                    event_id=eid,
                    device_id=dev_id,
                    event_type=etype,
                    occurred_at=ev_ts,
                    received_at=ev_ts,
                    processed_at=proc_ts,
                    schema_version="1.0",
                    payload=payload,
                    payload_hash=phash,
                    device_seq=hist_seq,
                    is_delayed=False,
                    is_buffered_replay=False,
                    simulation_meta={"evaluation_seed": True, "kind": "baseline_history"},
                    correlation_id=f"eval-hist-{m_idx:02d}-{j}",
                    processing_status="processed",
                )
            )
            hist_jobs.append(
                EventJob(
                    id=uuid.uuid4(),
                    workspace_id=workspace_id,
                    event_row_id=row_id,
                    device_id=dev_id,
                    event_id=eid,
                    status="completed",
                    attempt_count=1,
                    max_attempts=5,
                    created_at=ev_ts,
                    next_retry_at=ev_ts,
                    processing_started_at=ev_ts + timedelta(milliseconds=90),
                    worker_id="eval-seed-worker",
                    lease_token=1,
                    completed_at=proc_ts,
                )
            )
            hist_seq += 1
    session.add_all(hist_events)
    await session.flush()
    session.add_all(hist_jobs)
    events_created += len(hist_events)

    # Ensure every active device has a real accepted event in the last 55s so connectivity ('online')
    # and latest_telemetry are honestly derived from accepted events (never stamped without events).
    recent_skip_for_alert = {"eval-blr-01", "eval-blr-02", "eval-mum-01"}
    recent_offset_idx = 0
    for dev_id in online_devs:
        if dev_id in recent_skip_for_alert:
            continue
        dtype = dev_types[dev_id]
        ts = now - timedelta(seconds=8 + recent_offset_idx * 3)
        if dtype == "power_unit":
            etype = "battery"
            payload = {"battery_pct": round(rng.uniform(74.0, 93.0), 1), "voltage_v": round(rng.uniform(47.4, 48.5), 1)}
        elif dtype == "edge_gateway":
            etype = "heartbeat"
            payload = {"uptime_s": 14400 + recent_offset_idx * 120, "rssi_dbm": int(rng.uniform(-64, -48))}
        else:
            etype = "temperature"
            payload = {"temperature_c": round(41.5 + rng.uniform(-2.0, 3.8), 1), "humidity_pct": round(rng.uniform(42.0, 68.0), 1)}
        await _ingest_and_eval(dev_id, f"ev-live-{dev_id}", etype, ts, payload, 950 + recent_offset_idx)
        recent_offset_idx += 1

    # Smooth baseline readings for anomaly detector (eval-blr-01 & eval-mum-02)
    for i in range(6):
        ts = now - timedelta(minutes=25 - i * 4, seconds=15)
        await _ingest_and_eval("eval-blr-01", f"ev-base-blr01-{i}", "temperature", ts, {"temperature_c": 46.0 + i * 0.8}, 1000 + i)
        await _ingest_and_eval("eval-mum-02", f"ev-base-mum02-{i}", "temperature", ts, {"temperature_c": 41.5 + i * 0.6}, 1000 + i)

    # 3 consecutive critical spikes on eval-blr-01 -> SINGLE correlated OPEN incident (occurrence_count=3)
    for k, temp in enumerate((84.2, 86.7, 89.1)):
        ts = now - timedelta(seconds=30 - k * 8)
        await _ingest_and_eval("eval-blr-01", f"ev-crit-blr01-{k}", "temperature", ts, {"temperature_c": temp}, 1010 + k)

    # Historical delayed replay violation (archived cleanly as is_historical=True)
    await _ingest_and_eval(
        "eval-mum-02",
        "ev-hist-mum02-0",
        "temperature",
        now - timedelta(minutes=45, seconds=20),
        {"temperature_c": 74.5},
        1009,
        is_buffered=True,
    )

    # Low battery warning on eval-blr-02 -> SINGLE correlated ACKNOWLEDGED incident (occurrence_count=2)
    await _ingest_and_eval("eval-blr-02", "ev-batt-blr02-0", "battery", now - timedelta(seconds=24), {"battery_pct": 14.0}, 1001)
    await _ingest_and_eval("eval-blr-02", "ev-batt-blr02-1", "battery", now - timedelta(seconds=12), {"battery_pct": 12.5}, 1002)
    batt_inc = (
        await session.execute(
            select(Incident).where(
                Incident.workspace_id == workspace_id,
                Incident.device_id == "eval-blr-02",
                Incident.rule_id == batt_rule.id,
                Incident.is_historical.is_(False),
            )
        )
    ).scalar_one_or_none()
    if batt_inc is not None:
        await acknowledge_incident(
            session, batt_inc.id, operator, notes="Replacement battery pack dispatched to Bengaluru DC1."
        )

    # Resolved warning incident on eval-mum-01 so Incident Response MTTA/MTTR cards show real metrics immediately
    await _ingest_and_eval("eval-mum-01", "ev-warn-mum01-0", "temperature", now - timedelta(seconds=20), {"temperature_c": 73.2}, 1001)
    mum_inc = (
        await session.execute(
            select(Incident).where(
                Incident.workspace_id == workspace_id,
                Incident.device_id == "eval-mum-01",
                Incident.rule_id == warn_rule.id,
                Incident.is_historical.is_(False),
            )
        )
    ).scalar_one_or_none()
    if mum_inc is not None:
        mum_inc.created_at = now - timedelta(minutes=18)
        await acknowledge_incident(session, mum_inc.id, operator, notes="Verified airflow intake.")
        if mum_inc.acknowledged_at:
            mum_inc.acknowledged_at = now - timedelta(minutes=15)
        await resolve_incident(session, mum_inc.id, operator, notes="Chiller damper recalibrated; normal range restored.")
        if mum_inc.resolved_at:
            mum_inc.resolved_at = now - timedelta(minutes=10)

    # Fresh healthy reading on eval-mum-01 after incident resolved
    await _ingest_and_eval("eval-mum-01", "ev-ok-mum01-1", "temperature", now - timedelta(seconds=5), {"temperature_c": 44.0}, 1002)

    # Offline devices eval-del-01 & eval-ind-01: real last accepted event 4m ago -> inactivity incidents
    for off_idx, off_id in enumerate(sorted(EVAL_OFFLINE_DEVICE_IDS)):
        off_ts = now - timedelta(minutes=4, seconds=off_idx * 15)
        await _ingest_and_eval(
            off_id,
            f"ev-last-{off_id}",
            "heartbeat",
            off_ts,
            {"uptime_s": 14400 + off_idx * 600, "rssi_dbm": -78},
            1,
        )
        off_dev = devices[off_id]
        off_dev.connection_status = "offline"
        off_dev.last_contact_at = off_ts
        session.add(
            DeviceConnectionHistory(
                workspace_id=workspace_id,
                device_id=off_dev.device_id,
                previous_status="online",
                new_status="offline",
                reason="No heartbeat received for 240s (threshold 60s).",
                changed_at=now - timedelta(minutes=3),
            )
        )
        await create_or_correlate_incident(
            session,
            device=off_dev,
            rule=inact_rule,
            event_row_id=None,
            event_id=None,
            occurred_at=now - timedelta(minutes=3),
            reason="No contact for 240s (threshold 60s).",
            correlation_id=f"eval-inact-{workspace_id}-{off_id}",
            is_historical=False,
            publish_notify=False,
        )

    # One recoverable retry_scheduled sample job for System Health retry testing
    retry_ev_id = uuid.uuid4()
    retry_ev = Event(
        id=retry_ev_id,
        workspace_id=workspace_id,
        event_id="ev-retry-sample-01",
        device_id="eval-mum-02",
        event_type="heartbeat",
        occurred_at=now - timedelta(minutes=1),
        received_at=now - timedelta(minutes=1),
        schema_version="1.0",
        payload={"uptime_s": 86400},
        payload_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        device_seq=99,
        is_delayed=False,
        is_buffered_replay=False,
        correlation_id=f"eval-retry-{workspace_id}",
        processing_status="pending",
    )
    session.add(retry_ev)
    await session.flush()
    session.add(
        EventJob(
            id=uuid.uuid4(),
            workspace_id=workspace_id,
            event_row_id=retry_ev_id,
            device_id="eval-mum-02",
            event_id="ev-retry-sample-01",
            status="retry_scheduled",
            attempt_count=2,
            max_attempts=5,
            created_at=now - timedelta(minutes=1),
            next_retry_at=now + timedelta(minutes=15),
            last_error="Transient upstream timeout (evaluation sample — click Retry to recover).",
            error_class="transient",
            lease_token=2,
        )
    )

    # Mark seeded evaluation outbox entries as delivered simulated in-app notifications immediately
    outbox_rows = list(
        (
            await session.execute(
                select(NotificationOutbox).where(NotificationOutbox.workspace_id == workspace_id)
            )
        )
        .scalars()
        .all()
    )
    for ob in outbox_rows:
        ob.status = "delivered"
        ob.delivered_at = now
        session.add(
            Notification(
                id=uuid.uuid4(),
                workspace_id=workspace_id,
                outbox_id=ob.id,
                incident_id=ob.incident_id,
                recipient_operator_id=operator.id,
                title=ob.title,
                message=ob.message,
                severity=ob.severity,
                delivery_status="delivered",
                is_read=False,
                created_at=now,
            )
        )

    await record_activity(
        session,
        workspace_id=workspace_id,
        actor_type="system",
        actor_name="evaluation-provisioner",
        action="workspace.initialized",
        resource_type="workspace",
        resource_id=workspace_id,
        details={"devices": len(devices), "rules": len(rules), "events": events_created},
    )
    await session.flush()
    return {"devices": len(devices), "rules": len(rules), "events": events_created}


async def create_admin_demo_workspace(session: AsyncSession) -> tuple[EvaluationWorkspace, Operator]:
    """Create a new isolated evaluation workspace and bound admin_demo operator."""
    settings = get_settings()
    await cleanup_expired_workspaces(session)

    active = await count_active_workspaces(session)
    if active >= settings.max_active_admin_demo_workspaces:
        raise OverflowError(
            "Maximum active evaluation workspaces reached. Please retry in a few minutes."
        )

    now = utcnow()
    wid = f"eval-{secrets.token_hex(6)}"
    expires_at = now + timedelta(minutes=settings.admin_demo_session_expire_minutes)
    ws = EvaluationWorkspace(
        id=wid,
        status="active",
        created_at=now,
        expires_at=expires_at,
        last_active_at=now,
        reset_count=0,
    )
    session.add(ws)

    op = Operator(
        id=uuid.uuid4(),
        workspace_id=wid,
        email=f"{wid}@eval.opspulse.local",
        username=wid,
        full_name="Evaluator",
        password_hash=hash_password(secrets.token_urlsafe(32)),
        role="admin_demo",
        is_active=True,
        auth_provider="admin_demo",
        email_verified=False,
        created_at=now,
        updated_at=now,
        last_login_at=now,
    )
    session.add(op)
    await session.flush()

    await seed_evaluation_workspace(session, wid, op)
    return ws, op


async def reset_evaluation_workspace(
    session: AsyncSession,
    workspace_id: str,
    operator: Operator,
) -> EvaluationWorkspace:
    """Atomically wipe and re-seed ONLY the caller's isolated evaluation workspace."""
    _guard_non_default(workspace_id)
    now = utcnow()
    ws = (
        await session.execute(
            select(EvaluationWorkspace)
            .where(EvaluationWorkspace.id == workspace_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if ws is None or ws.status != "active" or ws.expires_at <= now:
        raise LookupError("Evaluation workspace has expired or does not exist.")

    for model in _WORKSPACE_DELETE_ORDER:
        await session.execute(delete(model).where(model.workspace_id == workspace_id))
    await session.flush()

    await seed_evaluation_workspace(session, workspace_id, operator)
    ws.last_reset_at = now
    ws.last_active_at = now
    ws.reset_count = (ws.reset_count or 0) + 1
    await session.flush()
    return ws
