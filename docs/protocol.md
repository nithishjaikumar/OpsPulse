# OpsPulse — Communication Protocol & Event Schema

## 1. Device Identity & Authentication

Every device must be explicitly registered before ingesting telemetry (`POST /api/v1/devices` by an authenticated operator or via `scripts/seed/seed_data.py`). Unregistered devices are rejected (`401 Unauthorized`).

- Each device receives a unique `device_id` slug and a high-entropy API key (`opk_...`).
- The server stores only the SHA-256 hash (`api_key_hash`) and compares keys in constant time (`hmac.compare_digest`).
- Clients pass the key in the `X-Device-Key` HTTP header on every ingestion request.
- Keys can be rotated via `POST /api/v1/devices/{device_id}/rotate-key`, immediately invalidating the previous key.

## 2. Event Schema (`schema_version: "1.0"`)

```json
{
  "event_id": "evt-dev-blr-01-42-9a1b2c3d",
  "device_id": "dev-blr-01",
  "event_type": "temperature",
  "occurred_at": "2026-12-31T18:10:00.123Z",
  "schema_version": "1.0",
  "device_seq": 42,
  "is_buffered_replay": false,
  "payload": {
    "temperature_c": 46.8,
    "humidity_pct": 52.1
  },
  "simulation_meta": {
    "scenario": "normal"
  }
}
```

### Known Event Type Validation
| Event Type | Required Payload Fields | Valid Range / Type |
|---|---|---|
| `temperature` | `temperature_c` (optional `humidity_pct`) | `-200..500 °C`, `0..100 %` |
| `battery` | `battery_pct` (optional `voltage_v`) | `0..100 %`, `0..100 V` |
| `heartbeat` | optional `uptime_s` | `>= 0` |
| `hardware_error` | `error_code` (optional `message`) | non-empty string |
| Other valid slug (`^[a-z][a-z0-9_]*$`) | generic JSON object | `<= 16 KB` |

## 3. Endpoints & Acknowledgment Semantics

### Single Event — `POST /api/v1/events`
| HTTP Status | Meaning | Simulator Action |
|---|---|---|
| `202 Accepted` | Event & processing job durably committed atomically | Delete from offline buffer |
| `200 OK` (`status: "duplicate"`) | Exact duplicate (same `event_id` + `payload_hash`) already stored | Delete from offline buffer |
| `409 Conflict` (`EVENT_ID_CONFLICT`) | Same `event_id` reused with different payload | Do **not** retry; move to rejected log |
| `401 / 403 / 422 / 413` | Permanent auth, validation, or size error | Do **not** retry; move to rejected log |
| `429 / 5xx / timeout / connection error` | Retryable failure / backpressure | Retain in SQLite buffer; retry with exponential backoff + jitter |

### Batch Replay — `POST /api/v1/events/batch`
- Accepts `{ "events": [...] }` up to `MAX_BATCH_SIZE` (default `200`).
- **Per-event savepoint semantics**: each event is validated and committed inside its own nested savepoint so a single malformed payload never discards valid events in the same batch.
- Returns `{ total, accepted, duplicates, conflicts, rejected, results: [...] }`.

## 4. Offline Buffering, Reconnection & Ordering

- **Local persistence**: `simulator/buffering/sqlite_buffer.py` uses SQLite WAL mode with `UNIQUE(device_id, event_id)`.
- **Overflow policy**: configurable `max_buffer_size` (default `1000`); default overflow policy is `drop_oldest` to protect constrained edge storage.
- **Stable identifiers**: `event_id` and original `occurred_at` remain identical across retries and replay.
- **Delayed detection**: server sets `is_delayed = TRUE` if `received_at - occurred_at > DELAYED_EVENT_THRESHOLD_SECONDS` (60s), or `occurred_at < device.last_event_occurred_at`, or `is_buffered_replay == true`.
- **Current telemetry ordering**: device `latest_telemetry` updates **only** when `(occurred_at, COALESCE(device_seq, -1), event_id)` is strictly greater than the device's current latest tuple.
- **Historical rule violations**: evaluated and preserved in `rule_evaluations` and archived as resolved historical incidents (`is_historical = TRUE`) so old buffered spikes never falsely raise live active alerts.
