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
from datetime import timedelta

from sqlalchemy import func, select, text

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.logging import get_logger
from app.models.entities import Device, Event, Rule, utcnow
from app.schemas.device import DeviceCreate
from app.schemas.event import EventIn
from app.services.device_service import register_device
from app.services.event_ingestion import ingest_single_event

logger = get_logger(__name__)

_CLOUD_GATEWAYS = {
    "Bengaluru DC1": "gw-blr-core",
    "Mumbai Hub": "gw-mum-edge",
    "Delhi North": "gw-del-north",
    "Hyderabad East": "gw-hyd-east",
}

_CLOUD_SEED_DEVICES = [
    ("dev-blr-01", "Server Rack A1 Thermal", "thermal_sensor", "Bengaluru DC1"),
    ("dev-blr-02", "Core Switch UPS Monitor", "power_unit", "Bengaluru DC1"),
    ("dev-blr-03", "Cold Aisle Sensor B4", "thermal_sensor", "Bengaluru DC1"),
    ("dev-mum-01", "Edge Gateway West-01", "edge_gateway", "Mumbai Hub"),
    ("dev-mum-02", "HVAC Chiller Unit 02", "hvac_controller", "Mumbai Hub"),
    ("dev-mum-03", "Battery Bank Rack 09", "power_unit", "Mumbai Hub"),
    ("dev-del-01", "Rooftop Relay Node 01", "edge_gateway", "Delhi North"),
    ("dev-del-02", "Distribution Panel Sensor", "thermal_sensor", "Delhi North"),
    ("dev-hyd-01", "Telemetry Concentrator H1", "edge_gateway", "Hyderabad East"),
    ("dev-hyd-02", "Generator Controller G2", "power_unit", "Hyderabad East"),
]

_CLOUD_SEED_RULES = [
    {
        "name": "High Temperature Critical",
        "description": "Triggers a critical incident whenever a device reports temperature_c > 80°C.",
        "category": "threshold",
        "event_type": "temperature",
        "field_path": "temperature_c",
        "operator": "gt",
        "threshold_value": 80.0,
        "severity": "critical",
    },
    {
        "name": "Elevated Temperature Warning",
        "description": "Triggers a warning incident when temperature_c >= 70°C.",
        "category": "threshold",
        "event_type": "temperature",
        "field_path": "temperature_c",
        "operator": "gte",
        "threshold_value": 70.0,
        "severity": "warning",
    },
    {
        "name": "Low Battery Warning",
        "description": "Alerts when battery level drops below 20%.",
        "category": "threshold",
        "event_type": "battery",
        "field_path": "battery_pct",
        "operator": "lt",
        "threshold_value": 20.0,
        "severity": "warning",
    },
    {
        "name": "Device Inactivity (60s)",
        "description": "Marks a device offline and raises an incident after 60 seconds without contact.",
        "category": "inactivity",
        "inactivity_seconds": 60,
        "severity": "warning",
    },
    {
        "name": "Hardware Error Event",
        "description": "Raises a critical incident whenever a device emits a hardware_error event.",
        "category": "event_type",
        "event_type": "hardware_error",
        "severity": "critical",
    },
]


