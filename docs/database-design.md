# Database Design

OpsPulse uses **PostgreSQL 16** managed via **Alembic migrations** (`backend/migrations/versions/0001_initial_schema.py`). All timestamps are stored as `TIMESTAMPTZ` in UTC.

## Core Tables

| Table | Key Constraints & Purpose |
|---|---|
| `operators` | `UNIQUE(email)`, `UNIQUE(username)`, `CHECK(role IN ('admin','operator','viewer'))`; Argon2id password hashes & JSONB preferences |
| `refresh_tokens` | `UNIQUE(token_hash)`, FK `operators.id ON DELETE CASCADE`; revocable rotating refresh tokens |
| `devices` | `UNIQUE(device_id)`, `CHECK(connection_status IN ('online','offline','unknown'))`; SHA-256 `api_key_hash`, deterministic latest ordering tuple (`last_event_occurred_at`, `last_event_seq`, `last_event_id`) |
| `device_connection_history` | Indexed `(device_id, changed_at DESC)` audit of connectivity transitions |
| `events` | **`UNIQUE(device_id, event_id)`** idempotency guard, canonical `payload_hash`, `is_delayed`, `is_buffered_replay`, `correlation_id`, JSONB payload |
| `event_jobs` | **`UNIQUE(event_row_id)`** durable queue, partial index on claimable statuses & expired leases, `lease_token` fencing |
| `rules` | `UNIQUE(name)`, `CHECK(category IN ('threshold','inactivity','event_type'))`, versioned declarative config (no code execution) |
| `rule_evaluations` | Explainable trace: `rule_version`, `actual_value`, `expected_condition`, `matched`, `is_historical`, `reason`, `action_taken` |
| `incidents` | **Partial unique index `uq_active_incident_device_rule`** on `(device_id, rule_id) WHERE status IN ('open','acknowledged') AND is_historical = FALSE`; immutable history |
| `incident_events` | **`UNIQUE(incident_id, event_row_id)`** prevents duplicate event associations and double-counted occurrences |
| `notification_outbox` | Atomic delivery queue (`pending`, `processing`, `delivered`, `retry_scheduled`, `dead_letter`) |
| `notifications` | **`UNIQUE(outbox_id)`** operator inbox with `(recipient_operator_id, is_read, created_at DESC)` index |
| `activity_log` | Immutable audit trail of operator & worker actions |
| `worker_heartbeats` | Live heartbeat tracking (`worker_type`, `status`, `last_heartbeat_at`, `jobs_processed`, `jobs_failed`) |
| `app_settings` | Shared runtime settings (e.g., `notification_delivery_mode`) |

## Retention Strategy

No historical data is automatically deleted in the prototype. Recommended production retention windows (configurable in `.env`):
- `events`: 30 days hot, monthly partitioning + cold archive.
- `rule_evaluations`: 7 days hot (capped per device/day by `MAX_RULE_EVALS_PER_DEVICE_DAY=5000`).
- `event_jobs` (`status='completed'`): 7 days.
- `incidents` & `activity_log`: Retain indefinitely per compliance policy.
