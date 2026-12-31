"""Authentication endpoints: login, refresh, logout, current operator, preferences."""

from __future__ import annotations

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import check_login_rate_limit, get_current_operator
from app.core.config import get_settings
from app.core.database import get_db
from app.models.entities import Operator
from app.schemas.auth import (
    LoginRequest,
    NotificationPreferencesUpdate,
    OperatorOut,
    OperatorSummary,
    RefreshRequest,
    TokenResponse,
)
from app.schemas.common import MessageResponse
from app.services.audit_service import record_activity
from app.services.auth_service import (
    authenticate_operator,
    issue_token_pair,
    revoke_refresh_token,
    rotate_refresh_token,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_auth_cookies(response: Response, access_token: str, refresh_token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key="opspulse_access",
        value=access_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.access_token_expire_minutes * 60,
        path="/",
    )
    response.set_cookie(
        key="opspulse_refresh",
        value=refresh_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.refresh_token_expire_days * 86400,
        path="/api/v1/auth",
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(key="opspulse_access", path="/")
    response.delete_cookie(key="opspulse_refresh", path="/api/v1/auth")


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    check_login_rate_limit(request)
    operator = await authenticate_operator(db, payload.identifier, payload.password)
    if operator is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username/email or password",
        )
    access_token, access_exp, raw_refresh, _refresh_exp = await issue_token_pair(db, operator)
    await record_activity(
        db,
        actor_type="operator",
        actor_id=str(operator.id),
        actor_name=operator.full_name,
        action="operator.login",
        resource_type="operator",
        resource_id=str(operator.id),
    )
    await db.commit()
    _set_auth_cookies(response, access_token, raw_refresh)
    return TokenResponse(
        access_token=access_token,
        expires_at=access_exp,
        operator=OperatorOut.model_validate(operator),
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    response: Response,
    body: RefreshRequest | None = None,
    refresh_cookie: str | None = Cookie(default=None, alias="opspulse_refresh"),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    raw_refresh = refresh_cookie or (body.refresh_token if body else None)
    if not raw_refresh:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing refresh token")

    rotated = await rotate_refresh_token(db, raw_refresh)
    if rotated is None:
        _clear_auth_cookies(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token"
        )
    operator, access_token, access_exp, new_raw_refresh, _new_exp = rotated
    await db.commit()
    _set_auth_cookies(response, access_token, new_raw_refresh)
    return TokenResponse(
        access_token=access_token,
        expires_at=access_exp,
        operator=OperatorOut.model_validate(operator),
    )


@router.post("/logout", response_model=MessageResponse)
async def logout(
    response: Response,
    refresh_cookie: str | None = Cookie(default=None, alias="opspulse_refresh"),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    await revoke_refresh_token(db, refresh_cookie)
    await db.commit()
    _clear_auth_cookies(response)
    return MessageResponse(message="Logged out successfully")


@router.get("/me", response_model=OperatorOut)
async def me(operator: Operator = Depends(get_current_operator)) -> OperatorOut:
    return OperatorOut.model_validate(operator)


@router.patch("/me/preferences", response_model=OperatorOut)
async def update_preferences(
    payload: NotificationPreferencesUpdate,
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> OperatorOut:
    prefs = dict(operator.notification_preferences or {})
    if payload.in_app is not None:
        prefs["in_app"] = payload.in_app
    if payload.smtp is not None:
        prefs["smtp"] = payload.smtp
    if payload.min_severity is not None:
        prefs["min_severity"] = payload.min_severity
    operator.notification_preferences = prefs
    if payload.full_name is not None:
        operator.full_name = payload.full_name
    await db.commit()
    await db.refresh(operator)
    return OperatorOut.model_validate(operator)


@router.get("/operators", response_model=list[OperatorSummary])
async def list_operators(
    _op: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> list[OperatorSummary]:
    res = await db.execute(select(Operator).where(Operator.is_active.is_(True)).order_by(Operator.full_name))
    return [OperatorSummary.model_validate(o) for o in res.scalars().all()]
