"""Device schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DeviceCreate(BaseModel):
    device_id: str = Field(..., min_length=2, max_length=80, pattern="^[a-zA-Z0-9][a-zA-Z0-9._-]*$")
    name: str = Field(..., min_length=2, max_length=120)
    device_type: str = Field(default="thermal_sensor", min_length=2, max_length=64)
    location: str = Field(..., min_length=2, max_length=120)
    is_enabled: bool = True
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class DeviceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    device_type: str | None = Field(default=None, min_length=2, max_length=64)
    location: str | None = Field(default=None, min_length=2, max_length=120)
    is_enabled: bool | None = None
    metadata_json: dict[str, Any] | None = None


class DeviceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    device_id: str
    name: str
    device_type: str
    location: str
    api_key_prefix: str
    connection_status: str
    is_enabled: bool
    registered_at: datetime
    last_contact_at: datetime | None = None
    last_heartbeat_at: datetime | None = None
    last_event_occurred_at: datetime | None = None
    last_event_seq: int | None = None
    last_event_id: str | None = None
    latest_telemetry: dict[str, Any] = Field(default_factory=dict)
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    last_status_change_at: datetime
    active_incident_count: int = 0
    highest_active_severity: str | None = None


class DeviceRegisterResponse(BaseModel):
    device: DeviceOut
    api_key: str = Field(..., description="Shown only once upon registration or key rotation.")


class DeviceConnectionHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    device_id: str
    previous_status: str
    new_status: str
    reason: str
    changed_at: datetime
