"""Idempotent, reproducible seed script for OpsPulse.

Creates:
- Demo operator account (credentials from .env)
- 10 realistic fleet devices across 4 locations (saves generated API keys to .local/sim_devices.json)
- Default rules covering all 3 mandatory categories (threshold, inactivity, event_type)
- Sample persisted historical events processed through the real ingestion pipeline
"""

from __future__ import annotations

import asyncio
import json
import sys
import uuid
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import get_settings
from app.core.database import dispose_engine, get_session_factory
from app.core.security import hash_password
from app.models.entities import Device, Operator, Rule, utcnow
from app.schemas.device import DeviceCreate
from app.schemas.event import EventIn
from app.services.device_service import register_device, rotate_device_key
from app.services.event_ingestion import ingest_single_event
from sqlalchemy import select

GATEWAY_BY_LOCATION = {
    "Bengaluru DC1": "gw-blr-core",
    "Mumbai Hub": "gw-mum-edge",
    "Delhi North": "gw-del-north",
    "Hyderabad East": "gw-hyd-east",
}

SEED_DEVICES = [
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

SEED_RULES = [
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


async def seed() -> None:
    settings = get_settings()
    factory = get_session_factory()
    creds_path = ROOT / ".local" / "sim_devices.json"
    creds_path.parent.mkdir(parents=True, exist_ok=True)
    existing_creds = {}
    if creds_path.exists():
        try:
            for item in json.loads(creds_path.read_text(encoding="utf-8")).get("devices", []):
                existing_creds[item["device_id"]] = item["api_key"]
        except (OSError, ValueError) as exc:
            print(f"[seed] Warning: could not read existing simulator creds: {exc}")

    async with factory() as session:
        # 1. Demo operator (NEVER seed known local password when SEED_KNOWN_LOCAL_ADMIN=false in public env)
        if settings.seed_known_local_admin:
            op = (
                await session.execute(select(Operator).where(Operator.email == settings.demo_operator_email))
            ).scalar_one_or_none()
            if op is None:
                op = Operator(
                    id=uuid.uuid4(),
                    email=settings.demo_operator_email,
                    username=settings.demo_operator_username,
                    full_name=settings.demo_operator_full_name,
                    password_hash=hash_password(settings.demo_operator_password),
                    role="admin",
                    is_active=True,
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
                session.add(op)
                print(f"[seed] Created demo operator: {settings.demo_operator_email} / {settings.demo_operator_username}")
            else:
                print(f"[seed] Demo operator already exists: {op.email}")
        else:
            print("[seed] Skipping known local admin account (SEED_KNOWN_LOCAL_ADMIN=false).")

        # 2. Fleet devices
        exported_devices = []
        created_count = 0
        for dev_id, name, dev_type, location in SEED_DEVICES:
            dev = (
                await session.execute(
                    select(Device).where(
                        Device.workspace_id == "default", Device.device_id == dev_id
                    )
                )
            ).scalar_one_or_none()
            if dev is None:
                dev, raw_key = await register_device(
                    session,
                    DeviceCreate(
                        device_id=dev_id,
                        name=name,
                        device_type=dev_type,
                        location=location,
                        metadata_json={"seeded": True, "firmware": "2.4.1"},
                    ),
                    workspace_id="default",
                )
                dev.gateway_id = GATEWAY_BY_LOCATION.get(location)
                created_count += 1
            elif dev_id in existing_creds:
                if not dev.gateway_id:
                    dev.gateway_id = GATEWAY_BY_LOCATION.get(location)
                raw_key = existing_creds[dev_id]
            else:
                raw_key = await rotate_device_key(session, dev)
            exported_devices.append(
                {
                    "device_id": dev.device_id,
                    "name": dev.name,
                    "location": dev.location,
                    "device_type": dev.device_type,
                    "api_key": raw_key,
                }
            )
        creds_path.write_text(json.dumps({"devices": exported_devices}, indent=2), encoding="utf-8")
        print(f"[seed] Devices ready: {len(exported_devices)} total ({created_count} newly created). Keys -> {creds_path}")

        # 3. Default rules
        rule_created = 0
        for rdata in SEED_RULES:
            exists = (
                await session.execute(
                    select(Rule).where(Rule.workspace_id == "default", Rule.name == rdata["name"])
                )
            ).scalar_one_or_none()
            if exists is None:
                now = utcnow()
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
                rule_created += 1
        print(f"[seed] Rules ready: {len(SEED_RULES)} defaults ({rule_created} newly created).")

        await session.commit()

        # 4. Seed initial baseline events only once so repeated runs stay completely clean & silent
        existing_seed_evt = (
            await session.execute(
                select(Device.device_id).where(Device.workspace_id == "default").limit(1)
            )
        ).scalar_one_or_none()
        from app.models.entities import Event

        has_seed_events = (
            await session.execute(
                select(Event.id)
                .where(Event.workspace_id == "default", Event.event_id.like("seed-%"))
                .limit(1)
            )
        ).scalar_one_or_none()
        seeded_events = 0
        if has_seed_events is None and existing_seed_evt is not None:
            now = utcnow()
            for idx, (dev_id, *_rest) in enumerate(SEED_DEVICES[:8]):
                dev = (
                    await session.execute(
                        select(Device).where(
                            Device.workspace_id == "default", Device.device_id == dev_id
                        )
                    )
                ).scalar_one()
                for step in range(3):
                    ts = now - timedelta(seconds=(3 - step) * 15)
                    temp = 44.0 + idx * 3.1 + step * 1.4
                    if dev_id == "dev-blr-01" and step == 2:
                        temp = 86.4  # one real critical incident trigger
                    res = await ingest_single_event(
                        session,
                        EventIn(
                            event_id=f"seed-{dev_id}-t-{step}",
                            device_id=dev_id,
                            event_type="temperature",
                            occurred_at=ts,
                            payload={"temperature_c": round(temp, 1), "humidity_pct": 48.0 + step},
                            device_seq=step + 1,
                            simulation_meta={"seed": True},
                        ),
                        device=dev,
                        publish_notify=False,
                    )
                    if res.status == "accepted":
                        seeded_events += 1
            await session.commit()
            print(f"[seed] Seeded {seeded_events} baseline events via real ingestion pipeline.")
        else:
            print("[seed] Baseline seed events already present; skipping.")

    await dispose_engine()


if __name__ == "__main__":
    asyncio.run(seed())
