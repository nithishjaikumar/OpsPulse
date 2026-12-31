"""Stage-3 PostgreSQL integration tests: RBAC, demo login, OAuth state, pg_trgm search,
incident correlation, anomaly detection, historical replay, and Prometheus /metrics.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.models.entities import Incident, NotificationOutbox, Operator, Rule, utcnow
from app.schemas.device import DeviceCreate
from app.schemas.event import EventIn
from app.services.device_service import register_device
from app.services.event_ingestion import ingest_single_event
from app.services.intelligence import (
    analyze_and_persist_correlations,
    build_historical_replay,
    detect_device_anomalies,
)


@pytest.mark.asyncio
async def test_rbac_demo_login_and_oauth_honest_status(db_session):
    viewer = Operator(
        id=uuid.uuid4(),
        email="viewer@test.local",
        username="viewer1",
        full_name="Viewer One",
        password_hash=hash_password("View!12345"),
        role="viewer",
        is_active=True,
    )
    db_session.add(viewer)
    await db_session.commit()

    viewer_tok, _, _ = create_access_token(str(viewer.id), viewer.username, "viewer")
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Honest provider status (no fake Google login)
        prov = (await client.get("/api/v1/auth/providers")).json()
        assert prov["email_password"] is True
        assert prov["google_oauth_configured"] is False
        assert (await client.get("/api/v1/auth/google/start")).status_code == 503

        # Viewer can read, CANNOT mutate or run chaos
        assert (
            await client.get("/api/v1/devices", headers={"Authorization": f"Bearer {viewer_tok}"})
        ).status_code == 200
        assert (
            await client.post(
                "/api/v1/devices",
                json={"device_id": "dev-no", "name": "No", "location": "X"},
                headers={"Authorization": f"Bearer {viewer_tok}"},
            )
        ).status_code == 403
        assert (
            await client.get(
                "/api/v1/simulation/scenarios",
                headers={"Authorization": f"Bearer {viewer_tok}"},
            )
        ).status_code == 403

        # Demo workspace login succeeds with restricted 'demo' role
        demo = await client.post("/api/v1/auth/demo")
        assert demo.status_code == 200
        assert demo.json()["operator"]["role"] == "demo"
        dtok = demo.json()["access_token"]
        # Demo cannot update global admin settings or run destructive worker outage chaos
        assert (
            await client.put(
                "/api/v1/system/settings/notification-mode",
                json={"mode": "simulate_failure"},
                headers={"Authorization": f"Bearer {dtok}"},
            )
        ).status_code == 403
        assert (
            await client.post(
                "/api/v1/simulation/run/worker_failure_recovery",
                headers={"Authorization": f"Bearer {dtok}"},
            )
        ).status_code == 403
        # Demo CAN list restricted safe scenarios
        scens = await client.get("/api/v1/simulation/scenarios", headers={"Authorization": f"Bearer {dtok}"})
        assert scens.status_code == 200
        ids = {s["id"] for s in scens.json()}
        assert "worker_failure_recovery" not in ids
        assert "duplicate_delivery" in ids

        # Prometheus metrics endpoint
        prom = await client.get("/metrics")
        assert prom.status_code == 200
        assert "opspulse_events_accepted_total" in prom.text


@pytest.mark.asyncio
async def test_gateway_correlation_and_false_correlation_prevention(db_session):
    d1, _ = await register_device(db_session, DeviceCreate(device_id="d-gw-1", name="Node 1", location="BLR"))
    d2, _ = await register_device(db_session, DeviceCreate(device_id="d-gw-2", name="Node 2", location="BLR"))
    d3, _ = await register_device(db_session, DeviceCreate(device_id="d-iso-1", name="Solo Node", location="DEL"))
    d1.gateway_id = "gw-shared"
    d2.gateway_id = "gw-shared"
    d3.gateway_id = "gw-solo"
    rule = Rule(id=uuid.uuid4(), name="Inact", category="inactivity", inactivity_seconds=30, severity="warning")
    db_session.add(rule)
    await db_session.flush()

    now = utcnow()
    for dev in (d1, d2, d3):
        db_session.add(
            Incident(
                id=uuid.uuid4(),
                device_id=dev.device_id,
                rule_id=rule.id,
                rule_version=1,
                title=f"Alert {dev.device_id}",
                severity="warning",
                status="open",
                is_historical=False,
                first_occurred_at=now,
                last_occurred_at=now,
                created_at=now,
                occurrence_count=1,
            )
        )
    await db_session.commit()

    groups = await analyze_and_persist_correlations(db_session, window_seconds=120, min_devices=2)
    await db_session.commit()
    assert len(groups) == 1
    assert groups[0]["scope_value"] == "gw-shared"
    assert sorted(groups[0]["device_ids"]) == ["d-gw-1", "d-gw-2"]


@pytest.mark.asyncio
async def test_anomaly_detection_and_read_only_replay(db_session):
    dev, _ = await register_device(db_session, DeviceCreate(device_id="dev-anom", name="Anom", location="MUM"))
    sparse, _ = await register_device(db_session, DeviceCreate(device_id="dev-sparse", name="Sparse", location="MUM"))
    await db_session.commit()

    base = utcnow() - timedelta(minutes=15)
    for i in range(10):
        await ingest_single_event(
            db_session,
            EventIn(
                event_id=f"e-anom-{i}",
                device_id=dev.device_id,
                event_type="temperature",
                occurred_at=base + timedelta(seconds=i * 30),
                payload={"temperature_c": 44.0 + (0.3 if i % 2 == 0 else -0.3)},
            ),
            device=dev,
            publish_notify=False,
        )
    await ingest_single_event(
        db_session,
        EventIn(
            event_id="e-anom-spike",
            device_id=dev.device_id,
            event_type="temperature",
            occurred_at=utcnow(),
            payload={"temperature_c": 91.0},
        ),
        device=dev,
        publish_notify=False,
    )
    await db_session.commit()

    res = {x["device_id"]: x for x in await detect_device_anomalies(db_session, z_threshold=2.8)}
    assert res["dev-anom"]["is_anomaly"] is True
    assert res["dev-anom"]["z_score"] > 2.8
    assert res[sparse.device_id]["status"] == "insufficient_data"

    # Historical replay must cause ZERO DB mutations
    before_inc = (await db_session.execute(select(func.count(Incident.id)))).scalar_one()
    before_ob = (await db_session.execute(select(func.count(NotificationOutbox.id)))).scalar_one()
    rep = await build_historical_replay(
        db_session, from_ts=base - timedelta(minutes=5), to_ts=utcnow() + timedelta(minutes=1)
    )
    after_inc = (await db_session.execute(select(func.count(Incident.id)))).scalar_one()
    after_ob = (await db_session.execute(select(func.count(NotificationOutbox.id)))).scalar_one()
    assert rep["mode"] == "read_only_replay"
    assert rep["event_count"] == 11
    assert before_inc == after_inc and before_ob == after_ob


@pytest.mark.asyncio
async def test_fuzzy_universal_search_pg_trgm(db_session):
    op = Operator(
        id=uuid.uuid4(),
        email="srch@test.local",
        username="srch",
        full_name="Search Op",
        password_hash=hash_password("Pass!12345"),
        role="operator",
        is_active=True,
    )
    rule = Rule(
        id=uuid.uuid4(),
        name="High Temperature Critical",
        category="threshold",
        event_type="temperature",
        field_path="temperature_c",
        operator="gt",
        threshold_value=80.0,
        severity="critical",
    )
    db_session.add_all([op, rule])
    await db_session.commit()

    tok, _, _ = create_access_token(str(op.id), op.username, "operator")
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Intentional typo: "temprature"
        r = await client.get(
            "/api/v1/system/search?q=temprature",
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["search_mode"] in ("pg_trgm", "ilike_fallback")
        if body["search_mode"] == "pg_trgm":
            assert any("Temperature" in x["name"] for x in body["rules"])
