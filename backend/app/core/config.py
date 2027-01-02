"""OpsPulse Core Configuration."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]


def _rewrite_db_url(
    url: str,
    *,
    scheme: str,
    ssl_param: str,
    drop_params: set[str] | None = None,
) -> str:
    """Normalize PostgreSQL URL scheme and SSL query param for a target driver."""
    parts = urlsplit(url.strip())
    if parts.scheme not in {
        "postgres",
        "postgresql",
        "postgresql+asyncpg",
        "postgresql+psycopg",
        "postgresql+psycopg2",
    }:
        return url.strip()

    drop = {k.lower() for k in (drop_params or set())}
    params = parse_qsl(parts.query, keep_blank_values=True)
    new_params: list[tuple[str, str]] = []
    other_ssl_value: str | None = None
    has_target_ssl = False
    other_ssl_key = "sslmode" if ssl_param == "ssl" else "ssl"

    for key, value in params:
        lower = key.lower()
        if lower in drop:
            continue
        if lower == other_ssl_key:
            other_ssl_value = value
            continue
        if lower == ssl_param:
            has_target_ssl = True
        new_params.append((key, value))

    if other_ssl_value is not None and not has_target_ssl:
        new_params.append((ssl_param, other_ssl_value))

    return urlunsplit((scheme, parts.netloc, parts.path, urlencode(new_params), parts.fragment))


def normalize_asyncpg_url(url: str) -> str:
    """Normalize a PostgreSQL URL for SQLAlchemy's asyncpg dialect (expects ssl=..., not sslmode=...)."""
    return _rewrite_db_url(
        url,
        scheme="postgresql+asyncpg",
        ssl_param="ssl",
        drop_params={"channel_binding"},
    )


def normalize_raw_asyncpg_dsn(url: str) -> str:
    """Normalize a PostgreSQL URL for direct asyncpg.connect() DSN calls (expects sslmode=...)."""
    return _rewrite_db_url(
        url,
        scheme="postgresql",
        ssl_param="sslmode",
        drop_params={"channel_binding"},
    )


def normalize_sync_db_url(url: str) -> str:
    """Normalize a PostgreSQL URL for SQLAlchemy psycopg (expects sslmode=...)."""
    return _rewrite_db_url(
        url,
        scheme="postgresql+psycopg",
        ssl_param="sslmode",
    )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "OpsPulse"
    environment: str = "development"
    debug: bool = False
    demo_mode: bool = True
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    log_level: str = "INFO"

    # Database
    database_url: str = "postgresql+asyncpg://opspulse:opspulse_local@127.0.0.1:5433/opspulse"
    database_sync_url: str = "postgresql+psycopg://opspulse:opspulse_local@127.0.0.1:5433/opspulse"
    db_pool_size: int = 10
    db_max_overflow: int = 5

    # Security
    jwt_secret_key: str = "CHANGE_ME_LOCAL_DEV_ONLY_MIN_32_CHARS_OPSPULSE_KEY"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    cookie_secure: bool = False
    cookie_samesite: str = "lax"  # 'lax' locally; 'none' for cross-origin HTTPS (pages.dev -> onrender.com)
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"

    # Demo Operator Seed
    demo_operator_email: str = "operator@opspulse.local"
    demo_operator_username: str = "admin"
    demo_operator_password: str = "OpsPulse!Local2026"
    demo_operator_full_name: str = "Alex Mercer"

    # Ingestion Limits & Policy
    max_request_body_bytes: int = 2_097_152  # 2 MB
    max_batch_size: int = 200
    delayed_event_threshold_seconds: int = 60
    future_timestamp_skew_seconds: int = 300
    login_rate_limit_per_min: int = 20
    ingest_rate_limit_per_min: int = 2400

    # Worker & Queue
    worker_id: str = "worker-1"
    worker_poll_interval_seconds: float = 0.25
    worker_batch_size: int = Field(default=10, ge=1, le=100)
    worker_concurrency: int = Field(default=4, ge=1, le=16)
    job_lease_seconds: int = Field(default=30, ge=5, le=300)
    job_max_attempts: int = Field(default=5, ge=1, le=20)
    inactivity_check_interval_seconds: float = 5.0
    startup_grace_seconds: int = 30

    # Google OAuth 2.0 / OpenID Connect (optional; leave empty when unconfigured)
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://127.0.0.1:8000/api/v1/auth/google/callback"
    frontend_base_url: str = "http://127.0.0.1:5173"

    # Public Demo Deployment Support
    # When deploying on a single free web service (e.g. Render free tier), set true
    # to run the bounded worker/simulator loops inside the API lifespan. Keep false locally!
    run_embedded_worker: bool = False
    run_embedded_simulator: bool = False
    embedded_simulator_interval_seconds: float = 10.0
    public_demo_max_events: int = 12000
    seed_known_local_admin: bool = True
    demo_session_expire_minutes: int = 20

    # Isolated Admin Demo evaluation workspace bounds (₹0 free-tier friendly)
    admin_demo_session_expire_minutes: int = 60
    admin_demo_idle_expire_minutes: int = 20
    max_active_admin_demo_workspaces: int = 15
    admin_demo_max_events_per_workspace: int = 800
    admin_demo_sim_enabled: bool = True
    admin_demo_sim_interval_seconds: float = 11.0
    admin_demo_sim_batch_size: int = 4
    admin_demo_sim_soft_cap: int = 650
    admin_demo_sim_target_after_prune: int = 620
    admin_demo_max_devices_per_workspace: int = 20
    admin_demo_max_rules_per_workspace: int = 25
    admin_demo_create_rate_limit_per_min: int = 10
    admin_demo_reset_rate_limit_per_min: int = 6
    admin_demo_chaos_rate_limit_per_min: int = 20

    # Intelligent Incident Correlation & Anomaly Detection
    correlation_window_seconds: int = 120
    correlation_min_devices: int = 2
    anomaly_z_threshold: float = 2.8
    anomaly_min_samples: int = 8

    # Notifications
    notification_delivery_mode: str = "in_app_only"  # in_app_only | smtp | simulate_failure
    smtp_host: str = "127.0.0.1"
    smtp_port: int = 1025
    smtp_from: str = "alerts@opspulse.local"
    smtp_use_tls: bool = False

    # Retention policy (documented, manual trigger or scheduled cleanup)
    event_retention_days: int = 30
    rule_eval_retention_days: int = 7
    completed_job_retention_days: int = 7
    max_rule_evals_per_device_day: int = 5000

    # Realtime SSE
    sse_heartbeat_seconds: float = 15.0
    sse_client_queue_size: int = 200

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def google_oauth_configured(self) -> bool:
        return bool(self.google_client_id.strip() and self.google_client_secret.strip())

    @property
    def async_database_url(self) -> str:
        """Return SQLAlchemy asyncpg URL with Neon-safe SSL normalization."""
        return normalize_asyncpg_url(self.database_url)

    @property
    def sync_database_url(self) -> str:
        """Return SQLAlchemy psycopg URL with normalized scheme and SSL parameter."""
        return normalize_sync_db_url(self.database_sync_url)

    @property
    def raw_asyncpg_dsn(self) -> str:
        """Return DSN suitable for direct asyncpg connections (LISTEN/NOTIFY)."""
        return normalize_raw_asyncpg_dsn(self.database_url)


@lru_cache
def get_settings() -> Settings:
    return Settings()
