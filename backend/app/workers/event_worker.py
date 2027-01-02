"""Durable event-processing worker backed by PostgreSQL SELECT FOR UPDATE SKIP LOCKED.

Reliability features:
- Safe concurrent claiming with SKIP LOCKED.
- Processing leases + automatic recovery of abandoned jobs after worker crash/restart.
- Lease token fencing prevents stale reclaimed workers from committing duplicate effects.
- Exponential backoff with jitter for transient errors; dead-letter state when attempts exhausted.
- Bounded concurrency via asyncio.Semaphore.
"""

from __future__ import annotations

import asyncio
import random
import uuid
from datetime import timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.logging import device_id_var, event_id_var, get_logger, job_id_var
from app.models.entities import (
    Device,
    Event,
    EventJob,
    Rule,
    RuleEvaluation,
    WorkerHeartbeat,
    utcnow,
)
from app.realtime.broker import publish_realtime
from app.rules.evaluator import RuleSpec, evaluate_event_rule
from app.services.incident_service import create_or_correlate_incident

logger = get_logger(__name__)


class TransientProcessingError(Exception):
    """Temporary error eligible for exponential-backoff retry."""


class PermanentProcessingError(Exception):
    """Permanent error moved immediately to dead-letter."""


def compute_backoff_seconds(attempt: int, base: float = 1.0, cap: float = 60.0) -> float:
    exp = min(base * (2 ** max(0, attempt - 1)), cap)
    jitter = random.uniform(0.8, 1.2)
    return round(exp * jitter, 2)


async def upsert_heartbeat(
    session: AsyncSession,
    worker_id: str,
    worker_type: str,
    *,
    status: str = "running",
    inc_processed: int = 0,
    inc_failed: int = 0,
    started_at=None,
) -> None:
    now = utcnow()
    stmt = (
        pg_insert(WorkerHeartbeat)
        .values(
            worker_id=worker_id,
            worker_type=worker_type,
            status=status,
            started_at=started_at or now,
            last_heartbeat_at=now,
            jobs_processed=inc_processed,
            jobs_failed=inc_failed,
            metadata_json={},
        )
        .on_conflict_do_update(
            index_elements=["worker_id"],
            set_={
                "status": status,
                "last_heartbeat_at": now,
                "jobs_processed": WorkerHeartbeat.jobs_processed + inc_processed,
                "jobs_failed": WorkerHeartbeat.jobs_failed + inc_failed,
            },
        )
    )
    await session.execute(stmt)


