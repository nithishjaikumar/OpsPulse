# Reliability Guarantees, Failure Semantics & Known Limitations

## 1. Explicit Guarantees by Layer

| Layer | Guarantee | Mechanism |
|---|---|---|
| **Network Delivery** | At-least-once (NOT exactly-once) | Client retries on timeouts/429/5xx using stable `event_id` |
| **Database Persistence** | Acknowledged events (`202`) are durably stored | PostgreSQL transaction commits `events` + `event_jobs` atomically before responding |
| **Deduplication** | Duplicate delivery creates at most 1 stored event & 1 processing job | PostgreSQL `UNIQUE(device_id, event_id)` + `ON CONFLICT DO NOTHING` + canonical SHA-256 `payload_hash` conflict detection |
| **Worker Processing** | At-least-once execution with idempotent incident effects | `SELECT ... FOR UPDATE SKIP LOCKED`, processing leases, incremented `lease_token` fencing, and `UNIQUE(incident_id, event_row_id)` |
| **Crash Recovery** | Abandoned jobs reclaimed after lease expiry | Expired leases (`status='processing' AND lease_expires_at < NOW()`) automatically eligible for reclaim |
| **Incident Correlation** | At most 1 active non-historical incident per `(device_id, rule_id)` | PostgreSQL partial unique index `uq_active_incident_device_rule` |
| **Telemetry Ordering** | Delayed/older events never overwrite newer current telemetry | Deterministic tuple comparison `(occurred_at, COALESCE(device_seq, -1), event_id)` under `SELECT ... FOR UPDATE` |
| **Notification Delivery** | Incident creation never rolls back due to notification failure | Atomic `notification_outbox` insert in same tx; independent delivery worker with retry + DLQ |
| **Dashboard Sync** | Missed SSE updates reconciled automatically on reconnect | Authoritative TanStack Query invalidation on SSE `onopen` after reconnect |

## 2. Explicit Policies

- **Rule versioning on queued/delayed events**: Events are evaluated using the rule configuration active at worker processing time; the exact `rule_version` and `rule_snapshot` are persisted on both `rule_evaluations` and `incidents`.
- **Never-connected devices**: Inactivity rules wait until a device has contacted the platform at least once (`last_contact_at IS NOT NULL`), avoiding false offline alerts immediately after registration.
- **Startup grace period**: Inactivity monitor skips triggering for `STARTUP_GRACE_SECONDS` (30s) after worker startup so recovering processes do not generate false-positive storms.
- **External delivery deduplication**: In-app notifications enforce strict uniqueness via `UNIQUE(outbox_id)`. External SMTP providers (such as Mailpit or commercial relays) without idempotency keys may receive duplicate emails if a worker crashes after SMTP accept but before DB commit (at-least-once external delivery).

## 3. Known Limitations

1. **Single PostgreSQL node**: No automatic failover/replication in the local prototype. Disk exhaustion or host failure would interrupt availability.
2. **In-process rate limiter & metrics**: Sliding-window rate limit buckets and process latency histograms reside in API process memory (resets on restart). Authoritative counts always come from PostgreSQL.
3. **Rule evaluation retention**: Bounded by `max_rule_evals_per_device_day` (default 5,000) to protect local disk; automated retention archival jobs are documented for production deployment.
4. **No external HTTPS/TLS locally**: Local development runs over `http://127.0.0.1` with `COOKIE_SECURE=false`. Production MUST terminate TLS at a reverse proxy and enable `COOKIE_SECURE=true`.
5. **No multi-tenant RBAC isolation**: Single-organization operator roles (`admin`, `operator`, `viewer`) are implemented.
6. **Hardware scale ceiling**: Benchmarked on a single Windows laptop (8 GB RAM) with portable PostgreSQL tuned to `shared_buffers=64MB`; not claimed to support thousands of concurrent devices without horizontal scaling and partitioning.
