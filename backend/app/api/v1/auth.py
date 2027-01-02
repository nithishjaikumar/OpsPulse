"""Authentication endpoints: login, demo workspace, Google OAuth 2.0/OIDC, refresh, logout, preferences."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    check_admin_demo_create_limit,
    check_admin_demo_reset_limit,
    check_login_rate_limit,
    get_current_operator,
    require_admin_demo,
)
from app.core.config import get_settings
from app.core.database import get_db
from app.core.logging import get_logger
from app.core.security import create_access_token, decode_access_token, hash_password
from app.models.entities import EvaluationWorkspace, Operator, utcnow
from app.schemas.auth import (
    AuthProvidersOut,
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
from app.services.google_oauth import create_google_auth_url, handle_google_callback
from app.services.workspace_service import (
    create_admin_demo_workspace,
    reset_evaluation_workspace,
)

logger = get_logger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])


def _set_auth_cookies(response: Response, access_token: str, refresh_token: str, *, max_access_s: int | None = None) -> None:
    settings = get_settings()
    response.set_cookie(
        key="opspulse_access",
        value=access_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=max_access_s or (settings.access_token_expire_minutes * 60),
        path="/",
    )
    response.set_cookie(
        key="opspulse_refresh",
        value=refresh_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.refresh_token_expire_days * 86400,
        path="/api/v1/auth",
    )


def _clear_auth_cookies(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key="opspulse_access",
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )
    response.delete_cookie(
        key="opspulse_refresh",
        path="/api/v1/auth",
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )


@router.get("/providers", response_model=AuthProvidersOut)
async def auth_providers() -> AuthProvidersOut:
    """Advertise enabled authentication methods honestly to the Login UI."""
    settings = get_settings()
    return AuthProvidersOut(
        email_password=True,
        demo_mode=settings.demo_mode,
        admin_demo_enabled=settings.demo_mode,
        google_oauth_configured=settings.google_oauth_configured,
        google_status_message=(
            "Google OAuth 2.0 (PKCE + OIDC) is active."
            if settings.google_oauth_configured
            else "Awaiting GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET configuration."
        ),
    )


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
        details={"provider": "local"},
    )
    await db.commit()
    _set_auth_cookies(response, access_token, raw_refresh)
    return TokenResponse(
        access_token=access_token,
        expires_at=access_exp,
        operator=OperatorOut.model_validate(operator),
    )


@router.post("/demo", response_model=TokenResponse)
async def demo_login(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Issue a short-lived, strictly restricted 'demo' role session (DEMO_MODE only)."""
    settings = get_settings()
    if not settings.demo_mode:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo workspace access is disabled.",
        )
    check_login_rate_limit(request)
    demo_email = "demo@opspulse.local"
    demo_op = (await db.execute(select(Operator).where(Operator.email == demo_email))).scalar_one_or_none()
    now = utcnow()
    if demo_op is None:
        demo_op = Operator(
            id=uuid.uuid4(),
            email=demo_email,
            username="demo",
            full_name="Demo Evaluator",
            password_hash=hash_password(secrets.token_urlsafe(32)),
            role="demo",
            is_active=True,
            auth_provider="demo",
            email_verified=False,
            created_at=now,
            updated_at=now,
            last_login_at=now,
        )
        db.add(demo_op)
        await db.flush()
    else:
        demo_op.last_login_at = now
        demo_op.role = "demo"
        await db.flush()

    access_token, _jti, _exp = create_access_token(str(demo_op.id), demo_op.username, "demo")
    short_exp = datetime.now(UTC) + timedelta(minutes=settings.demo_session_expire_minutes)
    await record_activity(
        db,
        actor_type="operator",
        actor_id=str(demo_op.id),
        actor_name=demo_op.full_name,
        action="operator.demo_login",
        resource_type="operator",
        resource_id=str(demo_op.id),
    )
    await db.commit()
    response.set_cookie(
        key="opspulse_access",
        value=access_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.demo_session_expire_minutes * 60,
        path="/",
    )
    return TokenResponse(
        access_token=access_token,
        expires_at=short_exp,
        operator=OperatorOut.model_validate(demo_op),
    )


