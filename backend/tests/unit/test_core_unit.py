"""Unit tests for rules evaluator, event validation, simulator buffer, and backoff logic."""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError
from simulator.buffering.sqlite_buffer import SQLiteEventBuffer

from app.core.config import (
    normalize_asyncpg_url,
    normalize_raw_asyncpg_dsn,
    normalize_sync_db_url,
)
from app.rules.evaluator import RuleSpec, evaluate_event_rule, evaluate_inactivity_rule
from app.schemas.event import EventIn
from app.workers.event_worker import compute_backoff_seconds


def test_event_validation_valid_and_invalid():
    now = datetime.now(UTC)
    ev = EventIn(
        event_id="evt-valid-001",
        device_id="dev-01",
        event_type="temperature",
        occurred_at=now,
        payload={"temperature_c": 42.5, "humidity_pct": 55},
    )
    assert ev.payload["temperature_c"] == 42.5

    # Out of range temperature
    with pytest.raises(ValidationError):
        EventIn(
            event_id="evt-bad-temp",
            device_id="dev-01",
            event_type="temperature",
            occurred_at=now,
            payload={"temperature_c": 9999},
        )

    # Boolean is not numeric
    with pytest.raises(ValidationError):
        EventIn(
            event_id="evt-bad-bool",
            device_id="dev-01",
            event_type="temperature",
            occurred_at=now,
            payload={"temperature_c": True},
        )

    # Missing battery_pct
    with pytest.raises(ValidationError):
        EventIn(
            event_id="evt-bad-batt",
            device_id="dev-01",
            event_type="battery",
            occurred_at=now,
            payload={"voltage_v": 3.7},
        )

    # Hardware error requires error_code
    with pytest.raises(ValidationError):
        EventIn(
            event_id="evt-bad-hw",
            device_id="dev-01",
            event_type="hardware_error",
            occurred_at=now,
            payload={"message": "boom"},
        )

    # Far future timestamp rejected
    with pytest.raises(ValidationError):
        EventIn(
            event_id="evt-future",
            device_id="dev-01",
            event_type="heartbeat",
            occurred_at=now + timedelta(hours=2),
            payload={},
        )


def test_threshold_rule_all_operators():
    cases = [
        ("gt", 80.0, 81.0, True),
        ("gt", 80.0, 80.0, False),
        ("gte", 80.0, 80.0, True),
        ("lt", 20.0, 19.5, True),
        ("lte", 20.0, 20.0, True),
        ("eq", 50.0, 50.0, True),
        ("ne", 50.0, 50.0, False),
    ]
    for op_name, threshold, actual, expected in cases:
        spec = RuleSpec(
            category="threshold",
            event_type="temperature",
            field_path="temperature_c",
            operator=op_name,
            threshold_value=threshold,
            inactivity_seconds=None,
            severity="warning",
            device_scope=None,
            location_scope=None,
        )
        dec = evaluate_event_rule(
            spec,
            device_id="dev-1",
            location="blr",
            event_type="temperature",
            payload={"temperature_c": actual},
        )
        assert dec.matched is expected, f"{op_name} {actual} vs {threshold}"
        assert dec.actual_value == actual


def test_nested_field_and_scope_and_delayed_policy():
    spec = RuleSpec(
        category="threshold",
        event_type="temperature",
        field_path="metrics.core_temp",
        operator="gt",
        threshold_value=75.0,
        inactivity_seconds=None,
        severity="critical",
        device_scope="dev-blr-01",
        location_scope="Bengaluru",
    )
    out_of_scope = evaluate_event_rule(
        spec,
        device_id="dev-mum-01",
        location="Mumbai",
        event_type="temperature",
        payload={"metrics": {"core_temp": 95}},
    )
    assert not out_of_scope.in_scope
    assert not out_of_scope.matched

    delayed_match = evaluate_event_rule(
        spec,
        device_id="dev-blr-01",
        location="Bengaluru",
        event_type="temperature",
        payload={"metrics": {"core_temp": 85}},
        is_delayed=True,
    )
    assert delayed_match.matched
    assert delayed_match.is_historical


def test_event_type_and_inactivity_rules():
    hw_spec = RuleSpec(
        category="event_type",
        event_type="hardware_error",
        field_path=None,
        operator=None,
        threshold_value=None,
        inactivity_seconds=None,
        severity="critical",
        device_scope=None,
        location_scope=None,
    )
    dec = evaluate_event_rule(
        hw_spec,
        device_id="dev-1",
        location="blr",
        event_type="hardware_error",
        payload={"error_code": "ERR_FAN"},
    )
    assert dec.matched

    inact_spec = RuleSpec(
        category="inactivity",
        event_type=None,
        field_path=None,
        operator=None,
        threshold_value=None,
        inactivity_seconds=60,
        severity="warning",
        device_scope=None,
        location_scope=None,
    )
    # Never-connected devices must NOT falsely trigger inactivity
    never = evaluate_inactivity_rule(
        inact_spec,
        device_id="dev-1",
        location="blr",
        seconds_since_last_contact=None,
        has_ever_connected=False,
    )
    assert not never.matched

    stale = evaluate_inactivity_rule(
        inact_spec,
        device_id="dev-1",
        location="blr",
        seconds_since_last_contact=75.2,
        has_ever_connected=True,
    )
    assert stale.matched


