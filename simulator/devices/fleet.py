"""Concurrent virtual device fleet generator with deterministic seeding."""

from __future__ import annotations

import asyncio
import json
import random
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from simulator.buffering.sqlite_buffer import SQLiteEventBuffer
from simulator.transport.http_client import IngestionTransport


@dataclass
class SimulatedDevice:
    device_id: str
    api_key: str
    location: str
    device_type: str = "thermal_sensor"
    seq: int = 0
    base_temp_c: float = 42.0
    battery_pct: float = 92.0
    uptime_s: int = 100
    connected: bool = True
    rng: random.Random = field(default_factory=random.Random)

    def make_event(
        self,
        event_type: str | None = None,
        *,
        occurred_at: datetime | None = None,
        payload_override: dict[str, Any] | None = None,
        event_id_override: str | None = None,
        is_buffered_replay: bool = False,
        simulation_meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.seq += 1
        self.uptime_s += 5
        ts = (occurred_at or datetime.now(UTC)).isoformat()
        eid = event_id_override or f"evt-{self.device_id}-{self.seq}-{uuid.uuid4().hex[:8]}"

        if event_type is None:
            roll = self.rng.random()
            if roll < 0.50:
                event_type = "temperature"
            elif roll < 0.78:
                event_type = "heartbeat"
            elif roll < 0.96:
                event_type = "battery"
            else:
                event_type = "hardware_error"

        if payload_override is not None:
            payload = payload_override
        elif event_type == "temperature":
            drift = self.rng.uniform(-2.5, 3.0)
            # Occasional thermal spike to exercise real alert rules
            spike = self.rng.uniform(38.0, 48.0) if self.rng.random() < 0.08 else 0.0
            temp = round(max(10.0, min(115.0, self.base_temp_c + drift + spike)), 2)
            payload = {
                "temperature_c": temp,
                "humidity_pct": round(self.rng.uniform(30.0, 75.0), 1),
            }
        elif event_type == "heartbeat":
            payload = {
                "uptime_s": self.uptime_s,
                "rssi_dbm": int(self.rng.uniform(-82, -45)),
                "firmware": "2.4.1",
            }
        elif event_type == "battery":
            self.battery_pct = max(5.0, round(self.battery_pct - self.rng.uniform(0.05, 0.4), 2))
            payload = {
                "battery_pct": self.battery_pct,
                "voltage_v": round(3.3 + (self.battery_pct / 100.0) * 0.9, 2),
            }
        elif event_type == "hardware_error":
            code = self.rng.choice(["ERR_FAN_STALL", "ERR_THERM_DRIFT", "ERR_MEM_PARITY", "ERR_CRC_FAIL"])
            payload = {
                "error_code": code,
                "message": f"Hardware fault {code} detected on {self.device_id}",
                "recoverable": self.rng.random() < 0.7,
            }
        else:
            payload = {"note": "generic event"}

        evt: dict[str, Any] = {
            "event_id": eid,
            "device_id": self.device_id,
            "event_type": event_type,
            "occurred_at": ts,
            "schema_version": "1.0",
            "payload": payload,
            "device_seq": self.seq,
            "is_buffered_replay": is_buffered_replay,
        }
        if simulation_meta:
            evt["simulation_meta"] = simulation_meta
        return evt


def load_devices_from_credentials(creds_path: Path, seed: int = 42, max_devices: int | None = None) -> list[SimulatedDevice]:
    data = json.loads(creds_path.read_text(encoding="utf-8"))
    items = data.get("devices", [])
    if max_devices is not None:
        items = items[:max_devices]
    devices: list[SimulatedDevice] = []
    for idx, d in enumerate(items):
        rng = random.Random(seed + idx * 101)
        devices.append(
            SimulatedDevice(
                device_id=d["device_id"],
                api_key=d["api_key"],
                location=d.get("location", "unknown"),
                device_type=d.get("device_type", "thermal_sensor"),
                base_temp_c=rng.uniform(36.0, 56.0),
                battery_pct=rng.uniform(62.0, 98.0),
                rng=rng,
            )
        )
    return devices


async def flush_buffer_for_device(
    device: SimulatedDevice,
    buffer: SQLiteEventBuffer,
    transport: IngestionTransport,
    batch_size: int = 25,
) -> dict[str, int]:
    stats = {"accepted": 0, "duplicates": 0, "rejected": 0, "retained": 0}
    while True:
        batch_rows = buffer.peek_batch(device_id=device.device_id, limit=batch_size)
        if not batch_rows:
            break
        payloads = [r["event"] for r in batch_rows]
        outcome, body = await transport.send_batch(device.api_key, payloads)
        if outcome == "ok" and body is not None:
            ack_ids: list[str] = []
            for res, row in zip(body.get("results", []), batch_rows, strict=False):
                st = res.get("status")
                if st in ("accepted", "duplicate"):
                    ack_ids.append(row["event_id"])
                    stats["accepted" if st == "accepted" else "duplicates"] += 1
                elif st in ("conflict", "rejected"):
                    buffer.move_to_rejected(
                        device.device_id,
                        row["event_id"],
                        row["event"],
                        res.get("error") or st,
                    )
                    stats["rejected"] += 1
            if ack_ids:
                buffer.ack_events(device.device_id, ack_ids)
            if len(batch_rows) < batch_size:
                break
        elif outcome == "permanent_error":
            for row in batch_rows:
                buffer.move_to_rejected(
                    device.device_id, row["event_id"], row["event"], str(body)
                )
                stats["rejected"] += 1
            break
        else:
            buffer.mark_retry_attempt(
                device.device_id, [r["event_id"] for r in batch_rows], str(body)
            )
            stats["retained"] += len(batch_rows)
            break
    return stats


async def run_scenario(
    scenario: str,
    devices: list[SimulatedDevice],
    buffer: SQLiteEventBuffer,
    transport: IngestionTransport,
) -> None:
    """Execute deterministic CLI simulation scenarios against the live backend."""
    if not devices:
        raise RuntimeError("No devices loaded for simulation scenario.")
    dev = devices[0]

    if scenario == "duplicate":
        evt = dev.make_event("temperature", payload_override={"temperature_c": 48.2})
        print(f"[scenario:duplicate] Sending event {evt['event_id']} 4 times...")
        for i in range(4):
            st, body = await transport.send_single(dev.api_key, evt)
            print(f"  attempt {i + 1}: status={st} body={body}")

    elif scenario == "disconnect-replay":
        print(f"[scenario:disconnect-replay] Disconnecting {dev.device_id}, buffering 5 events in SQLite...")
        dev.connected = False
        base = datetime.now(UTC) - timedelta(minutes=3)
        for i in range(5):
            evt = dev.make_event(
                "temperature",
                occurred_at=base + timedelta(seconds=i * 20),
                payload_override={"temperature_c": round(52.0 + i * 2.5, 1)},
                simulation_meta={"scenario": "disconnect-replay"},
            )
            buffer.enqueue(dev.device_id, evt)
        print(f"  SQLite buffer count for {dev.device_id}: {buffer.count(dev.device_id)}")
        print(f"  Reconnecting {dev.device_id} and flushing buffered batch...")
        dev.connected = True
        stats = await flush_buffer_for_device(dev, buffer, transport)
        print(f"  Flush stats: {stats} | remaining buffer={buffer.count(dev.device_id)}")

    elif scenario == "out-of-order":
        now = datetime.now(UTC)
        newer = dev.make_event("temperature", occurred_at=now, payload_override={"temperature_c": 58.0})
        older = dev.make_event(
            "temperature",
            occurred_at=now - timedelta(minutes=8),
            payload_override={"temperature_c": 94.0},
        )
        print(f"[scenario:out-of-order] Sending newer (58°C) then older (94°C) for {dev.device_id}...")
        s1, _ = await transport.send_single(dev.api_key, newer)
        s2, b2 = await transport.send_single(dev.api_key, older)
        print(f"  newer={s1}, older={s2} (is_delayed={b2.get('is_delayed') if b2 else None})")

    elif scenario == "burst":
        print(f"[scenario:burst] Sending 60-event burst across {len(devices)} devices...")
        tasks = []
        for i in range(60):
            d = devices[i % len(devices)]
            evt = d.make_event("temperature" if i % 3 else "heartbeat")
            tasks.append(transport.send_single(d.api_key, evt))
        results = await asyncio.gather(*tasks)
        accepted = sum(1 for s, _ in results if s == "accepted")
        print(f"  Burst complete: accepted={accepted}/60")

    elif scenario == "malformed":
        bad = {
            "event_id": f"bad-{uuid.uuid4().hex[:8]}",
            "device_id": dev.device_id,
            "event_type": "temperature",
            "occurred_at": datetime.now(UTC).isoformat(),
            "payload": {"temperature_c": 99999},
        }
        st, body = await transport.send_single(dev.api_key, bad)
        print(f"[scenario:malformed] Outcome={st} detail={body}")

    elif scenario == "thermal-spike":
        print(f"[scenario:thermal-spike] Sending 3 critical readings (>85°C) for {dev.device_id}...")
        for i in range(3):
            evt = dev.make_event("temperature", payload_override={"temperature_c": round(87.0 + i * 2.1, 1)})
            st, _ = await transport.send_single(dev.api_key, evt)
            print(f"  spike {i + 1}: status={st}")

    else:
        raise ValueError(f"Unknown scenario '{scenario}'")