@router.post("/admin-demo", response_model=TokenResponse)
async def admin_demo_login(
    request: Request,
    response: Response,
    access_cookie: str | None = Cookie(default=None, alias="opspulse_access"),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Provision a bounded, server-isolated Admin Demo evaluation workspace (no credentials required).

    Reuses the caller's own active evaluation workspace if they already hold a valid cookie
    (prevents duplicate workspace slots from double-clicks / retries).
    """
    settings = get_settings()
    if not settings.demo_mode:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin Demo evaluation access is disabled.",
        )

    # Reuse existing valid active admin_demo session owned by this exact browser cookie
    if access_cookie:
        try:
            payload = decode_access_token(access_cookie)
            tok_wid = str(payload.get("wid") or "")
            if payload.get("role") == "admin_demo" and tok_wid.startswith("eval-"):
                op_id = uuid.UUID(str(payload["sub"]))
                now = utcnow()
                idle_cutoff = now - timedelta(minutes=settings.admin_demo_idle_expire_minutes)
                existing_ws = (
                    await db.execute(
                        select(EvaluationWorkspace).where(
                            EvaluationWorkspace.id == tok_wid,
                            EvaluationWorkspace.status == "active",
                            EvaluationWorkspace.expires_at > now,
                            EvaluationWorkspace.last_active_at > idle_cutoff,
                        )
                    )
                ).scalar_one_or_none()
                existing_op = (
                    await db.execute(
                        select(Operator).where(
                            Operator.id == op_id,
                            Operator.workspace_id == tok_wid,
                            Operator.role == "admin_demo",
                            Operator.is_active.is_(True),
                        )
                    )
                ).scalar_one_or_none()
                if existing_ws is not None and existing_op is not None:
                    existing_ws.last_active_at = now
                    await db.commit()
                    exp_ts = payload.get("exp")
                    exp_dt = (
                        datetime.fromtimestamp(int(exp_ts), tz=UTC)
                        if exp_ts
                        else existing_ws.expires_at
                    )
                    op_out = OperatorOut.model_validate(existing_op)
                    op_out.workspace_expires_at = existing_ws.expires_at
                    return TokenResponse(access_token=access_cookie, expires_at=exp_dt, operator=op_out)
        except Exception:
            pass

    check_admin_demo_create_limit(request)
    try:
        ws, op = await create_admin_demo_workspace(db)
    except OverflowError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    access_token, _jti, access_exp = create_access_token(
        str(op.id),
        op.username,
        "admin_demo",
        workspace_id=ws.id,
        expires_minutes=settings.admin_demo_session_expire_minutes,
    )
    await record_activity(
        db,
        workspace_id=ws.id,
        actor_type="operator",
        actor_id=str(op.id),
        actor_name=op.full_name,
        action="operator.admin_demo_login",
        resource_type="workspace",
        resource_id=ws.id,
    )
    await db.commit()
    response.set_cookie(
        key="opspulse_access",
        value=access_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.admin_demo_session_expire_minutes * 60,
        path="/",
    )
    # Clear any leftover refresh cookie from a prior local/Google session
    response.delete_cookie(
        key="opspulse_refresh",
        path="/api/v1/auth",
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )
    op_out = OperatorOut.model_validate(op)
    op_out.workspace_expires_at = ws.expires_at
    return TokenResponse(access_token=access_token, expires_at=access_exp, operator=op_out)


@router.post("/admin-demo/reset", response_model=MessageResponse)
async def admin_demo_reset(
    operator: Operator = Depends(require_admin_demo),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """Reset ONLY the caller's isolated Admin Demo evaluation workspace."""
    check_admin_demo_reset_limit(operator.workspace_id)
    try:
        ws = await reset_evaluation_workspace(db, operator.workspace_id, operator)
        await db.commit()
    except LookupError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    return MessageResponse(
        message=f"Evaluation workspace reset successfully (reset #{ws.reset_count})."
    )


@router.get("/google/start")
async def google_start(db: AsyncSession = Depends(get_db)):
    """Initiate OAuth 2.0 Authorization Code + PKCE flow with Google."""
    settings = get_settings()
    if not settings.google_oauth_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google Sign-In is awaiting GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET configuration.",
        )
    url = await create_google_auth_url(db)
    await db.commit()
    logger.info(
        "Google OAuth flow initiated",
        extra={
            "extra_fields": {
                "redirect_uri_host": settings.google_redirect_uri.split("/")[2]
                if "://" in settings.google_redirect_uri
                else "",
                "frontend_host": settings.frontend_base_url.split("/")[2]
                if "://" in settings.frontend_base_url
                else "",
            }
        },
    )
    return RedirectResponse(url=url, status_code=status.HTTP_302_FOUND)