def test_backoff_bounds():
    for attempt in range(1, 10):
        d = compute_backoff_seconds(attempt, base=1.0, cap=10.0)
        assert 0.8 <= d <= 12.1


def test_sqlite_offline_buffer_persistence_and_overflow():
    with tempfile.TemporaryDirectory() as tmp:
        db_file = Path(tmp) / "buf.db"
        buf = SQLiteEventBuffer(db_file, max_buffer_size=3, overflow_policy="drop_oldest")
        for i in range(4):
            buf.enqueue("dev-1", {"event_id": f"e-{i}", "payload": {"n": i}})
        assert buf.count("dev-1") == 3
        buf.close()

        # Reopen to simulate process restart
        buf2 = SQLiteEventBuffer(db_file, max_buffer_size=3)
        batch = buf2.peek_batch("dev-1", limit=10)
        assert [b["event_id"] for b in batch] == ["e-1", "e-2", "e-3"]
        assert batch[0]["event"]["is_buffered_replay"] is True
        buf2.ack_events("dev-1", ["e-1"])
        assert buf2.count("dev-1") == 2
        buf2.close()


def test_database_url_ssl_normalization():
    neon_raw = (
        "postgresql://neondb_owner:secret@ep-demo.ap-southeast-1.aws.neon.tech/"
        "neondb?sslmode=require&channel_binding=require"
    )
    assert normalize_asyncpg_url(neon_raw) == (
        "postgresql+asyncpg://neondb_owner:secret@ep-demo.ap-southeast-1.aws.neon.tech/"
        "neondb?ssl=require"
    )
    assert normalize_raw_asyncpg_dsn(neon_raw) == (
        "postgresql://neondb_owner:secret@ep-demo.ap-southeast-1.aws.neon.tech/"
        "neondb?sslmode=require"
    )
    assert normalize_sync_db_url(neon_raw) == (
        "postgresql+psycopg://neondb_owner:secret@ep-demo.ap-southeast-1.aws.neon.tech/"
        "neondb?sslmode=require&channel_binding=require"
    )

    # Already formatted asyncpg URL with ssl=require still produces sslmode=require for raw asyncpg
    neon_asyncpg = "postgresql+asyncpg://u:p@ep-demo.aws.neon.tech/neondb?ssl=require"
    assert normalize_asyncpg_url(neon_asyncpg) == neon_asyncpg
    assert normalize_raw_asyncpg_dsn(neon_asyncpg) == (
        "postgresql://u:p@ep-demo.aws.neon.tech/neondb?sslmode=require"
    )

    # postgres:// shorthand supported
    assert normalize_asyncpg_url("postgres://u:p@host/db?sslmode=require") == (
        "postgresql+asyncpg://u:p@host/db?ssl=require"
    )

    # Local URLs without SSL params are unchanged
    local_async = "postgresql+asyncpg://opspulse:opspulse_local@127.0.0.1:5433/opspulse"
    local_sync = "postgresql+psycopg://opspulse:opspulse_local@127.0.0.1:5433/opspulse"
    assert normalize_asyncpg_url(local_async) == local_async
    assert normalize_raw_asyncpg_dsn(local_async) == (
        "postgresql://opspulse:opspulse_local@127.0.0.1:5433/opspulse"
    )
    assert normalize_sync_db_url(local_sync) == local_sync


def test_oauth_redirect_sets_secure_httponly_cookies(monkeypatch):
    from fastapi.responses import RedirectResponse

    from app.api.v1.auth import _clear_auth_cookies, _set_auth_cookies
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "cookie_secure", True)
    monkeypatch.setattr(settings, "cookie_samesite", "none")

    redir = RedirectResponse(url="https://opspulse-e8x.pages.dev/?oauth=ok", status_code=302)
    _set_auth_cookies(redir, "acc-token", "ref-token")
    set_cookies = redir.headers.getlist("set-cookie")
    assert len(set_cookies) == 2

    acc_hdr = next(h for h in set_cookies if h.startswith("opspulse_access="))
    ref_hdr = next(h for h in set_cookies if h.startswith("opspulse_refresh="))
    for hdr in (acc_hdr, ref_hdr):
        low = hdr.lower()
        assert "httponly" in low
        assert "secure" in low
        assert "samesite=none" in low
    assert "path=/;" in acc_hdr.lower() or acc_hdr.lower().endswith("path=/")
    assert "path=/api/v1/auth" in ref_hdr.lower()

    cleared = RedirectResponse(url="https://opspulse-e8x.pages.dev/login", status_code=302)
    _clear_auth_cookies(cleared)
    cleared_hdrs = cleared.headers.getlist("set-cookie")
    assert len(cleared_hdrs) == 2
    for hdr in cleared_hdrs:
        low = hdr.lower()
        assert "secure" in low
        assert "samesite=none" in low
