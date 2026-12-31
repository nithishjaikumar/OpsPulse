"""Comprehensive PostgreSQL integration tests verifying reliability, concurrency & security guarantees."""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.security import hash_password
from app.main import create_app
from app.models.entities import Event, EventJob, Incident, NotificationOutbox, Operator, Rule, utcnow
from app.schemas.device import DeviceCreate
from app.schemas.event import EventIn
from app.services.device_service import register_device
from app.services.event_ingestion import ingest_single_event
from app.services.incident_service import acknowledge_incident, resolve_incident
from app.services.notification_service import set_delivery_mode
from app.workers.event_worker import claim_jobs, process_claimed_job
from app.workers.inactivity_worker import run_inactivity_scan_once
from app.workers.notification_worker import process_outbox_batch


@pytest.mark.asyncio
async def test_concurrent_duplicate_idempotency_and_conflict(db_session, session_factory):
    from sqlalchemy import func, select

    from app.models.entities import Device

    dev, _ = await register_device(
        db_session,
        DeviceCreate(device_id="dev-race-1", name="Race Sensor", location="Lab"),
    )
    await db_session.commit()

    ts = utcnow()
    eid = "evt-race-001"

    async def submit():
        async with session_factory() as s:
            d = (await s.execute(select(Device).where(Device.device_id == "dev-race-1"))).scalar_one()
            r = await ingest_single_event(
                s,
                EventIn(
                    event_id=eid,
                    device_id=d.device_id,
                    event_type="temperature",
                    occurred_at=ts,
                    payload={"temperature_c": 41.2},
                ),
                device=d,
            )
            await s.commit()
            return r.status

    results = await asyncio.gather(*[submit() for _ in range(8)])
    assert results.count("accepted") == 1
    assert results.count("duplicate") == 7

    evt_cnt = (await db_session.execute(select(func.count(Event.id)))).scalar_one()
    job_cnt = (await db_session.execute(select(func.count(EventJob.id)))).scalar_one()
    assert evt_cnt == 1
    assert job_cnt == 1

    # Conflicting payload with same event_id MUST NOT overwrite original event
    conflict = await ingest_single_event(
        db_session,
        EventIn(
            event_id=eid,
            device_id=dev.device_id,
            event_type="temperature",
            occurred_at=ts,
            payload={"temperature_c": 99.9},
        ),
        device=dev,
    )
    await db_session.commit()
    assert conflict.status == "conflict"
    assert conflict.error_code == "EVENT_ID_CONFLICT"


@pytest.mark.asyncio
async def test_out_of_order_does_not_overwrite_newer_telemetry(db_session):
    dev, _ = await register_device(
        db_session, DeviceCreate(device_id="dev-ooo-1", name="OOO Sensor", location="Mumbai")
    )
    await db_session.commit()
    now = utcnow()

    await ingest_single_event(
        db_session,
        EventIn(
            event_id="evt-new",
            device_id=dev.device_id,
            event_type="temperature",
            occurred_at=now,
            payload={"temperature_c": 52.0},
            device_seq=10,
        ),
        device=dev,
    )
    await db_session.commit()

    old_res = await ingest_single_event(
        db_session,
        EventIn(
            event_id="evt-old",
            device_id=dev.device_id,
            event_type="temperature",
            occurred_at=now - timedelta(minutes=15),
            payload={"temperature_c": 97.5},
            device_seq=2,
        ),
        device=dev,
    )
    await db_session.commit()
    await db_session.refresh(dev)

    assert old_res.is_delayed is True
    assert dev.latest_telemetry["temperature_c"] == 52.0
    assert dev.last_event_seq == 10


