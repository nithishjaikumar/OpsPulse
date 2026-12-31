"""Reproducible end-to-end live verification & Chaos Lab runner for OpsPulse."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
API = "http://127.0.0.1:8000"


async def main() -> None:
    async with httpx.AsyncClient(base_url=API, timeout=30.0) as client:
        # Health probes
        live = (await client.get("/health/live")).json()
        ready = (await client.get("/health/ready")).json()
        print(f"[health] live={live} | ready={ready}")

        # Login
        login_res = await client.post(
            "/api/v1/auth/login",
            json={"identifier": "operator@opspulse.local", "password": "OpsPulse!Local2026"},
        )
        assert login_res.status_code == 200, login_res.text
        tok = login_res.json()["access_token"]
        headers = {"Authorization": f"Bearer {tok}"}

        # System health & metrics check
        sys_health = (await client.get("/api/v1/system/health", headers=headers)).json()
        print(f"[system] status={sys_health['status']} active_workers={sys_health['active_event_workers']} db={sys_health['database']['status']}")

        # Run all 12 Chaos Engineering Lab scenarios
        scenarios = (await client.get("/api/v1/simulation/scenarios", headers=headers)).json()
        print(f"\n=== CHAOS ENGINEERING LAB ({len(scenarios)} scenarios) ===")
        chaos_results = []
        passed = 0
        for s in scenarios:
            r = (await client.post(f"/api/v1/simulation/run/{s['id']}", headers=headers)).json()
            chaos_results.append(r)
            if r["status"] == "passed":
                passed += 1
            print(f"  {r['status'].upper():6} | {s['id']:28} | {r['duration_ms']:6}ms | {r['observed_behaviour']}")

        print(f"\nChaos Summary: {passed}/{len(scenarios)} passed")

        # Verify explainable event journey & rule dry-run sandbox
        events = (await client.get("/api/v1/events?page=1&page_size=5", headers=headers)).json()
        if events["items"]:
            j = (await client.get(f"/api/v1/events/{events['items'][0]['id']}/journey", headers=headers)).json()
            print(f"[journey] event={j['event']['event_id']} stages={len(j['stages'])} evals={len(j['evaluations'])}")

        rules = (await client.get("/api/v1/rules", headers=headers)).json()
        temp_rule = next(
            (r for r in rules if r["category"] == "threshold" and r["event_type"] == "temperature" and not r["device_scope"]),
            None,
        )
        if temp_rule:
            dr = (
                await client.post(
                    "/api/v1/rules/dry-run",
                    headers=headers,
                    json={"rule_id": temp_rule["id"], "event_type": "temperature", "payload": {"temperature_c": 91.5}},
                )
            ).json()
            print(f"[dry-run] rule='{temp_rule['name']}' matched={dr['matched']} action={dr['expected_action']}")

        out_file = ROOT / ".local" / "chaos_results.json"
        out_file.write_text(json.dumps(chaos_results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
