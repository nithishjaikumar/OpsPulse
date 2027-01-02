"""Notification delivery service supporting in-app, local SMTP (Mailpit), and controlled failure mode."""

from __future__ import annotations

import asyncio
import smtplib
from email.message import EmailMessage

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.entities import AppSetting, Notification, NotificationOutbox, utcnow

SETTING_KEY_DELIVERY_MODE = "notification_delivery_mode"


async def get_delivery_mode(session: AsyncSession) -> str:
    res = await session.execute(select(AppSetting).where(AppSetting.key == SETTING_KEY_DELIVERY_MODE))
    row = res.scalar_one_or_none()
    if row and isinstance(row.value, dict) and row.value.get("mode"):
        return str(row.value["mode"])
    return get_settings().notification_delivery_mode


async def set_delivery_mode(session: AsyncSession, mode: str) -> str:
    now = utcnow()
    stmt = (
        pg_insert(AppSetting)
        .values(key=SETTING_KEY_DELIVERY_MODE, value={"mode": mode}, updated_at=now)
        .on_conflict_do_update(
            index_elements=["key"],
            set_={"value": {"mode": mode}, "updated_at": now},
        )
    )
    await session.execute(stmt)
    await session.flush()
    return mode


def _send_smtp_sync(destination: str, subject: str, body: str) -> None:
    settings = get_settings()
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = destination
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=5) as smtp:
        if settings.smtp_use_tls:
            smtp.starttls()
        smtp.send_message(msg)


async def deliver_outbox_item(session: AsyncSession, item: NotificationOutbox) -> tuple[bool, str | None]:
    """Deliver one outbox item according to workspace & delivery mode.

    Evaluation workspaces (workspace_id != 'default') ALWAYS use simulated local in-app
    delivery — never SMTP, never reading global simulate_failure mode.
    """
    is_eval = item.workspace_id != "default"
    if not is_eval:
        mode = await get_delivery_mode(session)
        if mode == "simulate_failure":
            return False, "Simulated notification service outage (delivery_mode=simulate_failure)."

        if mode == "smtp":
            try:
                await asyncio.to_thread(_send_smtp_sync, item.destination, item.title, item.message)
            except Exception as exc:
                return False, f"SMTP delivery failed ({type(exc).__name__}): {exc}"

    # Always persist in-app notification idempotently via UNIQUE(outbox_id)
    if item.recipient_operator_id is not None:
        stmt = (
            pg_insert(Notification)
            .values(
                workspace_id=item.workspace_id,
                outbox_id=item.id,
                incident_id=item.incident_id,
                recipient_operator_id=item.recipient_operator_id,
                title=item.title,
                message=item.message,
                severity=item.severity,
                delivery_status="delivered",
                is_read=False,
                created_at=utcnow(),
            )
            .on_conflict_do_nothing(index_elements=["outbox_id"])
        )
        await session.execute(stmt)

    return True, None
