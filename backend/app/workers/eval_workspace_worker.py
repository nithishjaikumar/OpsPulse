"""Single-loop bounded simulator & retention worker for active Admin Demo workspaces.

Design guarantees (zero extra infrastructure, zero per-workspace orphan tasks):
- Runs as ONE asyncio loop inside the existing worker process (or embedded API lifespan on Render Free).
- Uses a PostgreSQL transaction-scoped advisory lock (pg_try_advisory_xact_lock) so running both
  standalone worker and embedded API never double-ticks the same evaluation workspaces.
- Only simulates devices explicitly opted in via metadata_json->>'simulate_telemetry' = 'true'
  inside active, unexpired 'eval-*' workspaces. Intentionally disconnected devices and newly
  registered user devices stay honest until real telemetry arrives or explicit opt-in is set.
- Uses real ingest_single_event() so connectivity, rules, EventJobs, and SSE updates are all real.
- Prunes only oldest eligible processed synthetic/baseline events above soft cap (650 -> 620),
  keeping >= 150-180 events reserved for Chaos Lab bursts inside the 800-event workspace cap.
- Periodically reaps expired evaluation workspaces so zero stale rows or cursor entries remain.
"""

from __future__ import annotations

import asyncio
import random
import uuid

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.logging import get_logger
from app.models.entities import Device, EvaluationWorkspace, Event, utcnow
from app.schemas.event import EventIn
from app.services.event_ingestion import ingest_single_event
from app.services.workspace_service import cleanup_expired_workspaces, prune_workspace_events
from app.workers.event_worker import upsert_heartbeat

logger = get_logger(__name__)

# Stable 64-bit advisory lock key reserved strictly for the evaluation workspace simulator
_EVAL_SIM_LOCK_KEY = 70401099

# In-memory round-robin cursors keyed by workspace_id (reaped whenever a workspace expires)
_ws_cursors: dict[str, int] = {}
_rng = random.Random(202701)


def _generate_telemetry(device: Device, seq: int) -> tuple[str, dict]:
    """Generate realistic healthy telemetry matching the device's type (no unrequested alert storms)."""
    dtype = device.device_type
    if dtype == "power_unit":
        return "battery", {
            "battery_pct": round(_rng.uniform(58.0, 94.0), 1),
            "voltage_v": round(_rng.uniform(47.2, 48.6), 1),
        }
    if dtype == "edge_gateway":
        return "heartbeat", {
            "uptime_s": 14400 + seq * 11,
            "rssi_dbm": int(_rng.uniform(-68, -46)),
        }
    if device.device_id == "eval-blr-01":
        # Keep the Bengaluru critical sensor oscillating naturally near warm levels (mostly healthy)
        temp = round(_rng.uniform(45.5, 58.0), 1)
    else:
        temp = round(_rng.uniform(39.5, 49.0), 1)
    return "temperature", {
        "temperature_c": temp,
        "humidity_pct": round(_rng.uniform(42.0, 68.0), 1),
    }


