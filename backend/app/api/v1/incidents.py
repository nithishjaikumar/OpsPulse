"""Incident management endpoints with backend transition validation & audit trail."""

from __future__ import annotations

import csv
import io
import math
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_operator, require_write_role
from app.core.database import get_db
from app.models.entities import (
    ActivityLog,
    Device,
    Event,
    Incident,
    IncidentEvent,
    NotificationOutbox,
    Operator,
    Rule,
    RuleEvaluation,
)
from app.schemas.common import PaginatedResponse
from app.schemas.domain import (
    ActivityLogOut,
    IncidentActionRequest,
    IncidentOut,
    NotificationOutboxOut,
)
from app.schemas.event import EventOut, RuleEvaluationOut
from app.services.incident_service import acknowledge_incident, resolve_incident

router = APIRouter(prefix="/incidents", tags=["incidents"])


def _enrich_incident(
    inc: Incident,
    device_map: dict[str, Device],
    rule_map: dict[uuid.UUID, Rule],
    op_map: dict[uuid.UUID, Operator],
) -> IncidentOut:
    out = IncidentOut.model_validate(inc)
    dev = device_map.get(inc.device_id)
    if dev:
        out.device_name = dev.name
        out.device_location = dev.location
    rule = rule_map.get(inc.rule_id)
    if rule:
        out.rule_name = rule.name
    if inc.acknowledged_by_id and inc.acknowledged_by_id in op_map:
        out.acknowledged_by_name = op_map[inc.acknowledged_by_id].full_name
    if inc.resolved_by_id and inc.resolved_by_id in op_map:
        out.resolved_by_name = op_map[inc.resolved_by_id].full_name
    return out


async def _load_maps(
    db: AsyncSession, incidents: list[Incident], *, workspace_id: str = "default"
) -> tuple[dict[str, Device], dict[uuid.UUID, Rule], dict[uuid.UUID, Operator]]:
    dev_ids = {i.device_id for i in incidents}
    rule_ids = {i.rule_id for i in incidents}
    op_ids = {
        uid
        for i in incidents
        for uid in (i.acknowledged_by_id, i.resolved_by_id)
        if uid is not None
    }
    devs = (
        {
            d.device_id: d
            for d in (
                await db.execute(
                    select(Device).where(
                        Device.workspace_id == workspace_id, Device.device_id.in_(dev_ids)
                    )
                )
            ).scalars()
        }
        if dev_ids
        else {}
    )
    rules = (
        {
            r.id: r
            for r in (
                await db.execute(
                    select(Rule).where(Rule.workspace_id == workspace_id, Rule.id.in_(rule_ids))
                )
            ).scalars()
        }
        if rule_ids
        else {}
    )
    ops = (
        {
            o.id: o
            for o in (
                await db.execute(
                    select(Operator).where(
                        Operator.workspace_id == workspace_id, Operator.id.in_(op_ids)
                    )
                )
            ).scalars()
        }
        if op_ids
        else {}
    )
    return devs, rules, ops


