"""Authentication & operator schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=255, description="Username or email")
    password: str = Field(..., min_length=1, max_length=256)


class OperatorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: str = "default"
    email: str
    username: str
    full_name: str
    role: str
    is_active: bool
    auth_provider: str = "local"
    email_verified: bool = False
    avatar_url: str | None = None
    notification_preferences: dict[str, Any]
    created_at: datetime
    last_login_at: datetime | None = None
    workspace_expires_at: datetime | None = None


class AuthProvidersOut(BaseModel):
    email_password: bool = True
    demo_mode: bool
    admin_demo_enabled: bool = True
    google_oauth_configured: bool
    google_status_message: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    operator: OperatorOut


class RefreshRequest(BaseModel):
    refresh_token: str | None = None


class NotificationPreferencesUpdate(BaseModel):
    in_app: bool | None = None
    smtp: bool | None = None
    min_severity: str | None = Field(default=None, pattern="^(info|warning|critical)$")
    full_name: str | None = Field(default=None, min_length=1, max_length=120)


class OperatorSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    username: str
    full_name: str
    role: str
