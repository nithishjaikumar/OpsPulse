"""Device management endpoints."""

from __future__ import annotations

import math

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_operator, require_write_role
from app.core.database import get_db
from app.models.entities import Device, DeviceConnectionHistory, Event, Incident, Operator
from app.schemas.common import PaginatedResponse
from app.schemas.device import (
    DeviceConnectionHistoryOut,
    DeviceCreate,
    DeviceOut,
    DeviceRegisterResponse,
    DeviceUpdate,
)
from app.schemas.domain import IncidentOut
from app.schemas.event import EventOut
from app.services.audit_service import record_activity
from app.services.device_service import (
    enrich_devices_with_incidents,
    register_device,
    rotate_device_key,
    update_device,
)

router = APIRouter(prefix="/devices", tags=["devices"])


@router.get("", response_model=PaginatedResponse[DeviceOut])
async def list_devices(
    search: str | None = Query(default=None),
    location: str | None = Query(default=None),
    device_type: str | None = Query(default=None),
    connection_status: str | None = Query(default=None),
    sort_by: str = Query(default="device_id", pattern="^(device_id|name|location|connection_status|last_contact_at|registered_at)$"),
    sort_dir: str = Query(default="asc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[DeviceOut]:
    filters = [Device.workspace_id == operator.workspace_id]
    if search:
        pattern = f"%{search.strip()}%"
        filters.append(or_(Device.device_id.ilike(pattern), Device.name.ilike(pattern), Device.location.ilike(pattern)))
    if location:
        filters.append(Device.location == location)
    if device_type:
        filters.append(Device.device_type == device_type)
    if connection_status:
        filters.append(Device.connection_status == connection_status)

    total = (await db.execute(select(func.count(Device.id)).where(*filters))).scalar_one()
    col = getattr(Device, sort_by)
    order_expr = asc(col) if sort_dir == "asc" else desc(col)

    rows = list(
        (
            await db.execute(
                select(Device)
                .where(*filters)
                .order_by(order_expr)
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    items = await enrich_devices_with_incidents(db, rows)
    return PaginatedResponse(
        items=items,
        total=int(total),
        page=page,
        page_size=page_size,
        total_pages=max(1, math.ceil(int(total) / page_size)),
    )


@router.get("/facets")
async def device_facets(
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> dict:
    locs = [
        r[0]
        for r in (
            await db.execute(
                select(Device.location)
                .where(Device.workspace_id == operator.workspace_id)
                .distinct()
                .order_by(Device.location)
            )
        ).all()
    ]
    types = [
        r[0]
        for r in (
            await db.execute(
                select(Device.device_type)
                .where(Device.workspace_id == operator.workspace_id)
                .distinct()
                .order_by(Device.device_type)
            )
        ).all()
    ]
    return {"locations": locs, "device_types": types}


@router.post("", response_model=DeviceRegisterResponse, status_code=status.HTTP_201_CREATED)
async def create_device(
    payload: DeviceCreate,
    operator: Operator = Depends(require_write_role),
    db: AsyncSession = Depends(get_db),
) -> DeviceRegisterResponse:
    ws = operator.workspace_id
    if operator.role == "admin_demo":
        from app.core.config import get_settings

        cnt = (
            await db.execute(select(func.count(Device.id)).where(Device.workspace_id == ws))
        ).scalar_one()
        if cnt >= get_settings().admin_demo_max_devices_per_workspace:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Evaluation workspace device limit reached. Reset workspace or remove unused devices.",
            )
    existing = (
        await db.execute(
            select(Device).where(Device.workspace_id == ws, Device.device_id == payload.device_id)
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Device '{payload.device_id}' is already registered.",
        )
    device, raw_key = await register_device(db, payload, workspace_id=ws)
    await record_activity(
        db,
        workspace_id=ws,
        actor_type="operator",
        actor_id=str(operator.id),
        actor_name=operator.full_name,
        action="device.registered",
        resource_type="device",
        resource_id=device.device_id,
        details={"location": device.location, "device_type": device.device_type},
    )
    await db.commit()
    enriched = (await enrich_devices_with_incidents(db, [device], workspace_id=ws))[0]
    return DeviceRegisterResponse(device=enriched, api_key=raw_key)


@router.get("/{device_id}", response_model=DeviceOut)
async def get_device(
    device_id: str,
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> DeviceOut:
    ws = operator.workspace_id
    device = (
        await db.execute(
            select(Device).where(Device.workspace_id == ws, Device.device_id == device_id)
        )
    ).scalar_one_or_none()
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    return (await enrich_devices_with_incidents(db, [device], workspace_id=ws))[0]


@router.patch("/{device_id}", response_model=DeviceOut)
async def patch_device(
    device_id: str,
    payload: DeviceUpdate,
    operator: Operator = Depends(require_write_role),
    db: AsyncSession = Depends(get_db),
) -> DeviceOut:
    ws = operator.workspace_id
    device = (
        await db.execute(
            select(Device).where(Device.workspace_id == ws, Device.device_id == device_id)
        )
    ).scalar_one_or_none()
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    await update_device(db, device, payload)
    await record_activity(
        db,
        workspace_id=ws,
        actor_type="operator",
        actor_id=str(operator.id),
        actor_name=operator.full_name,
        action="device.updated",
        resource_type="device",
        resource_id=device.device_id,
        details=payload.model_dump(exclude_none=True),
    )
    await db.commit()
    return (await enrich_devices_with_incidents(db, [device], workspace_id=ws))[0]


@router.post("/{device_id}/rotate-key", response_model=DeviceRegisterResponse)
async def rotate_key(
    device_id: str,
    operator: Operator = Depends(require_write_role),
    db: AsyncSession = Depends(get_db),
) -> DeviceRegisterResponse:
    ws = operator.workspace_id
    device = (
        await db.execute(
            select(Device).where(Device.workspace_id == ws, Device.device_id == device_id)
        )
    ).scalar_one_or_none()
    if device is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    raw_key = await rotate_device_key(db, device)
    await record_activity(
        db,
        workspace_id=ws,
        actor_type="operator",
        actor_id=str(operator.id),
        actor_name=operator.full_name,
        action="device.key_rotated",
        resource_type="device",
        resource_id=device.device_id,
    )
    await db.commit()
    enriched = (await enrich_devices_with_incidents(db, [device], workspace_id=ws))[0]
    return DeviceRegisterResponse(device=enriched, api_key=raw_key)


@router.get("/{device_id}/history", response_model=list[DeviceConnectionHistoryOut])
async def get_connection_history(
    device_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> list[DeviceConnectionHistoryOut]:
    rows = (
        await db.execute(
            select(DeviceConnectionHistory)
            .where(
                DeviceConnectionHistory.workspace_id == operator.workspace_id,
                DeviceConnectionHistory.device_id == device_id,
            )
            .order_by(desc(DeviceConnectionHistory.changed_at))
            .limit(limit)
        )
    ).scalars().all()
    return [DeviceConnectionHistoryOut.model_validate(r) for r in rows]


@router.get("/{device_id}/telemetry")
async def get_device_telemetry(
    device_id: str,
    limit: int = Query(default=60, ge=1, le=300),
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> dict:
    ws = operator.workspace_id
    events = list(
        (
            await db.execute(
                select(Event)
                .where(
                    Event.workspace_id == ws,
                    Event.device_id == device_id,
                    Event.event_type.in_(["temperature", "battery", "telemetry"]),
                )
                .order_by(desc(Event.occurred_at))
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    events.reverse()
    temp_series = []
    battery_series = []
    for ev in events:
        if "temperature_c" in (ev.payload or {}):
            temp_series.append(
                {
                    "ts": ev.occurred_at.isoformat(),
                    "temperature_c": ev.payload["temperature_c"],
                    "humidity_pct": ev.payload.get("humidity_pct"),
                    "is_delayed": ev.is_delayed,
                }
            )
        if "battery_pct" in (ev.payload or {}):
            battery_series.append(
                {
                    "ts": ev.occurred_at.isoformat(),
                    "battery_pct": ev.payload["battery_pct"],
                    "voltage_v": ev.payload.get("voltage_v"),
                    "is_delayed": ev.is_delayed,
                }
            )
    incidents = list(
        (
            await db.execute(
                select(Incident)
                .where(Incident.workspace_id == ws, Incident.device_id == device_id)
                .order_by(desc(Incident.last_occurred_at))
                .limit(20)
            )
        )
        .scalars()
        .all()
    )
    return {
        "temperature_series": temp_series,
        "battery_series": battery_series,
        "recent_events": [EventOut.model_validate(e) for e in reversed(events[-20:])],
        "incidents": [IncidentOut.model_validate(i) for i in incidents],
    }
