"""Google OAuth 2.0 / OpenID Connect authorization code + PKCE + ID token verification.

Security guarantees:
- Uses authorization code flow with PKCE (S256), cryptographic state, and nonce.
- Stores pending OAuth state in PostgreSQL (oauth_states) with 10-minute expiry & single-use guard.
- Verifies Google ID token signature against Google's official JWKS, plus issuer, audience,
  expiration, nonce, and email_verified == true strictly on the backend.
- Maps accounts exclusively by stable Google `sub` claim (never merges untrusted emails).
- Assigns 'viewer' role to all newly provisioned Google users (never auto-admin).
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from datetime import timedelta
from urllib.parse import urlencode

import httpx
import jwt
from jwt import PyJWKClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import hash_password
from app.models.entities import OAuthState, Operator, utcnow

logger = get_logger(__name__)

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


async def create_google_auth_url(session: AsyncSession) -> str:
    settings = get_settings()
    if not settings.google_oauth_configured:
        raise RuntimeError("Google OAuth is not configured.")

    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier, challenge = _pkce_pair()
    now = utcnow()
    session.add(
        OAuthState(
            state=state,
            code_verifier=verifier,
            nonce=nonce,
            redirect_uri=settings.google_redirect_uri,
            expires_at=now + timedelta(minutes=10),
            created_at=now,
        )
    )
    await session.flush()

    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "access_type": "online",
        "prompt": "select_account",
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


def verify_google_id_token(id_token: str, expected_nonce: str) -> dict:
    """Cryptographically verify a Google OIDC ID token using Google's live JWKS."""
    settings = get_settings()
    jwks_client = PyJWKClient(GOOGLE_JWKS_URL, cache_keys=True, lifespan=3600)
    signing_key = jwks_client.get_signing_key_from_jwt(id_token)
    claims = jwt.decode(
        id_token,
        signing_key.key,
        algorithms=["RS256"],
        audience=settings.google_client_id,
        options={"require": ["exp", "iat", "iss", "aud", "sub"]},
    )
    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise ValueError("Invalid Google token issuer.")
    if claims.get("nonce") != expected_nonce:
        raise ValueError("OAuth nonce mismatch.")
    if not claims.get("email_verified"):
        raise ValueError("Google email address is not verified.")
    return claims


async def handle_google_callback(session: AsyncSession, code: str, state: str) -> Operator:
    """Validate OAuth state, exchange authorization code with PKCE, verify ID token, and map operator."""
    settings = get_settings()
    now = utcnow()
    rec = (
        await session.execute(select(OAuthState).where(OAuthState.state == state).with_for_update())
    ).scalar_one_or_none()
    if rec is None or rec.used_at is not None or rec.expires_at <= now:
        raise ValueError("Invalid, expired, or already-used OAuth state.")
    rec.used_at = now
    await session.flush()

    async with httpx.AsyncClient(timeout=10.0) as client:
        tok_resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": rec.redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": rec.code_verifier,
            },
        )
    if tok_resp.status_code != 200:
        safe_err = "unknown"
        try:
            body_json = tok_resp.json()
            if isinstance(body_json, dict) and isinstance(body_json.get("error"), str):
                safe_err = body_json["error"][:64]
        except Exception:
            pass
        logger.warning(
            "Google token exchange failed",
            extra={"extra_fields": {"status_code": tok_resp.status_code, "oauth_error": safe_err}},
        )
        raise ValueError(f"Google token exchange failed ({safe_err}).")
    id_token = tok_resp.json().get("id_token")
    if not id_token:
        logger.warning("Google token response missing id_token")
        raise ValueError("Missing id_token from Google response.")

    claims = verify_google_id_token(id_token, expected_nonce=rec.nonce)
    logger.info("Google ID token verified", extra={"extra_fields": {"email_verified": bool(claims.get("email_verified"))}})
    sub = str(claims["sub"])
    email = str(claims.get("email", "")).strip().lower()
    full_name = str(claims.get("name") or email.split("@")[0] or "Google Viewer")[:120]
    avatar_url = claims.get("picture")

    # Lookup exclusively by stable Google subject identifier (NEVER auto-merge untrusted emails)
    op = (await session.execute(select(Operator).where(Operator.google_sub == sub))).scalar_one_or_none()
    if op is not None:
        if not op.is_active:
            logger.warning("Google sign-in rejected for disabled operator", extra={"extra_fields": {"role": op.role}})
            raise ValueError("This operator account is disabled.")
        op.last_login_at = now
        op.avatar_url = avatar_url or op.avatar_url
        await session.flush()
        logger.info("Google operator matched by sub", extra={"extra_fields": {"outcome": "existing_sub", "role": op.role}})
        return op

    # Prevent silent merge with an existing local password account sharing the same email
    conflict = (await session.execute(select(Operator).where(Operator.email == email))).scalar_one_or_none()
    if conflict is not None:
        logger.warning(
            "Google sign-in blocked due to local email conflict",
            extra={"extra_fields": {"outcome": "email_conflict", "existing_provider": conflict.auth_provider}},
        )
        raise ValueError(
            "An account with this email already exists using password authentication. "
            "Sign in with your password or contact an administrator."
        )

    username_base = (email.split("@")[0] if email else "guser")[:40]
    username = f"{username_base}_{sub[-6:]}"
    op = Operator(
        id=uuid.uuid4(),
        email=email,
        username=username,
        full_name=full_name,
        password_hash=hash_password(secrets.token_urlsafe(32)),  # unusable random secret
        role="viewer",  # Least privilege default: NEVER auto-grant admin
        is_active=True,
        auth_provider="google",
        google_sub=sub,
        email_verified=True,
        avatar_url=str(avatar_url)[:512] if avatar_url else None,
        created_at=now,
        updated_at=now,
        last_login_at=now,
    )
    session.add(op)
    await session.flush()
    logger.info("Provisioned new Google viewer operator", extra={"extra_fields": {"outcome": "created_viewer", "role": "viewer"}})
    return op
