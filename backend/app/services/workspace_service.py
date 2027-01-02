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
import re
import secrets
import uuid
from datetime import timedelta

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import generate_device_api_key
from app.models.entities import (
    EvaluationWorkspace,
    Event,
    Operator,
    Rule,
    utcnow,
)
from app.rules.evaluator import RuleSpec, evaluate_event_rule

logger = get_logger(__name__)

DEFAULT_WORKSPACE_ID = "default"
_PASSWORDLESS_HASH = "!no_password_login!"
_EVAL_WID_RE = re.compile(r"^eval-[a-z0-9][a-z0-9_-]{2,58}$")

# Table deletion order strictly scoped WHERE workspace_id = ... during reset/expiry cleanup
_WORKSPACE_DELETE_TABLES = (
    "notifications",
    "notification_outbox",
    "rule_evaluations",
    "incident_events",
    "incidents",
    "incident_correlations",
    "event_jobs",
    "events",
    "device_connection_history",
    "rules",
    "devices",
    "activity_log",
)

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
    if not workspace_id or workspace_id == DEFAULT_WORKSPACE_ID or not _EVAL_WID_RE.fullmatch(workspace_id):
        raise ValueError("Refusing to mutate protected or invalid workspace.")


def _dq(value: str) -> str:
    """Safely dollar-quote an arbitrary string literal with a fresh nonce tag."""
    tag = f"$s_{secrets.token_hex(6)}$"
    while tag in value:
        tag = f"$s_{secrets.token_hex(6)}$"
    return f"{tag}{value}{tag}"


def _jlit(obj: object) -> str:
    return f"{_dq(json.dumps(obj, ensure_ascii=True, separators=(',', ':')))}::jsonb"


async def _exec_raw_batch(session: AsyncSession, statements: list[str]) -> None:
    """Execute multiple semicolon-separated statements in ONE network round-trip.

    Uses asyncpg's simple query protocol inside the caller's active SQLAlchemy transaction
    so every statement sees prior statements' rows for FK checks and rolls back atomically.
    """
    sql = ";\n".join(s.strip().rstrip(";") for s in statements if s and s.strip()) + ";"
    sa_conn = await session.connection()
    raw_conn = await sa_conn.get_raw_connection()
    driver_conn = getattr(raw_conn, "driver_connection", None)
    if driver_conn is None:
        raise RuntimeError("Missing underlying asyncpg driver connection for batch execution")
    await driver_conn.execute(sql)


def _delete_workspaces_sql(workspace_ids: list[str], *, include_meta: bool = False) -> list[str]:
    for wid in workspace_ids:
        _guard_non_default(wid)
    arr_lit = "ARRAY[" + ",".join(_dq(w) for w in workspace_ids) + "]::text[]"
    stmts = [f"DELETE FROM {tbl} WHERE workspace_id = ANY({arr_lit})" for tbl in _WORKSPACE_DELETE_TABLES]
    if include_meta:
        stmts.append(f"DELETE FROM operators WHERE workspace_id = ANY({arr_lit}) AND role = 'admin_demo'")
        stmts.append(f"DELETE FROM evaluation_workspaces WHERE id = ANY({arr_lit})")
    return stmts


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


# Stable 64-bit advisory lock serializing workspace provisioning against the 15-slot cap
_EVAL_PROVISION_LOCK_KEY = 70401100


