"""Audit trail helper writing structured records to activity_log."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import ActivityLog, utcnow


async def record_activity(
    session: AsyncSession,
    *,
    actor_type: str,
    actor_name: str,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    actor_id: str | None = None,
    details: dict[str, Any] | None = None,
    correlation_id: str | None = None,
    workspace_id: str = "default",
) -> ActivityLog:
    entry = ActivityLog(
        workspace_id=workspace_id,
        actor_type=actor_type,
        actor_id=actor_id,
        actor_name=actor_name,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        details=details or {},
        correlation_id=correlation_id,
        created_at=utcnow(),
    )
    session.add(entry)
    return entry
