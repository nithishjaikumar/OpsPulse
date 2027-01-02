"""Notification center & persistent outbox endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_operator, require_write_role
from app.core.database import get_db
from app.models.entities import Notification, NotificationOutbox, Operator, utcnow
from app.schemas.common import MessageResponse
from app.schemas.domain import NotificationOut, NotificationOutboxOut

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=list[NotificationOut])
async def list_notifications(
    unread_only: bool = Query(default=False),
    severity: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> list[NotificationOut]:
    filters = [Notification.recipient_operator_id == operator.id]
    if unread_only:
        filters.append(Notification.is_read.is_(False))
    if severity:
        filters.append(Notification.severity == severity)
    rows = (
        await db.execute(
            select(Notification)
            .where(Notification.workspace_id == operator.workspace_id, *filters)
            .order_by(desc(Notification.created_at))
            .limit(limit)
        )
    ).scalars().all()
    return [NotificationOut.model_validate(r) for r in rows]


@router.get("/unread-count")
async def unread_count(
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> dict:
    cnt = (
        await db.execute(
            select(func.count(Notification.id)).where(
                Notification.workspace_id == operator.workspace_id,
                Notification.recipient_operator_id == operator.id,
                Notification.is_read.is_(False),
            )
        )
    ).scalar_one()
    return {"unread": int(cnt)}


@router.post("/{notification_id}/read", response_model=NotificationOut)
async def mark_read(
    notification_id: uuid.UUID,
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> NotificationOut:
    n = (
        await db.execute(
            select(Notification).where(
                Notification.id == notification_id,
                Notification.workspace_id == operator.workspace_id,
                Notification.recipient_operator_id == operator.id,
            )
        )
    ).scalar_one_or_none()
    if n is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
    if not n.is_read:
        n.is_read = True
        n.read_at = utcnow()
        await db.commit()
    return NotificationOut.model_validate(n)


@router.post("/read-all", response_model=MessageResponse)
async def mark_all_read(
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    await db.execute(
        update(Notification)
        .where(
            Notification.workspace_id == operator.workspace_id,
            Notification.recipient_operator_id == operator.id,
            Notification.is_read.is_(False),
        )
        .values(is_read=True, read_at=utcnow())
    )
    await db.commit()
    return MessageResponse(message="All notifications marked as read.")


@router.get("/outbox", response_model=list[NotificationOutboxOut])
async def list_outbox(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> list[NotificationOutboxOut]:
    filters = [NotificationOutbox.workspace_id == operator.workspace_id]
    if status_filter:
        filters.append(NotificationOutbox.status == status_filter)
    rows = (
        await db.execute(
            select(NotificationOutbox)
            .where(*filters)
            .order_by(desc(NotificationOutbox.created_at))
            .limit(limit)
        )
    ).scalars().all()
    return [NotificationOutboxOut.model_validate(r) for r in rows]


@router.post("/outbox/{outbox_id}/retry", response_model=NotificationOutboxOut)
async def retry_outbox_item(
    outbox_id: uuid.UUID,
    operator: Operator = Depends(require_write_role),
    db: AsyncSession = Depends(get_db),
) -> NotificationOutboxOut:
    item = (
        await db.execute(
            select(NotificationOutbox).where(
                NotificationOutbox.id == outbox_id,
                NotificationOutbox.workspace_id == operator.workspace_id,
            )
        )
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Outbox entry not found")
    if item.status not in ("retry_scheduled", "dead_letter"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot retry outbox item in status '{item.status}'.",
        )
    item.status = "pending"
    item.next_retry_at = utcnow()
    item.attempt_count = 0
    item.last_error = None
    await db.commit()
    return NotificationOutboxOut.model_validate(item)