async def _ensure_cloud_demo_fleet() -> None:
    """Idempotently seed baseline devices, rules, and initial readings on an empty cloud DB.

    Never creates operator/admin credentials (SEED_KNOWN_LOCAL_ADMIN remains strictly respected).
    """
    async with get_session_factory()() as session:
        existing_dev_count = (
            await session.execute(
                select(func.count(Device.device_id)).where(Device.workspace_id == "default")
            )
        ).scalar_one()
        if existing_dev_count == 0:
            for dev_id, name, dev_type, location in _CLOUD_SEED_DEVICES:
                dev, _raw_key = await register_device(
                    session,
                    DeviceCreate(
                        device_id=dev_id,
                        name=name,
                        device_type=dev_type,
                        location=location,
                        metadata_json={"seeded": True, "source": "cloud_bootstrap", "firmware": "2.4.1"},
                    ),
                    workspace_id="default",
                )
                dev.gateway_id = _CLOUD_GATEWAYS.get(location)
            logger.info("Seeded cloud demo fleet devices", extra={"extra_fields": {"count": len(_CLOUD_SEED_DEVICES)}})

        existing_rule_count = (
            await session.execute(select(func.count(Rule.id)).where(Rule.workspace_id == "default"))
        ).scalar_one()
        if existing_rule_count == 0:
            now = utcnow()
            for rdata in _CLOUD_SEED_RULES:
                session.add(
                    Rule(
                        id=uuid.uuid4(),
                        workspace_id="default",
                        name=rdata["name"],
                        description=rdata["description"],
                        category=rdata["category"],
                        version=1,
                        event_type=rdata.get("event_type"),
                        field_path=rdata.get("field_path"),
                        operator=rdata.get("operator"),
                        threshold_value=rdata.get("threshold_value"),
                        inactivity_seconds=rdata.get("inactivity_seconds"),
                        severity=rdata["severity"],
                        is_enabled=True,
                        notify_on_trigger=True,
                        notify_operator_ids=[],
                        created_at=now,
                        updated_at=now,
                    )
                )
            logger.info("Seeded cloud demo rules", extra={"extra_fields": {"count": len(_CLOUD_SEED_RULES)}})

        await session.commit()

    # Ingest one realistic initial wave only if default workspace events table is completely empty
    async with get_session_factory()() as session:
        event_count = (
            await session.execute(select(func.count(Event.id)).where(Event.workspace_id == "default"))
        ).scalar_one()
        if event_count == 0:
            devices = list(
                (
                    await session.execute(
                        select(Device)
                        .where(
                            Device.workspace_id == "default",
                            Device.is_enabled.is_(True),
                            ~Device.device_id.like("chaos-%"),
                        )
                        .order_by(Device.device_id)
                    )
                )
                .scalars()
                .all()
            )
            now = utcnow()
            for idx, dev in enumerate(devices[:8]):
                for step in range(2):
                    ts = now - timedelta(seconds=(2 - step) * 15)
                    temp = 45.0 + idx * 2.8 + step * 1.4
                    if dev.device_id == "dev-blr-01" and step == 1:
                        temp = 86.4
                    await ingest_single_event(
                        session,
                        EventIn(
                            event_id=f"cloud-seed-{dev.device_id}-t-{step}",
                            device_id=dev.device_id,
                            event_type="temperature",
                            occurred_at=ts,
                            payload={"temperature_c": round(temp, 1), "humidity_pct": round(46.0 + step * 2.0, 1)},
                            device_seq=step + 1,
                            simulation_meta={"source": "cloud_bootstrap"},
                        ),
                        device=dev,
                    )
            await session.commit()
            logger.info("Seeded initial cloud demo readings", extra={"extra_fields": {"devices": min(len(devices), 8)}})


async def run_embedded_simulator_loop(stop_event: asyncio.Event) -> None:
    settings = get_settings()
    rng = random.Random(2027)
    seq = 0
    interval = max(3.0, settings.embedded_simulator_interval_seconds)
    logger.info(
        "Embedded simulator active",
        extra={"extra_fields": {"interval_s": interval, "max_events": settings.public_demo_max_events}},
    )

    try:
        await _ensure_cloud_demo_fleet()
    except Exception as exc:
        logger.warning("Cloud demo fleet bootstrap failed; will retry on ticks", extra={"extra_fields": {"error": str(exc)}})

    while not stop_event.is_set():
        try:
            async with get_session_factory()() as session:
                devices = list(
                    (
                        await session.execute(
                            select(Device)
                            .where(
                                Device.workspace_id == "default",
                                Device.is_enabled.is_(True),
                                ~Device.device_id.like("chaos-%"),
                            )
                            .order_by(Device.device_id)
                        )
                    )
                    .scalars()
                    .all()
                )
                if not devices:
                    await _ensure_cloud_demo_fleet()
                    devices = list(
                        (
                            await session.execute(
                                select(Device)
                                .where(
                                    Device.workspace_id == "default",
                                    Device.is_enabled.is_(True),
                                    ~Device.device_id.like("chaos-%"),
                                )
                                .order_by(Device.device_id)
                            )
                        )
                        .scalars()
                        .all()
                    )
                if devices:
                    # Emit 2 devices per tick so all 10 fleet devices report within 50s (< 60s inactivity threshold)
                    batch_count = 2 if len(devices) > 5 else 1
                    for _ in range(batch_count):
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

                        # Periodically keep default workspace events bounded inside free-tier storage limits
                        if seq % 50 == 0:
                            cnt = (
                                await session.execute(
                                    select(func.count(Event.id)).where(Event.workspace_id == "default")
                                )
                            ).scalar_one()
                            if cnt > settings.public_demo_max_events:
                                excess = int(cnt - settings.public_demo_max_events)
                                await session.execute(
                                    text(
                                        """
                                        DELETE FROM events WHERE id IN (
                                            SELECT e.id FROM events e
                                            WHERE e.workspace_id = 'default'
                                              AND e.processing_status = 'processed'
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
