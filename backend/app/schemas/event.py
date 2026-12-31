"""Event ingestion & query schemas with meaningful payload validation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.config import get_settings

KNOWN_EVENT_TYPES = {"temperature", "heartbeat", "battery", "hardware_error", "telemetry", "custom"}


def validate_known_payload(event_type: str, payload: dict[str, Any]) -> None:
    """Validate known telemetry event types for meaningful field types and sensible ranges."""
    if event_type == "temperature":
        if "temperature_c" not in payload:
            raise ValueError("temperature events require numeric 'temperature_c' in payload")
        val = payload["temperature_c"]
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise ValueError("'temperature_c' must be a number")
        if not (-200.0 <= float(val) <= 500.0):
            raise ValueError("'temperature_c' must be between -200 and 500 Celsius")
        if "humidity_pct" in payload:
            hum = payload["humidity_pct"]
            if isinstance(hum, bool) or not isinstance(hum, (int, float)) or not (0 <= float(hum) <= 100):
                raise ValueError("'humidity_pct' must be a number between 0 and 100")

    elif event_type == "battery":
        if "battery_pct" not in payload:
            raise ValueError("battery events require numeric 'battery_pct' in payload")
        val = payload["battery_pct"]
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise ValueError("'battery_pct' must be a number")
        if not (0.0 <= float(val) <= 100.0):
            raise ValueError("'battery_pct' must be between 0 and 100")
        if "voltage_v" in payload:
            v = payload["voltage_v"]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not (0 <= float(v) <= 100):
                raise ValueError("'voltage_v' must be a number between 0 and 100")

    elif event_type == "heartbeat":
        if "uptime_s" in payload:
            up = payload["uptime_s"]
            if isinstance(up, bool) or not isinstance(up, (int, float)) or float(up) < 0:
                raise ValueError("'uptime_s' must be a non-negative number")

    elif event_type == "hardware_error":
        if "error_code" not in payload or not isinstance(payload["error_code"], str) or not payload["error_code"].strip():
            raise ValueError("hardware_error events require non-empty string 'error_code'")
        if "message" in payload and not isinstance(payload["message"], str):
            raise ValueError("'message' must be a string")


class EventIn(BaseModel):
    event_id: str = Field(..., min_length=4, max_length=128)
    device_id: str = Field(..., min_length=2, max_length=80)
    event_type: str = Field(..., min_length=2, max_length=64, pattern="^[a-z][a-z0-9_]*$")
    occurred_at: datetime
    schema_version: str = Field(default="1.0", max_length=16)
    payload: dict[str, Any] = Field(default_factory=dict)
    device_seq: int | None = Field(default=None, ge=0)
    is_buffered_replay: bool = False
    simulation_meta: dict[str, Any] | None = None

    @field_validator("occurred_at")
    @classmethod
    def ensure_timezone_and_range(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            v = v.replace(tzinfo=UTC)
        else:
            v = v.astimezone(UTC)
        settings = get_settings()
        now = datetime.now(UTC)
        if v > now + timedelta(seconds=settings.future_timestamp_skew_seconds):
            raise ValueError(
                f"occurred_at is too far in the future (max skew {settings.future_timestamp_skew_seconds}s)"
            )
        if v < now - timedelta(days=365):
            raise ValueError("occurred_at cannot be older than 365 days")
        return v

    @model_validator(mode="after")
    def validate_payload_by_type(self) -> EventIn:
        # Unknown event types are accepted with generic JSON object payload (documented in docs/protocol.md)
        if len(str(self.payload)) > 16384:
            raise ValueError("Event payload exceeds 16 KB limit")
        validate_known_payload(self.event_type, self.payload)
        return self


class EventIngestResult(BaseModel):
    event_id: str
    device_id: str
    status: str  # accepted | duplicate | conflict | rejected
    row_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    received_at: datetime | None = None
    is_delayed: bool = False
    correlation_id: str | None = None
    error: str | None = None
    error_code: str | None = None


class BatchEventIn(BaseModel):
    events: list[dict[str, Any]] = Field(..., min_length=1)


class BatchIngestResponse(BaseModel):
    total: int
    accepted: int
    duplicates: int
    conflicts: int
    rejected: int
    results: list[EventIngestResult]


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event_id: str
    device_id: str
    event_type: str
    occurred_at: datetime
    received_at: datetime
    processed_at: datetime | None = None
    schema_version: str
    payload: dict[str, Any]
    device_seq: int | None = None
    is_delayed: bool
    is_buffered_replay: bool
    simulation_meta: dict[str, Any] | None = None
    correlation_id: str
    processing_status: str


class JourneyStage(BaseModel):
    stage: str
    status: str  # completed | skipped | pending | failed | not_recorded
    timestamp: datetime | None = None
    duration_ms: float | None = None
    detail: str


class RuleEvaluationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    rule_id: uuid.UUID
    rule_version: int
    rule_name: str | None = None
    event_row_id: uuid.UUID | None = None
    device_id: str
    event_id: str | None = None
    correlation_id: str
    field_name: str | None = None
    actual_value: Any | None = None
    expected_condition: str
    matched: bool
    is_historical: bool
    reason: str
    action_taken: str
    incident_id: uuid.UUID | None = None
    evaluated_at: datetime


class EventJourneyOut(BaseModel):
    event: EventOut
    job_status: str | None = None
    job_attempts: int | None = None
    job_worker_id: str | None = None
    job_last_error: str | None = None
    stages: list[JourneyStage]
    evaluations: list[RuleEvaluationOut]
    linked_incident_ids: list[uuid.UUID]
