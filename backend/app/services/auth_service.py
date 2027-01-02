"""Operator authentication service with Argon2id + revocable rotating refresh tokens."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    needs_rehash,
    verify_password,
)
from app.models.entities import Operator, RefreshToken, utcnow


async def authenticate_operator(
    session: AsyncSession, identifier: str, password: str
) -> Operator | None:
    ident = identifier.strip().lower()
    stmt = select(Operator).where(
        or_(Operator.email == ident, Operator.username == ident)
    )
    result = await session.execute(stmt)
    operator = result.scalar_one_or_none()
    if operator is None or not operator.is_active:
        return None
    if not verify_password(password, operator.password_hash):
        return None

    operator.last_login_at = utcnow()
    if needs_rehash(operator.password_hash):
        operator.password_hash = hash_password(password)
    await session.flush()
    return operator


async def issue_token_pair(
    session: AsyncSession, operator: Operator
) -> tuple[str, datetime, str, datetime]:
    """Return (access_token, access_expires_at, raw_refresh_token, refresh_expires_at)."""
    settings = get_settings()
    access_token, _jti, access_exp = create_access_token(
        str(operator.id),
        operator.username,
        operator.role,
        workspace_id=operator.workspace_id,
    )
    raw_refresh, refresh_hash = generate_refresh_token()
    refresh_exp = datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days)
    session.add(
        RefreshToken(
            operator_id=operator.id,
            token_hash=refresh_hash,
            expires_at=refresh_exp,
            created_at=utcnow(),
        )
    )
    await session.flush()
    return access_token, access_exp, raw_refresh, refresh_exp


async def rotate_refresh_token(
    session: AsyncSession, raw_refresh: str
) -> tuple[Operator, str, datetime, str, datetime] | None:
    token_hash = hash_token(raw_refresh)
    now = utcnow()
    stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
    result = await session.execute(stmt)
    rt = result.scalar_one_or_none()
    if rt is None or rt.revoked_at is not None or rt.expires_at <= now:
        return None

    op_res = await session.execute(select(Operator).where(Operator.id == rt.operator_id))
    operator = op_res.scalar_one_or_none()
    if operator is None or not operator.is_active:
        return None

    rt.revoked_at = now
    access_token, access_exp, new_raw_refresh, new_refresh_exp = await issue_token_pair(
        session, operator
    )
    return operator, access_token, access_exp, new_raw_refresh, new_refresh_exp


async def revoke_refresh_token(session: AsyncSession, raw_refresh: str | None) -> None:
    if not raw_refresh:
        return
    token_hash = hash_token(raw_refresh)
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.token_hash == token_hash, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


async def revoke_all_operator_tokens(session: AsyncSession, operator_id: uuid.UUID) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.operator_id == operator_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
