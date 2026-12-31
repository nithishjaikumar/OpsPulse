"""OpsPulse Device Simulator CLI entrypoint.

Examples:
    # Continuous fleet simulation
    python -m simulator.main --api-url http://127.0.0.1:8000 --interval 3.0 --seed 42

    # Specific deterministic scenarios
    python -m simulator.main --scenario duplicate
    python -m simulator.main --scenario disconnect-replay
    python -m simulator.main --scenario out-of-order
    python -m simulator.main --scenario burst
    python -m simulator.main --scenario malformed
    python -m simulator.main --scenario thermal-spike
"""

from __future__ import annotations

import argparse
import asyncio
import signal
import sys
from pathlib import Path

from simulator.buffering.sqlite_buffer import SQLiteEventBuffer
from simulator.devices.fleet import (
    SimulatedDevice,
    flush_buffer_for_device,
    load_devices_from_credentials,
    run_scenario,
)
from simulator.transport.http_client import IngestionTransport

DEFAULT_CREDS = Path(__file__).resolve().parents[1] / ".local" / "sim_devices.json"
DEFAULT_BUFFER_DB = Path(__file__).resolve().parents[1] / ".local" / "sim_buffer.db"


async def _device_loop(
    device: SimulatedDevice,
    buffer: SQLiteEventBuffer,
    transport: IngestionTransport,
    interval: float,
    stop_event: asyncio.Event,
    disconnect_prob: float,
) -> None:
    while not stop_event.is_set():
        # Simulate occasional transient disconnection & reconnection
        if device.connected and disconnect_prob > 0 and device.rng.random() < disconnect_prob:
            device.connected = False
            print(f"[sim] {device.device_id} went OFFLINE (buffering to SQLite)")
        elif not device.connected and device.rng.random() < 0.35:
            device.connected = True
            buffered = buffer.count(device.device_id)
            print(f"[sim] {device.device_id} RECONNECTED (flushing {buffered} buffered events)")
            if buffered > 0:
                stats = await flush_buffer_for_device(device, buffer, transport)
                print(f"[sim] {device.device_id} replay stats={stats}")

        evt = device.make_event()
        if not device.connected:
            buffer.enqueue(device.device_id, evt)
        else:
            st, body = await transport.send_single(device.api_key, evt)
            if st == "retryable_error":
                buffer.enqueue(device.device_id, evt)
                print(f"[sim] {device.device_id} buffered event {evt['event_id']} (backend unreachable/retryable)")
            elif st == "permanent_error":
                print(f"[sim] {device.device_id} permanent rejection: {body}")

        jitter = device.rng.uniform(0.8, 1.2)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=max(0.25, interval * jitter))
        except TimeoutError:
            pass


async def async_main() -> None:
    parser = argparse.ArgumentParser(description="OpsPulse lightweight concurrent device simulator")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000", help="Backend API base URL")
    parser.add_argument("--creds", default=str(DEFAULT_CREDS), help="Device credentials JSON path")
    parser.add_argument("--buffer-db", default=str(DEFAULT_BUFFER_DB), help="SQLite offline buffer path")
    parser.add_argument("--max-buffer", type=int, default=1000, help="Max buffered events")
    parser.add_argument("--devices", type=int, default=None, help="Limit number of simulated devices")
    parser.add_argument("--interval", type=float, default=3.0, help="Mean event interval (seconds)")
    parser.add_argument("--disconnect-prob", type=float, default=0.04, help="Per-tick disconnect probability")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic RNG seed")
    parser.add_argument(
        "--scenario",
        choices=["duplicate", "disconnect-replay", "out-of-order", "burst", "malformed", "thermal-spike"],
        default=None,
        help="Run a one-shot deterministic scenario and exit",
    )
    parser.add_argument("--duration", type=float, default=0, help="Optional run duration in seconds (0 = until Ctrl+C)")
    args = parser.parse_args()

    creds_path = Path(args.creds)
    if not creds_path.exists():
        print(
            f"ERROR: Credentials file not found at {creds_path}. Run scripts/seed/seed_data.py first.",
            file=sys.stderr,
        )
        sys.exit(1)

    devices = load_devices_from_credentials(creds_path, seed=args.seed, max_devices=args.devices)
    buffer = SQLiteEventBuffer(args.buffer_db, max_buffer_size=args.max_buffer)
    transport = IngestionTransport(args.api_url)

    try:
        if args.scenario:
            await run_scenario(args.scenario, devices, buffer, transport)
            return

        stop_event = asyncio.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                asyncio.get_running_loop().add_signal_handler(sig, stop_event.set)
            except NotImplementedError:
                signal.signal(sig, lambda _s, _f: stop_event.set())

        print(
            f"[sim] Starting {len(devices)} virtual devices -> {args.api_url} "
            f"(interval={args.interval}s, seed={args.seed}, buffer={args.buffer_db})"
        )
        tasks = [
            asyncio.create_task(
                _device_loop(d, buffer, transport, args.interval, stop_event, args.disconnect_prob)
            )
            for d in devices
        ]
        if args.duration > 0:
            await asyncio.sleep(args.duration)
            stop_event.set()
        await asyncio.gather(*tasks)
    finally:
        await transport.close()
        buffer.close()
        print("[sim] Simulator stopped cleanly.")


if __name__ == "__main__":
    try:
        asyncio.run(async_main())
    except KeyboardInterrupt:
        sys.exit(0)