@router.get("/google/callback")
async def google_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    """Handle Google OAuth callback, verify ID token, and issue secure session cookies."""
    settings = get_settings()
    login_url = f"{settings.frontend_base_url.rstrip('/')}/login"
    if error or not code or not state:
        logger.warning(
            "Google OAuth callback aborted before exchange",
            extra={
                "extra_fields": {
                    "has_error": bool(error),
                    "has_code": bool(code),
                    "has_state": bool(state),
                    "oauth_error": str(error)[:64] if error else None,
                }
            },
        )
        return RedirectResponse(
            url=f"{login_url}?auth_error={quote(error or 'Missing OAuth callback parameters.')}",
            status_code=status.HTTP_302_FOUND,
        )
    try:
        operator = await handle_google_callback(db, code=code, state=state)
        access_token, _access_exp, raw_refresh, _refresh_exp = await issue_token_pair(db, operator)
        await record_activity(
            db,
            workspace_id=operator.workspace_id,
            actor_type="operator",
            actor_id=str(operator.id),
            actor_name=operator.full_name,
            action="operator.google_login",
            resource_type="operator",
            resource_id=str(operator.id),
            details={"provider": "google", "role": operator.role},
        )
        await db.commit()
    except Exception as exc:
        await db.rollback()
        logger.warning(
            "Google OAuth callback failed",
            extra={"extra_fields": {"error_type": type(exc).__name__, "reason": str(exc)[:140]}},
        )
        return RedirectResponse(
            url=f"{login_url}?auth_error={quote(str(exc)[:180])}",
            status_code=status.HTTP_302_FOUND,
        )

    redirect = RedirectResponse(
        url=f"{settings.frontend_base_url.rstrip('/')}/?oauth=ok",
        status_code=status.HTTP_302_FOUND,
    )
    _set_auth_cookies(redirect, access_token, raw_refresh)
    logger.info(
        "Google OAuth callback succeeded; redirecting with cookies",
        extra={
            "extra_fields": {
                "role": operator.role,
                "cookie_secure": settings.cookie_secure,
                "cookie_samesite": settings.cookie_samesite,
                "cookies_set": True,
            }
        },
    )
    return redirect


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    response: Response,
    body: RefreshRequest | None = None,
    refresh_cookie: str | None = Cookie(default=None, alias="opspulse_refresh"),
    access_cookie: str | None = Cookie(default=None, alias="opspulse_access"),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    raw_refresh = refresh_cookie or (body.refresh_token if body else None)
    if not raw_refresh:
        # Demo and Admin Demo sessions intentionally do not hold long-lived refresh tokens;
        # restore short-lived sessions from their HttpOnly opspulse_access cookie on reload.
        if access_cookie:
            try:
                payload = decode_access_token(access_cookie)
                tok_role = payload.get("role")
                tok_wid = payload.get("wid") or "default"
                if tok_role in ("demo", "admin_demo") and payload.get("sub"):
                    op_id = uuid.UUID(str(payload["sub"]))
                    eval_op = (
                        await db.execute(
                            select(Operator).where(
                                Operator.id == op_id,
                                Operator.workspace_id == tok_wid,
                                Operator.is_active.is_(True),
                                Operator.role == tok_role,
                            )
                        )
                    ).scalar_one_or_none()
                    if eval_op is not None:
                        ws_exp = None
                        if tok_role == "admin_demo":
                            ws = (
                                await db.execute(
                                    select(EvaluationWorkspace).where(
                                        EvaluationWorkspace.id == eval_op.workspace_id
                                    )
                                )
                            ).scalar_one_or_none()
                            if ws is None or ws.status != "active" or ws.expires_at <= utcnow():
                                _clear_auth_cookies(response)
                                raise HTTPException(
                                    status_code=status.HTTP_401_UNAUTHORIZED,
                                    detail="Evaluation workspace session has expired.",
                                )
                            ws_exp = ws.expires_at
                        exp_ts = payload.get("exp")
                        exp_dt = (
                            datetime.fromtimestamp(int(exp_ts), tz=UTC)
                            if exp_ts
                            else datetime.now(UTC) + timedelta(minutes=get_settings().demo_session_expire_minutes)
                        )
                        op_out = OperatorOut.model_validate(eval_op)
                        op_out.workspace_expires_at = ws_exp
                        return TokenResponse(
                            access_token=access_cookie,
                            expires_at=exp_dt,
                            operator=op_out,
                        )
            except HTTPException:
                raise
            except Exception:
                pass
        logger.info(
            "Session refresh rejected: missing refresh token",
            extra={
                "extra_fields": {
                    "has_refresh_cookie": bool(refresh_cookie),
                    "has_access_cookie": bool(access_cookie),
                    "has_body_token": bool(body and body.refresh_token),
                }
            },
        )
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
    request: Request,
    response: Response,
    refresh_cookie: str | None = Cookie(default=None, alias="opspulse_refresh"),
    access_cookie: str | None = Cookie(default=None, alias="opspulse_access"),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    await revoke_refresh_token(db, refresh_cookie)
    # Free ephemeral Admin Demo workspace slots immediately on explicit logout
    # Check both Authorization: Bearer and cookie so API clients carrying cookies expire the intended token
    auth_hdr = request.headers.get("authorization") or ""
    bearer_tok = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else None
    for candidate in (bearer_tok, access_cookie):
        if not candidate:
            continue
        try:
            payload = decode_access_token(candidate)
            wid = str(payload.get("wid") or "")
            if payload.get("role") == "admin_demo" and wid.startswith("eval-"):
                ws = (
                    await db.execute(
                        select(EvaluationWorkspace).where(EvaluationWorkspace.id == wid)
                    )
                ).scalar_one_or_none()
                if ws is not None:
                    ws.status = "expired"
                    ws.expires_at = utcnow()
                break
        except Exception:
            continue
    await db.commit()
    _clear_auth_cookies(response)
    return MessageResponse(message="Logged out successfully")


@router.get("/me", response_model=OperatorOut)
async def me(
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> OperatorOut:
    out = OperatorOut.model_validate(operator)
    if operator.role == "admin_demo":
        ws = (
            await db.execute(
                select(EvaluationWorkspace).where(EvaluationWorkspace.id == operator.workspace_id)
            )
        ).scalar_one_or_none()
        if ws:
            out.workspace_expires_at = ws.expires_at
    return out


@router.patch("/me/preferences", response_model=OperatorOut)
async def update_preferences(
    payload: NotificationPreferencesUpdate,
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> OperatorOut:
    if operator.role in ("demo", "admin_demo"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Evaluation workspace accounts cannot modify persistent profile settings.",
        )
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
    operator: Operator = Depends(get_current_operator),
    db: AsyncSession = Depends(get_db),
) -> list[OperatorSummary]:
    if operator.role in ("demo", "admin_demo"):
        return [OperatorSummary.model_validate(operator)]
    res = await db.execute(
        select(Operator)
        .where(Operator.workspace_id == operator.workspace_id, Operator.is_active.is_(True))
        .order_by(Operator.full_name)
    )
    return [OperatorSummary.model_validate(o) for o in res.scalars().all()]
