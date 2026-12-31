"""OpsPulse Core Configuration."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]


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
    def raw_asyncpg_dsn(self) -> str:
        """Return DSN suitable for direct asyncpg connections (LISTEN/NOTIFY)."""
        return self.database_url.replace("postgresql+asyncpg://", "postgresql://")


@lru_cache
def get_settings() -> Settings:
    return Settings()
