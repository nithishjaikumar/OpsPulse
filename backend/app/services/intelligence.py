"""Operational intelligence services:
1. Shared-infrastructure incident correlation (gateway / location parent groups).
2. Explainable statistical anomaly detection (rolling mean + std-dev z-score).
3. Read-only historical event replay (zero DB mutation, zero notifications).
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import desc, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.entities import (
    Device,
    Event,
    Incident,
    IncidentCorrelation,
    RuleEvaluation,
    utcnow,
)


async def analyze_and_persist_correlations(
    session: AsyncSession,
    *,
    window_seconds: int | None = None,
    min_devices: int | None = None,
    workspace_id: str = "default",
) -> list[dict[str, Any]]:
    """Group active non-historical incidents sharing a gateway_id or location within time window.

    Preserves every individual child incident intact and labels parent groups explicitly
    as *suspected* shared infrastructure failures (never confirmed root-cause diagnoses).
    """
    settings = get_settings()
    win_s = window_seconds if window_seconds is not None else settings.correlation_window_seconds
    min_devs = min_devices if min_devices is not None else settings.correlation_min_devices
    now = utcnow()
    cutoff = now - timedelta(seconds=win_s)

    incs = list(
        (
            await session.execute(
                select(Incident)
                .where(
                    Incident.workspace_id == workspace_id,
                    Incident.status.in_(["open", "acknowledged"]),
                    Incident.is_historical.is_(False),
                    Incident.last_occurred_at >= cutoff,
                )
                .order_by(desc(Incident.last_occurred_at))
            )
        )
        .scalars()
        .all()
    )
    if not incs:
        return []

    dev_ids = {i.device_id for i in incs}
    devs = {
        d.device_id: d
        for d in (
            await session.execute(
                select(Device).where(Device.workspace_id == workspace_id, Device.device_id.in_(dev_ids))
            )
        ).scalars()
    }

    # Prefer shared gateway_id when present; fallback to shared location
    buckets: dict[tuple[str, str], list[Incident]] = defaultdict(list)
    for inc in incs:
        dev = devs.get(inc.device_id)
        if not dev:
            continue
        if dev.gateway_id:
            buckets[("gateway", dev.gateway_id)].append(inc)
        elif dev.location:
            buckets[("location", dev.location)].append(inc)

    created_or_updated: list[dict[str, Any]] = []
    for (scope_kind, scope_val), group_incs in buckets.items():
        distinct_devices = sorted({i.device_id for i in group_incs})
        if len(distinct_devices) < min_devs:
            continue

        # Check if an active correlation group already exists for this scope in this workspace
        if scope_kind == "gateway":
            existing = (
                await session.execute(
                    select(IncidentCorrelation).where(
                        IncidentCorrelation.workspace_id == workspace_id,
                        IncidentCorrelation.gateway_id == scope_val,
                        IncidentCorrelation.status == "active",
                    )
                )
            ).scalar_one_or_none()
        else:
            existing = (
                await session.execute(
                    select(IncidentCorrelation).where(
                        IncidentCorrelation.workspace_id == workspace_id,
                        IncidentCorrelation.location == scope_val,
                        IncidentCorrelation.gateway_id.is_(None),
                        IncidentCorrelation.status == "active",
                    )
                )
            ).scalar_one_or_none()

        first_ts = min(i.first_occurred_at for i in group_incs)
        last_ts = max(i.last_occurred_at for i in group_incs)
        confidence = round(min(0.95, 0.55 + 0.1 * len(distinct_devices)), 2)
        reason = (
            f"Suspected shared {scope_kind} issue: {len(distinct_devices)} devices "
            f"({', '.join(distinct_devices[:5])}) reported active incidents within {win_s}s."
        )

        if existing is None:
            existing = IncidentCorrelation(
                id=uuid.uuid4(),
                workspace_id=workspace_id,
                title=f"Suspected Shared {scope_kind.title()} Failure — {scope_val}",
                location=scope_val if scope_kind == "location" else (devs[distinct_devices[0]].location),
                gateway_id=scope_val if scope_kind == "gateway" else None,
                category=f"shared_{scope_kind}",
                status="active",
                confidence_score=confidence,
                reason=reason,
                child_count=len(group_incs),
                first_occurred_at=first_ts,
                last_occurred_at=last_ts,
                created_at=now,
            )
            session.add(existing)
            await session.flush()
        else:
            existing.confidence_score = confidence
            existing.reason = reason
            existing.child_count = len(group_incs)
            existing.last_occurred_at = max(existing.last_occurred_at, last_ts)

        for inc in group_incs:
            inc.correlation_group_id = existing.id

        created_or_updated.append(
            {
                "id": str(existing.id),
                "title": existing.title,
                "scope_kind": scope_kind,
                "scope_value": scope_val,
                "confidence_score": existing.confidence_score,
                "reason": existing.reason,
                "device_ids": distinct_devices,
                "child_incident_count": len(group_incs),
                "last_occurred_at": existing.last_occurred_at.isoformat(),
            }
        )

    await session.flush()
    return created_or_updated


async def detect_device_anomalies(
    session: AsyncSession,
    *,
    device_id: str | None = None,
    z_threshold: float | None = None,
    min_samples: int | None = None,
    lookback_events: int = 80,
    workspace_id: str = "default",
) -> list[dict[str, Any]]:
    """Lightweight explainable z-score anomaly detector over per-device rolling baselines.

    Operates independently from deterministic rules — never creates production incidents.
    """
    settings = get_settings()
    threshold = z_threshold if z_threshold is not None else settings.anomaly_z_threshold
    min_n = min_samples if min_samples is not None else settings.anomaly_min_samples

    dev_query = select(Device).where(Device.workspace_id == workspace_id, Device.is_enabled.is_(True))
    if device_id:
        dev_query = dev_query.where(Device.device_id == device_id)
    devices = list((await session.execute(dev_query.order_by(Device.device_id))).scalars().all())
    if not devices:
        return []

    # Batch-fetch top N temperature events per device in ONE window-function query (eliminates N+1)
    dev_ids = [d.device_id for d in devices]
    ranked_rows = (
        await session.execute(
            text(
                """
                SELECT event_id, device_id, occurred_at, payload
                FROM (
                    SELECT
                        event_id,
                        device_id,
                        occurred_at,
                        payload,
                        ROW_NUMBER() OVER (PARTITION BY device_id ORDER BY occurred_at DESC) AS rn
                    FROM events
                    WHERE workspace_id = :wid
                      AND event_type = 'temperature'
                      AND device_id = ANY(:dev_ids)
                ) ranked
                WHERE rn <= :lim
                ORDER BY device_id ASC, occurred_at DESC
                """
            ),
            {"wid": workspace_id, "dev_ids": dev_ids, "lim": lookback_events},
        )
    ).all()
    events_by_device: dict[str, list] = defaultdict(list)
    for row in ranked_rows:
        events_by_device[row.device_id].append(row)

    results: list[dict[str, Any]] = []
    for dev in devices:
        events = events_by_device.get(dev.device_id, [])
        readings = [
            (ev.occurred_at, float(ev.payload["temperature_c"]), ev.event_id)
            for ev in events
            if isinstance((ev.payload or {}).get("temperature_c"), (int, float))
            and not isinstance(ev.payload["temperature_c"], bool)
        ]
        if len(readings) < min_n:
            results.append(
                {
                    "device_id": dev.device_id,
                    "location": dev.location,
                    "metric": "temperature_c",
                    "status": "insufficient_data",
                    "is_anomaly": False,
                    "sample_count": len(readings),
                    "min_samples_required": min_n,
                    "z_score": None,
                    "latest_value": readings[0][1] if readings else None,
                    "baseline_mean": None,
                    "baseline_std": None,
                    "reason": f"Need at least {min_n} temperature readings for baseline (have {len(readings)}).",
                }
            )
            continue

        latest_ts, latest_val, latest_eid = readings[0]
        baseline_vals = [r[1] for r in readings[1:]]
        mean = sum(baseline_vals) / len(baseline_vals)
        variance = sum((x - mean) ** 2 for x in baseline_vals) / max(1, len(baseline_vals))
        std = math.sqrt(variance)

        if std < 0.01:
            z_score = 0.0 if abs(latest_val - mean) < 0.5 else 9.9
        else:
            z_score = round((latest_val - mean) / std, 2)

        is_anomaly = abs(z_score) >= threshold
        direction = "above" if latest_val >= mean else "below"
        reason = (
            f"Latest temperature {latest_val:.1f}°C is {abs(z_score):.2f}σ {direction} "
            f"rolling baseline ({mean:.1f}°C ± {std:.1f}°C across {len(baseline_vals)} samples)."
        )
        results.append(
            {
                "device_id": dev.device_id,
                "location": dev.location,
                "metric": "temperature_c",
                "status": "anomaly" if is_anomaly else "normal",
                "is_anomaly": is_anomaly,
                "sample_count": len(readings),
                "latest_event_id": latest_eid,
                "latest_at": latest_ts.isoformat(),
                "latest_value": round(latest_val, 2),
                "baseline_mean": round(mean, 2),
                "baseline_std": round(std, 2),
                "z_score": z_score,
                "z_threshold": threshold,
                "reason": reason,
                "recent_samples": [
                    {"ts": ts.isoformat(), "value": val} for ts, val, _eid in reversed(readings[:20])
                ],
            }
        )
    return results


async def build_historical_replay(
    session: AsyncSession,
    *,
    from_ts: datetime,
    to_ts: datetime,
    device_id: str | None = None,
    limit: int = 200,
    workspace_id: str = "default",
) -> dict[str, Any]:
    """Read-only historical investigation snapshot over a time window.

    NEVER creates incidents, sends notifications, or modifies device state.
    """
    filters = [Event.workspace_id == workspace_id, Event.occurred_at >= from_ts, Event.occurred_at <= to_ts]
    if device_id:
        filters.append(Event.device_id == device_id)

    events = list(
        (
            await session.execute(
                select(Event).where(*filters).order_by(Event.occurred_at.asc()).limit(limit)
            )
        )
        .scalars()
        .all()
    )
    inc_filters = [
        Incident.workspace_id == workspace_id,
        Incident.first_occurred_at <= to_ts,
        Incident.last_occurred_at >= from_ts,
    ]
    if device_id:
        inc_filters.append(Incident.device_id == device_id)
    incidents = list(
        (await session.execute(select(Incident).where(*inc_filters).order_by(Incident.first_occurred_at.asc()).limit(50)))
        .scalars()
        .all()
    )
    eval_filters = [
        RuleEvaluation.workspace_id == workspace_id,
        RuleEvaluation.evaluated_at >= from_ts,
        RuleEvaluation.evaluated_at <= to_ts,
    ]
    if device_id:
        eval_filters.append(RuleEvaluation.device_id == device_id)
    evals = list(
        (await session.execute(select(RuleEvaluation).where(*eval_filters).order_by(RuleEvaluation.evaluated_at.asc()).limit(100)))
        .scalars()
        .all()
    )

    return {
        "mode": "read_only_replay",
        "from_ts": from_ts.isoformat(),
        "to_ts": to_ts.isoformat(),
        "device_id": device_id,
        "truncated": len(events) >= limit,
        "event_count": len(events),
        "events": [
            {
                "id": str(e.id),
                "event_id": e.event_id,
                "device_id": e.device_id,
                "event_type": e.event_type,
                "occurred_at": e.occurred_at.isoformat(),
                "received_at": e.received_at.isoformat(),
                "payload": e.payload,
                "is_delayed": e.is_delayed,
                "processing_status": e.processing_status,
            }
            for e in events
        ],
        "incidents": [
            {
                "id": str(i.id),
                "title": i.title,
                "device_id": i.device_id,
                "severity": i.severity,
                "status": i.status,
                "first_occurred_at": i.first_occurred_at.isoformat(),
                "last_occurred_at": i.last_occurred_at.isoformat(),
            }
            for i in incidents
        ],
        "evaluations": [
            {
                "id": str(ev.id),
                "device_id": ev.device_id,
                "event_id": ev.event_id,
                "matched": ev.matched,
                "reason": ev.reason,
                "evaluated_at": ev.evaluated_at.isoformat(),
            }
            for ev in evals
        ],
    }
