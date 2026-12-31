"""Rule, incident, notification, system, and simulation schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


# --- Rules ---
class RuleBase(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    description: str = Field(default="", max_length=1000)
    category: str = Field(..., pattern="^(threshold|inactivity|event_type)$")
    event_type: str | None = Field(default=None, max_length=64)
    field_path: str | None = Field(default=None, max_length=120)
    operator: str | None = Field(default=None, pattern="^(gt|gte|lt|lte|eq|ne)$")
    threshold_value: float | None = None
    inactivity_seconds: int | None = Field(default=None, ge=5, le=86400)
    severity: str = Field(default="warning", pattern="^(info|warning|critical)$")
    device_scope: str | None = Field(default=None, max_length=80)
    location_scope: str | None = Field(default=None, max_length=120)
    is_enabled: bool = True
    notify_on_trigger: bool = True
    notify_operator_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_by_category(self) -> RuleBase:
        if self.category == "threshold":
            if not self.event_type or not self.field_path or not self.operator or self.threshold_value is None:
                raise ValueError(
                    "threshold rules require event_type, field_path, operator, and threshold_value"
                )
        elif self.category == "inactivity":
            if self.inactivity_seconds is None:
                raise ValueError("inactivity rules require inactivity_seconds >= 5")
        elif self.category == "event_type":
            if not self.event_type:
                raise ValueError("event_type rules require event_type")
        return self


class RuleCreate(RuleBase):
    pass


class RuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    event_type: str | None = Field(default=None, max_length=64)
    field_path: str | None = Field(default=None, max_length=120)
    operator: str | None = Field(default=None, pattern="^(gt|gte|lt|lte|eq|ne)$")
    threshold_value: float | None = None
    inactivity_seconds: int | None = Field(default=None, ge=5, le=86400)
    severity: str | None = Field(default=None, pattern="^(info|warning|critical)$")
    device_scope: str | None = Field(default=None, max_length=80)
    location_scope: str | None = Field(default=None, max_length=120)
    is_enabled: bool | None = None
    notify_on_trigger: bool | None = None
    notify_operator_ids: list[str] | None = None


class RuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str
    category: str
    version: int
    event_type: str | None = None
    field_path: str | None = None
    operator: str | None = None
    threshold_value: float | None = None
    inactivity_seconds: int | None = None
    severity: str
    device_scope: str | None = None
    location_scope: str | None = None
    is_enabled: bool
    notify_on_trigger: bool
    notify_operator_ids: list[str]
    created_at: datetime
    updated_at: datetime


class RuleDryRunRequest(BaseModel):
    rule_id: uuid.UUID | None = None
    rule: RuleBase | None = None
    device_id: str = "dev-sandbox-01"
    location: str = "blr-hq"
    event_type: str = "temperature"
    payload: dict[str, Any] = Field(default_factory=lambda: {"temperature_c": 85.4})
    seconds_since_last_contact: float | None = None
    is_delayed: bool = False


class RuleDryRunResult(BaseModel):
    matched: bool
    in_scope: bool
    field_name: str | None = None
    actual_value: Any | None = None
    expected_condition: str
    reason: str
    expected_action: str
    severity: str
    is_historical: bool = False
    validation_errors: list[str] = Field(default_factory=list)


# --- Incidents ---
class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    device_id: str
    device_name: str | None = None
    device_location: str | None = None
    rule_id: uuid.UUID
    rule_name: str | None = None
    rule_version: int
    rule_snapshot: dict[str, Any]
    title: str
    description: str
    severity: str
    status: str
    is_historical: bool
    first_occurred_at: datetime
    last_occurred_at: datetime
    created_at: datetime
    acknowledged_at: datetime | None = None
    resolved_at: datetime | None = None
    acknowledged_by_id: uuid.UUID | None = None
    acknowledged_by_name: str | None = None
    resolved_by_id: uuid.UUID | None = None
    resolved_by_name: str | None = None
    occurrence_count: int
    resolution_notes: str | None = None
    last_event_id: str | None = None


class IncidentActionRequest(BaseModel):
    notes: str | None = Field(default=None, max_length=2000)


class ActivityLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_type: str
    actor_id: str | None = None
    actor_name: str
    action: str
    resource_type: str
    resource_id: str | None = None
    details: dict[str, Any]
    correlation_id: str | None = None
    created_at: datetime


# --- Notifications ---
class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    outbox_id: uuid.UUID | None = None
    incident_id: uuid.UUID | None = None
    recipient_operator_id: uuid.UUID
    title: str
    message: str
    severity: str
    delivery_status: str
    is_read: bool
    read_at: datetime | None = None
    created_at: datetime


class NotificationOutboxOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID | None = None
    recipient_operator_id: uuid.UUID | None = None
    destination: str
    channel: str
    title: str
    message: str
    severity: str
    status: str
    attempt_count: int
    max_attempts: int
    next_retry_at: datetime
    last_error: str | None = None
    created_at: datetime
    delivered_at: datetime | None = None


# --- System ---
class EventJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event_row_id: uuid.UUID
    device_id: str
    event_id: str
    status: str
    attempt_count: int
    max_attempts: int
    created_at: datetime
    next_retry_at: datetime
    processing_started_at: datetime | None = None
    lease_expires_at: datetime | None = None
    worker_id: str | None = None
    lease_token: int
    last_error: str | None = None
    error_class: str | None = None
    completed_at: datetime | None = None


class WorkerHeartbeatOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    worker_id: str
    worker_type: str
    status: str
    started_at: datetime
    last_heartbeat_at: datetime
    jobs_processed: int
    jobs_failed: int
    age_seconds: float = 0.0
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class NotificationModeUpdate(BaseModel):
    mode: str = Field(..., pattern="^(in_app_only|smtp|simulate_failure)$")


# --- Simulation / Chaos ---
class ChaosScenarioInfo(BaseModel):
    id: str
    name: str
    category: str
    description: str
    expected_behaviour: str


class ChaosScenarioResult(BaseModel):
    scenario_id: str
    scenario_name: str
    status: str  # passed | failed | incomplete
    started_at: datetime
    finished_at: datetime
    duration_ms: float
    expected_behaviour: str
    observed_behaviour: str
    metrics: dict[str, Any] = Field(default_factory=dict)
    event_ids: list[str] = Field(default_factory=list)
    incident_ids: list[str] = Field(default_factory=list)
    logs: list[str] = Field(default_factory=list)
