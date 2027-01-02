"""Security utilities: Argon2id password hashing, JWT tokens, device API key hashing."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.config import get_settings

# Standard Argon2id parameters balancing security and local laptop latency (~50-120ms)
_ph = PasswordHasher(time_cost=2, memory_cost=32768, parallelism=2, hash_len=32, salt_len=16)


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return _ph.verify(hashed_password, plain_password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


def needs_rehash(hashed_password: str) -> bool:
    try:
        return _ph.check_needs_rehash(hashed_password)
    except Exception:
        return False


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def verify_token_hash(raw_token: str, expected_hash: str) -> bool:
    computed = hash_token(raw_token)
    return hmac.compare_digest(computed, expected_hash)


def generate_device_api_key() -> tuple[str, str, str]:
    """Return (raw_key, key_prefix, sha256_hash)."""
    raw_key = f"opk_{secrets.token_urlsafe(32)}"
    return raw_key, raw_key[:10], hash_token(raw_key)


def generate_refresh_token() -> tuple[str, str]:
    """Return (raw_refresh_token, sha256_hash)."""
    raw = f"opr_{secrets.token_urlsafe(40)}"
    return raw, hash_token(raw)


def create_access_token(
    operator_id: str,
    username: str,
    role: str,
    *,
    workspace_id: str = "default",
    expires_minutes: int | None = None,
) -> tuple[str, str, datetime]:
    """Create a short-lived signed JWT access token. Returns (token, jti, expires_at)."""
    settings = get_settings()
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=expires_minutes or settings.access_token_expire_minutes)
    jti = str(uuid.uuid4())
    payload: dict[str, Any] = {
        "sub": operator_id,
        "usr": username,
        "role": role,
        "wid": workspace_id,
        "jti": jti,
        "typ": "access",
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    encoded = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return encoded, jti, expires_at


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    if payload.get("typ") != "access":
        raise jwt.InvalidTokenError("Invalid token type")
    return payload