@router.get("", response_model=PaginatedResponse[IncidentOut])
async def list_incidents(
    status_filter: str | None = Query(default=None, alias="status"),
    severity: str | None = Query(default=None),
    device_id: str | None = Query(default=None),
    include_historical: bool = Query(default=False),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[IncidentOut]:
    ws = operator.workspace_id
    filters = [Incident.workspace_id == ws]
    if not include_historical:
        filters.append(Incident.is_historical.is_(False))
    if status_filter:
        statuses = [s.strip() for s in status_filter.split(",") if s.strip()]
        filters.append(Incident.status.in_(statuses))
    if severity:
        filters.append(Incident.severity == severity)
    if device_id:
        filters.append(Incident.device_id == device_id)
    if search:
        pat = f"%{search.strip()}%"
        filters.append(or_(Incident.title.ilike(pat), Incident.device_id.ilike(pat), Incident.description.ilike(pat)))

    total = (await db.execute(select(func.count(Incident.id)).where(*filters))).scalar_one()
    rows = list(
        (
            await db.execute(
                select(Incident)
                .where(*filters)
                .order_by(desc(Incident.last_occurred_at))
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    dev_map, rule_map, op_map = await _load_maps(db, rows, workspace_id=ws)
    return PaginatedResponse(
        items=[_enrich_incident(i, dev_map, rule_map, op_map) for i in rows],
        total=int(total),
        page=page,
        page_size=page_size,
        total_pages=max(1, math.ceil(int(total) / page_size)),
    )


@router.get("/export")
async def export_incidents_csv(
    include_historical: bool = Query(default=True),
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    filters = [Incident.workspace_id == operator.workspace_id]
    if not include_historical:
        filters.append(Incident.is_historical.is_(False))
    rows = list(
        (await db.execute(select(Incident).where(*filters).order_by(desc(Incident.created_at)).limit(2000)))
        .scalars()
        .all()
    )
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "id",
            "title",
            "device_id",
            "severity",
            "status",
            "is_historical",
            "occurrence_count",
            "first_occurred_at",
            "last_occurred_at",
            "acknowledged_at",
            "resolved_at",
            "resolution_notes",
        ]
    )
    for i in rows:
        w.writerow(
            [
                str(i.id),
                i.title,
                i.device_id,
                i.severity,
                i.status,
                i.is_historical,
                i.occurrence_count,
                i.first_occurred_at.isoformat(),
                i.last_occurred_at.isoformat(),
                i.acknowledged_at.isoformat() if i.acknowledged_at else "",
                i.resolved_at.isoformat() if i.resolved_at else "",
                i.resolution_notes or "",
            ]
        )
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=opspulse-incidents.csv"},
    )


@router.get("/{incident_id}")
async def get_incident_detail(
    incident_id: uuid.UUID,
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> dict:
    ws = operator.workspace_id
    inc = (
        await db.execute(
            select(Incident).where(Incident.id == incident_id, Incident.workspace_id == ws)
        )
    ).scalar_one_or_none()
    if inc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")
    dev_map, rule_map, op_map = await _load_maps(db, [inc], workspace_id=ws)

    events = list(
        (
            await db.execute(
                select(Event)
                .join(IncidentEvent, IncidentEvent.event_row_id == Event.id)
                .where(
                    IncidentEvent.workspace_id == ws,
                    IncidentEvent.incident_id == inc.id,
                    Event.workspace_id == ws,
                )
                .order_by(desc(Event.occurred_at))
                .limit(50)
            )
        )
        .scalars()
        .all()
    )
    timeline = list(
        (
            await db.execute(
                select(ActivityLog)
                .where(
                    ActivityLog.workspace_id == ws,
                    ActivityLog.resource_type == "incident",
                    ActivityLog.resource_id == str(inc.id),
                )
                .order_by(desc(ActivityLog.created_at))
                .limit(50)
            )
        )
        .scalars()
        .all()
    )
    evals = (
        await db.execute(
            select(RuleEvaluation, Rule.name)
            .outerjoin(Rule, RuleEvaluation.rule_id == Rule.id)
            .where(RuleEvaluation.workspace_id == ws, RuleEvaluation.incident_id == inc.id)
            .order_by(desc(RuleEvaluation.evaluated_at))
            .limit(30)
        )
    ).all()
    eval_outs = []
    for ev_row, r_name in evals:
        o = RuleEvaluationOut.model_validate(ev_row)
        o.rule_name = r_name
        eval_outs.append(o)

    outbox = list(
        (
            await db.execute(
                select(NotificationOutbox)
                .where(
                    NotificationOutbox.workspace_id == ws,
                    NotificationOutbox.incident_id == inc.id,
                )
                .order_by(desc(NotificationOutbox.created_at))
            )
        )
        .scalars()
        .all()
    )

    return {
        "incident": _enrich_incident(inc, dev_map, rule_map, op_map),
        "events": [EventOut.model_validate(e) for e in events],
        "timeline": [ActivityLogOut.model_validate(t) for t in timeline],
        "evaluations": eval_outs,
        "notifications": [NotificationOutboxOut.model_validate(n) for n in outbox],
    }


async def _enrich_single_fast(
    db: AsyncSession, inc: Incident, operator: Operator
) -> IncidentOut:
    """Enrich one mutated incident in at most 1 SQL round-trip (vs 3 sequential queries)."""
    ws = operator.workspace_id
    out = IncidentOut.model_validate(inc)
    meta = (
        await db.execute(
            select(Device.name, Device.location, Rule.name)
            .select_from(Device)
            .outerjoin(Rule, (Rule.id == inc.rule_id) & (Rule.workspace_id == ws))
            .where(Device.workspace_id == ws, Device.device_id == inc.device_id)
        )
    ).one_or_none()
    if meta is not None:
        out.device_name, out.device_location, out.rule_name = meta
    if inc.acknowledged_by_id == operator.id:
        out.acknowledged_by_name = operator.full_name
    if inc.resolved_by_id == operator.id:
        out.resolved_by_name = operator.full_name
    return out


@router.post("/{incident_id}/acknowledge", response_model=IncidentOut)
async def ack_incident(
    incident_id: uuid.UUID,
    body: IncidentActionRequest | None = None,
    operator: Operator = Depends(require_write_role),
    db: AsyncSession = Depends(get_db),
) -> IncidentOut:
    inc, err = await acknowledge_incident(db, incident_id, operator, notes=body.notes if body else None)
    if inc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=err)
    if err is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=err)
    out = await _enrich_single_fast(db, inc, operator)
    await db.commit()
    return out


@router.post("/{incident_id}/resolve", response_model=IncidentOut)
async def res_incident(
    incident_id: uuid.UUID,
    body: IncidentActionRequest | None = None,
    operator: Operator = Depends(require_write_role),
    db: AsyncSession = Depends(get_db),
) -> IncidentOut:
    inc, err = await resolve_incident(db, incident_id, operator, notes=body.notes if body else None)
    if inc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=err)
    out = await _enrich_single_fast(db, inc, operator)
    await db.commit()
    return out
