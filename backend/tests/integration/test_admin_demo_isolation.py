"""Comprehensive backend integration tests for Admin Demo workspace isolation.

Runs against the live isolated Atelier stack (http://127.0.0.1:8001) and PostgreSQL 5434.
Never prints secrets or passwords.
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[3]
API = os.environ.get("OPSPULSE_TEST_API", "http://127.0.0.1:8000")


def _load_env() -> dict[str, str]:
    vals: dict[str, str] = {}
    env_file = ROOT / ".env"
    if env_file.exists():
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip()
    return vals


@pytest.mark.asyncio
async def test_admin_demo_full_isolation_and_security():
    env = _load_env()
    admin_email = os.environ.get("DEMO_OPERATOR_EMAIL") or env.get("DEMO_OPERATOR_EMAIL", "operator@opspulse.local")
    admin_pw = os.environ.get("DEMO_OPERATOR_PASSWORD") or env.get("DEMO_OPERATOR_PASSWORD", "")
    if not admin_pw:
        pytest.skip("Requires local live OpsPulse API server and DEMO_OPERATOR_PASSWORD.")

    async with httpx.AsyncClient(base_url=API, timeout=20.0) as client:
        try:
            health = await client.get("/health/ready")
            if health.status_code != 200:
                pytest.skip("Live OpsPulse API server not ready.")
        except httpx.HTTPError:
            pytest.skip("Live OpsPulse API server not reachable.")
        # 1. Authenticate real owner Administrator
        owner_r = await client.post(
            "/api/v1/auth/login",
            json={"identifier": admin_email, "password": admin_pw},
        )
        assert owner_r.status_code == 200, owner_r.text
        owner_tok = owner_r.json()["access_token"]
        owner_hdr = {"Authorization": f"Bearer {owner_tok}"}
        owner_metrics_before = (await client.get("/api/v1/system/metrics", headers=owner_hdr)).json()
        owner_incs = (await client.get("/api/v1/incidents?page=1&page_size=5", headers=owner_hdr)).json()["items"]
        owner_devs = (await client.get("/api/v1/devices?page=1&page_size=5", headers=owner_hdr)).json()["items"]
        owner_rules = (await client.get("/api/v1/rules", headers=owner_hdr)).json()

        # 2. Provision two independent Admin Demo sessions concurrently (no credentials!)
        r_a, r_b = await asyncio.gather(
            client.post("/api/v1/auth/admin-demo"),
            client.post("/api/v1/auth/admin-demo"),
        )
        assert r_a.status_code == 200, r_a.text
        assert r_b.status_code == 200, r_b.text
        data_a, data_b = r_a.json(), r_b.json()
        tok_a, tok_b = data_a["access_token"], data_b["access_token"]
        ws_a, ws_b = data_a["operator"]["workspace_id"], data_b["operator"]["workspace_id"]
        assert ws_a.startswith("eval-") and ws_b.startswith("eval-")
        assert ws_a != ws_b
        assert data_a["operator"]["role"] == "admin_demo"
        assert data_b["operator"]["role"] == "admin_demo"
        assert data_a["operator"]["workspace_expires_at"] is not None

        hdr_a = {"Authorization": f"Bearer {tok_a}"}
        hdr_b = {"Authorization": f"Bearer {tok_b}"}

        # 3. Verify seeded realistic 18-device evaluation dataset across 13 locations in Session A
        metrics_a = (await client.get("/api/v1/system/metrics", headers=hdr_a)).json()
        assert metrics_a["devices"]["total"] == 18
        assert metrics_a["incidents"]["active"] >= 2
        assert metrics_a["incidents"]["mtta_seconds"] is not None
        assert metrics_a["incidents"]["mttr_seconds"] is not None
        assert metrics_a["events"]["total_received"] >= 400
        devs_a_all = (await client.get("/api/v1/devices?page=1&page_size=50", headers=hdr_a)).json()["items"]
        assert len({d["location"] for d in devs_a_all}) == 13
        assert len({d["device_id"] for d in devs_a_all}) == 18

        # 4. Incident ack + resolve with notes in Session A -> Session B & Owner untouched
        incs_a = (await client.get("/api/v1/incidents?status=open&page_size=10", headers=hdr_a)).json()["items"]
        incs_b_before = (await client.get("/api/v1/incidents?status=open&page_size=10", headers=hdr_b)).json()["items"]
        assert len(incs_a) >= 1 and len(incs_b_before) >= 1
        target_inc_a = incs_a[0]
        target_inc_id_a = target_inc_a["id"]

        ack_r = await client.post(
            f"/api/v1/incidents/{target_inc_id_a}/acknowledge",
            json={"notes": "Acknowledged in Session A"},
            headers=hdr_a,
        )
        assert ack_r.status_code == 200 and ack_r.json()["status"] == "acknowledged"

        res_r = await client.post(
            f"/api/v1/incidents/{target_inc_id_a}/resolve",
            json={"notes": "Resolved cleanly in Session A"},
            headers=hdr_a,
        )
        assert res_r.status_code == 200
        assert res_r.json()["status"] == "resolved"
        assert res_r.json()["resolution_notes"] == "Resolved cleanly in Session A"

        incs_b_after = (await client.get("/api/v1/incidents?status=open&page_size=10", headers=hdr_b)).json()["items"]
        assert len(incs_b_after) == len(incs_b_before)

        # 5. Cross-workspace incident read/write rejected (404 — never leaks existence!)
        assert (await client.get(f"/api/v1/incidents/{target_inc_id_a}", headers=hdr_b)).status_code == 404
        assert (await client.post(f"/api/v1/incidents/{target_inc_id_a}/acknowledge", json={}, headers=hdr_b)).status_code == 404
        if owner_incs:
            oid = owner_incs[0]["id"]
            assert (await client.get(f"/api/v1/incidents/{oid}", headers=hdr_a)).status_code == 404
            assert (await client.post(f"/api/v1/incidents/{oid}/resolve", json={}, headers=hdr_a)).status_code == 404

        # 6. Rule creation & modification in Session A -> invisible & immutable from Session B
        rule_name = f"Eval Custom Rule {uuid.uuid4().hex[:6]}"
        cr = await client.post(
            "/api/v1/rules",
            json={
                "name": rule_name,
                "category": "threshold",
                "event_type": "temperature",
                "field_path": "temperature_c",
                "operator": "gt",
                "threshold_value": 91.0,
                "severity": "warning",
                "is_enabled": True,
            },
            headers=hdr_a,
        )
        assert cr.status_code == 201, cr.text
        rule_a_id = cr.json()["id"]
        assert (await client.patch(f"/api/v1/rules/{rule_a_id}", json={"severity": "critical"}, headers=hdr_a)).status_code == 200
        assert (await client.post(f"/api/v1/rules/{rule_a_id}/toggle", headers=hdr_a)).status_code == 200

        rules_b = (await client.get("/api/v1/rules", headers=hdr_b)).json()
        assert all(r["id"] != rule_a_id for r in rules_b)
        assert (await client.patch(f"/api/v1/rules/{rule_a_id}", json={"severity": "info"}, headers=hdr_b)).status_code == 404
        assert (await client.post(f"/api/v1/rules/{rule_a_id}/toggle", headers=hdr_b)).status_code == 404
        if owner_rules:
            assert (await client.patch(f"/api/v1/rules/{owner_rules[0]['id']}", json={"severity": "info"}, headers=hdr_a)).status_code == 404

        # 7. Device registration + device key isolation + cross-workspace device check
        custom_dev_id = f"eval-custom-{uuid.uuid4().hex[:5]}"
        dev_r = await client.post(
            "/api/v1/devices",
            json={"device_id": custom_dev_id, "name": "Eval Sensor", "location": "Bengaluru DC1"},
            headers=hdr_a,
        )
        assert dev_r.status_code == 201, dev_r.text
        eval_dev_key = dev_r.json()["api_key"]
        assert (await client.get(f"/api/v1/devices/{custom_dev_id}", headers=hdr_b)).status_code == 404
        if owner_devs:
            # Owner device slug cannot be read or modified with eval session
            assert (await client.get(f"/api/v1/devices/{owner_devs[0]['device_id']}", headers=hdr_a)).status_code == 404
            # Eval device API key cannot ingest into an owner device
            bad_ingest = await client.post(
                "/api/v1/events",
                headers={"X-Device-Key": eval_dev_key},
                json={
                    "event_id": f"bad-{uuid.uuid4().hex[:8]}",
                    "device_id": owner_devs[0]["device_id"],
                    "event_type": "heartbeat",
                    "occurred_at": "2027-01-02T10:00:00Z",
                    "payload": {"uptime_s": 1},
                },
            )
            assert bad_ingest.status_code == 401

        # 8. Cross-workspace event journey & job retry rejected
        evs_a = (await client.get("/api/v1/events?page=1&page_size=2", headers=hdr_a)).json()["items"]
        assert len(evs_a) >= 1
        assert (await client.get(f"/api/v1/events/{evs_a[0]['id']}/journey", headers=hdr_b)).status_code == 404
        assert (await client.get(f"/api/v1/events/{evs_a[0]['id']}/journey", headers=hdr_a)).status_code == 200

        jobs_a = (await client.get("/api/v1/system/jobs?status=retry_scheduled", headers=hdr_a)).json()
        assert len(jobs_a) >= 1
        retry_job_id = jobs_a[0]["id"]
        assert (await client.post(f"/api/v1/system/jobs/{retry_job_id}/retry", headers=hdr_b)).status_code == 404
        assert (await client.post(f"/api/v1/system/jobs/{retry_job_id}/retry", headers=hdr_a)).status_code == 200

        # 9. Notifications, exports, search, and correlation scoping
        notifs_a = (await client.get("/api/v1/notifications", headers=hdr_a)).json()
        if notifs_a:
            assert (await client.post(f"/api/v1/notifications/{notifs_a[0]['id']}/read", headers=hdr_b)).status_code == 404
        exp_csv_a = (await client.get("/api/v1/incidents/export", headers=hdr_a)).text
        assert "eval-blr-01" in exp_csv_a and "dev-blr-01" not in exp_csv_a
        search_a = (await client.get("/api/v1/system/search?q=eval-blr", headers=hdr_a)).json()
        assert any(d["device_id"] == "eval-blr-01" for d in search_a["devices"])
        assert all(not d["device_id"].startswith("dev-") for d in search_a["devices"])

        # 10. Restricted global settings & Chaos Lab limits (NEVER allowed for admin_demo)
        assert (
            await client.put(
                "/api/v1/system/settings/notification-mode",
                json={"mode": "simulate_failure"},
                headers=hdr_a,
            )
        ).status_code == 403
        assert (
            await client.patch(
                "/api/v1/auth/me/preferences",
                json={"full_name": "Attempted Escalation"},
                headers=hdr_a,
            )
        ).status_code == 403
        assert (
            await client.post("/api/v1/simulation/run/worker_failure_recovery", headers=hdr_a)
        ).status_code == 403
        assert (
            await client.post("/api/v1/simulation/run/notification_failure_retry", headers=hdr_a)
        ).status_code == 403

        # Safe workspace-scoped Chaos scenario WORKS inside Session A and keeps occurrence aggregation real
        corr_r = await client.post("/api/v1/simulation/run/incident_correlation", headers=hdr_a)
        assert corr_r.status_code == 200 and corr_r.json()["status"] == "passed", corr_r.text

        # 11. Workspace reset in Session A restores clean baseline WITHOUT touching Session B or Owner
        reset_r = await client.post("/api/v1/auth/admin-demo/reset", headers=hdr_a)
        assert reset_r.status_code == 200, reset_r.text
        rules_a_after_reset = (await client.get("/api/v1/rules", headers=hdr_a)).json()
        assert all(r["id"] != rule_a_id for r in rules_a_after_reset)
        assert len(rules_a_after_reset) == 4
        metrics_a_after = (await client.get("/api/v1/system/metrics", headers=hdr_a)).json()
        assert metrics_a_after["devices"]["total"] == 18

        # Concurrent reset guard (no 500s / corruption)
        cr1, cr2 = await asyncio.gather(
            client.post("/api/v1/auth/admin-demo/reset", headers=hdr_a),
            client.post("/api/v1/auth/admin-demo/reset", headers=hdr_a),
        )
        assert cr1.status_code == 200 and cr2.status_code == 200

        # 12. Real owner workspace remained 100% unchanged!
        owner_metrics_after = (await client.get("/api/v1/system/metrics", headers=owner_hdr)).json()
        assert owner_metrics_after["devices"]["total"] == owner_metrics_before["devices"]["total"]
        owner_rules_after = (await client.get("/api/v1/rules", headers=owner_hdr)).json()
        assert len(owner_rules_after) == len(owner_rules)

        # 13. Viewer Demo cannot call admin-demo reset (403)
        viewer_demo_tok = (await client.post("/api/v1/auth/demo")).json()["access_token"]
        assert (
            await client.post(
                "/api/v1/auth/admin-demo/reset",
                headers={"Authorization": f"Bearer {viewer_demo_tok}"},
            )
        ).status_code == 403

        # 14. Clean up test workspaces directly against the live API database
        # (use an explicit engine so pytest conftest's opspulse_test cache never masks live expiry check)
        sys.path.insert(0, str(ROOT / "backend"))
        from sqlalchemy import text as sa_text
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from app.services.workspace_service import cleanup_expired_workspaces

        live_engine = create_async_engine(env["DATABASE_URL"])
        live_sf = async_sessionmaker(live_engine, expire_on_commit=False)
        try:
            async with live_sf() as s:
                await s.execute(
                    sa_text("UPDATE evaluation_workspaces SET expires_at = now() - interval '5 minutes' WHERE id IN (:wa, :wb)"),
                    {"wa": ws_a, "wb": ws_b},
                )
                await s.commit()

                # Expired token is immediately rejected with 401
                assert (await client.get("/api/v1/system/metrics", headers=hdr_a)).status_code == 401

                purged = await cleanup_expired_workspaces(s)
                await s.commit()
                assert purged >= 2
        finally:
            await live_engine.dispose()

        # Confirm owner workspace STILL intact after cleanup
        owner_final = (await client.get("/api/v1/system/metrics", headers=owner_hdr)).json()
        assert owner_final["devices"]["total"] == owner_metrics_before["devices"]["total"]
