"""Structured JSON logging with correlation context variables."""

from __future__ import annotations

import contextvars
import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

# Correlation context populated per request or per worker job
request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
device_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("device_id", default=None)
event_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("event_id", default=None)
job_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("job_id", default=None)
incident_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("incident_id", default=None)

SENSITIVE_KEYS = {"password", "api_key", "device_key", "authorization", "token", "refresh_token", "secret", "x-device-key"}


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: "[REDACTED]" if k.lower() in SENSITIVE_KEYS else _redact(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


class StructuredJsonFormatter(logging.Formatter):
    def __init__(self, service_name: str = "opspulse-api") -> None:
        super().__init__()
        self.service_name = service_name

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "service": getattr(record, "service", self.service_name),
            "logger": record.name,
            "message": record.getMessage(),
        }
        ctx = {
            "request_id": getattr(record, "request_id", None) or request_id_var.get(),
            "device_id": getattr(record, "device_id", None) or device_id_var.get(),
            "event_id": getattr(record, "event_id", None) or event_id_var.get(),
            "job_id": getattr(record, "job_id", None) or job_id_var.get(),
            "incident_id": getattr(record, "incident_id", None) or incident_id_var.get(),
        }
        for k, v in ctx.items():
            if v is not None:
                payload[k] = v

        extra_fields = getattr(record, "extra_fields", None)
        if isinstance(extra_fields, dict):
            payload.update(_redact(extra_fields))

        attempt = getattr(record, "attempt", None)
        if attempt is not None:
            payload["attempt"] = attempt

        if record.exc_info:
            payload["error"] = self.formatException(record.exc_info)

        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(service_name: str = "opspulse-api", level: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(StructuredJsonFormatter(service_name=service_name))
    root.handlers = [handler]
    # Quieten noisy libraries
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
