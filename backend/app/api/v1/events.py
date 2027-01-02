"""Event ingestion (single & batch), exploration, CSV export, and event journey tracker."""

from __future__ import annotations

import csv
import io
import math
import time
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import check_ingest_rate_limit, get_current_operator, verify_device_api_key
from app.core.config import get_settings
from app.core.database import get_db
from app.core.logging import request_id_var
from app.core.metrics import metrics
from app.models.entities import Event, EventJob, IncidentEvent, Operator, Rule, RuleEvaluation
from app.schemas.common import PaginatedResponse
from app.schemas.event import (
    BatchEventIn,
    BatchIngestResponse,
    EventIn,
    EventIngestResult,
    EventJourneyOut,
    EventOut,
    JourneyStage,
    RuleEvaluationOut,
)
from app.services.event_ingestion import ingest_single_event

router = APIRouter(prefix="/events", tags=["events"])


@router.post("", response_model=EventIngestResult, status_code=status.HTTP_202_ACCEPTED)
async def ingest_event(
    event_in: EventIn,
    response: Response,
    x_device_key: str | None = Header(default=None, alias="X-Device-Key"),
    db: AsyncSession = Depends(get_db),
) -> EventIngestResult:
    """Ingest a single device event with durable atomic persistence & idempotency."""
    t0 = time.perf_counter()
    check_ingest_rate_limit(f"dev:{event_in.device_id}")
    device = await verify_device_api_key(event_in.device_id, x_device_key, db)
    if device.workspace_id != "default":
        max_events = get_settings().admin_demo_max_events_per_workspace
        ev_count = (
            await db.execute(select(func.count(Event.id)).where(Event.workspace_id == device.workspace_id))
        ).scalar_one()
        if ev_count >= max_events:
            from app.services.workspace_service import prune_workspace_events

            await prune_workspace_events(db, device.workspace_id, max_events - 1)
            ev_count = (
                await db.execute(select(func.count(Event.id)).where(Event.workspace_id == device.workspace_id))
            ).scalar_one()
        if ev_count >= max_events:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Evaluation workspace event limit reached. Reset workspace to clear older events.",
            )

    result = await ingest_single_event(
        db,
        event_in,
        device=device,
        correlation_id=request_id_var.get() or str(uuid.uuid4()),
    )
    await db.commit()
    metrics.record_ingest_latency((time.perf_counter() - t0) * 1000.0)

    if result.status == "duplicate":
        response.status_code = status.HTTP_200_OK
    elif result.status == "conflict":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": result.error_code,
                "message": result.error,
                "event_id": result.event_id,
                "device_id": result.device_id,
            },
        )
    return result


@router.post("/batch", response_model=BatchIngestResponse)
async def ingest_event_batch(
    batch: BatchEventIn,
    x_device_key: str | None = Header(default=None, alias="X-Device-Key"),
    db: AsyncSession = Depends(get_db),
) -> BatchIngestResponse:
    """Batch ingestion with per-event validation and per-event idempotency results.

    Semantics: each valid event is validated and persisted independently inside its own
    savepoint so one malformed payload does NOT discard valid events in the same batch.
    """
    settings = get_settings()
    if len(batch.events) > settings.max_batch_size:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Batch size {len(batch.events)} exceeds limit of {settings.max_batch_size}.",
        )

    t0 = time.perf_counter()
    corr_base = request_id_var.get() or str(uuid.uuid4())
    results: list[EventIngestResult] = []
    accepted = duplicates = conflicts = rejected = 0
    device_cache: dict = {}

    for idx, raw in enumerate(batch.events):
        try:
            event_in = EventIn.model_validate(raw)
        except ValidationError as exc:
            rejected += 1
            metrics.record_rejected()
            results.append(
                EventIngestResult(
                    event_id=str(raw.get("event_id", f"index-{idx}")),
                    device_id=str(raw.get("device_id", "unknown")),
                    status="rejected",
                    error="; ".join(e["msg"] for e in exc.errors()[:3]),
                    error_code="VALIDATION_ERROR",
                )
            )
            continue

        check_ingest_rate_limit(f"dev:{event_in.device_id}")
        try:
            if event_in.device_id not in device_cache:
                device_cache[event_in.device_id] = await verify_device_api_key(
                    event_in.device_id, x_device_key, db
                )
            device = device_cache[event_in.device_id]
        except HTTPException as exc:
            rejected += 1
            metrics.record_rejected()
            results.append(
                EventIngestResult(
                    event_id=event_in.event_id,
                    device_id=event_in.device_id,
                    status="rejected",
                    error=str(exc.detail),
                    error_code="AUTH_ERROR",
                )
            )
            continue

        async with db.begin_nested():
            res = await ingest_single_event(
                db,
                event_in,
                device=device,
                correlation_id=f"{corr_base}-{idx}",
            )
        results.append(res)
        if res.status == "accepted":
            accepted += 1
        elif res.status == "duplicate":
            duplicates += 1
        elif res.status == "conflict":
            conflicts += 1

    await db.commit()
    metrics.record_ingest_latency((time.perf_counter() - t0) * 1000.0)
    return BatchIngestResponse(
        total=len(batch.events),
        accepted=accepted,
        duplicates=duplicates,
        conflicts=conflicts,
        rejected=rejected,
        results=results,
    )