async def run_eval_workspace_tick_once(
    session: AsyncSession,
    *,
    run_cleanup: bool = False,
) -> dict[str, int]:
    """Execute one bounded simulation + retention tick across all active evaluation workspaces.

    Uses a transaction-scoped advisory lock so concurrent worker processes never double-tick.
    """
    settings = get_settings()
    if not settings.admin_demo_sim_enabled:
        return {"workspaces": 0, "ingested": 0, "pruned": 0, "cleaned": 0}

    got_lock = (
        await session.execute(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": _EVAL_SIM_LOCK_KEY})
    ).scalar_one()
    if not got_lock:
        return {"workspaces": 0, "ingested": 0, "pruned": 0, "cleaned": 0}

    cleaned = 0
    if run_cleanup:
        cleaned = await cleanup_expired_workspaces(session)

    now = utcnow()
    from datetime import timedelta

    idle_cutoff = now - timedelta(minutes=settings.admin_demo_idle_expire_minutes)
    active_ws_ids = list(
        (
            await session.execute(
                select(EvaluationWorkspace.id)
                .where(
                    EvaluationWorkspace.id != "default",
                    EvaluationWorkspace.id.like("eval-%"),
                    EvaluationWorkspace.status == "active",
                    EvaluationWorkspace.expires_at > now,
                    EvaluationWorkspace.last_active_at > idle_cutoff,
                )
                .order_by(EvaluationWorkspace.created_at.asc())
            )
        )
        .scalars()
        .all()
    )

    # Drop in-memory cursors for expired/deleted workspaces
    active_set = set(active_ws_ids)
    for stale_wid in [wid for wid in _ws_cursors if wid not in active_set]:
        _ws_cursors.pop(stale_wid, None)

    ingested = 0
    pruned = 0
    batch_size = max(1, settings.admin_demo_sim_batch_size)
    soft_cap = min(settings.admin_demo_sim_soft_cap, settings.admin_demo_max_events_per_workspace)
    target_cap = min(settings.admin_demo_sim_target_after_prune, soft_cap)

    for wid in active_ws_ids:
        try:
            async with session.begin_nested():
                devices = list(
                    (
                        await session.execute(
                            select(Device)
                            .where(
                                Device.workspace_id == wid,
                                Device.is_enabled.is_(True),
                                ~Device.device_id.like("chaos-%"),
                                text("COALESCE(metadata_json->>'simulate_telemetry', 'false') = 'true'"),
                            )
                            .order_by(Device.device_id.asc())
                        )
                    )
                    .scalars()
                    .all()
                )
                if not devices:
                    continue

                # Safely prune oldest eligible processed synthetic events BEFORE hitting the cap
                ev_count = int(
                    (
                        await session.execute(
                            select(func.count(Event.id)).where(Event.workspace_id == wid)
                        )
                    ).scalar_one()
                )
                if ev_count >= soft_cap:
                    pruned += await prune_workspace_events(session, wid, target_cap)

                cursor = _ws_cursors.get(wid, 0)
                count = min(batch_size, len(devices))
                for _ in range(count):
                    dev = devices[cursor % len(devices)]
                    cursor += 1
                    etype, payload = _generate_telemetry(dev, cursor)
                    ev_id = f"eval-sim-{dev.device_id}-{cursor}-{uuid.uuid4().hex[:6]}"
                    res = await ingest_single_event(
                        session,
                        EventIn(
                            event_id=ev_id,
                            device_id=dev.device_id,
                            event_type=etype,
                            occurred_at=utcnow(),
                            payload=payload,
                            device_seq=2000 + cursor,
                            simulation_meta={"source": "eval_workspace_simulator"},
                        ),
                        device=dev,
                        correlation_id=f"eval-sim-{wid}-{cursor}",
                    )
                    if res.status == "accepted":
                        ingested += 1
                _ws_cursors[wid] = cursor
        except Exception as ws_exc:
            # A workspace may expire or reset concurrently mid-tick; never abort other workspaces.
            logger.debug(
                "Skipped evaluation workspace during concurrent reset/expiry",
                extra={"extra_fields": {"workspace_id": wid, "error": str(ws_exc)[:120]}},
            )

    return {
        "workspaces": len(active_ws_ids),
        "ingested": ingested,
        "pruned": pruned,
        "cleaned": cleaned,
    }


async def run_eval_workspace_worker_loop(stop_event: asyncio.Event, worker_id: str) -> None:
    """Background loop keeping active Admin Demo evaluation workspaces live & bounded."""
    settings = get_settings()
    interval = max(4.0, settings.admin_demo_sim_interval_seconds)
    started_at = utcnow()
    tick = 0
    logger.info(
        "Evaluation workspace simulator worker started",
        extra={
            "extra_fields": {
                "worker_id": worker_id,
                "enabled": settings.admin_demo_sim_enabled,
                "interval_s": interval,
                "batch_size": settings.admin_demo_sim_batch_size,
                "soft_cap": settings.admin_demo_sim_soft_cap,
            }
        },
    )
    while not stop_event.is_set():
        tick += 1
        try:
            async with get_session_factory()() as session:
                stats = await run_eval_workspace_tick_once(session, run_cleanup=(tick % 5 == 1))
                await upsert_heartbeat(
                    session,
                    f"{worker_id}-eval-sim",
                    "eval_sim",
                    status="running",
                    inc_processed=stats["ingested"],
                    started_at=started_at,
                )
                await session.commit()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Evaluation workspace simulator tick error", extra={"extra_fields": {"error": str(exc)}})

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except TimeoutError:
            pass
