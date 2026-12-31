"""Bounded embedded device simulator for single-service public free-tier deployments.

Keeps the public cloud demo alive with realistic telemetry while the web service is awake,
without depending on any local laptop remaining online.
Automatically bounds storage inside free PostgreSQL limits (Neon 0.5 GB free tier).
Keep RUN_EMBEDDED_SIMULATOR=false locally when running simulator/main.py separately.
"""

from __future__ import annotations

import asyncio
import random
import uuid

from sqlalchemy import func, select, text

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.logging import get_logger
from app.models.entities import Device, Event, utcnow
from app.schemas.event import EventIn
from app.services.event_ingestion import ingest_single_event

logger = get_logger(__name__)


async def run_embedded_simulator_loop(stop_event: asyncio.Event) -> None:
    settings = get_settings()
    rng = random.Random(2027)
    seq = 0
    interval = max(3.0, settings.embedded_simulator_interval_seconds)
    logger.info(
        "Embedded simulator active",
        extra={"extra_fields": {"interval_s": interval, "max_events": settings.public_demo_max_events}},
    )

    while not stop_event.is_set():
        try:
            async with get_session_factory()() as session:
                devices = list(
                    (
                        await session.execute(
                            select(Device)
                            .where(Device.is_enabled.is_(True), ~Device.device_id.like("chaos-%"))
                            .order_by(Device.device_id)
                        )
                    )
                    .scalars()
                    .all()
                )
                if devices:
                    dev = devices[seq % len(devices)]
                    seq += 1
                    roll = rng.random()
                    if roll < 0.55:
                        etype = "temperature"
                        spike = rng.uniform(34.0, 44.0) if rng.random() < 0.08 else 0.0
                        payload = {
                            "temperature_c": round(44.0 + rng.uniform(-3.0, 4.0) + spike, 1),
                            "humidity_pct": round(rng.uniform(35.0, 70.0), 1),
                        }
                    elif roll < 0.80:
                        etype = "heartbeat"
                        payload = {"uptime_s": seq * 10, "rssi_dbm": int(rng.uniform(-78, -48))}
                    elif roll < 0.95:
                        etype = "battery"
                        payload = {"battery_pct": round(rng.uniform(25.0, 96.0), 1)}
                    else:
                        etype = "hardware_error"
                        payload = {
                            "error_code": rng.choice(["ERR_FAN_STALL", "ERR_THERM_DRIFT"]),
                            "message": f"Simulated public demo fault on {dev.device_id}",
                        }

                    await ingest_single_event(
                        session,
                        EventIn(
                            event_id=f"cloud-sim-{dev.device_id}-{seq}-{uuid.uuid4().hex[:6]}",
                            device_id=dev.device_id,
                            event_type=etype,
                            occurred_at=utcnow(),
                            payload=payload,
                            device_seq=seq,
                            simulation_meta={"source": "embedded_cloud_simulator"},
                        ),
                        device=dev,
                    )

                    # Periodically keep event table bounded inside free-tier storage limits
                    if seq % 50 == 0:
                        cnt = (await session.execute(select(func.count(Event.id)))).scalar_one()
                        if cnt > settings.public_demo_max_events:
                            excess = int(cnt - settings.public_demo_max_events)
                            await session.execute(
                                text(
                                    """
                                    DELETE FROM events WHERE id IN (
                                        SELECT e.id FROM events e
                                        WHERE e.processing_status = 'processed'
                                          AND NOT EXISTS (
                                              SELECT 1 FROM incident_events ie
                                              WHERE ie.event_row_id = e.id
                                          )
                                          AND NOT EXISTS (
                                              SELECT 1 FROM event_jobs j
                                              WHERE j.event_row_id = e.id
                                                AND j.status IN ('pending', 'processing', 'retry_scheduled')
                                          )
                                        ORDER BY e.received_at ASC
                                        LIMIT :lim
                                    )
                                    """
                                ),
                                {"lim": min(excess, 500)},
                            )
                await session.commit()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Embedded simulator tick failed", extra={"extra_fields": {"error": str(exc)}})

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except TimeoutError:
            pass