@router.get("", response_model=PaginatedResponse[EventOut])
async def list_events(
    device_id: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    processing_status: str | None = Query(default=None),
    is_delayed: bool | None = Query(default=None),
    search: str | None = Query(default=None),
    from_ts: datetime | None = Query(default=None),
    to_ts: datetime | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[EventOut]:
    filters = [Event.workspace_id == operator.workspace_id]
    if device_id:
        filters.append(Event.device_id == device_id)
    if event_type:
        filters.append(Event.event_type == event_type)
    if processing_status:
        filters.append(Event.processing_status == processing_status)
    if is_delayed is not None:
        filters.append(Event.is_delayed == is_delayed)
    if from_ts:
        filters.append(Event.occurred_at >= from_ts)
    if to_ts:
        filters.append(Event.occurred_at <= to_ts)
    if search:
        pat = f"%{search.strip()}%"
        filters.append(or_(Event.event_id.ilike(pat), Event.device_id.ilike(pat), Event.event_type.ilike(pat)))

    total = (await db.execute(select(func.count(Event.id)).where(*filters))).scalar_one()
    rows = list(
        (
            await db.execute(
                select(Event)
                .where(*filters)
                .order_by(desc(Event.received_at))
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return PaginatedResponse(
        items=[EventOut.model_validate(r) for r in rows],
        total=int(total),
        page=page,
        page_size=page_size,
        total_pages=max(1, math.ceil(int(total) / page_size)),
    )


@router.get("/export")
async def export_events_csv(
    device_id: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    limit: int = Query(default=1000, ge=1, le=5000),
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    filters = [Event.workspace_id == operator.workspace_id]
    if device_id:
        filters.append(Event.device_id == device_id)
    if event_type:
        filters.append(Event.event_type == event_type)
    rows = list(
        (
            await db.execute(
                select(Event).where(*filters).order_by(desc(Event.received_at)).limit(limit)
            )
        )
        .scalars()
        .all()
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "event_id",
            "device_id",
            "event_type",
            "occurred_at",
            "received_at",
            "processed_at",
            "processing_status",
            "is_delayed",
            "is_buffered_replay",
            "payload",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                r.event_id,
                r.device_id,
                r.event_type,
                r.occurred_at.isoformat(),
                r.received_at.isoformat(),
                r.processed_at.isoformat() if r.processed_at else "",
                r.processing_status,
                r.is_delayed,
                r.is_buffered_replay,
                str(r.payload),
            ]
        )
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=opspulse-events.csv"},
    )


@router.get("/{row_id}/journey", response_model=EventJourneyOut)
async def get_event_journey(
    row_id: uuid.UUID,
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> EventJourneyOut:
    """Return full processing traceability for one event strictly within operator.workspace_id."""
    ev = (
        await db.execute(
            select(Event).where(Event.id == row_id, Event.workspace_id == operator.workspace_id)
        )
    ).scalar_one_or_none()
    if ev is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    job = (
        await db.execute(
            select(EventJob).where(
                EventJob.workspace_id == operator.workspace_id,
                EventJob.event_row_id == ev.id,
            )
        )
    ).scalar_one_or_none()
    eval_rows = (
        await db.execute(
            select(RuleEvaluation, Rule.name)
            .outerjoin(Rule, RuleEvaluation.rule_id == Rule.id)
            .where(
                RuleEvaluation.workspace_id == operator.workspace_id,
                RuleEvaluation.event_row_id == ev.id,
            )
            .order_by(RuleEvaluation.evaluated_at.asc())
        )
    ).all()
    linked_inc = list(
        (
            await db.execute(
                select(IncidentEvent.incident_id).where(
                    IncidentEvent.workspace_id == operator.workspace_id,
                    IncidentEvent.event_row_id == ev.id,
                )
            )
        )
        .scalars()
        .all()
    )

    transit_ms = round((ev.received_at - ev.occurred_at).total_seconds() * 1000.0, 1)
    stages: list[JourneyStage] = [
        JourneyStage(
            stage="Generated by device",
            status="completed",
            timestamp=ev.occurred_at,
            detail=f"Device '{ev.device_id}' seq={ev.device_seq if ev.device_seq is not None else 'n/a'}",
        ),
        JourneyStage(
            stage="Buffered offline / replayed",
            status="completed" if ev.is_buffered_replay else "skipped",
            timestamp=None,
            duration_ms=transit_ms if ev.is_buffered_replay else None,
            detail=(
                "Replayed from device offline SQLite buffer."
                if ev.is_buffered_replay
                else "Sent directly while online."
            ),
        ),
        JourneyStage(
            stage="Received & validated by API",
            status="completed",
            timestamp=ev.received_at,
            duration_ms=max(0.0, transit_ms),
            detail=f"Delayed={ev.is_delayed}; correlation_id={ev.correlation_id}",
        ),
        JourneyStage(
            stage="Persisted & job queued atomically",
            status="completed" if job else "not_recorded",
            timestamp=job.created_at if job else ev.received_at,
            detail=f"Job ID: {job.id}" if job else "No processing job record found.",
        ),
        JourneyStage(
            stage="Worker claimed job",
            status="completed" if (job and job.processing_started_at) else ("pending" if job else "not_recorded"),
            timestamp=job.processing_started_at if job else None,
            duration_ms=(
                round((job.processing_started_at - job.created_at).total_seconds() * 1000.0, 1)
                if (job and job.processing_started_at)
                else None
            ),
            detail=(
                f"Claimed by {job.worker_id} (attempt {job.attempt_count}/{job.max_attempts})"
                if (job and job.worker_id)
                else "Waiting in durable queue"
            ),
        ),
        JourneyStage(
            stage="Rules evaluated",
            status="completed" if eval_rows else ("pending" if ev.processing_status == "pending" else "completed"),
            timestamp=eval_rows[0][0].evaluated_at if eval_rows else ev.processed_at,
            detail=f"{len(eval_rows)} rule evaluation record(s) persisted.",
        ),
        JourneyStage(
            stage="Incident created / correlated",
            status="completed" if linked_inc else "skipped",
            timestamp=None,
            detail=f"Linked to {len(linked_inc)} incident(s)." if linked_inc else "No rule matched / no incident created.",
        ),
        JourneyStage(
            stage="Processing completed",
            status=(
                "completed"
                if ev.processing_status == "processed"
                else ("failed" if ev.processing_status == "dead_letter" else "pending")
            ),
            timestamp=ev.processed_at,
            duration_ms=(
                round((ev.processed_at - ev.received_at).total_seconds() * 1000.0, 1)
                if ev.processed_at
                else None
            ),
            detail=f"Status: {ev.processing_status}",
        ),
    ]

    eval_outs: list[RuleEvaluationOut] = []
    for ev_row, r_name in eval_rows:
        out = RuleEvaluationOut.model_validate(ev_row)
        out.rule_name = r_name
        eval_outs.append(out)

    return EventJourneyOut(
        event=EventOut.model_validate(ev),
        job_status=job.status if job else None,
        job_attempts=job.attempt_count if job else None,
        job_worker_id=job.worker_id if job else None,
        job_last_error=job.last_error if job else None,
        stages=stages,
        evaluations=eval_outs,
        linked_incident_ids=linked_inc,
    )
