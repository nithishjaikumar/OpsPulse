"""Focused integration tests for the bounded Admin Demo simulator, retention safety, and Chaos headroom.

Runs against live PostgreSQL 5433 (opspulse). Never prints secrets.
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))


def _ensure_env() -> None:
    if os.environ.get("TEST_DATABASE_URL"):
        os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
    env_file = ROOT / ".env"
    if env_file.exists():
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


@pytest.mark.asyncio
async def test_eval_simulator_isolation_retention_and_expiry():
    _ensure_env()
    from app.core.config import get_settings
    from app.core.database import dispose_engine, get_session_factory
    from app.models.entities import (
        Device,
        EvaluationWorkspace,
        Event,
        EventJob,
        IncidentEvent,
        Operator,
        utcnow,
    )
    from app.schemas.device import DeviceCreate
    from app.services.device_service import register_device
    from app.services.workspace_service import (
        cleanup_expired_workspaces,
        create_admin_demo_workspace,
        prune_workspace_events,
    )
    from app.workers.eval_workspace_worker import run_eval_workspace_tick_once

    await dispose_engine()
    sf = get_session_factory()
    created_ws: list[str] = []
    try:
        async with sf() as db:
            # 1. Create two isolated 18-device Admin Demo workspaces
            ws_a, _op_a = await create_admin_demo_workspace(db)
            ws_b, _op_b = await create_admin_demo_workspace(db)
            created_ws.extend([ws_a.id, ws_b.id])

            # Register a custom device WITHOUT simulate_telemetry opt-in -> must stay untouched/unknown
            custom_id = f"eval-optout-{uuid.uuid4().hex[:5]}"
            custom_dev, _ = await register_device(
                db,
                DeviceCreate(
                    device_id=custom_id,
                    name="Manual Opt-Out Sensor",
                    device_type="thermal_sensor",
                    location="Hyderabad",
                ),
                workspace_id=ws_a.id,
            )

            owner_before = int(
                (await db.execute(select(func.count(Event.id)).where(Event.workspace_id == "default"))).scalar_one()
            )
            await db.commit()

            # 2. Run 2 bounded simulator ticks
            t1 = await run_eval_workspace_tick_once(db, run_cleanup=False)
            await db.commit()
            assert t1["workspaces"] >= 2
            assert t1["ingested"] >= 8  # 4 events per active workspace

            # Custom device without explicit simulate_telemetry MUST remain unknown
            await db.refresh(custom_dev)
            assert custom_dev.connection_status == "unknown"
            assert custom_dev.last_contact_at is None

            # Intentionally disconnected devices (eval-del-01, eval-ind-01) MUST remain offline
            off_devs = list(
                (
                    await db.execute(
                        select(Device).where(
                            Device.workspace_id == ws_a.id,
                            Device.device_id.in_(("eval-del-01", "eval-ind-01")),
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(off_devs) == 2
            assert all(d.connection_status == "offline" for d in off_devs)

            # Owner workspace untouched by eval simulator
            owner_after = int(
                (await db.execute(select(func.count(Event.id)).where(Event.workspace_id == "default"))).scalar_one()
            )
            # Owner workspace has zero eval_workspace_simulator events
            eval_sim_in_owner = int(
                (
                    await db.execute(
                        select(func.count(Event.id)).where(
                            Event.workspace_id == "default",
                            Event.simulation_meta["source"].astext == "eval_workspace_simulator",
                        )
                    )
                ).scalar_one()
            )
            assert eval_sim_in_owner == 0
            assert owner_after >= owner_before

            # 3. Safe retention check: measure active/retry/DLQ jobs RIGHT BEFORE pruning
            # (step 2 legitimately enqueued 4 fresh pending jobs!)
            pending_jobs_before = int(
                (
                    await db.execute(
                        select(func.count(EventJob.id)).where(
                            EventJob.workspace_id == ws_a.id,
                            EventJob.status.in_(("pending", "processing", "retry_scheduled", "dead_letter")),
                        )
                    )
                ).scalar_one()
            )
            inc_links_before = int(
                (
                    await db.execute(
                        select(func.count(IncidentEvent.id)).where(IncidentEvent.workspace_id == ws_a.id)
                    )
                ).scalar_one()
            )
            target = 520
            pruned = await prune_workspace_events(db, ws_a.id, target)
            await db.commit()
            assert pruned > 0

            inc_links_after = int(
                (
                    await db.execute(
                        select(func.count(IncidentEvent.id)).where(IncidentEvent.workspace_id == ws_a.id)
                    )
                ).scalar_one()
            )
            pending_jobs_after = int(
                (
                    await db.execute(
                        select(func.count(EventJob.id)).where(
                            EventJob.workspace_id == ws_a.id,
                            EventJob.status.in_(("pending", "processing", "retry_scheduled", "dead_letter")),
                        )
                    )
                ).scalar_one()
            )
            assert inc_links_after == inc_links_before
            assert pending_jobs_after == pending_jobs_before

            # Guard: prune_workspace_events MUST refuse to touch 'default' workspace
            with pytest.raises(ValueError):
                await prune_workspace_events(db, "default", 10)

            # Headroom check: workspace count well below hard cap (800) so Chaos Lab bursts fit cleanly
            ws_a_ev_count = int(
                (await db.execute(select(func.count(Event.id)).where(Event.workspace_id == ws_a.id))).scalar_one()
            )
            assert ws_a_ev_count <= get_settings().admin_demo_max_events_per_workspace - 150

            # 4. Idle abandonment check: workspace idle > admin_demo_idle_expire_minutes is reclaimed
            #    even when absolute expires_at is still in the future!
            idle_past = utcnow() - timedelta(minutes=get_settings().admin_demo_idle_expire_minutes + 2)
            ws_a_row = (
                await db.execute(select(EvaluationWorkspace).where(EvaluationWorkspace.id == ws_a.id))
            ).scalar_one()
            ws_a_row.last_active_at = idle_past
            ws_a_row.expires_at = utcnow() + timedelta(minutes=45)
            await db.commit()

            cleaned_idle = await cleanup_expired_workspaces(db)
            await db.commit()
            assert cleaned_idle >= 1
            assert (
                await db.execute(select(EvaluationWorkspace).where(EvaluationWorkspace.id == ws_a.id))
            ).scalar_one_or_none() is None

            # 5. Absolute expiry cleanup check: remaining workspace purged cleanly
            ws_b_row = (
                await db.execute(select(EvaluationWorkspace).where(EvaluationWorkspace.id == ws_b.id))
            ).scalar_one()
            ws_b_row.expires_at = utcnow() - timedelta(minutes=5)
            await db.commit()

            cleaned = await cleanup_expired_workspaces(db)
            await db.commit()
            assert cleaned >= 1

            for wid in created_ws:
                assert (
                    await db.execute(select(EvaluationWorkspace).where(EvaluationWorkspace.id == wid))
                ).scalar_one_or_none() is None
                assert (
                    await db.execute(select(Operator).where(Operator.workspace_id == wid))
                ).scalar_one_or_none() is None
                assert (
                    int((await db.execute(select(func.count(Event.id)).where(Event.workspace_id == wid))).scalar_one())
                    == 0
                )
    finally:
        await dispose_engine()
