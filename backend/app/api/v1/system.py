"""System health, metrics, overview stats, dead-letter jobs, audit logs, and global search."""

from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_operator, require_admin, require_write_role
from app.core.config import get_settings
from app.core.database import get_db
from app.core.metrics import metrics
from app.models.entities import (
    ActivityLog,
    Device,
    Event,
    EventJob,
    Incident,
    NotificationOutbox,
    Operator,
    Rule,
    WorkerHeartbeat,
    utcnow,
)
from app.schemas.domain import (
    ActivityLogOut,
    EventJobOut,
    NotificationModeUpdate,
    WorkerHeartbeatOut,
)
from app.services.audit_service import record_activity
from app.services.notification_service import get_delivery_mode, set_delivery_mode

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/health")
async def system_health(
    _op: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> dict:
    db_ok = True
    db_error = None
    try:
        await db.execute(text("SELECT 1"))
    except Exception as exc:
        db_ok = False
        db_error = str(exc)

    now = utcnow()
    workers_rows = (await db.execute(select(WorkerHeartbeat).order_by(WorkerHeartbeat.worker_id))).scalars().all()
    workers: list[WorkerHeartbeatOut] = []
    active_event_workers = 0
    for w in workers_rows:
        age = max(0.0, (now - w.last_heartbeat_at).total_seconds())
        wo = WorkerHeartbeatOut.model_validate(w)
        wo.age_seconds = round(age, 1)
        workers.append(wo)
        if w.worker_type == "event" and w.status == "running" and age < 20.0:
            active_event_workers += 1

    queue_depth = (
        await db.execute(
            select(func.count(EventJob.id)).where(
                EventJob.status.in_(["pending", "retry_scheduled", "processing"])
            )
        )
    ).scalar_one()
    dlq_count = (
        await db.execute(select(func.count(EventJob.id)).where(EventJob.status == "dead_letter"))
    ).scalar_one()
    notif_failed = (
        await db.execute(
            select(func.count(NotificationOutbox.id)).where(
                NotificationOutbox.status.in_(["retry_scheduled", "dead_letter"])
            )
        )
    ).scalar_one()
    delivery_mode = await get_delivery_mode(db)

    if not db_ok:
        overall = "unhealthy"
    elif active_event_workers == 0 or delivery_mode == "simulate_failure" or int(dlq_count) > 0:
        overall = "degraded"
    else:
        overall = "healthy"

    return {
        "status": overall,
        "timestamp": now.isoformat(),
        "demo_mode": get_settings().demo_mode,
        "database": {"status": "healthy" if db_ok else "unhealthy", "error": db_error},
        "workers": workers,
        "active_event_workers": active_event_workers,
        "queue_depth": int(queue_depth),
        "dead_letter_jobs": int(dlq_count),
        "notification_failures": int(notif_failed),
        "notification_delivery_mode": delivery_mode,
        "connected_sse_clients": metrics.sse_clients,
    }


@router.get("/metrics")
async def system_metrics(
    _op: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> dict:
    now = utcnow()
    # Authoritative DB totals
    total_events = (await db.execute(select(func.count(Event.id)))).scalar_one()
    processed_events = (
        await db.execute(select(func.count(Event.id)).where(Event.processing_status == "processed"))
    ).scalar_one()
    delayed_events = (
        await db.execute(select(func.count(Event.id)).where(Event.is_delayed.is_(True)))
    ).scalar_one()

    dev_rows = (
        await db.execute(select(Device.connection_status, func.count(Device.id)).group_by(Device.connection_status))
    ).all()
    dev_counts = {"online": 0, "offline": 0, "unknown": 0}
    for st, cnt in dev_rows:
        dev_counts[st] = int(cnt)
    total_devices = sum(dev_counts.values())

    active_incidents = (
        await db.execute(
            select(func.count(Incident.id)).where(
                Incident.status.in_(["open", "acknowledged"]),
                Incident.is_historical.is_(False),
            )
        )
    ).scalar_one()
    critical_incidents = (
        await db.execute(
            select(func.count(Incident.id)).where(
                Incident.status.in_(["open", "acknowledged"]),
                Incident.severity == "critical",
                Incident.is_historical.is_(False),
            )
        )
    ).scalar_one()

    queue_depth = (
        await db.execute(
            select(func.count(EventJob.id)).where(EventJob.status.in_(["pending", "retry_scheduled"]))
        )
    ).scalar_one()
    oldest_pending = (
        await db.execute(
            select(func.min(EventJob.created_at)).where(EventJob.status.in_(["pending", "retry_scheduled"]))
        )
    ).scalar_one()
    oldest_pending_age_s = round((now - oldest_pending).total_seconds(), 2) if oldest_pending else 0.0
    retry_count = (
        await db.execute(select(func.count(EventJob.id)).where(EventJob.status == "retry_scheduled"))
    ).scalar_one()
    dlq_count = (
        await db.execute(select(func.count(EventJob.id)).where(EventJob.status == "dead_letter"))
    ).scalar_one()
    notif_failures = (
        await db.execute(
            select(func.count(NotificationOutbox.id)).where(
                NotificationOutbox.status.in_(["retry_scheduled", "dead_letter"])
            )
        )
    ).scalar_one()

    # Mean time to acknowledge & resolve (live incidents)
    mtta_row = (
        await db.execute(
            select(func.avg(func.extract("epoch", Incident.acknowledged_at - Incident.created_at))).where(
                Incident.acknowledged_at.is_not(None), Incident.is_historical.is_(False)
            )
        )
    ).scalar_one()
    mttr_row = (
        await db.execute(
            select(func.avg(func.extract("epoch", Incident.resolved_at - Incident.created_at))).where(
                Incident.resolved_at.is_not(None), Incident.is_historical.is_(False)
            )
        )
    ).scalar_one()

    # Throughput bucketed over last 60 minutes (or 15-min window)
    events_last_5m = (
        await db.execute(
            select(func.count(Event.id)).where(Event.received_at >= now - timedelta(minutes=5))
        )
    ).scalar_one()
    proc_last_5m = (
        await db.execute(
            select(func.count(Event.id)).where(Event.processed_at >= now - timedelta(minutes=5))
        )
    ).scalar_one()

    workers_rows = (await db.execute(select(WorkerHeartbeat))).scalars().all()
    active_workers = sum(
        1 for w in workers_rows if w.status == "running" and (now - w.last_heartbeat_at).total_seconds() < 20.0
    )
    oldest_hb_age = max(
        ((now - w.last_heartbeat_at).total_seconds() for w in workers_rows),
        default=0.0,
    )

    fleet_health_pct = (
        round(((dev_counts["online"]) / max(1, total_devices)) * 100.0, 1)
        if total_devices > 0
        else 100.0
    )

    # Event timeline histogram (last 60m in 5-min buckets)
    bucket_rows = (
        await db.execute(
            text(
                """
                SELECT
                    date_trunc('minute', received_at) AS bucket,
                    count(*) AS received_count,
                    count(*) FILTER (WHERE processing_status = 'processed') AS processed_count,
                    count(*) FILTER (WHERE is_delayed = true) AS delayed_count
                FROM events
                WHERE received_at >= :since
                GROUP BY 1
                ORDER BY 1 ASC
                """
            ),
            {"since": now - timedelta(minutes=60)},
        )
    ).all()
    throughput_series = [
        {
            "ts": r.bucket.isoformat(),
            "received": int(r.received_count),
            "processed": int(r.processed_count),
            "delayed": int(r.delayed_count),
        }
        for r in bucket_rows
    ]

    proc_snap = metrics.snapshot()
    return {
        "timestamp": now.isoformat(),
        "devices": {"total": total_devices, **dev_counts, "fleet_health_pct": fleet_health_pct},
        "events": {
            "total_received": int(total_events),
            "total_processed": int(processed_events),
            "total_delayed": int(delayed_events),
            "received_rate_per_min_5m": round(int(events_last_5m) / 5.0, 1),
            "processed_rate_per_min_5m": round(int(proc_last_5m) / 5.0, 1),
        },
        "incidents": {
            "active": int(active_incidents),
            "critical_active": int(critical_incidents),
            "mtta_seconds": round(float(mtta_row), 1) if mtta_row is not None else None,
            "mttr_seconds": round(float(mttr_row), 1) if mttr_row is not None else None,
        },
        "queue": {
            "depth": int(queue_depth),
            "oldest_pending_age_seconds": oldest_pending_age_s,
            "retry_scheduled": int(retry_count),
            "dead_letter": int(dlq_count),
        },
        "notifications": {"failures": int(notif_failures)},
        "workers": {"active_count": active_workers, "max_heartbeat_age_seconds": round(oldest_hb_age, 1)},
        "throughput_series": throughput_series,
        "process": proc_snap,
    }


@router.get("/jobs", response_model=list[EventJobOut])
async def list_jobs(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    _op: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> list[EventJobOut]:
    filters = []
    if status_filter:
        filters.append(EventJob.status == status_filter)
    rows = (
        await db.execute(select(EventJob).where(*filters).order_by(desc(EventJob.created_at)).limit(limit))
    ).scalars().all()
    return [EventJobOut.model_validate(r) for r in rows]


@router.post("/jobs/{job_id}/retry", response_model=EventJobOut)
async def retry_job(
    job_id: uuid.UUID,
    operator: Operator = Depends(require_write_role),
    db: AsyncSession = Depends(get_db),
) -> EventJobOut:
    job = (await db.execute(select(EventJob).where(EventJob.id == job_id).with_for_update())).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    if job.status not in ("dead_letter", "retry_scheduled"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only dead_letter or retry_scheduled jobs can be retried (current: {job.status}).",
        )
    job.status = "pending"
    job.attempt_count = 0
    job.next_retry_at = utcnow()
    job.last_error = None
    job.error_class = None
    job.lease_expires_at = None
    await db.execute(
        text("UPDATE events SET processing_status = 'pending' WHERE id = :eid"),
        {"eid": job.event_row_id},
    )
    await record_activity(
        db,
        actor_type="operator",
        actor_id=str(operator.id),
        actor_name=operator.full_name,
        action="job.manual_retry",
        resource_type="event_job",
        resource_id=str(job.id),
        details={"event_id": job.event_id, "device_id": job.device_id},
    )
    await db.commit()
    return EventJobOut.model_validate(job)


@router.get("/activity", response_model=list[ActivityLogOut])
async def list_activity(
    limit: int = Query(default=40, ge=1, le=200),
    _op: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> list[ActivityLogOut]:
    rows = (
        await db.execute(select(ActivityLog).order_by(desc(ActivityLog.created_at)).limit(limit))
    ).scalars().all()
    return [ActivityLogOut.model_validate(r) for r in rows]


@router.get("/settings/notification-mode")
async def get_notif_mode(
    _op: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return {"mode": await get_delivery_mode(db)}


@router.put("/settings/notification-mode")
async def update_notif_mode(
    payload: NotificationModeUpdate,
    operator: Operator = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if payload.mode == "simulate_failure" and not get_settings().demo_mode:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Simulated failure mode is restricted to DEMO_MODE.",
        )
    mode = await set_delivery_mode(db, payload.mode)
    await record_activity(
        db,
        actor_type="operator",
        actor_id=str(operator.id),
        actor_name=operator.full_name,
        action="settings.notification_mode_updated",
        resource_type="setting",
        resource_id="notification_delivery_mode",
        details={"mode": mode},
    )
    await db.commit()
    return {"mode": mode}


@router.get("/search")
async def global_search(
    q: str = Query(..., min_length=1, max_length=100),
    _op: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Fuzzy universal search using PostgreSQL pg_trgm similarity (graceful ILIKE fallback)."""
    raw_q = q.strip()
    pat = f"%{raw_q}%"
    fuzzy_mode = "pg_trgm"
    try:
        devs = (
            await db.execute(
                text(
                    """
                    SELECT device_id, name, location, connection_status,
                           GREATEST(similarity(name, :q), similarity(location, :q), similarity(device_id, :q)) AS score
                    FROM devices
                    WHERE name ILIKE :pat OR device_id ILIKE :pat OR location ILIKE :pat
                       OR similarity(name, :q) >= 0.2 OR similarity(location, :q) >= 0.2
                    ORDER BY score DESC
                    LIMIT 8
                    """
                ),
                {"q": raw_q, "pat": pat},
            )
        ).all()
        incs = (
            await db.execute(
                text(
                    """
                    SELECT id, title, severity, status, device_id,
                           GREATEST(similarity(title, :q), similarity(description, :q)) AS score
                    FROM incidents
                    WHERE title ILIKE :pat OR device_id ILIKE :pat OR description ILIKE :pat
                       OR similarity(title, :q) >= 0.2 OR similarity(description, :q) >= 0.2
                    ORDER BY score DESC, last_occurred_at DESC
                    LIMIT 8
                    """
                ),
                {"q": raw_q, "pat": pat},
            )
        ).all()
        rules = (
            await db.execute(
                text(
                    """
                    SELECT id, name, category, severity, is_enabled,
                           GREATEST(similarity(name, :q), similarity(COALESCE(event_type, ''), :q)) AS score
                    FROM rules
                    WHERE name ILIKE :pat OR COALESCE(event_type, '') ILIKE :pat
                       OR similarity(name, :q) >= 0.2 OR similarity(COALESCE(event_type, ''), :q) >= 0.2
                    ORDER BY score DESC
                    LIMIT 8
                    """
                ),
                {"q": raw_q, "pat": pat},
            )
        ).all()
    except Exception:
        await db.rollback()
        fuzzy_mode = "ilike_fallback"
        devs = (
            await db.execute(
                select(Device.device_id, Device.name, Device.location, Device.connection_status)
                .where(or_(Device.device_id.ilike(pat), Device.name.ilike(pat), Device.location.ilike(pat)))
                .limit(8)
            )
        ).all()
        incs = (
            await db.execute(
                select(Incident.id, Incident.title, Incident.severity, Incident.status, Incident.device_id)
                .where(or_(Incident.title.ilike(pat), Incident.device_id.ilike(pat)))
                .order_by(desc(Incident.last_occurred_at))
                .limit(8)
            )
        ).all()
        rules = (
            await db.execute(
                select(Rule.id, Rule.name, Rule.category, Rule.severity, Rule.is_enabled)
                .where(Rule.name.ilike(pat))
                .limit(8)
            )
        ).all()

    return {
        "search_mode": fuzzy_mode,
        "devices": [
            {"device_id": d.device_id, "name": d.name, "location": d.location, "status": d.connection_status}
            for d in devs
        ],
        "incidents": [
            {"id": str(i.id), "title": i.title, "severity": i.severity, "status": i.status, "device_id": i.device_id}
            for i in incs
        ],
        "rules": [
            {"id": str(r.id), "name": r.name, "category": r.category, "severity": r.severity, "is_enabled": r.is_enabled}
            for r in rules
        ],
    }
