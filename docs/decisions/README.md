# Architecture Decision Records (ADRs)

## ADR-0001: PostgreSQL Durable Queue vs. Redis / RabbitMQ / Kafka
- **Decision**: Use a PostgreSQL `event_jobs` table claimed via `SELECT ... FOR UPDATE SKIP LOCKED` with lease expiration and `lease_token` fencing.
- **Alternatives**: Redis Streams, RabbitMQ, Apache Kafka.
- **Why**: Single transactional store guarantees atomic persistence of `events` + `event_jobs` (no dual-write consistency bugs), zero extra infrastructure on an 8 GB RAM laptop, simple backups, and strong observability via SQL.
- **Trade-off**: Higher write IOPS on PostgreSQL and polling overhead vs. dedicated brokers. Acceptable up to a few hundred/thousand EPS; documented migration threshold in `deployment.md`.

## ADR-0002: Server-Sent Events (SSE) vs. WebSockets
- **Decision**: Use authenticated SSE (`/api/v1/stream`) backed by PostgreSQL `LISTEN/NOTIFY`.
- **Alternatives**: WebSockets, short HTTP polling.
- **Why**: OpsPulse dashboard traffic is predominantly server → browser; operator mutations cleanly use standard REST APIs. SSE uses plain HTTP, automatically reconnects, works seamlessly through proxies, and needs no extra broker when paired with `LISTEN/NOTIFY`.
- **Trade-off**: One-way stream; `EventSource` cannot send custom `Authorization` headers (mitigated via HttpOnly cookie auth and query-token fallback restricted solely to `/stream`).

## ADR-0003: Modular Monolith + Independent Worker Process vs. Microservices
- **Decision**: Single FastAPI backend codebase deployed as two lightweight processes: API server (`uvicorn`) and background worker (`python -m app.workers.runner`).
- **Why**: Clean module separation (api, services, rules, workers, realtime) without distributed tracing, RPC versioning, or multi-container RAM overhead.

## ADR-0004: REST HTTP Ingestion vs. MQTT
- **Decision**: Versioned REST JSON ingestion (`POST /api/v1/events` & `/events/batch`) with `X-Device-Key` authentication.
- **Alternatives**: MQTT broker (Mosquitto/EMQX).
- **Why**: Transparent request/response semantics make idempotency (`202` vs `200 duplicate` vs `409 conflict`), validation rejection (`422`), and backpressure (`429`) explicit and straightforward to verify without running a separate broker.

## ADR-0005: Deterministic Event Ordering Policy
- **Decision**: Order current device telemetry by `(occurred_at, COALESCE(device_seq, -1), event_id)`.
- **Why**: Handles clock ties and out-of-order replay deterministically while keeping older buffered readings in immutable event history without corrupting current live telemetry.

## ADR-0006: Active Incident Correlation via Partial Unique Index
- **Decision**: Enforce at most one active non-historical incident per `(device_id, rule_id)` directly in PostgreSQL using `CREATE UNIQUE INDEX uq_active_incident_device_rule ON incidents (device_id, rule_id) WHERE status IN ('open', 'acknowledged') AND is_historical = FALSE`.
- **Why**: Prevents alert storms even when multiple concurrent workers process simultaneous threshold violations.
