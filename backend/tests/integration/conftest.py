"""Integration test fixtures using a real PostgreSQL test database (NEVER SQLite)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

TEST_DB_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://opspulse:opspulse_local@127.0.0.1:5433/opspulse_test",
)

# Force app config to target test DB when importing app modules in integration tests
os.environ["DATABASE_URL"] = TEST_DB_URL
os.environ["DATABASE_SYNC_URL"] = TEST_DB_URL.replace("+asyncpg", "+psycopg")

from app.core.config import get_settings  # noqa: E402
from app.core.database import Base, dispose_engine  # noqa: E402
from app.models import entities  # noqa: E402, F401


@pytest_asyncio.fixture(scope="session")
async def pg_engine():
    get_settings.cache_clear()
    engine = create_async_engine(TEST_DB_URL, pool_size=8, max_overflow=4)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
    yield engine
    await engine.dispose()
    await dispose_engine()


@pytest_asyncio.fixture
async def db_session(pg_engine):
    factory = async_sessionmaker(bind=pg_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        # Clean tables between tests for deterministic state
        await session.execute(
            text(
                """
                TRUNCATE TABLE
                    activity_log,
                    notifications,
                    notification_outbox,
                    rule_evaluations,
                    incident_events,
                    incidents,
                    incident_correlations,
                    event_jobs,
                    events,
                    device_connection_history,
                    rules,
                    devices,
                    refresh_tokens,
                    oauth_states,
                    operators,
                    worker_heartbeats,
                    app_settings
                CASCADE
                """
            )
        )
        await session.commit()
        yield session


@pytest_asyncio.fixture
async def session_factory(pg_engine):
    return async_sessionmaker(bind=pg_engine, class_=AsyncSession, expire_on_commit=False)
