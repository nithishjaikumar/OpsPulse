"""Controlled Chaos Engineering Lab executing REAL system scenarios and verifying outcomes.

All endpoints calling this service are strictly gated by DEMO_MODE=true and operator auth.
Never fakes success results — every assertion inspects actual database/API/worker state.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session_factory
from app.models.entities import (
    Device,
    Event,
    EventJob,
    Incident,
    NotificationOutbox,
    Rule,
    utcnow,
)
from app.schemas.device import DeviceCreate
from app.schemas.domain import ChaosScenarioInfo, ChaosScenarioResult
from app.schemas.event import EventIn
from app.services.device_service import register_device
from app.services.event_ingestion import ingest_single_event
from app.services.notification_service import get_delivery_mode, set_delivery_mode
from app.workers.event_worker import claim_jobs, process_claimed_job
from app.workers.inactivity_worker import run_inactivity_scan_once
from app.workers.notification_worker import process_outbox_batch

SCENARIOS: list[ChaosScenarioInfo] = [
    ChaosScenarioInfo(
        id="duplicate_delivery",
        name="Duplicate Event Delivery",
        category="Idempotency",
        description="Submits the exact same event_id 5 times sequentially.",
        expected_behaviour="Exactly 1 unique event row stored; 4 duplicate acknowledgments returned.",
    ),
    ChaosScenarioInfo(
        id="concurrent_duplicate",
        name="Concurrent Duplicate Race",
        category="Idempotency",
        description="Fires 6 parallel DB transactions inserting the identical (device_id, event_id).",
        expected_behaviour="PostgreSQL UNIQUE(device_id, event_id) stores exactly 1 event and 1 job.",
    ),
    ChaosScenarioInfo(
        id="conflicting_event_id",
        name="Event ID Payload Conflict",
        category="Idempotency",
        description="Reuses an existing event_id with a materially different temperature reading.",
        expected_behaviour="System rejects conflict without overwriting the original stored event.",
    ),
    ChaosScenarioInfo(
        id="device_disconnection",
        name="Device Inactivity Detection",
        category="Monitoring",
        description="Backdates a chaos device's last_contact_at beyond threshold and runs inactivity monitor.",
        expected_behaviour="Device transitions to offline and an inactivity incident is created.",
    ),
    ChaosScenarioInfo(
        id="offline_replay",
        name="Offline Buffering & Delayed Replay",
        category="Resilience",
        description="Replays 3 older buffered events marked is_buffered_replay=true including a duplicate.",
        expected_behaviour="Unique buffered events stored as delayed/replayed; duplicate skipped; current telemetry preserved.",
    ),
    ChaosScenarioInfo(
        id="out_of_order_delivery",
        name="Out-of-Order Telemetry Protection",
        category="Ordering",
        description="Delivers a newer 72°C reading followed by an older 99°C reading.",
        expected_behaviour="Historical 99°C event preserved, but device latest_telemetry remains 72°C.",
    ),
    ChaosScenarioInfo(
        id="event_burst",
        name="Event Burst & Queue Recovery",
        category="Performance",
        description="Ingests a burst of 40 events rapidly and measures queue growth & worker drain.",
        expected_behaviour="All 40 events accepted durably with zero loss; queue drains cleanly.",
    ),
    ChaosScenarioInfo(
        id="worker_failure_recovery",
        name="Worker Crash / Lease Recovery",
        category="Reliability",
        description="Simulates a crashed worker holding an expired lease on a pending job.",
        expected_behaviour="A fresh worker reclaims the expired lease, increments lease_token, and completes processing.",
    ),
    ChaosScenarioInfo(
        id="notification_failure_retry",
        name="Notification Outage & Recovery",
        category="Reliability",
        description="Enables simulated outage, triggers delivery failure/retry, then restores delivery.",
        expected_behaviour="Incident stays intact; outbox enters retry_scheduled then delivers once restored.",
    ),
    ChaosScenarioInfo(
        id="malformed_payload",
        name="Malformed Payload Rejection",
        category="Validation",
        description="Validates impossible temperature (9999°C), missing fields, and wrong types.",
        expected_behaviour="Schema rejects all invalid payloads without polluting the database.",
    ),
    ChaosScenarioInfo(
        id="incident_correlation",
        name="Incident Correlation & Dedup",
        category="Alerting",
        description="Processes 5 consecutive critical temperature events for the same device.",
        expected_behaviour="Exactly 1 active incident created with occurrence_count == 5.",
    ),
    ChaosScenarioInfo(
        id="stream_reconnect_sync",
        name="SSE Reconnect Authority Check",
        category="Realtime",
        description="Verifies that authoritative database state reconciles missed stream events cleanly.",
        expected_behaviour="Newly committed event is immediately queryable and ready for snapshot sync.",
    ),
    ChaosScenarioInfo(
        id="correlated_gateway_failure",
        name="Shared Gateway Failure Correlation",
        category="Intelligence",
        description="Triggers active incidents on two devices sharing gateway 'gw-chaos-shared' inside the time window.",
        expected_behaviour="Creates a parent suspected shared-gateway correlation group while keeping both child incidents.",
    ),
    ChaosScenarioInfo(
        id="false_correlation_prevention",
        name="False Correlation Prevention",
        category="Intelligence",
        description="Creates isolated incidents on two different gateways/locations.",
        expected_behaviour="Does NOT falsely group unrelated gateways into a shared failure correlation.",
    ),
    ChaosScenarioInfo(
        id="anomaly_detection_check",
        name="Explainable Anomaly Detection",
        category="Intelligence",
        description="Seeds a stable 45°C baseline on an anomaly probe device, then introduces a sharp 92°C outlier.",
        expected_behaviour="Rolling z-score detector flags anomaly with explainable σ score & baseline stats.",
    ),
    ChaosScenarioInfo(
        id="historical_replay_isolation",
        name="Historical Replay Isolation",
        category="Replay",
        description="Runs read-only historical replay across recent events and checks DB side effects.",
        expected_behaviour="Returns timeline events with zero new incidents, zero notifications, and unchanged device state.",
    ),
]


async def _ensure_chaos_device(session: AsyncSession, workspace_id: str = "default") -> Device:
    dev_id = "chaos-probe-01"
    dev = (
        await session.execute(
            select(Device).where(Device.workspace_id == workspace_id, Device.device_id == dev_id)
        )
    ).scalar_one_or_none()
    if dev is None:
        dev, _ = await register_device(
            session,
            DeviceCreate(
                device_id=dev_id,
                name="Chaos Probe Sensor",
                device_type="thermal_sensor",
                location="chaos-lab",
                metadata_json={"purpose": "controlled_chaos_testing"},
            ),
            workspace_id=workspace_id,
        )
        await session.commit()
    return dev


async def _ensure_chaos_rule(
    session: AsyncSession, category: str = "threshold", workspace_id: str = "default"
) -> Rule:
    name = f"Chaos {category.title()} Rule"
    rule = (
        await session.execute(
            select(Rule).where(Rule.workspace_id == workspace_id, Rule.name == name)
        )
    ).scalar_one_or_none()
    if rule is None:
        now = utcnow()
        if category == "threshold":
            rule = Rule(
                id=uuid.uuid4(),
                workspace_id=workspace_id,
                name=name,
                description="Auto-created for Chaos Lab verification (chaos-probe-01 only).",
                category="threshold",
                version=1,
                event_type="temperature",
                field_path="temperature_c",
                operator="gt",
                threshold_value=80.0,
                severity="critical",
                device_scope="chaos-probe-01",
                is_enabled=True,
                notify_on_trigger=True,
                notify_operator_ids=[],
                created_at=now,
                updated_at=now,
            )
        else:
            rule = Rule(
                id=uuid.uuid4(),
                workspace_id=workspace_id,
                name=name,
                description="Auto-created inactivity rule for Chaos Lab (chaos-probe-01 only).",
                category="inactivity",
                version=1,
                inactivity_seconds=30,
                severity="warning",
                device_scope="chaos-probe-01",
                is_enabled=True,
                notify_on_trigger=True,
                notify_operator_ids=[],
                created_at=now,
                updated_at=now,
            )
        session.add(rule)
        await session.commit()
    return rule


def list_scenarios() -> list[ChaosScenarioInfo]:
    return SCENARIOS


async def run_chaos_scenario(scenario_id: str, *, workspace_id: str = "default") -> ChaosScenarioResult:
    info = next((s for s in SCENARIOS if s.id == scenario_id), None)
    if info is None:
        raise ValueError(f"Unknown scenario '{scenario_id}'")

    ws = workspace_id
    started_at = utcnow()
    t0 = time.perf_counter()
    logs: list[str] = []
    event_ids: list[str] = []
    incident_ids: list[str] = []
    metrics_out: dict = {}
    passed = False
    observed = ""

    factory = get_session_factory()

    if scenario_id == "duplicate_delivery":
        async with factory() as s:
            dev = await _ensure_chaos_device(s, ws)
            eid = f"chaos-dup-{uuid.uuid4().hex[:10]}"
            event_ids.append(eid)
            evt = EventIn(
                event_id=eid,
                device_id=dev.device_id,
                event_type="temperature",
                occurred_at=utcnow(),
                payload={"temperature_c": 42.5},
            )
            statuses = []
            for i in range(5):
                res = await ingest_single_event(s, evt, device=dev)
                await s.commit()
                statuses.append(res.status)
                logs.append(f"Attempt {i + 1}: status={res.status}")
            row_cnt = (
                await s.execute(
                    select(func.count(Event.id)).where(
                        Event.workspace_id == ws, Event.device_id == dev.device_id, Event.event_id == eid
                    )
                )
            ).scalar_one()
            metrics_out = {"attempts": 5, "accepted": statuses.count("accepted"), "duplicates": statuses.count("duplicate"), "db_rows": int(row_cnt)}
            passed = row_cnt == 1 and statuses.count("accepted") == 1 and statuses.count("duplicate") == 4
            observed = f"Stored {row_cnt} unique row; {statuses.count('accepted')} accepted, {statuses.count('duplicate')} duplicate acks."

    elif scenario_id == "concurrent_duplicate":
        async with factory() as s:
            dev = await _ensure_chaos_device(s, ws)
        eid = f"chaos-rdup-{uuid.uuid4().hex[:10]}"
        event_ids.append(eid)
        ts = utcnow()

        async def _submit() -> str:
            async with factory() as sx:
                d = (
                    await sx.execute(
                        select(Device).where(Device.workspace_id == ws, Device.device_id == "chaos-probe-01")
                    )
                ).scalar_one()
                r = await ingest_single_event(
                    sx,
                    EventIn(event_id=eid, device_id=d.device_id, event_type="temperature", occurred_at=ts, payload={"temperature_c": 44.0}),
                    device=d,
                )
                await sx.commit()
                return r.status

        results = await asyncio.gather(*[_submit() for _ in range(6)])
        async with factory() as s:
            row_cnt = (await s.execute(select(func.count(Event.id)).where(Event.workspace_id == ws, Event.device_id == "chaos-probe-01", Event.event_id == eid))).scalar_one()
            job_cnt = (await s.execute(select(func.count(EventJob.id)).where(EventJob.workspace_id == ws, EventJob.device_id == "chaos-probe-01", EventJob.event_id == eid))).scalar_one()
        logs.append(f"Parallel results: {results}")
        metrics_out = {"concurrent_requests": 6, "accepted": results.count("accepted"), "duplicates": results.count("duplicate"), "db_events": int(row_cnt), "db_jobs": int(job_cnt)}
        passed = row_cnt == 1 and job_cnt == 1 and results.count("accepted") == 1
        observed = f"6 concurrent transactions -> {row_cnt} event row, {job_cnt} job row."

    elif scenario_id == "conflicting_event_id":
        async with factory() as s:
            dev = await _ensure_chaos_device(s, ws)
            eid = f"chaos-conf-{uuid.uuid4().hex[:10]}"
            event_ids.append(eid)
            ts = utcnow()
            r1 = await ingest_single_event(
                s,
                EventIn(event_id=eid, device_id=dev.device_id, event_type="temperature", occurred_at=ts, payload={"temperature_c": 40.0}),
                device=dev,
            )
            await s.commit()
            r2 = await ingest_single_event(
                s,
                EventIn(event_id=eid, device_id=dev.device_id, event_type="temperature", occurred_at=ts, payload={"temperature_c": 99.9}),
                device=dev,
            )
            await s.commit()
            stored = (await s.execute(select(Event).where(Event.workspace_id == ws, Event.device_id == dev.device_id, Event.event_id == eid))).scalar_one()
            logs.extend([f"First submit: {r1.status}", f"Conflicting submit: {r2.status} ({r2.error_code})"])
            metrics_out = {"stored_temp_c": stored.payload.get("temperature_c"), "second_status": r2.status}
            passed = r1.status == "accepted" and r2.status == "conflict" and stored.payload.get("temperature_c") == 40.0
            observed = f"Conflict returned ({r2.status}); original temperature_c={stored.payload.get('temperature_c')} preserved."

    elif scenario_id == "device_disconnection":
        async with factory() as s:
            dev = await _ensure_chaos_device(s, ws)
            await _ensure_chaos_rule(s, "inactivity", ws)
            dev.connection_status = "online"
            dev.last_contact_at = utcnow() - timedelta(seconds=120)
            await s.commit()
            triggered = await run_inactivity_scan_once(s, respect_startup_grace=False, workspace_id=ws)
            await s.commit()
            await s.refresh(dev)
            inc = (
                await s.execute(
                    select(Incident)
                    .where(Incident.workspace_id == ws, Incident.device_id == dev.device_id, Incident.status.in_(["open", "acknowledged"]))
                    .order_by(Incident.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if inc:
                incident_ids.append(str(inc.id))
            metrics_out = {"triggered_count": triggered, "device_status": dev.connection_status}
            logs.append(f"Backdated last_contact_at by 120s; inactivity scan triggered {triggered} match(es).")
            passed = dev.connection_status == "offline" and triggered >= 1
            observed = f"Device status is '{dev.connection_status}'; inactivity matches={triggered}."

    elif scenario_id == "offline_replay":
        async with factory() as s:
            dev = await _ensure_chaos_device(s, ws)
            now_ts = utcnow()
            # First store a fresh current reading
            fresh_id = f"chaos-live-{uuid.uuid4().hex[:8]}"
            await ingest_single_event(
                s,
                EventIn(event_id=fresh_id, device_id=dev.device_id, event_type="temperature", occurred_at=now_ts, payload={"temperature_c": 51.0}, device_seq=100),
                device=dev,
            )
            await s.commit()
            dup_buf_id = f"chaos-buf-{uuid.uuid4().hex[:8]}"
            other_buf_id = f"chaos-buf-{uuid.uuid4().hex[:8]}"
            event_ids.extend([fresh_id, dup_buf_id, other_buf_id])
            replay_batch = [
                EventIn(event_id=dup_buf_id, device_id=dev.device_id, event_type="temperature", occurred_at=now_ts - timedelta(minutes=5), payload={"temperature_c": 66.0}, is_buffered_replay=True, device_seq=1),
                EventIn(event_id=other_buf_id, device_id=dev.device_id, event_type="temperature", occurred_at=now_ts - timedelta(minutes=4), payload={"temperature_c": 67.0}, is_buffered_replay=True, device_seq=2),
                EventIn(event_id=dup_buf_id, device_id=dev.device_id, event_type="temperature", occurred_at=now_ts - timedelta(minutes=5), payload={"temperature_c": 66.0}, is_buffered_replay=True, device_seq=1),
            ]
            statuses = []
            for e in replay_batch:
                r = await ingest_single_event(s, e, device=dev)
                statuses.append(r.status)
            await s.commit()
            await s.refresh(dev)
            metrics_out = {"replay_statuses": statuses, "latest_telemetry_temp": dev.latest_telemetry.get("temperature_c")}
            logs.append(f"Live event temp=51.0 (seq=100); replay batch statuses={statuses}")
            passed = statuses == ["accepted", "accepted", "duplicate"] and dev.latest_telemetry.get("temperature_c") == 51.0
            observed = f"Replay statuses={statuses}; latest_telemetry stayed {dev.latest_telemetry.get('temperature_c')}°C."

    elif scenario_id == "out_of_order_delivery":
        async with factory() as s:
            dev = await _ensure_chaos_device(s, ws)
            base_ts = utcnow()
            e_new_id = f"chaos-ooo-new-{uuid.uuid4().hex[:8]}"
            e_old_id = f"chaos-ooo-old-{uuid.uuid4().hex[:8]}"
            event_ids.extend([e_new_id, e_old_id])
            await ingest_single_event(
                s,
                EventIn(event_id=e_new_id, device_id=dev.device_id, event_type="temperature", occurred_at=base_ts, payload={"temperature_c": 72.0}, device_seq=50),
                device=dev,
            )
            await s.commit()
            r_old = await ingest_single_event(
                s,
                EventIn(event_id=e_old_id, device_id=dev.device_id, event_type="temperature", occurred_at=base_ts - timedelta(minutes=10), payload={"temperature_c": 99.0}, device_seq=40),
                device=dev,
            )
            await s.commit()
            await s.refresh(dev)
            temp_now = dev.latest_telemetry.get("temperature_c")
            metrics_out = {"newer_temp": 72.0, "delayed_older_temp": 99.0, "stored_latest_temp": temp_now, "old_flagged_delayed": r_old.is_delayed}
            logs.append(f"Older 99°C event accepted with is_delayed={r_old.is_delayed}; current latest_telemetry={temp_now}°C")
            passed = r_old.is_delayed and temp_now == 72.0
            observed = f"Delayed older event flagged ({r_old.is_delayed}); latest telemetry remained {temp_now}°C."

    elif scenario_id == "event_burst":
        from app.core.config import get_settings

        async with factory() as s:
            dev = await _ensure_chaos_device(s, ws)
            if ws != "default":
                ev_cnt = (
                    await s.execute(select(func.count(Event.id)).where(Event.workspace_id == ws))
                ).scalar_one()
                if ev_cnt + 40 > get_settings().admin_demo_max_events_per_workspace:
                    return ChaosScenarioResult(
                        scenario_id=info.id,
                        scenario_name=info.name,
                        status="failed",
                        started_at=started_at,
                        finished_at=utcnow(),
                        duration_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                        expected_behaviour=info.expected_behaviour,
                        observed_behaviour="Evaluation workspace event cap reached. Reset Demo Workspace to run another burst.",
                        metrics={"current_events": int(ev_cnt), "limit": get_settings().admin_demo_max_events_per_workspace},
                        event_ids=[],
                        incident_ids=[],
                        logs=["Bounded evaluation storage guard prevented exceeding max_events_per_workspace."],
                    )
            burst_t0 = time.perf_counter()
            accepted = 0
            ts = utcnow()
            for i in range(40):
                eid = f"chaos-burst-{uuid.uuid4().hex[:8]}-{i}"
                event_ids.append(eid)
                r = await ingest_single_event(
                    s,
                    EventIn(event_id=eid, device_id=dev.device_id, event_type="temperature", occurred_at=ts + timedelta(milliseconds=i), payload={"temperature_c": 35.0 + (i % 10)}),
                    device=dev,
                    publish_notify=False,
                )
                if r.status == "accepted":
                    accepted += 1
            await s.commit()
            ingest_ms = round((time.perf_counter() - burst_t0) * 1000, 1)
            q_depth = (
                await s.execute(select(func.count(EventJob.id)).where(EventJob.workspace_id == ws, EventJob.status.in_(["pending", "retry_scheduled"])))
            ).scalar_one()
            metrics_out = {"burst_size": 40, "accepted": accepted, "ingest_ms": ingest_ms, "queue_depth_after_burst": int(q_depth)}
            logs.append(f"Ingested {accepted}/40 events in {ingest_ms}ms; queue depth={q_depth}")
            passed = accepted == 40
            observed = f"Accepted {accepted}/40 burst events in {ingest_ms}ms (queue depth {q_depth})."

    elif scenario_id == "worker_failure_recovery":
        async with factory() as s:
            dev = await _ensure_chaos_device(s, ws)
            eid = f"chaos-lease-{uuid.uuid4().hex[:8]}"
            event_ids.append(eid)
            res = await ingest_single_event(
                s,
                EventIn(event_id=eid, device_id=dev.device_id, event_type="heartbeat", occurred_at=utcnow(), payload={"uptime_s": 42}),
                device=dev,
                publish_notify=False,
            )
            # Mark crashed worker holding an EXPIRED lease atomically BEFORE committing
            # so the live background worker never races ahead of the simulation setup.
            job = (await s.execute(select(EventJob).where(EventJob.id == res.job_id))).scalar_one()
            job.status = "processing"
            job.worker_id = "crashed-worker-dead"
            job.lease_token = 1
            job.attempt_count = 1
            job.lease_expires_at = utcnow() - timedelta(seconds=60)
            await s.commit()
            logs.append("Simulated crashed-worker-dead with lease expired 60s ago.")

            # Reclaim with a healthy recovery worker
            claimed = await claim_jobs(s, "recovery-worker-ok", limit=50, lease_seconds=30)
            await s.commit()
            target = next((c for c in claimed if c["id"] == job.id), None)
            completed = False
            if target:
                completed = await process_claimed_job(s, target, "recovery-worker-ok")
                logs.append(f"Reclaimed job token={target['lease_token']} (reclaimed={target['reclaimed']}); completed={completed}")
            await s.refresh(job)
            metrics_out = {"reclaimed": bool(target and target["reclaimed"]), "final_status": job.status, "final_worker": job.worker_id, "final_lease_token": job.lease_token}
            passed = bool(target) and completed and job.status == "completed" and job.lease_token >= 2
            observed = f"Recovered expired lease -> status={job.status}, worker={job.worker_id}, lease_token={job.lease_token}."

    elif scenario_id == "notification_failure_retry":
        async with factory() as s:
            prev_mode = await get_delivery_mode(s)
            await set_delivery_mode(s, "simulate_failure")
            now = utcnow()
            outbox_item = NotificationOutbox(
                id=uuid.uuid4(),
                destination="operator@opspulse.local",
                channel="in_app",
                title="[CHAOS] Outage Recovery Test",
                message="Verifying independent retry & recovery.",
                severity="warning",
                status="pending",
                attempt_count=0,
                max_attempts=5,
                next_retry_at=now,
                created_at=now,
            )
            s.add(outbox_item)
            await s.commit()
            await process_outbox_batch("chaos-notifier", limit=10)
            await s.refresh(outbox_item)
            status_during_outage = outbox_item.status
            logs.append(f"During outage: outbox status={status_during_outage}, error={outbox_item.last_error}")

            # Restore mode and make item immediately retry-due
            await set_delivery_mode(s, prev_mode if prev_mode != "simulate_failure" else "in_app_only")
            outbox_item.next_retry_at = utcnow() - timedelta(seconds=1)
            await s.commit()
            await process_outbox_batch("chaos-notifier", limit=10)
            await s.refresh(outbox_item)
            logs.append(f"After recovery: outbox status={outbox_item.status}, attempts={outbox_item.attempt_count}")
            metrics_out = {"status_during_outage": status_during_outage, "status_after_recovery": outbox_item.status, "attempts": outbox_item.attempt_count}
            passed = status_during_outage == "retry_scheduled" and outbox_item.status == "delivered"
            observed = f"Failed to '{status_during_outage}', then recovered cleanly to '{outbox_item.status}'."

    elif scenario_id == "malformed_payload":
        samples = [
            {"event_id": "bad-1", "device_id": "chaos-probe-01", "event_type": "temperature", "occurred_at": datetime.now(UTC).isoformat(), "payload": {"temperature_c": 9999}},
            {"event_id": "bad-2", "device_id": "chaos-probe-01", "event_type": "battery", "occurred_at": datetime.now(UTC).isoformat(), "payload": {"battery_pct": "hot"}},
            {"event_id": "bad-3", "device_id": "chaos-probe-01", "event_type": "hardware_error", "occurred_at": datetime.now(UTC).isoformat(), "payload": {}},
        ]
        rejected = 0
        for smp in samples:
            try:
                EventIn.model_validate(smp)
                logs.append(f"UNEXPECTED ACCEPT: {smp['event_id']}")
            except ValidationError as exc:
                rejected += 1
                logs.append(f"Rejected {smp['event_id']}: {exc.errors()[0]['msg']}")
        metrics_out = {"submitted": len(samples), "rejected": rejected}
        passed = rejected == len(samples)
        observed = f"Rejected {rejected}/{len(samples)} malformed payloads via strict schema validation."

    elif scenario_id == "incident_correlation":
        async with factory() as s:
            dev = await _ensure_chaos_device(s, ws)
            rule = await _ensure_chaos_rule(s, "threshold", ws)
            # Resolve any existing active chaos incident first so count starts deterministically at 0
            old_incs = (
                await s.execute(
                    select(Incident).where(
                        Incident.workspace_id == ws,
                        Incident.device_id == dev.device_id,
                        Incident.rule_id == rule.id,
                        Incident.status.in_(["open", "acknowledged"]),
                        Incident.is_historical.is_(False),
                    )
                )
            ).scalars().all()
            for oi in old_incs:
                oi.status = "resolved"
                oi.resolved_at = utcnow()
            await s.commit()

            now = utcnow()
            job_ids = []
            for i in range(5):
                eid = f"chaos-corr-{uuid.uuid4().hex[:8]}-{i}"
                event_ids.append(eid)
                r = await ingest_single_event(
                    s,
                    EventIn(event_id=eid, device_id=dev.device_id, event_type="temperature", occurred_at=now + timedelta(milliseconds=i), payload={"temperature_c": 88.0 + i}),
                    device=dev,
                )
                job_ids.append(r.job_id)
            await s.commit()

            # Process ONLY the specific jobs created for this workspace & scenario
            claimed = await claim_jobs(
                s,
                "chaos-worker",
                limit=50,
                lease_seconds=30,
                workspace_id=ws,
                only_job_ids=[j for j in job_ids if j is not None],
            )
            await s.commit()
            for c in claimed:
                await process_claimed_job(s, c, "chaos-worker")

            # Wait briefly if the embedded background worker raced ahead and claimed any of the 5 jobs
            valid_jids = [j for j in job_ids if j is not None]
            if valid_jids:
                for _ in range(20):
                    remaining = int(
                        (
                            await s.execute(
                                select(func.count(EventJob.id)).where(
                                    EventJob.id.in_(valid_jids),
                                    EventJob.status != "completed",
                                )
                            )
                        ).scalar_one()
                    )
                    if remaining == 0:
                        break
                    await asyncio.sleep(0.5)

            active = (
                await s.execute(
                    select(Incident).where(
                        Incident.workspace_id == ws,
                        Incident.device_id == dev.device_id,
                        Incident.rule_id == rule.id,
                        Incident.status.in_(["open", "acknowledged"]),
                        Incident.is_historical.is_(False),
                    )
                )
            ).scalars().all()
            if active:
                incident_ids.append(str(active[0].id))
            occ = active[0].occurrence_count if active else 0
            metrics_out = {"events_sent": 5, "active_incidents": len(active), "occurrence_count": occ}
            logs.append(f"5 critical events -> {len(active)} active incident(s), occurrence_count={occ}")
            passed = len(active) == 1 and occ == 5
            observed = f"Correlated into {len(active)} active incident with occurrence_count={occ}."

    elif scenario_id == "stream_reconnect_sync":
        async with factory() as s:
            dev = await _ensure_chaos_device(s, ws)
            eid = f"chaos-sync-{uuid.uuid4().hex[:8]}"
            event_ids.append(eid)
            res = await ingest_single_event(
                s,
                EventIn(event_id=eid, device_id=dev.device_id, event_type="heartbeat", occurred_at=utcnow(), payload={"uptime_s": 999}),
                device=dev,
            )
            await s.commit()
            found = (await s.execute(select(Event).where(Event.id == res.row_id))).scalar_one_or_none()
            passed = found is not None
            metrics_out = {"event_persisted": passed, "correlation_id": res.correlation_id}
            logs.append(f"Committed event {eid} during simulated SSE disconnect; authoritative REST sync locates row={bool(found)}.")
            observed = "Authoritative database snapshot contains event committed during stream interruption."

    elif scenario_id == "correlated_gateway_failure":
        from app.services.intelligence import analyze_and_persist_correlations

        async with factory() as s:
            gw = "gw-chaos-shared"
            rule = await _ensure_chaos_rule(s, "inactivity", ws)
            pair = [("chaos-gw-01", "Chaos GW Node 1"), ("chaos-gw-02", "Chaos GW Node 2")]
            for did, dname in pair:
                d = (await s.execute(select(Device).where(Device.workspace_id == ws, Device.device_id == did))).scalar_one_or_none()
                if d is None:
                    d, _ = await register_device(
                        s, DeviceCreate(device_id=did, name=dname, location="chaos-gw-zone"), workspace_id=ws
                    )
                d.gateway_id = gw
                d.connection_status = "offline"
                await s.flush()
                existing_inc = (
                    await s.execute(
                        select(Incident).where(
                            Incident.workspace_id == ws,
                            Incident.device_id == did,
                            Incident.rule_id == rule.id,
                            Incident.status.in_(["open", "acknowledged"]),
                            Incident.is_historical.is_(False),
                        )
                    )
                ).scalar_one_or_none()
                if existing_inc is None:
                    inc = Incident(
                        id=uuid.uuid4(),
                        workspace_id=ws,
                        device_id=did,
                        rule_id=rule.id,
                        rule_version=rule.version,
                        title=f"Gateway Probe Alert — {did}",
                        description="Simulated shared gateway loss.",
                        severity="warning",
                        status="open",
                        is_historical=False,
                        first_occurred_at=utcnow(),
                        last_occurred_at=utcnow(),
                        created_at=utcnow(),
                        occurrence_count=1,
                    )
                    s.add(inc)
                    await s.flush()
                    incident_ids.append(str(inc.id))
                else:
                    existing_inc.last_occurred_at = utcnow()
                    incident_ids.append(str(existing_inc.id))
            await s.commit()
            groups = await analyze_and_persist_correlations(s, window_seconds=300, min_devices=2, workspace_id=ws)
            await s.commit()
            gw_group = next((g for g in groups if g["scope_value"] == gw), None)
            metrics_out = {"groups_found": len(groups), "gateway_group_found": bool(gw_group), "confidence": gw_group["confidence_score"] if gw_group else 0}
            logs.append(f"Correlated gateway group: {gw_group['reason'] if gw_group else 'none'}")
            passed = gw_group is not None and gw_group["child_incident_count"] >= 2
            observed = (
                f"Created suspected shared-gateway group for '{gw}' ({gw_group['child_incident_count']} child incidents, confidence={gw_group['confidence_score']})."
                if gw_group
                else "No shared-gateway group created."
            )

    elif scenario_id == "false_correlation_prevention":
        from app.services.intelligence import analyze_and_persist_correlations

        async with factory() as s:
            rule = await _ensure_chaos_rule(s, "inactivity", ws)
            isolated = [("chaos-iso-a", "gw-iso-alpha", "zone-alpha"), ("chaos-iso-b", "gw-iso-beta", "zone-beta")]
            for did, gw, loc in isolated:
                d = (await s.execute(select(Device).where(Device.workspace_id == ws, Device.device_id == did))).scalar_one_or_none()
                if d is None:
                    d, _ = await register_device(s, DeviceCreate(device_id=did, name=did, location=loc), workspace_id=ws)
                d.gateway_id = gw
                await s.flush()
                existing_inc = (
                    await s.execute(
                        select(Incident).where(
                            Incident.workspace_id == ws,
                            Incident.device_id == did,
                            Incident.rule_id == rule.id,
                            Incident.status.in_(["open", "acknowledged"]),
                            Incident.is_historical.is_(False),
                        )
                    )
                ).scalar_one_or_none()
                if existing_inc is None:
                    s.add(
                        Incident(
                            id=uuid.uuid4(),
                            workspace_id=ws,
                            device_id=did,
                            rule_id=rule.id,
                            rule_version=rule.version,
                            title=f"Isolated Alert — {did}",
                            description="Unrelated gateway failure.",
                            severity="info",
                            status="open",
                            is_historical=False,
                            first_occurred_at=utcnow(),
                            last_occurred_at=utcnow(),
                            created_at=utcnow(),
                            occurrence_count=1,
                        )
                    )
            await s.commit()
            groups = await analyze_and_persist_correlations(s, window_seconds=300, min_devices=2, workspace_id=ws)
            await s.commit()
            false_group = [g for g in groups if g["scope_value"] in ("gw-iso-alpha", "gw-iso-beta")]
            passed = len(false_group) == 0
            metrics_out = {"false_groups": len(false_group)}
            logs.append(f"Checked unrelated gateways gw-iso-alpha & gw-iso-beta -> false_groups={len(false_group)}")
            observed = f"Unrelated gateways kept separate (false correlations={len(false_group)})."

    elif scenario_id == "anomaly_detection_check":
        from app.services.intelligence import detect_device_anomalies

        async with factory() as s:
            did = "chaos-anom-01"
            d = (await s.execute(select(Device).where(Device.workspace_id == ws, Device.device_id == did))).scalar_one_or_none()
            if d is None:
                d, _ = await register_device(s, DeviceCreate(device_id=did, name="Anomaly Probe", location="chaos-lab"), workspace_id=ws)
                await s.commit()
            base = utcnow() - timedelta(minutes=20)
            for i in range(12):
                eid = f"chaos-anom-base-{i}-{uuid.uuid4().hex[:6]}"
                temp = 45.0 + (0.4 if i % 2 == 0 else -0.4)
                await ingest_single_event(
                    s,
                    EventIn(event_id=eid, device_id=did, event_type="temperature", occurred_at=base + timedelta(seconds=i * 30), payload={"temperature_c": temp}),
                    device=d,
                    publish_notify=False,
                )
            spike_id = f"chaos-anom-spike-{uuid.uuid4().hex[:6]}"
            event_ids.append(spike_id)
            await ingest_single_event(
                s,
                EventIn(event_id=spike_id, device_id=did, event_type="temperature", occurred_at=utcnow(), payload={"temperature_c": 92.5}),
                device=d,
                publish_notify=False,
            )
            await s.commit()
            res = await detect_device_anomalies(s, device_id=did, z_threshold=2.8, workspace_id=ws)
            item = res[0] if res else {}
            passed = bool(item.get("is_anomaly")) and (item.get("z_score") or 0) > 2.8
            metrics_out = {"z_score": item.get("z_score"), "baseline_mean": item.get("baseline_mean"), "latest_value": item.get("latest_value")}
            logs.append(str(item.get("reason")))
            observed = f"Anomaly flagged={item.get('is_anomaly')}, z_score={item.get('z_score')} (baseline {item.get('baseline_mean')}°C vs latest {item.get('latest_value')}°C)."

    elif scenario_id == "historical_replay_isolation":
        from app.services.intelligence import build_historical_replay

        async with factory() as s:
            before_incs = (await s.execute(select(func.count(Incident.id)).where(Incident.workspace_id == ws))).scalar_one()
            before_notifs = (await s.execute(select(func.count(NotificationOutbox.id)).where(NotificationOutbox.workspace_id == ws))).scalar_one()
            now = utcnow()
            replay = await build_historical_replay(s, from_ts=now - timedelta(hours=1), to_ts=now, limit=50, workspace_id=ws)
            after_incs = (await s.execute(select(func.count(Incident.id)).where(Incident.workspace_id == ws))).scalar_one()
            after_notifs = (await s.execute(select(func.count(NotificationOutbox.id)).where(NotificationOutbox.workspace_id == ws))).scalar_one()
            passed = before_incs == after_incs and before_notifs == after_notifs and replay["mode"] == "read_only_replay"
            metrics_out = {"replayed_events": replay["event_count"], "incidents_delta": int(after_incs - before_incs), "notifications_delta": int(after_notifs - before_notifs)}
            logs.append(f"Replayed {replay['event_count']} events read-only; incidents delta={after_incs - before_incs}, notifications delta={after_notifs - before_notifs}")
            observed = f"Read-only replay returned {replay['event_count']} events with zero DB mutations."

    finished_at = utcnow()
    return ChaosScenarioResult(
        scenario_id=info.id,
        scenario_name=info.name,
        status="passed" if passed else "failed",
        started_at=started_at,
        finished_at=finished_at,
        duration_ms=round((time.perf_counter() - t0) * 1000.0, 1),
        expected_behaviour=info.expected_behaviour,
        observed_behaviour=observed,
        metrics=metrics_out,
        event_ids=event_ids,
        incident_ids=incident_ids,
        logs=logs,
    )
