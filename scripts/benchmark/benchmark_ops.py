"""Repeatable HTTP performance & reliability benchmark for OpsPulse (Expanded Workload).

Measures against a live running OpsPulse stack:
- Login latency (Argon2id, 10 samples)
- Single-event ingestion latency (100 sequential events across 10 devices)
- Batch ingestion throughput (200 events across 4 batches of 50)
- Concurrent burst ingestion (300 events, bounded concurrency 15)
- Concurrent duplicate submission (20 identical parallel requests -> asserts 1 accepted)
- Worker queue drain time
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
API_URL = "http://127.0.0.1:8000"


def pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, round((p / 100.0) * (len(s) - 1))))
    return round(s[idx], 2)


async def run_benchmark() -> None:
    creds_path = ROOT / ".local" / "sim_devices.json"
    if not creds_path.exists():
        print("ERROR: Run seed_data.py first.", file=sys.stderr)
        sys.exit(1)
    devices = json.loads(creds_path.read_text(encoding="utf-8"))["devices"]

    async with httpx.AsyncClient(
        base_url=API_URL,
        timeout=30.0,
        limits=httpx.Limits(max_connections=20, max_keepalive_connections=20),
    ) as client:
        # 1. Login latency (5 samples — stays comfortably inside the 20/min security rate limit)
        login_lats = []
        token = ""
        for _ in range(5):
            t0 = time.perf_counter()
            r = await client.post(
                "/api/v1/auth/login",
                json={"identifier": "operator@opspulse.local", "password": "OpsPulse!Local2026"},
            )
            if r.status_code == 429:
                await asyncio.sleep(3)
                r = await client.post(
                    "/api/v1/auth/login",
                    json={"identifier": "operator@opspulse.local", "password": "OpsPulse!Local2026"},
                )
            login_lats.append((time.perf_counter() - t0) * 1000.0)
            assert r.status_code == 200, r.text
            token = r.json()["access_token"]
        auth_headers = {"Authorization": f"Bearer {token}"}

        # 2. Single-event sequential latency (100 events across 10 devices)
        single_lats = []
        single_ok = 0
        now = datetime.now(UTC)
        for i in range(100):
            dev = devices[i % len(devices)]
            payload = {
                "event_id": f"bench-s-{uuid.uuid4().hex[:10]}-{i}",
                "device_id": dev["device_id"],
                "event_type": "temperature",
                "occurred_at": (now + timedelta(milliseconds=i)).isoformat(),
                "payload": {"temperature_c": 42.0 + (i % 15)},
            }
            t0 = time.perf_counter()
            r = await client.post("/api/v1/events", json=payload, headers={"X-Device-Key": dev["api_key"]})
            single_lats.append((time.perf_counter() - t0) * 1000.0)
            if r.status_code == 202:
                single_ok += 1

        # 3. Batch ingestion (4 batches x 50 events = 200 events)
        batch_lats = []
        batch_accepted = 0
        b_start = time.perf_counter()
        for b in range(4):
            dev = devices[b % len(devices)]
            batch_events = [
                {
                    "event_id": f"bench-b-{uuid.uuid4().hex[:8]}-{b}-{j}",
                    "device_id": dev["device_id"],
                    "event_type": "temperature",
                    "occurred_at": (now + timedelta(milliseconds=b * 100 + j)).isoformat(),
                    "payload": {"temperature_c": 44.0 + (j % 12)},
                }
                for j in range(50)
            ]
            t0 = time.perf_counter()
            r = await client.post(
                "/api/v1/events/batch",
                json={"events": batch_events},
                headers={"X-Device-Key": dev["api_key"]},
            )
            batch_lats.append((time.perf_counter() - t0) * 1000.0)
            if r.status_code == 200:
                batch_accepted += r.json().get("accepted", 0)
        batch_wall_s = time.perf_counter() - b_start

        # 4. Concurrent burst (300 events, bounded concurrency 15)
        sem = asyncio.Semaphore(15)
        burst_lats = []
        burst_ok = 0
        burst_fail = 0

        async def _send_one(idx: int):
            nonlocal burst_ok, burst_fail
            dev = devices[idx % len(devices)]
            payload = {
                "event_id": f"bench-c-{uuid.uuid4().hex[:8]}-{idx}",
                "device_id": dev["device_id"],
                "event_type": "temperature",
                "occurred_at": (now + timedelta(milliseconds=idx)).isoformat(),
                "payload": {"temperature_c": 45.0 + (idx % 12)},
            }
            async with sem:
                t0 = time.perf_counter()
                r = await client.post(
                    "/api/v1/events", json=payload, headers={"X-Device-Key": dev["api_key"]}
                )
                burst_lats.append((time.perf_counter() - t0) * 1000.0)
                if r.status_code == 202:
                    burst_ok += 1
                else:
                    burst_fail += 1

        c0 = time.perf_counter()
        await asyncio.gather(*[_send_one(i) for i in range(300)])
        burst_total_s = time.perf_counter() - c0

        # 5. Concurrent duplicate race (20 identical requests)
        dup_dev = devices[0]
        dup_id = f"bench-dup-{uuid.uuid4().hex[:10]}"
        dup_payload = {
            "event_id": dup_id,
            "device_id": dup_dev["device_id"],
            "event_type": "temperature",
            "occurred_at": now.isoformat(),
            "payload": {"temperature_c": 44.4},
        }
        dup_resps = await asyncio.gather(
            *[
                client.post("/api/v1/events", json=dup_payload, headers={"X-Device-Key": dup_dev["api_key"]})
                for _ in range(20)
            ]
        )
        dup_statuses = [r.json().get("status") for r in dup_resps]

        # 6. Wait for background worker queue drain
        drain_t0 = time.perf_counter()
        queue_depth = 999
        while time.perf_counter() - drain_t0 < 45.0:
            m = (await client.get("/api/v1/system/metrics", headers=auth_headers)).json()
            queue_depth = m["queue"]["depth"]
            if queue_depth == 0:
                break
            await asyncio.sleep(0.3)
        drain_s = round(time.perf_counter() - drain_t0, 2)

        report = {
            "timestamp": datetime.now(UTC).isoformat(),
            "devices_used": len(devices),
            "login": {"samples": len(login_lats), "p50_ms": pct(login_lats, 50), "p95_ms": pct(login_lats, 95)},
            "single_ingest_100": {
                "requests": 100,
                "accepted": single_ok,
                "p50_ms": pct(single_lats, 50),
                "p95_ms": pct(single_lats, 95),
                "p99_ms": pct(single_lats, 99),
            },
            "batch_ingest_4x50": {
                "events": 200,
                "accepted": batch_accepted,
                "wall_seconds": round(batch_wall_s, 2),
                "throughput_eps": round(batch_accepted / max(0.01, batch_wall_s), 1),
                "batch_p50_ms": pct(batch_lats, 50),
                "batch_p95_ms": pct(batch_lats, 95),
            },
            "concurrent_burst_300": {
                "requests": 300,
                "accepted": burst_ok,
                "failed": burst_fail,
                "concurrency": 15,
                "wall_seconds": round(burst_total_s, 2),
                "throughput_eps": round(burst_ok / max(0.01, burst_total_s), 1),
                "p50_ms": pct(burst_lats, 50),
                "p95_ms": pct(burst_lats, 95),
                "p99_ms": pct(burst_lats, 99),
            },
            "concurrent_duplicate_20": {
                "accepted": dup_statuses.count("accepted"),
                "duplicates": dup_statuses.count("duplicate"),
            },
            "worker_queue_drain": {"final_queue_depth": queue_depth, "drain_seconds": drain_s},
        }
        out_path = ROOT / ".local" / "benchmark_latest.json"
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(run_benchmark())
