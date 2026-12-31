"""FastAPI dependencies: operator auth, device key auth, CSRF & rate limiting."""

from __future__ import annotations

import uuid

import jwt
from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import BoundedRateLimiter
from app.core.security import decode_access_token, hash_token, verify_token_hash
from app.models.entities import Device, Operator

_settings = get_settings()
login_limiter = BoundedRateLimiter(max_requests=_settings.login_rate_limit_per_min, window_seconds=60)
ingest_limiter = BoundedRateLimiter(max_requests=_settings.ingest_rate_limit_per_min, window_seconds=60)


async def get_current_operator(
    request: Request,
    authorization: str | None = Header(default=None),
    access_cookie: str | None = Cookie(default=None, alias="opspulse_access"),
    db: AsyncSession = Depends(get_db),
) -> Operator:
    token: str | None = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    elif access_cookie:
        token = access_cookie
    elif request.query_params.get("token"):
        # Allowed ONLY for EventSource SSE streams where custom headers cannot be set
        if request.url.path.endswith("/stream"):
            token = request.query_params["token"]

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    try:
        payload = decode_access_token(token)
        operator_id = uuid.UUID(str(payload["sub"]))
    except (jwt.PyJWTError, ValueError, KeyError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
        ) from None

    res = await db.execute(select(Operator).where(Operator.id == operator_id))
    operator = res.scalar_one_or_none()
    if operator is None or not operator.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Operator account unavailable",
        )
    return operator


def require_demo_mode() -> None:
    if not get_settings().demo_mode:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Failure-injection and chaos endpoints are disabled when DEMO_MODE is false.",
        )


def require_write_role(operator: Operator = Depends(get_current_operator)) -> Operator:
    if operator.role not in ("admin", "operator"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions. This action requires 'operator' or 'admin' role.",
        )
    return operator


def require_admin(operator: Operator = Depends(get_current_operator)) -> Operator:
    if operator.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions. This action requires 'admin' role.",
        )
    return operator


def require_safe_chaos_access(operator: Operator = Depends(get_current_operator)) -> Operator:
    """Allow admin/operator full chaos access; allow demo users strictly safe non-destructive scenarios."""
    if operator.role not in ("admin", "operator", "demo"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Viewer accounts cannot execute simulation scenarios.",
        )
    return operator


async def verify_device_api_key(
    device_id: str,
    raw_key: str | None,
    db: AsyncSession,
) -> Device:
    if not raw_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Device-Key header",
        )
    res = await db.execute(select(Device).where(Device.device_id == device_id))
    device = res.scalar_one_or_none()
    if device is None:
        # Run dummy hash to reduce timing oracle
        _ = hash_token(raw_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Unregistered device '{device_id}'",
        )
    if not device.is_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Device '{device_id}' is disabled",
        )
    if not verify_token_hash(raw_key, device.api_key_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid device API key",
        )
    return device


def check_ingest_rate_limit(key: str) -> None:
    allowed, retry_after = ingest_limiter.allow(key)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Ingestion rate limit exceeded; retry with backoff.",
            headers={"Retry-After": str(retry_after)},
        )


def check_login_rate_limit(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    allowed, retry_after = login_limiter.allow(f"login:{ip}")
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts; please wait before retrying.",
            headers={"Retry-After": str(retry_after)},
        )