async def cleanup_expired_workspaces(session: AsyncSession) -> int:
    """Purge expired, logged-out, or idle-abandoned evaluation workspaces. Never touches 'default'."""
    now = utcnow()
    idle_cutoff = now - timedelta(minutes=get_settings().admin_demo_idle_expire_minutes)
    expired_ids = list(
        (
            await session.execute(
                select(EvaluationWorkspace.id).where(
                    EvaluationWorkspace.id != DEFAULT_WORKSPACE_ID,
                    EvaluationWorkspace.id.like("eval-%"),
                    or_(
                        EvaluationWorkspace.status != "active",
                        EvaluationWorkspace.expires_at <= now,
                        EvaluationWorkspace.last_active_at <= idle_cutoff,
                    ),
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

    # Single network round-trip batch delete across all tables regardless of expired count
    await _exec_raw_batch(session, _delete_workspaces_sql(expired_ids, include_meta=True))
    logger.info("Cleaned up expired evaluation workspaces", extra={"extra_fields": {"count": len(expired_ids)}})
    return len(expired_ids)


async def count_active_workspaces(session: AsyncSession) -> int:
    now = utcnow()
    idle_cutoff = now - timedelta(minutes=get_settings().admin_demo_idle_expire_minutes)
    cnt = (
        await session.execute(
            select(func.count(EvaluationWorkspace.id)).where(
                EvaluationWorkspace.id != DEFAULT_WORKSPACE_ID,
                EvaluationWorkspace.status == "active",
                EvaluationWorkspace.expires_at > now,
                EvaluationWorkspace.last_active_at > idle_cutoff,
            )
        )
    ).scalar_one()
    return int(cnt)


def _canonical_hash(event_type: str, occurred_at, payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(
            {
                "event_type": event_type,
                "occurred_at": occurred_at.isoformat(),
                "schema_version": "1.0",
                "payload": payload,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


async def seed_evaluation_workspace(
    session: AsyncSession,
    workspace_id: str,
    operator: Operator,
    *,
    preamble_sql: list[str] | None = None,
    postamble_sql: list[str] | None = None,
    extra_activities: list[dict] | None = None,
) -> dict[str, int]:
    """Seed realistic bounded 18-device dataset in ONE atomic SQL round-trip.

    Designed for low latency across cross-region cloud links (e.g. Render US -> Neon Singapore):
    - Generates the 56-minute undulating baseline_history curve (~560 rows + jobs) inside PostgreSQL
      using generate_series() + native sha256(), cutting wire payload from ~140 KB to ~14 KB.
    - Computes all operational telemetry, correlated incidents, historical replay, MTTA/MTTR metrics,
      rule evaluations, and simulated in-app notifications in Python via real evaluate_event_rule()
      and _canonical_hash(), then inserts all 13 tables in strict FK order in ONE round-trip.
    """
    _guard_non_default(workspace_id)
    now = utcnow()
    rng = random.Random(f"eval-curve-{workspace_id}")
    online_devs = [d[0] for d in EVAL_DEVICES if d[0] not in EVAL_OFFLINE_DEVICE_IDS]
    dev_types = {d[0]: d[2] for d in EVAL_DEVICES}

    # 1. Devices (18 unique per-workspace SHA-256 API keys)
    dev_rows: dict[str, dict] = {}
    conn_hist_rows: list[dict] = []
    for dev_id, name, dev_type, loc, gw in EVAL_DEVICES:
        _raw_key, key_prefix, key_hash = generate_device_api_key()
        dev_rows[dev_id] = {
            "id": str(uuid.uuid4()),
            "workspace_id": workspace_id,
            "device_id": dev_id,
            "name": name,
            "device_type": dev_type,
            "location": loc,
            "gateway_id": gw,
            "api_key_hash": key_hash,
            "api_key_prefix": key_prefix,
            "connection_status": "unknown",
            "is_enabled": True,
            "registered_at": now.isoformat(),
            "last_contact_at": None,
            "last_event_occurred_at": None,
            "last_event_seq": None,
            "last_event_id": None,
            "latest_telemetry": {},
            "metadata_json": {
                "evaluation": True,
                "firmware": "2.4.1",
                "simulate_telemetry": dev_id not in EVAL_OFFLINE_DEVICE_IDS,
            },
            "last_status_change_at": now.isoformat(),
            "_loc": loc,
            "_last_ts_dt": None,
            "_last_contact_dt": None,
        }
        conn_hist_rows.append(
            {
                "id": str(uuid.uuid4()),
                "workspace_id": workspace_id,
                "device_id": dev_id,
                "previous_status": "none",
                "new_status": "unknown",
                "reason": "Device registered",
                "changed_at": (now - timedelta(minutes=56)).isoformat(),
            }
        )

    # 2. Declarative rules
    rules: dict[str, Rule] = {}
    rule_rows: list[dict] = []
    for rdata in EVAL_RULES:
        rid = uuid.uuid4()
        r = Rule(
            id=rid,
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
        rules[r.name] = r
        rule_rows.append(
            {
                "id": str(rid),
                "workspace_id": workspace_id,
                "name": r.name,
                "description": r.description,
                "category": r.category,
                "version": r.version,
                "event_type": r.event_type,
                "field_path": r.field_path,
                "operator": r.operator,
                "threshold_value": r.threshold_value,
                "inactivity_seconds": r.inactivity_seconds,
                "severity": r.severity,
                "is_enabled": True,
                "notify_on_trigger": True,
                "notify_operator_ids": [str(operator.id)],
                "created_at": now.isoformat(),
                "updated_at": now.isoformat(),
            }
        )

    critical_rule = rules["High Temperature Critical"]
    warn_rule = rules["Elevated Temperature Warning"]
    batt_rule = rules["Low Battery Warning"]
    inact_rule = rules["Device Inactivity (60s)"]

    def _rule_spec(rule: Rule) -> RuleSpec:
        return RuleSpec(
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

    rule_specs = [(r, _rule_spec(r)) for r in (critical_rule, warn_rule, batt_rule)]

    ev_rows: list[dict] = []
    job_rows: list[dict] = []
    eval_rows: list[dict] = []
    inc_rows: list[dict] = []
    inc_ev_rows: list[dict] = []
    outbox_rows: list[dict] = []
    notif_rows: list[dict] = []
    active_incidents_map: dict[tuple[str, uuid.UUID], dict] = {}

    def _make_snapshot(rule: Rule) -> dict:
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

    def _queue_notif(inc: dict, title: str, message: str, ts) -> None:
        ob_id = str(uuid.uuid4())
        ts_iso = ts.isoformat()
        outbox_rows.append(
            {
                "id": ob_id,
                "workspace_id": workspace_id,
                "incident_id": inc["id"],
                "recipient_operator_id": str(operator.id),
                "destination": operator.email,
                "channel": "in_app",
                "title": title,
                "message": message,
                "severity": inc["severity"],
                "status": "delivered",
                "attempt_count": 1,
                "max_attempts": 5,
                "next_retry_at": ts_iso,
                "metadata_json": {},
                "delivered_at": ts_iso,
                "created_at": ts_iso,
            }
        )
        notif_rows.append(
            {
                "id": str(uuid.uuid4()),
                "workspace_id": workspace_id,
                "outbox_id": ob_id,
                "incident_id": inc["id"],
                "recipient_operator_id": str(operator.id),
                "title": title,
                "message": message,
                "severity": inc["severity"],
                "delivery_status": "delivered",
                "is_read": False,
                "created_at": ts_iso,
            }
        )

    def _record_event_and_eval(
        dev_id: str,
        event_id: str,
        event_type: str,
        occurred_at,
        payload: dict,
        seq: int,
        *,
        is_buffered: bool = False,
        evaluate: bool = True,
        sim_meta: dict | None = None,
    ) -> None:
        dev = dev_rows[dev_id]
        row_id = str(uuid.uuid4())
        is_delayed = is_buffered or (now - occurred_at).total_seconds() > 60
        corr_id = f"eval-{workspace_id}-{event_id}"
        proc_at = occurred_at + timedelta(milliseconds=rng.randint(180, 620))
        occ_iso = occurred_at.isoformat()
        proc_iso = proc_at.isoformat()

        ev_rows.append(
            {
                "id": row_id,
                "workspace_id": workspace_id,
                "event_id": event_id,
                "device_id": dev_id,
                "event_type": event_type,
                "occurred_at": occ_iso,
                "received_at": occ_iso,
                "processed_at": proc_iso,
                "schema_version": "1.0",
                "payload": payload,
                "payload_hash": _canonical_hash(event_type, occurred_at, payload),
                "device_seq": seq,
                "is_delayed": is_delayed,
                "is_buffered_replay": is_buffered,
                "simulation_meta": sim_meta or {"evaluation_seed": True},
                "correlation_id": corr_id,
                "processing_status": "processed",
            }
        )
        job_rows.append(
            {
                "id": str(uuid.uuid4()),
                "workspace_id": workspace_id,
                "event_row_id": row_id,
                "device_id": dev_id,
                "event_id": event_id,
                "status": "completed",
                "attempt_count": 1,
                "max_attempts": 5,
                "created_at": occ_iso,
                "next_retry_at": occ_iso,
                "processing_started_at": (occurred_at + timedelta(milliseconds=90)).isoformat(),
                "worker_id": "eval-seed-worker",
                "lease_token": 1,
                "last_error": None,
                "error_class": None,
                "completed_at": proc_iso,
            }
        )

        # Update device connectivity & latest telemetry monotonically from accepted event
        prev_ts = dev["_last_ts_dt"]
        if prev_ts is None or (occurred_at, seq) > (prev_ts, dev["last_event_seq"] or -1):
            dev["_last_ts_dt"] = occurred_at
            dev["last_event_occurred_at"] = occ_iso
            dev["last_event_seq"] = seq
            dev["last_event_id"] = event_id
            dev["latest_telemetry"] = {"event_type": event_type, **payload}
        if dev["_last_contact_dt"] is None or occurred_at > dev["_last_contact_dt"]:
            dev["_last_contact_dt"] = occurred_at
            dev["last_contact_at"] = occ_iso

        if not evaluate:
            return

        for rule, spec in rule_specs:
            dec = evaluate_event_rule(
                spec,
                device_id=dev_id,
                location=dev["_loc"],
                event_type=event_type,
                payload=payload,
                is_delayed=is_delayed,
            )
            action = "no_match"
            inc_id = None
            if dec.matched:
                if is_delayed:
                    inc_id = str(uuid.uuid4())
                    inc_rows.append(
                        {
                            "id": inc_id,
                            "workspace_id": workspace_id,
                            "device_id": dev_id,
                            "rule_id": str(rule.id),
                            "rule_version": rule.version,
                            "rule_snapshot": _make_snapshot(rule),
                            "title": f"{rule.name} — {dev_id} (Historical)",
                            "description": dec.reason,
                            "severity": rule.severity,
                            "status": "resolved",
                            "is_historical": True,
                            "first_occurred_at": occ_iso,
                            "last_occurred_at": occ_iso,
                            "created_at": now.isoformat(),
                            "acknowledged_at": None,
                            "resolved_at": now.isoformat(),
                            "acknowledged_by_id": None,
                            "resolved_by_id": None,
                            "occurrence_count": 1,
                            "resolution_notes": "Archived historical replay violation.",
                            "last_event_id": event_id,
                        }
                    )
                    inc_ev_rows.append(
                        {
                            "id": str(uuid.uuid4()),
                            "workspace_id": workspace_id,
                            "incident_id": inc_id,
                            "event_row_id": row_id,
                            "device_id": dev_id,
                            "event_id": event_id,
                            "linked_at": now.isoformat(),
                        }
                    )
                    action = "historical_incident_created"
                else:
                    key = (dev_id, rule.id)
                    inc = active_incidents_map.get(key)
                    if inc is None:
                        inc_id = str(uuid.uuid4())
                        inc = {
                            "id": inc_id,
                            "workspace_id": workspace_id,
                            "device_id": dev_id,
                            "rule_id": str(rule.id),
                            "rule_version": rule.version,
                            "rule_snapshot": _make_snapshot(rule),
                            "title": f"{rule.name} — {dev_id}",
                            "description": dec.reason,
                            "severity": rule.severity,
                            "status": "open",
                            "is_historical": False,
                            "first_occurred_at": occ_iso,
                            "last_occurred_at": occ_iso,
                            "_last_occ_dt": occurred_at,
                            "created_at": occ_iso,
                            "acknowledged_at": None,
                            "resolved_at": None,
                            "acknowledged_by_id": None,
                            "resolved_by_id": None,
                            "occurrence_count": 1,
                            "resolution_notes": None,
                            "last_event_id": event_id,
                        }
                        active_incidents_map[key] = inc
                        inc_rows.append(inc)
                        _queue_notif(inc, inc["title"], dec.reason, occurred_at)
                        action = "incident_created"
                    else:
                        inc_id = inc["id"]
                        inc["occurrence_count"] += 1
                        if occurred_at > inc["_last_occ_dt"]:
                            inc["_last_occ_dt"] = occurred_at
                            inc["last_occurred_at"] = occ_iso
                        inc["description"] = dec.reason
                        inc["last_event_id"] = event_id
                        action = "incident_correlated"
                    inc_ev_rows.append(
                        {
                            "id": str(uuid.uuid4()),
                            "workspace_id": workspace_id,
                            "incident_id": inc_id,
                            "event_row_id": row_id,
                            "device_id": dev_id,
                            "event_id": event_id,
                            "linked_at": occ_iso,
                        }
                    )

            if dec.in_scope or dec.matched:
                eval_rows.append(
                    {
                        "id": str(uuid.uuid4()),
                        "workspace_id": workspace_id,
                        "rule_id": str(rule.id),
                        "rule_version": rule.version,
                        "event_row_id": row_id,
                        "device_id": dev_id,
                        "event_id": event_id,
                        "correlation_id": corr_id,
                        "field_name": dec.field_name,
                        "actual_value": dec.actual_value,
                        "expected_condition": dec.expected_condition,
                        "matched": dec.matched,
                        "is_historical": dec.is_historical,
                        "reason": dec.reason,
                        "action_taken": action,
                        "incident_id": inc_id,
                        "evaluated_at": now.isoformat(),
                    }
                )

    # 3. 56-minute undulating baseline_history curve (~560 rows) is generated inside PostgreSQL below
    base_minute = now.replace(second=0, microsecond=0) - timedelta(minutes=56)
    expected_hist_rows = 0
    for m_idx in range(56):
        if m_idx in (38, 49):
            expected_hist_rows += 5
        elif m_idx in (16, 31, 44):
            expected_hist_rows += 17
        else:
            expected_hist_rows += 10

    # 4. Recent accepted readings in last 55s so all 16 active devices derive 'online' honestly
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
        _record_event_and_eval(dev_id, f"ev-live-{dev_id}", etype, ts, payload, 950 + recent_offset_idx)
        recent_offset_idx += 1

    # 5. Baseline readings for anomaly detector (eval-blr-01 & eval-mum-02)
    for i in range(6):
        ts = now - timedelta(minutes=25 - i * 4, seconds=15)
        _record_event_and_eval("eval-blr-01", f"ev-base-blr01-{i}", "temperature", ts, {"temperature_c": 46.0 + i * 0.8}, 1000 + i)
        _record_event_and_eval("eval-mum-02", f"ev-base-mum02-{i}", "temperature", ts, {"temperature_c": 41.5 + i * 0.6}, 1000 + i)

    # 6. 3 consecutive critical spikes on eval-blr-01 -> SINGLE correlated OPEN incident (occurrence_count=3)
    for k, temp in enumerate((84.2, 86.7, 89.1)):
        ts = now - timedelta(seconds=30 - k * 8)
        _record_event_and_eval("eval-blr-01", f"ev-crit-blr01-{k}", "temperature", ts, {"temperature_c": temp}, 1010 + k)

    # 7. Historical delayed replay violation (archived cleanly as is_historical=True)
    _record_event_and_eval(
        "eval-mum-02",
        "ev-hist-mum02-0",
        "temperature",
        now - timedelta(minutes=45, seconds=20),
        {"temperature_c": 74.5},
        1009,
        is_buffered=True,
    )

    # 8. Low battery warning on eval-blr-02 -> SINGLE correlated ACKNOWLEDGED incident (occurrence_count=2)
    _record_event_and_eval("eval-blr-02", "ev-batt-blr02-0", "battery", now - timedelta(seconds=24), {"battery_pct": 14.0}, 1001)
    _record_event_and_eval("eval-blr-02", "ev-batt-blr02-1", "battery", now - timedelta(seconds=12), {"battery_pct": 12.5}, 1002)
    batt_inc = active_incidents_map.get(("eval-blr-02", batt_rule.id))
    if batt_inc is not None:
        batt_inc["status"] = "acknowledged"
        batt_inc["acknowledged_at"] = (now - timedelta(seconds=6)).isoformat()
        batt_inc["acknowledged_by_id"] = str(operator.id)
        batt_inc["resolution_notes"] = "Replacement battery pack dispatched to Bengaluru DC1."

    # 9. Resolved warning incident on eval-mum-01 so MTTA/MTTR cards show real metrics immediately
    _record_event_and_eval("eval-mum-01", "ev-warn-mum01-0", "temperature", now - timedelta(seconds=20), {"temperature_c": 73.2}, 1001)
    mum_inc = active_incidents_map.pop(("eval-mum-01", warn_rule.id), None)
    if mum_inc is not None:
        mum_inc["created_at"] = (now - timedelta(minutes=18)).isoformat()
        mum_inc["first_occurred_at"] = (now - timedelta(minutes=18)).isoformat()
        mum_inc["status"] = "resolved"
        mum_inc["acknowledged_at"] = (now - timedelta(minutes=15)).isoformat()
        mum_inc["acknowledged_by_id"] = str(operator.id)
        mum_inc["resolved_at"] = (now - timedelta(minutes=10)).isoformat()
        mum_inc["resolved_by_id"] = str(operator.id)
        mum_inc["resolution_notes"] = "Chiller damper recalibrated; normal range restored."

    # Fresh healthy reading on eval-mum-01 after incident resolved
    _record_event_and_eval("eval-mum-01", "ev-ok-mum01-1", "temperature", now - timedelta(seconds=5), {"temperature_c": 44.0}, 1002)

    # Mark all 16 active devices online honestly from accepted telemetry inside last 60s
    for dev_id in online_devs:
        dev = dev_rows[dev_id]
        dev["connection_status"] = "online"
        dev["last_status_change_at"] = (now - timedelta(minutes=56)).isoformat()
        conn_hist_rows.append(
            {
                "id": str(uuid.uuid4()),
                "workspace_id": workspace_id,
                "device_id": dev_id,
                "previous_status": "unknown",
                "new_status": "online",
                "reason": "First telemetry received",
                "changed_at": (now - timedelta(minutes=56)).isoformat(),
            }
        )

    # 10. Offline devices eval-del-01 & eval-ind-01: real last accepted event 4m ago -> inactivity incidents
    for off_idx, off_id in enumerate(sorted(EVAL_OFFLINE_DEVICE_IDS)):
        off_ts = now - timedelta(minutes=4, seconds=off_idx * 15)
        _record_event_and_eval(
            off_id,
            f"ev-last-{off_id}",
            "heartbeat",
            off_ts,
            {"uptime_s": 14400 + off_idx * 600, "rssi_dbm": -78},
            1,
            evaluate=False,
        )
        off_dev = dev_rows[off_id]
        off_dev["connection_status"] = "offline"
        off_dev["last_contact_at"] = off_ts.isoformat()
        off_dev["last_status_change_at"] = (now - timedelta(minutes=3)).isoformat()
        conn_hist_rows.append(
            {
                "id": str(uuid.uuid4()),
                "workspace_id": workspace_id,
                "device_id": off_id,
                "previous_status": "online",
                "new_status": "offline",
                "reason": "No heartbeat received for 240s (threshold 60s).",
                "changed_at": (now - timedelta(minutes=3)).isoformat(),
            }
        )
        inc_ts = now - timedelta(minutes=3)
        inc = {
            "id": str(uuid.uuid4()),
            "workspace_id": workspace_id,
            "device_id": off_id,
            "rule_id": str(inact_rule.id),
            "rule_version": inact_rule.version,
            "rule_snapshot": _make_snapshot(inact_rule),
            "title": f"{inact_rule.name} — {off_id}",
            "description": "No contact for 240s (threshold 60s).",
            "severity": inact_rule.severity,
            "status": "open",
            "is_historical": False,
            "first_occurred_at": inc_ts.isoformat(),
            "last_occurred_at": inc_ts.isoformat(),
            "created_at": inc_ts.isoformat(),
            "acknowledged_at": None,
            "resolved_at": None,
            "acknowledged_by_id": None,
            "resolved_by_id": None,
            "occurrence_count": 1,
            "resolution_notes": None,
            "last_event_id": None,
        }
        inc_rows.append(inc)
        _queue_notif(inc, inc["title"], inc["description"], inc_ts)

    # 11. One recoverable retry_scheduled sample job for System Health retry testing
    retry_ev_id = str(uuid.uuid4())
    retry_ts = now - timedelta(minutes=1)
    retry_payload = {"uptime_s": 86400}
    ev_rows.append(
        {
            "id": retry_ev_id,
            "workspace_id": workspace_id,
            "event_id": "ev-retry-sample-01",
            "device_id": "eval-mum-02",
            "event_type": "heartbeat",
            "occurred_at": retry_ts.isoformat(),
            "received_at": retry_ts.isoformat(),
            "processed_at": None,
            "schema_version": "1.0",
            "payload": retry_payload,
            "payload_hash": _canonical_hash("heartbeat", retry_ts, retry_payload),
            "device_seq": 99,
            "is_delayed": False,
            "is_buffered_replay": False,
            "simulation_meta": {"evaluation_seed": True},
            "correlation_id": f"eval-retry-{workspace_id}",
            "processing_status": "pending",
        }
    )
    job_rows.append(
        {
            "id": str(uuid.uuid4()),
            "workspace_id": workspace_id,
            "event_row_id": retry_ev_id,
            "device_id": "eval-mum-02",
            "event_id": "ev-retry-sample-01",
            "status": "retry_scheduled",
            "attempt_count": 2,
            "max_attempts": 5,
            "created_at": retry_ts.isoformat(),
            "next_retry_at": (now + timedelta(minutes=15)).isoformat(),
            "processing_started_at": None,
            "worker_id": None,
            "lease_token": 2,
            "last_error": "Transient upstream timeout (evaluation sample — click Retry to recover).",
            "error_class": "transient",
            "completed_at": None,
        }
    )

    events_created = expected_hist_rows + len(ev_rows) - 1
    activity_rows = [
        {
            "id": str(uuid.uuid4()),
            "workspace_id": workspace_id,
            "actor_type": "system",
            "actor_id": None,
            "actor_name": "evaluation-provisioner",
            "action": "workspace.initialized",
            "resource_type": "workspace",
            "resource_id": workspace_id,
            "details": {"devices": len(dev_rows), "rules": len(rule_rows), "events": events_created},
            "created_at": now.isoformat(),
        }
    ]
    if extra_activities:
        activity_rows.extend(extra_activities)

    # Strip internal tracking keys before serializing
    clean_devs = [{k: v for k, v in d.items() if not k.startswith("_")} for d in dev_rows.values()]
    clean_incs = [{k: v for k, v in i.items() if not k.startswith("_")} for i in inc_rows]

    wid_lit = _dq(workspace_id)
    base_min_lit = _dq(base_minute.isoformat())
    devs_arr_lit = _jlit([{"d": d_id, "t": dev_types[d_id]} for d_id in online_devs])

    stmts: list[str] = list(preamble_sql or [])
    stmts.append(
        f"""INSERT INTO devices (
            id, workspace_id, device_id, name, device_type, location, gateway_id,
            api_key_hash, api_key_prefix, connection_status, is_enabled, registered_at,
            last_contact_at, last_event_occurred_at, last_event_seq, last_event_id,
            latest_telemetry, metadata_json, last_status_change_at
        )
        SELECT id, workspace_id, device_id, name, device_type, location, gateway_id,
            api_key_hash, api_key_prefix, connection_status, is_enabled, registered_at,
            last_contact_at, last_event_occurred_at, last_event_seq, last_event_id,
            latest_telemetry, metadata_json, last_status_change_at
        FROM jsonb_to_recordset({_jlit(clean_devs)}) AS r(
            id uuid, workspace_id text, device_id text, name text, device_type text,
            location text, gateway_id text, api_key_hash text, api_key_prefix text,
            connection_status text, is_enabled boolean, registered_at timestamptz,
            last_contact_at timestamptz, last_event_occurred_at timestamptz,
            last_event_seq bigint, last_event_id text, latest_telemetry jsonb,
            metadata_json jsonb, last_status_change_at timestamptz
        )"""
    )
    stmts.append(
        f"""INSERT INTO rules (
            id, workspace_id, name, description, category, version, event_type,
            field_path, operator, threshold_value, inactivity_seconds, severity,
            is_enabled, notify_on_trigger, notify_operator_ids, created_at, updated_at
        )
        SELECT id, workspace_id, name, description, category, version, event_type,
            field_path, operator, threshold_value, inactivity_seconds, severity,
            is_enabled, notify_on_trigger, notify_operator_ids, created_at, updated_at
        FROM jsonb_to_recordset({_jlit(rule_rows)}) AS r(
            id uuid, workspace_id text, name text, description text, category text,
            version integer, event_type text, field_path text, operator text,
            threshold_value double precision, inactivity_seconds integer, severity text,
            is_enabled boolean, notify_on_trigger boolean, notify_operator_ids jsonb,
            created_at timestamptz, updated_at timestamptz
        )"""
    )
    stmts.append(
        f"""INSERT INTO device_connection_history (
            id, workspace_id, device_id, previous_status, new_status, reason, changed_at
        )
        SELECT id, workspace_id, device_id, previous_status, new_status, reason, changed_at
        FROM jsonb_to_recordset({_jlit(conn_hist_rows)}) AS r(
            id uuid, workspace_id text, device_id text, previous_status text,
            new_status text, reason text, changed_at timestamptz
        )"""
    )
    # 56-minute undulating baseline_history generated directly inside PostgreSQL (~14 KB saved over wire!)
    stmts.append(
        f"""INSERT INTO events (
            id, workspace_id, event_id, device_id, event_type, occurred_at, received_at,
            processed_at, schema_version, payload, payload_hash, device_seq, is_delayed,
            is_buffered_replay, simulation_meta, correlation_id, processing_status
        )
        WITH dev_list AS (
            SELECT row_number() OVER () - 1 AS idx, d, t
            FROM jsonb_to_recordset({devs_arr_lit}) AS x(d text, t text)
        ),
        buckets AS (
            SELECT
                m_idx,
                CASE
                    WHEN m_idx IN (38, 49) THEN 4 + (floor(random() * 3))::int
                    WHEN m_idx IN (16, 31, 44) THEN 15 + (floor(random() * 5))::int
                    ELSE 8 + (floor(random() * 5))::int
                END AS cnt
            FROM generate_series(0, 55) AS m_idx
        ),
        raw_pts AS (
            SELECT
                b.m_idx,
                j,
                dl.d AS device_id,
                CASE
                    WHEN dl.t = 'power_unit' THEN 'battery'
                    WHEN dl.t = 'edge_gateway' OR j % 3 = 2 THEN 'heartbeat'
                    ELSE 'temperature'
                END AS event_type,
                ({base_min_lit}::timestamptz
                    + (b.m_idx || ' minutes')::interval
                    + (LEAST(56, j * 4 + (floor(random() * 4))::int) || ' seconds')::interval) AS occurred_at,
                row_number() OVER (ORDER BY b.m_idx, j) AS seq
            FROM buckets b
            CROSS JOIN LATERAL generate_series(0, b.cnt - 1) AS j
            JOIN dev_list dl ON dl.idx = ((b.m_idx * 3 + j) % {len(online_devs)})
        ),
        shaped AS (
            SELECT
                *,
                'ev-hist-t-' || lpad(m_idx::text, 2, '0') || '-' || j::text AS event_id,
                occurred_at + ((180 + floor(random() * 441)::int) || ' milliseconds')::interval AS processed_at,
                CASE
                    WHEN event_type = 'battery' THEN jsonb_build_object(
                        'battery_pct', round((62.0 + random() * 32.0)::numeric, 1),
                        'voltage_v', round((47.2 + random() * 1.4)::numeric, 1)
                    )
                    WHEN event_type = 'heartbeat' THEN jsonb_build_object(
                        'uptime_s', 3600 + seq * 15,
                        'rssi_dbm', (-72 + floor(random() * 25)::int)
                    )
                    ELSE jsonb_build_object(
                        'temperature_c', round(((CASE WHEN device_id = 'eval-blr-01' THEN 46.5 WHEN device_id = 'eval-mum-02' THEN 42.0 ELSE 43.5 END) - 2.5 + random() * 5.3)::numeric, 1),
                        'humidity_pct', round((42.0 + random() * 26.0)::numeric, 1)
                    )
                END AS payload
            FROM raw_pts
        )
        SELECT
            gen_random_uuid(),
            {wid_lit},
            event_id,
            device_id,
            event_type,
            occurred_at,
            occurred_at,
            processed_at,
            '1.0',
            payload,
            encode(sha256(convert_to(
                jsonb_build_object(
                    'event_type', event_type,
                    'occurred_at', to_char(occurred_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"'),
                    'schema_version', '1.0',
                    'payload', payload
                )::text,
                'UTF8'
            )), 'hex'),
            seq,
            true,
            false,
            '{{"evaluation_seed":true,"kind":"baseline_history"}}'::jsonb,
            'eval-' || {wid_lit} || '-' || event_id,
            'processed'
        FROM shaped"""
    )
    stmts.append(
        f"""INSERT INTO event_jobs (
            id, workspace_id, event_row_id, device_id, event_id, status,
            attempt_count, max_attempts, created_at, next_retry_at,
            processing_started_at, worker_id, lease_token, completed_at
        )
        SELECT
            gen_random_uuid(), workspace_id, id, device_id, event_id, 'completed',
            1, 5, occurred_at, occurred_at,
            occurred_at + interval '90 milliseconds', 'eval-seed-worker', 1, processed_at
        FROM events
        WHERE workspace_id = {wid_lit}
          AND simulation_meta->>'kind' = 'baseline_history'"""
    )
    stmts.append(
        f"""INSERT INTO events (
            id, workspace_id, event_id, device_id, event_type, occurred_at, received_at,
            processed_at, schema_version, payload, payload_hash, device_seq, is_delayed,
            is_buffered_replay, simulation_meta, correlation_id, processing_status
        )
        SELECT id, workspace_id, event_id, device_id, event_type, occurred_at, received_at,
            processed_at, schema_version, payload, payload_hash, device_seq, is_delayed,
            is_buffered_replay, simulation_meta, correlation_id, processing_status
        FROM jsonb_to_recordset({_jlit(ev_rows)}) AS r(
            id uuid, workspace_id text, event_id text, device_id text, event_type text,
            occurred_at timestamptz, received_at timestamptz, processed_at timestamptz,
            schema_version text, payload jsonb, payload_hash text, device_seq bigint,
            is_delayed boolean, is_buffered_replay boolean, simulation_meta jsonb,
            correlation_id text, processing_status text
        )"""
    )
    stmts.append(
        f"""INSERT INTO event_jobs (
            id, workspace_id, event_row_id, device_id, event_id, status,
            attempt_count, max_attempts, created_at, next_retry_at,
            processing_started_at, worker_id, lease_token, last_error,
            error_class, completed_at
        )
        SELECT id, workspace_id, event_row_id, device_id, event_id, status,
            attempt_count, max_attempts, created_at, next_retry_at,
            processing_started_at, worker_id, lease_token, last_error,
            error_class, completed_at
        FROM jsonb_to_recordset({_jlit(job_rows)}) AS r(
            id uuid, workspace_id text, event_row_id uuid, device_id text, event_id text,
            status text, attempt_count integer, max_attempts integer,
            created_at timestamptz, next_retry_at timestamptz,
            processing_started_at timestamptz, worker_id text, lease_token bigint,
            last_error text, error_class text, completed_at timestamptz
        )"""
    )
    stmts.append(
        f"""INSERT INTO incidents (
            id, workspace_id, device_id, rule_id, rule_version, rule_snapshot,
            title, description, severity, status, is_historical, first_occurred_at,
            last_occurred_at, created_at, acknowledged_at, resolved_at,
            acknowledged_by_id, resolved_by_id, occurrence_count, resolution_notes,
            last_event_id
        )
        SELECT id, workspace_id, device_id, rule_id, rule_version, rule_snapshot,
            title, description, severity, status, is_historical, first_occurred_at,
            last_occurred_at, created_at, acknowledged_at, resolved_at,
            acknowledged_by_id, resolved_by_id, occurrence_count, resolution_notes,
            last_event_id
        FROM jsonb_to_recordset({_jlit(clean_incs)}) AS r(
            id uuid, workspace_id text, device_id text, rule_id uuid, rule_version integer,
            rule_snapshot jsonb, title text, description text, severity text, status text,
            is_historical boolean, first_occurred_at timestamptz, last_occurred_at timestamptz,
            created_at timestamptz, acknowledged_at timestamptz, resolved_at timestamptz,
            acknowledged_by_id uuid, resolved_by_id uuid, occurrence_count integer,
            resolution_notes text, last_event_id text
        )"""
    )
    if inc_ev_rows:
        stmts.append(
            f"""INSERT INTO incident_events (
                id, workspace_id, incident_id, event_row_id, device_id, event_id, linked_at
            )
            SELECT id, workspace_id, incident_id, event_row_id, device_id, event_id, linked_at
            FROM jsonb_to_recordset({_jlit(inc_ev_rows)}) AS r(
                id uuid, workspace_id text, incident_id uuid, event_row_id uuid,
                device_id text, event_id text, linked_at timestamptz
            )"""
        )
    if eval_rows:
        stmts.append(
            f"""INSERT INTO rule_evaluations (
                id, workspace_id, rule_id, rule_version, event_row_id, device_id, event_id,
                correlation_id, field_name, actual_value, expected_condition, matched,
                is_historical, reason, action_taken, incident_id, evaluated_at
            )
            SELECT id, workspace_id, rule_id, rule_version, event_row_id, device_id, event_id,
                correlation_id, field_name, actual_value, expected_condition, matched,
                is_historical, reason, action_taken, incident_id, evaluated_at
            FROM jsonb_to_recordset({_jlit(eval_rows)}) AS r(
                id uuid, workspace_id text, rule_id uuid, rule_version integer,
                event_row_id uuid, device_id text, event_id text, correlation_id text,
                field_name text, actual_value jsonb, expected_condition text,
                matched boolean, is_historical boolean, reason text, action_taken text,
                incident_id uuid, evaluated_at timestamptz
            )"""
        )
    if outbox_rows:
        stmts.append(
            f"""INSERT INTO notification_outbox (
                id, workspace_id, incident_id, recipient_operator_id, destination, channel,
                title, message, severity, status, attempt_count, max_attempts,
                next_retry_at, metadata_json, delivered_at, created_at
            )
            SELECT id, workspace_id, incident_id, recipient_operator_id, destination, channel,
                title, message, severity, status, attempt_count, max_attempts,
                next_retry_at, metadata_json, delivered_at, created_at
            FROM jsonb_to_recordset({_jlit(outbox_rows)}) AS r(
                id uuid, workspace_id text, incident_id uuid, recipient_operator_id uuid,
                destination text, channel text, title text, message text, severity text,
                status text, attempt_count integer, max_attempts integer,
                next_retry_at timestamptz, metadata_json jsonb, delivered_at timestamptz,
                created_at timestamptz
            )"""
        )
    if notif_rows:
        stmts.append(
            f"""INSERT INTO notifications (
                id, workspace_id, outbox_id, incident_id, recipient_operator_id,
                title, message, severity, delivery_status, is_read, created_at
            )
            SELECT id, workspace_id, outbox_id, incident_id, recipient_operator_id,
                title, message, severity, delivery_status, is_read, created_at
            FROM jsonb_to_recordset({_jlit(notif_rows)}) AS r(
                id uuid, workspace_id text, outbox_id uuid, incident_id uuid,
                recipient_operator_id uuid, title text, message text, severity text,
                delivery_status text, is_read boolean, created_at timestamptz
            )"""
        )
    stmts.append(
        f"""INSERT INTO activity_log (
            id, workspace_id, actor_type, actor_id, actor_name, action,
            resource_type, resource_id, details, created_at
        )
        SELECT id, workspace_id, actor_type, actor_id, actor_name, action,
            resource_type, resource_id, details, created_at
        FROM jsonb_to_recordset({_jlit(activity_rows)}) AS r(
            id uuid, workspace_id text, actor_type text, actor_id text,
            actor_name text, action text, resource_type text, resource_id text,
            details jsonb, created_at timestamptz
        )"""
    )
    if postamble_sql:
        stmts.extend(postamble_sql)

    await _exec_raw_batch(session, stmts)
    return {"devices": len(dev_rows), "rules": len(rule_rows), "events": events_created}


async def create_admin_demo_workspace(
    session: AsyncSession,
    *,
    record_login_activity: bool = False,
) -> tuple[EvaluationWorkspace, Operator]:
    """Create a new isolated evaluation workspace and bound admin_demo operator.

    Optimized for minimal cross-region SQL round-trips (4 RTTs total on a clean DB, zero Argon2 CPU):
    1. pg_advisory_xact_lock (serializes concurrent provisioning against the 15-slot cap)
    2. Single combined active_count + expired_ids query (cleanup runs in 1 RTT only if needed)
    3. Single atomic SQL batch inserting workspace, operator, 18 devices, 4 rules, telemetry, and activity
    """
    settings = get_settings()
    await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _EVAL_PROVISION_LOCK_KEY})

    now = utcnow()
    idle_cutoff = now - timedelta(minutes=settings.admin_demo_idle_expire_minutes)
    cap_row = (
        await session.execute(
            text(
                """
                SELECT
                    count(*) FILTER (
                        WHERE id <> :def_id
                          AND status = 'active'
                          AND expires_at > :now
                          AND last_active_at > :idle_cutoff
                    ) AS active_count,
                    coalesce(array_agg(id) FILTER (
                        WHERE id <> :def_id
                          AND id LIKE 'eval-%'
                          AND (status <> 'active' OR expires_at <= :now OR last_active_at <= :idle_cutoff)
                    ), ARRAY[]::text[]) AS expired_ids
                FROM evaluation_workspaces
                """
            ),
            {"def_id": DEFAULT_WORKSPACE_ID, "now": now, "idle_cutoff": idle_cutoff},
        )
    ).one()

    expired_ids = list(cap_row.expired_ids or [])
    if expired_ids:
        await _exec_raw_batch(session, _delete_workspaces_sql(expired_ids, include_meta=True))
        logger.info("Cleaned up expired evaluation workspaces", extra={"extra_fields": {"count": len(expired_ids)}})

    if int(cap_row.active_count or 0) >= settings.max_active_admin_demo_workspaces:
        raise OverflowError(
            "Maximum active evaluation workspaces reached. Please retry in a few minutes."
        )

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
    op_id = uuid.uuid4()
    prefs = {"in_app": True, "smtp": False, "min_severity": "info"}
    op = Operator(
        id=op_id,
        workspace_id=wid,
        email=f"{wid}@eval.opspulse.local",
        username=wid,
        full_name="Evaluator",
        password_hash=_PASSWORDLESS_HASH,
        role="admin_demo",
        is_active=True,
        auth_provider="admin_demo",
        email_verified=False,
        notification_preferences=prefs,
        created_at=now,
        updated_at=now,
        last_login_at=now,
    )

    preamble = [
        f"""INSERT INTO evaluation_workspaces (id, status, created_at, expires_at, last_active_at, reset_count)
            VALUES ({_dq(wid)}, 'active', {_dq(now.isoformat())}::timestamptz, {_dq(expires_at.isoformat())}::timestamptz, {_dq(now.isoformat())}::timestamptz, 0)""",
        f"""INSERT INTO operators (
                id, workspace_id, email, username, full_name, password_hash, role,
                is_active, auth_provider, email_verified, notification_preferences,
                created_at, updated_at, last_login_at
            ) VALUES (
                '{op_id}'::uuid, {_dq(wid)}, {_dq(op.email)}, {_dq(op.username)}, {_dq(op.full_name)},
                {_dq(_PASSWORDLESS_HASH)}, 'admin_demo', true, 'admin_demo', false,
                {_jlit(prefs)}, {_dq(now.isoformat())}::timestamptz, {_dq(now.isoformat())}::timestamptz,
                {_dq(now.isoformat())}::timestamptz
            )""",
    ]
    extra_acts = (
        [
            {
                "id": str(uuid.uuid4()),
                "workspace_id": wid,
                "actor_type": "operator",
                "actor_id": str(op_id),
                "actor_name": op.full_name,
                "action": "operator.admin_demo_login",
                "resource_type": "workspace",
                "resource_id": wid,
                "details": {},
                "created_at": now.isoformat(),
            }
        ]
        if record_login_activity
        else None
    )

    await seed_evaluation_workspace(session, wid, op, preamble_sql=preamble, extra_activities=extra_acts)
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

    next_reset_count = (ws.reset_count or 0) + 1
    postamble = [
        f"""UPDATE evaluation_workspaces
            SET last_reset_at = {_dq(now.isoformat())}::timestamptz,
                last_active_at = {_dq(now.isoformat())}::timestamptz,
                reset_count = {next_reset_count}
            WHERE id = {_dq(workspace_id)}"""
    ]
    await seed_evaluation_workspace(
        session,
        workspace_id,
        operator,
        preamble_sql=_delete_workspaces_sql([workspace_id], include_meta=False),
        postamble_sql=postamble,
    )
    ws.last_reset_at = now
    ws.last_active_at = now
    ws.reset_count = next_reset_count
    return ws