async def claim_jobs(
    session: AsyncSession,
    worker_id: str,
    limit: int,
    lease_seconds: int,
    *,
    workspace_id: str | None = None,
    only_job_ids: list[uuid.UUID] | None = None,
) -> list[dict]:
    """Claim up to `limit` pending, retry-due, or lease-expired jobs atomically."""
    from app.models.entities import EvaluationWorkspace

    now = utcnow()
    lease_until = now + timedelta(seconds=lease_seconds)

    # Skip jobs belonging to expired evaluation workspaces
    expired_ws_sq = select(EvaluationWorkspace.id).where(
        or_(EvaluationWorkspace.status != "active", EvaluationWorkspace.expires_at <= now)
    )
    filters = [
        or_(
            (EventJob.status.in_(["pending", "retry_scheduled"])) & (EventJob.next_retry_at <= now),
            (EventJob.status == "processing") & (EventJob.lease_expires_at < now),
        ),
        ~EventJob.workspace_id.in_(expired_ws_sq),
    ]
    if workspace_id is not None:
        filters.append(EventJob.workspace_id == workspace_id)
    if only_job_ids is not None:
        filters.append(EventJob.id.in_(only_job_ids))

    stmt = (
        select(EventJob)
        .where(*filters)
        .order_by(EventJob.created_at.asc())
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    claimed: list[dict] = []
    for job in rows:
        reclaimed = job.status == "processing"
        job.status = "processing"
        job.worker_id = worker_id
        job.lease_token = (job.lease_token or 0) + 1
        job.attempt_count = (job.attempt_count or 0) + 1
        job.processing_started_at = now
        job.lease_expires_at = lease_until
        claimed.append(
            {
                "id": job.id,
                "event_row_id": job.event_row_id,
                "device_id": job.device_id,
                "event_id": job.event_id,
                "attempt_count": job.attempt_count,
                "max_attempts": job.max_attempts,
                "lease_token": job.lease_token,
                "reclaimed": reclaimed,
            }
        )
    await session.flush()
    return claimed


async def process_claimed_job(
    session: AsyncSession,
    job_info: dict,
    worker_id: str,
    *,
    simulate_transient_failure: bool = False,
) -> bool:
    """Process one claimed job with lease fencing. Returns True if completed."""
    job_id: uuid.UUID = job_info["id"]
    lease_token: int = job_info["lease_token"]
    attempt: int = job_info["attempt_count"]
    max_attempts: int = job_info["max_attempts"]

    t_job = job_id_var.set(str(job_id))
    t_dev = device_id_var.set(job_info["device_id"])
    t_evt = event_id_var.set(job_info["event_id"])
    try:
        if simulate_transient_failure:
            raise TransientProcessingError("Simulated transient worker failure for resilience test.")

        event = (
            await session.execute(select(Event).where(Event.id == job_info["event_row_id"]))
        ).scalar_one_or_none()
        if event is None:
            raise PermanentProcessingError(f"Event row {job_info['event_row_id']} not found.")

        ws = event.workspace_id
        device = (
            await session.execute(
                select(Device).where(Device.workspace_id == ws, Device.device_id == event.device_id)
            )
        ).scalar_one_or_none()
        if device is None:
            raise PermanentProcessingError(f"Device '{event.device_id}' not found in workspace.")

        # Fetch enabled non-inactivity rules STRICTLY inside event.workspace_id
        rules_res = await session.execute(
            select(Rule).where(
                Rule.workspace_id == ws,
                Rule.is_enabled.is_(True),
                Rule.category.in_(["threshold", "event_type"]),
            )
        )
        rules = list(rules_res.scalars().all())

        # Guard against unbounded rule_evaluations growth per device
        settings = get_settings()
        eval_count = (
            await session.execute(
                select(func.count(RuleEvaluation.id)).where(
                    RuleEvaluation.workspace_id == ws,
                    RuleEvaluation.device_id == device.device_id,
                    RuleEvaluation.evaluated_at >= utcnow() - timedelta(days=1),
                )
            )
        ).scalar_one()
        persist_evals = eval_count < settings.max_rule_evals_per_device_day

        now = utcnow()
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
            decision = evaluate_event_rule(
                spec,
                device_id=device.device_id,
                location=device.location,
                event_type=event.event_type,
                payload=event.payload or {},
                is_delayed=event.is_delayed,
            )
            action_taken = "no_match"
            incident_id = None

            if decision.matched:
                incident, action_taken = await create_or_correlate_incident(
                    session,
                    device=device,
                    rule=rule,
                    event_row_id=event.id,
                    event_id=event.event_id,
                    occurred_at=event.occurred_at,
                    reason=decision.reason,
                    correlation_id=event.correlation_id,
                    is_historical=event.is_delayed,
                )
                incident_id = incident.id

            if persist_evals and (decision.in_scope or decision.matched):
                session.add(
                    RuleEvaluation(
                        id=uuid.uuid4(),
                        workspace_id=ws,
                        rule_id=rule.id,
                        rule_version=rule.version,
                        event_row_id=event.id,
                        device_id=device.device_id,
                        event_id=event.event_id,
                        correlation_id=event.correlation_id,
                        field_name=decision.field_name,
                        actual_value=decision.actual_value,
                        expected_condition=decision.expected_condition,
                        matched=decision.matched,
                        is_historical=decision.is_historical,
                        reason=decision.reason,
                        action_taken=action_taken,
                        incident_id=incident_id,
                        evaluated_at=now,
                    )
                )

        # Lease-fenced completion: only commit if this worker still owns the job!
        upd = await session.execute(
            update(EventJob)
            .where(
                EventJob.id == job_id,
                EventJob.worker_id == worker_id,
                EventJob.lease_token == lease_token,
            )
            .values(
                status="completed",
                completed_at=now,
                lease_expires_at=None,
                last_error=None,
                error_class=None,
            )
        )
        if upd.rowcount == 0:
            # Another worker reclaimed this job after our lease expired — discard our side effects!
            await session.rollback()
            logger.warning(
                "Stale worker lost job lease before commit; rolled back",
                extra={"attempt": attempt},
            )
            return False

        event.processing_status = "processed"
        event.processed_at = now
        await publish_realtime(
            session,
            "event.processed",
            {
                "id": str(event.id),
                "event_id": event.event_id,
                "device_id": event.device_id,
                "processing_status": "processed",
                "processed_at": now.isoformat(),
            },
            workspace_id=ws,
        )
        await session.commit()
        return True

    except PermanentProcessingError as exc:
        await session.rollback()
        now = utcnow()
        await session.execute(
            update(EventJob)
            .where(
                EventJob.id == job_id,
                EventJob.worker_id == worker_id,
                EventJob.lease_token == lease_token,
            )
            .values(
                status="dead_letter",
                last_error=str(exc)[:1000],
                error_class="permanent",
                lease_expires_at=None,
            )
        )
        await session.execute(
            update(Event)
            .where(Event.id == job_info["event_row_id"])
            .values(processing_status="dead_letter")
        )
        await session.commit()
        logger.error("Job moved to dead_letter (permanent error)", extra={"extra_fields": {"error": str(exc)}})
        return False

    except Exception as exc:
        await session.rollback()
        now = utcnow()
        exhausted = attempt >= max_attempts
        new_status = "dead_letter" if exhausted else "retry_scheduled"
        delay = compute_backoff_seconds(attempt)
        await session.execute(
            update(EventJob)
            .where(
                EventJob.id == job_id,
                EventJob.worker_id == worker_id,
                EventJob.lease_token == lease_token,
            )
            .values(
                status=new_status,
                next_retry_at=now + timedelta(seconds=delay),
                last_error=str(exc)[:1000],
                error_class="transient",
                lease_expires_at=None,
            )
        )
        if exhausted:
            await session.execute(
                update(Event)
                .where(Event.id == job_info["event_row_id"])
                .values(processing_status="dead_letter")
            )
        await session.commit()
        logger.warning(
            f"Job processing failed; status={new_status}",
            extra={"attempt": attempt, "extra_fields": {"error": str(exc), "retry_in_s": delay}},
        )
        return False
    finally:
        job_id_var.reset(t_job)
        device_id_var.reset(t_dev)
        event_id_var.reset(t_evt)


async def run_event_worker_loop(stop_event: asyncio.Event, worker_id: str | None = None) -> None:
    settings = get_settings()
    wid = worker_id or settings.worker_id
    started_at = utcnow()
    factory = get_session_factory()
    sem = asyncio.Semaphore(settings.worker_concurrency)
    logger.info("Event worker started", extra={"extra_fields": {"worker_id": wid}})

    async def _run_one(job_info: dict) -> bool:
        async with sem:
            async with factory() as s:
                ok = await process_claimed_job(s, job_info, wid)
                await upsert_heartbeat(
                    s,
                    wid,
                    "event",
                    status="running",
                    inc_processed=1 if ok else 0,
                    inc_failed=0 if ok else 1,
                    started_at=started_at,
                )
                await s.commit()
                return ok

    last_hb = 0.0
    loop = asyncio.get_running_loop()
    while not stop_event.is_set():
        try:
            async with factory() as claim_session:
                claimed = await claim_jobs(
                    claim_session,
                    wid,
                    settings.worker_batch_size,
                    settings.job_lease_seconds,
                )
                now_mono = loop.time()
                if not claimed and (now_mono - last_hb >= 5.0):
                    await upsert_heartbeat(claim_session, wid, "event", status="running", started_at=started_at)
                    last_hb = now_mono
                await claim_session.commit()

            if claimed:
                await asyncio.gather(*[_run_one(j) for j in claimed])
                last_hb = loop.time()
            else:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=settings.worker_poll_interval_seconds)
                except TimeoutError:
                    pass
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("Event worker loop error", extra={"extra_fields": {"error": str(exc)}})
            await asyncio.sleep(1.0)

    try:
        async with factory() as s:
            await upsert_heartbeat(s, wid, "event", status="stopped", started_at=started_at)
            await s.commit()
    except Exception:
        pass
