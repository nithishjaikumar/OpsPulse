"""Device registration, API key rotation, and enrichment helpers."""

from __future__ import annotations

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import generate_device_api_key
from app.models.entities import Device, DeviceConnectionHistory, Incident, utcnow
from app.schemas.device import DeviceCreate, DeviceOut, DeviceUpdate

SEVERITY_RANK = {"info": 1, "warning": 2, "critical": 3}


async def register_device(
    session: AsyncSession,
    data: DeviceCreate,
    *,
    workspace_id: str = "default",
) -> tuple[Device, str]:
    raw_key, key_prefix, key_hash = generate_device_api_key()
    now = utcnow()
    device = Device(
        workspace_id=workspace_id,
        device_id=data.device_id,
        name=data.name,
        device_type=data.device_type,
        location=data.location,
        api_key_hash=key_hash,
        api_key_prefix=key_prefix,
        connection_status="unknown",
        is_enabled=data.is_enabled,
        registered_at=now,
        latest_telemetry={},
        metadata_json=data.metadata_json,
        last_status_change_at=now,
    )
    session.add(device)
    await session.flush()
    session.add(
        DeviceConnectionHistory(
            workspace_id=workspace_id,
            device_id=device.device_id,
            previous_status="none",
            new_status="unknown",
            reason="Device registered",
            changed_at=now,
        )
    )
    return device, raw_key


async def rotate_device_key(session: AsyncSession, device: Device) -> str:
    raw_key, key_prefix, key_hash = generate_device_api_key()
    device.api_key_hash = key_hash
    device.api_key_prefix = key_prefix
    await session.flush()
    return raw_key


async def update_device(session: AsyncSession, device: Device, data: DeviceUpdate) -> Device:
    if data.name is not None:
        device.name = data.name
    if data.device_type is not None:
        device.device_type = data.device_type
    if data.location is not None:
        device.location = data.location
    if data.is_enabled is not None:
        device.is_enabled = data.is_enabled
    if data.metadata_json is not None:
        device.metadata_json = data.metadata_json
    await session.flush()
    return device


async def enrich_devices_with_incidents(
    session: AsyncSession,
    devices: list[Device],
    *,
    workspace_id: str | None = None,
) -> list[DeviceOut]:
    if not devices:
        return []
    ws = workspace_id or devices[0].workspace_id
    device_ids = [d.device_id for d in devices]
    sev_expr = case(
        (Incident.severity == "critical", 3),
        (Incident.severity == "warning", 2),
        else_=1,
    )
    stmt = (
        select(
            Incident.device_id,
            func.count(Incident.id).label("cnt"),
            func.max(sev_expr).label("max_sev"),
        )
        .where(
            Incident.workspace_id == ws,
            Incident.device_id.in_(device_ids),
            Incident.status.in_(["open", "acknowledged"]),
            Incident.is_historical.is_(False),
        )
        .group_by(Incident.device_id)
    )
    res = await session.execute(stmt)
    rank_to_sev = {1: "info", 2: "warning", 3: "critical"}
    stats = {
        row.device_id: (int(row.cnt), rank_to_sev.get(row.max_sev))
        for row in res.all()
    }
    output: list[DeviceOut] = []
    for d in devices:
        cnt, max_sev = stats.get(d.device_id, (0, None))
        out = DeviceOut.model_validate(d)
        out.active_incident_count = cnt
        out.highest_active_severity = max_sev
        output.append(out)
    return output
