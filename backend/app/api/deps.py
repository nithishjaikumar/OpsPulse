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
from app.models.entities import Device, EvaluationWorkspace, Operator, utcnow

_settings = get_settings()
login_limiter = BoundedRateLimiter(max_requests=_settings.login_rate_limit_per_min, window_seconds=60)
ingest_limiter = BoundedRateLimiter(max_requests=_settings.ingest_rate_limit_per_min, window_seconds=60)
admin_demo_create_limiter = BoundedRateLimiter(
    max_requests=_settings.admin_demo_create_rate_limit_per_min, window_seconds=60
)
admin_demo_reset_limiter = BoundedRateLimiter(
    max_requests=_settings.admin_demo_reset_rate_limit_per_min, window_seconds=60
)
admin_demo_chaos_limiter = BoundedRateLimiter(
    max_requests=_settings.admin_demo_chaos_rate_limit_per_min, window_seconds=60
)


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
        token_wid = str(payload.get("wid") or "default")
    except (jwt.PyJWTError, ValueError, KeyError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
        ) from None

    # Fetch Operator + EvaluationWorkspace in ONE SQL round-trip (saves ~250-400ms on every Admin Demo request)
    res = await db.execute(
        select(Operator, EvaluationWorkspace)
        .outerjoin(
            EvaluationWorkspace,
            (EvaluationWorkspace.id == Operator.workspace_id) & (Operator.role == "admin_demo"),
        )
        .where(Operator.id == operator_id, Operator.workspace_id == token_wid)
    )
    row = res.one_or_none()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Operator account unavailable",
        )
    operator, ws = row
    if not operator.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Operator account unavailable",
        )

    # Strictly enforce evaluation workspace expiry & idle timeout on every request
    if operator.role == "admin_demo":
        from datetime import timedelta

        now = utcnow()
        idle_cutoff = now - timedelta(minutes=get_settings().admin_demo_idle_expire_minutes)
        if ws is None or ws.status != "active" or ws.expires_at <= now or ws.last_active_at <= idle_cutoff:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Evaluation workspace session has expired. Start a new Admin Demo session.",
            )
        # Touch last_active_at only on meaningful non-SSE user requests (throttled to > 60s to spare DB writes)
        if not request.url.path.endswith("/stream") and (now - ws.last_active_at).total_seconds() >= 60.0:
            ws.last_active_at = now
    return operator


def require_demo_mode() -> None:
    if not get_settings().demo_mode:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Failure-injection and chaos endpoints are disabled when DEMO_MODE is false.",
        )


def require_write_role(operator: Operator = Depends(get_current_operator)) -> Operator:
    if operator.role not in ("admin", "operator", "admin_demo"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions. This action requires 'operator', 'admin', or 'admin_demo' role.",
        )
    return operator


def require_admin(operator: Operator = Depends(get_current_operator)) -> Operator:
    if operator.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions. This action requires 'admin' role.",
        )
    return operator


def require_admin_demo(operator: Operator = Depends(get_current_operator)) -> Operator:
    if operator.role != "admin_demo" or not operator.workspace_id.startswith("eval-"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This action is available only inside an isolated Admin Demo evaluation workspace.",
        )
    return operator


def require_safe_chaos_access(operator: Operator = Depends(get_current_operator)) -> Operator:
    """Allow admin/operator full chaos; allow demo/admin_demo bounded workspace-safe scenarios."""
    if operator.role not in ("admin", "operator", "demo", "admin_demo"):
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
    # Match device strictly by (device_id, api_key_hash) so evaluation devices can NEVER
    # authorize writes to protected 'default' devices sharing the same slug.
    key_hash = hash_token(raw_key)
    res = await db.execute(
        select(Device).where(Device.device_id == device_id, Device.api_key_hash == key_hash)
    )
    device = res.scalar_one_or_none()
    if device is None:
        exists_any = (
            await db.execute(select(Device.id).where(Device.device_id == device_id).limit(1))
        ).scalar_one_or_none()
        if exists_any is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Unregistered device '{device_id}'",
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid device API key",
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


def check_admin_demo_create_limit(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    allowed, retry_after = admin_demo_create_limiter.allow(f"admindemo:{ip}")
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many evaluation workspace requests; please wait before retrying.",
            headers={"Retry-After": str(retry_after)},
        )


def check_admin_demo_reset_limit(workspace_id: str) -> None:
    allowed, retry_after = admin_demo_reset_limiter.allow(f"reset:{workspace_id}")
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Workspace reset rate limit reached; please wait before resetting again.",
            headers={"Retry-After": str(retry_after)},
        )


def check_admin_demo_chaos_limit(workspace_id: str) -> None:
    allowed, retry_after = admin_demo_chaos_limiter.allow(f"chaos:{workspace_id}")
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Evaluation Chaos Lab rate limit reached; please wait before running again.",
            headers={"Retry-After": str(retry_after)},
        )
