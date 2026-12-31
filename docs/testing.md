# Testing & Verification Report

## Automated Unit Tests (6 / 6 Passed)
Command: `$env:PYTHONPATH = "$PWD;$PWD\backend"; .\.venv\Scripts\python.exe -m pytest backend\tests\unit -v`
- `test_event_validation_valid_and_invalid` — PASSED
- `test_threshold_rule_all_operators` — PASSED
- `test_nested_field_and_scope_and_delayed_policy` — PASSED
- `test_event_type_and_inactivity_rules` — PASSED
- `test_backoff_bounds` — PASSED
- `test_sqlite_offline_buffer_persistence_and_overflow` — PASSED

## Real PostgreSQL 16 Integration Tests (6 / 6 Passed)
Command: `$env:PYTHONPATH = "$PWD;$PWD\backend"; .\.venv\Scripts\python.exe -m pytest backend\tests\integration -v`
- `test_concurrent_duplicate_idempotency_and_conflict` — PASSED
- `test_out_of_order_does_not_overwrite_newer_telemetry` — PASSED
- `test_incident_correlation_lifecycle_and_outbox` — PASSED
- `test_worker_lease_recovery_and_fencing` — PASSED
- `test_inactivity_detection_and_notification_outage_recovery` — PASSED
- `test_api_auth_and_device_key_protection` — PASSED

> **Real bug caught & fixed during PostgreSQL integration testing:** SQLAlchemy parameterized `ON CONFLICT ... WHERE status IN ($16, $17) AND is_historical IS false` did not match PostgreSQL's literal partial unique index predicate. Updated to `text("status IN ('open', 'acknowledged') AND is_historical = FALSE")` in `backend/app/services/incident_service.py`.

## Chaos Engineering Lab (12 / 12 Passed)
Executed live via `scripts/demo/run_demo.py` against running API + PostgreSQL + Worker:
1. `duplicate_delivery` — PASSED (1 stored row, 4 duplicate acks)
2. `concurrent_duplicate` — PASSED (6 concurrent txs → 1 event row, 1 job row)
3. `conflicting_event_id` — PASSED (409 conflict returned, original 40.0°C preserved)
4. `device_disconnection` — PASSED (offline status + inactivity incident triggered)
5. `offline_replay` — PASSED (`['accepted', 'accepted', 'duplicate']`, latest telemetry stayed 51.0°C)
6. `out_of_order_delivery` — PASSED (`is_delayed=True`, latest telemetry remained 72.0°C)
7. `event_burst` — PASSED (40/40 accepted durably in 384.8 ms)
8. `worker_failure_recovery` — PASSED (expired lease reclaimed → `completed`, `worker=recovery-worker-ok`, `lease_token=2`)
9. `notification_failure_retry` — PASSED (`retry_scheduled` during outage → `delivered` after recovery)
10. `malformed_payload` — PASSED (3/3 invalid payloads rejected)
11. `incident_correlation` — PASSED (5 matching events → 1 active incident, `occurrence_count=5`)
12. `stream_reconnect_sync` — PASSED (authoritative DB snapshot reconciles committed event)

## Device Simulator CLI Scenarios (5 / 5 Verified)
- `--scenario duplicate` → 1 accepted, 3 duplicate acks
- `--scenario disconnect-replay` → 5 buffered in SQLite → 5 accepted on reconnect, 0 remaining
- `--scenario out-of-order` → newer accepted, older accepted with `is_delayed=True`
- `--scenario malformed` → HTTP 422 `permanent_error` (not retried)
- `--scenario thermal-spike` → 3 critical readings accepted

## Code Quality & Build Checks
- `ruff check backend simulator scripts` → **All checks passed!**
- `npm.cmd --prefix frontend run typecheck` → **0 errors**
- `npm.cmd --prefix frontend run lint` → **0 errors, 0 warnings**
- `npm.cmd --prefix frontend run build` → **Production build succeeded** (route-based lazy chunks)