@pytest.mark.asyncio
async def test_incident_correlation_lifecycle_and_outbox(db_session):
    from sqlalchemy import select

    op = Operator(
        id=uuid.uuid4(),
        email="ops@test.local",
        username="ops",
        full_name="Test Op",
        password_hash=hash_password("StrongPass!123"),
        role="admin",
        is_active=True,
    )
    dev, _ = await register_device(
        db_session, DeviceCreate(device_id="dev-inc-1", name="Rack 1", location="BLR")
    )
    rule = Rule(
        id=uuid.uuid4(),
        name="Temp > 80",
        category="threshold",
        event_type="temperature",
        field_path="temperature_c",
        operator="gt",
        threshold_value=80.0,
        severity="critical",
        is_enabled=True,
        notify_on_trigger=True,
    )
    db_session.add_all([op, rule])
    await db_session.commit()

    now = utcnow()
    for i in range(4):
        await ingest_single_event(
            db_session,
            EventIn(
                event_id=f"evt-hot-{i}",
                device_id=dev.device_id,
                event_type="temperature",
                occurred_at=now + timedelta(seconds=i),
                payload={"temperature_c": 85.0 + i},
            ),
            device=dev,
        )
    await db_session.commit()

    claimed = await claim_jobs(db_session, "test-worker", limit=10, lease_seconds=30)
    await db_session.commit()
    assert len(claimed) == 4
    for c in claimed:
        assert await process_claimed_job(db_session, c, "test-worker") is True

    active = list(
        (
            await db_session.execute(
                select(Incident).where(
                    Incident.device_id == dev.device_id,
                    Incident.rule_id == rule.id,
                    Incident.is_historical.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(active) == 1
    assert active[0].occurrence_count == 4
    assert active[0].status == "open"

    # Acknowledge (idempotent)
    inc, err = await acknowledge_incident(db_session, active[0].id, op)
    assert err is None and inc.status == "acknowledged"
    inc2, err2 = await acknowledge_incident(db_session, active[0].id, op)
    assert err2 is None and inc2.status == "acknowledged"

    # Resolve (and verify cannot re-acknowledge resolved incident)
    inc3, err3 = await resolve_incident(db_session, active[0].id, op, notes="Cooling restored")
    assert err3 is None and inc3.status == "resolved"
    _, err4 = await acknowledge_incident(db_session, active[0].id, op)
    assert err4 is not None

    # Verify atomic outbox row was created for the incident
    outbox = list((await db_session.execute(select(NotificationOutbox))).scalars().all())
    assert len(outbox) == 1


@pytest.mark.asyncio
async def test_worker_lease_recovery_and_fencing(db_session):
    from sqlalchemy import select

    dev, _ = await register_device(
        db_session, DeviceCreate(device_id="dev-lease-1", name="Lease Sensor", location="DEL")
    )
    await db_session.commit()
    res = await ingest_single_event(
        db_session,
        EventIn(
            event_id="evt-lease-1",
            device_id=dev.device_id,
            event_type="heartbeat",
            occurred_at=utcnow(),
            payload={"uptime_s": 10},
        ),
        device=dev,
    )
    await db_session.commit()

    # Worker A claims, then crashes and its lease expires
    job = (await db_session.execute(select(EventJob).where(EventJob.id == res.job_id))).scalar_one()
    job.status = "processing"
    job.worker_id = "worker-a-dead"
    job.lease_token = 1
    job.attempt_count = 1
    job.lease_expires_at = utcnow() - timedelta(seconds=30)
    await db_session.commit()

    # Worker B reclaims the expired lease
    reclaimed = await claim_jobs(db_session, "worker-b-alive", limit=5, lease_seconds=30)
    await db_session.commit()
    assert len(reclaimed) == 1
    assert reclaimed[0]["reclaimed"] is True
    assert reclaimed[0]["lease_token"] == 2

    # Stale Worker A tries to commit with token=1 -> MUST fail & roll back!
    stale_ok = await process_claimed_job(
        db_session,
        {**reclaimed[0], "lease_token": 1},
        "worker-a-dead",
    )
    assert stale_ok is False

    # Worker B completes cleanly with token=2
    good_ok = await process_claimed_job(db_session, reclaimed[0], "worker-b-alive")
    assert good_ok is True


@pytest.mark.asyncio
async def test_inactivity_detection_and_notification_outage_recovery(db_session):
    from sqlalchemy import select

    op = Operator(
        id=uuid.uuid4(),
        email="oncall@test.local",
        username="oncall",
        full_name="On Call",
        password_hash=hash_password("StrongPass!123"),
        role="operator",
        is_active=True,
    )
    dev, _ = await register_device(
        db_session, DeviceCreate(device_id="dev-quiet-1", name="Quiet Node", location="HYD")
    )
    dev.connection_status = "online"
    dev.last_contact_at = utcnow() - timedelta(seconds=120)
    rule = Rule(
        id=uuid.uuid4(),
        name="Inactivity 60s",
        category="inactivity",
        inactivity_seconds=60,
        severity="warning",
        is_enabled=True,
        notify_on_trigger=True,
    )
    db_session.add_all([op, rule])
    await db_session.commit()

    # Simulate notification outage while inactivity triggers
    await set_delivery_mode(db_session, "simulate_failure")
    await db_session.commit()

    triggered = await run_inactivity_scan_once(db_session, respect_startup_grace=False)
    await db_session.commit()
    assert triggered == 1
    await db_session.refresh(dev)
    assert dev.connection_status == "offline"

    # Delivery fails into retry_scheduled, incident stays safe
    delivered, failed = await process_outbox_batch("test-notifier", limit=10)
    assert delivered == 0 and failed == 1
    ob = (await db_session.execute(select(NotificationOutbox))).scalar_one()
    assert ob.status == "retry_scheduled"

    # Restore delivery adapter and retry
    await set_delivery_mode(db_session, "in_app_only")
    ob.next_retry_at = utcnow() - timedelta(seconds=1)
    await db_session.commit()
    delivered2, failed2 = await process_outbox_batch("test-notifier", limit=10)
    assert delivered2 == 1 and failed2 == 0


@pytest.mark.asyncio
async def test_api_auth_and_device_key_protection(db_session):
    op = Operator(
        id=uuid.uuid4(),
        email="admin@test.local",
        username="admin",
        full_name="Admin",
        password_hash=hash_password("Pass!12345"),
        role="admin",
        is_active=True,
    )
    dev, raw_key = await register_device(
        db_session, DeviceCreate(device_id="dev-api-1", name="API Node", location="BLR")
    )
    db_session.add(op)
    await db_session.commit()

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Public liveness probe works
        assert (await client.get("/health/live")).status_code == 200

        # Protected operator endpoint rejects unauthenticated requests
        assert (await client.get("/api/v1/devices")).status_code == 401

        # Device ingestion rejects missing/wrong API key
        bad_payload = {
            "event_id": "evt-unauth-1",
            "device_id": dev.device_id,
            "event_type": "heartbeat",
            "occurred_at": utcnow().isoformat(),
            "payload": {"uptime_s": 5},
        }
        assert (await client.post("/api/v1/events", json=bad_payload)).status_code == 401
        assert (
            await client.post("/api/v1/events", json=bad_payload, headers={"X-Device-Key": "wrong"})
        ).status_code == 401

        # Valid key succeeds (202), duplicate returns 200
        ok1 = await client.post("/api/v1/events", json=bad_payload, headers={"X-Device-Key": raw_key})
        assert ok1.status_code == 202
        ok2 = await client.post("/api/v1/events", json=bad_payload, headers={"X-Device-Key": raw_key})
        assert ok2.status_code == 200
        assert ok2.json()["status"] == "duplicate"

        # Operator login returns access token
        login = await client.post(
            "/api/v1/auth/login",
            json={"identifier": "admin@test.local", "password": "Pass!12345"},
        )
        assert login.status_code == 200
        tok = login.json()["access_token"]
        devs = await client.get("/api/v1/devices", headers={"Authorization": f"Bearer {tok}"})
        assert devs.status_code == 200
        assert devs.json()["total"] == 1
