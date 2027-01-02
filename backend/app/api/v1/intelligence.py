"""Operational Intelligence API: correlations, anomaly detection, and read-only historical replay."""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_operator, require_safe_chaos_access
from app.core.database import get_db
from app.models.entities import Incident, IncidentCorrelation, Operator, utcnow
from app.services.intelligence import (
    analyze_and_persist_correlations,
    build_historical_replay,
    detect_device_anomalies,
)

router = APIRouter(prefix="/intelligence", tags=["intelligence"])


@router.get("/correlations")
async def list_correlations(
    limit: int = Query(default=20, ge=1, le=100),
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    ws = operator.workspace_id
    groups = list(
        (
            await db.execute(
                select(IncidentCorrelation)
                .where(IncidentCorrelation.workspace_id == ws)
                .order_by(desc(IncidentCorrelation.last_occurred_at))
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    out = []
    for g in groups:
        children = list(
            (
                await db.execute(
                    select(Incident.id, Incident.device_id, Incident.title, Incident.severity, Incident.status)
                    .where(Incident.workspace_id == ws, Incident.correlation_group_id == g.id)
                    .limit(25)
                )
            ).all()
        )
        out.append(
            {
                "id": str(g.id),
                "title": g.title,
                "location": g.location,
                "gateway_id": g.gateway_id,
                "category": g.category,
                "status": g.status,
                "confidence_score": g.confidence_score,
                "reason": g.reason,
                "child_count": g.child_count,
                "first_occurred_at": g.first_occurred_at.isoformat(),
                "last_occurred_at": g.last_occurred_at.isoformat(),
                "children": [
                    {
                        "id": str(c.id),
                        "device_id": c.device_id,
                        "title": c.title,
                        "severity": c.severity,
                        "status": c.status,
                    }
                    for c in children
                ],
            }
        )
    return out


@router.post("/correlations/analyze")
async def run_correlation_analysis(
    window_seconds: int = Query(default=300, ge=10, le=86400),
    min_devices: int = Query(default=2, ge=2, le=50),
    operator: Operator = Depends(require_safe_chaos_access),
    db: AsyncSession = Depends(get_db),
) -> dict:
    groups = await analyze_and_persist_correlations(
        db,
        window_seconds=window_seconds,
        min_devices=min_devices,
        workspace_id=operator.workspace_id,
    )
    await db.commit()
    return {"groups_found": len(groups), "groups": groups}


@router.get("/anomalies")
async def list_anomalies(
    z_threshold: float = Query(default=2.8, ge=1.0, le=10.0),
    device_id: str | None = Query(default=None),
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> dict:
    items = await detect_device_anomalies(
        db,
        device_id=device_id,
        z_threshold=z_threshold,
        workspace_id=operator.workspace_id,
    )
    anomaly_count = sum(1 for x in items if x["is_anomaly"])
    return {
        "anomaly_count": anomaly_count,
        "devices_evaluated": len(items),
        "z_threshold": z_threshold,
        "items": items,
    }


@router.get("/replay")
async def historical_replay(
    device_id: str | None = Query(default=None),
    minutes: int = Query(default=30, ge=1, le=1440),
    from_ts: datetime | None = Query(default=None),
    to_ts: datetime | None = Query(default=None),
    limit: int = Query(default=200, ge=10, le=500),
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> dict:
    end = to_ts or utcnow()
    start = from_ts or (end - timedelta(minutes=minutes))
    return await build_historical_replay(
        db,
        from_ts=start,
        to_ts=end,
        device_id=device_id,
        limit=limit,
        workspace_id=operator.workspace_id,
    )
