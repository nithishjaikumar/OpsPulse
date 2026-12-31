# OpsPulse — Architecture Notes

OpsPulse uses a **modular monolith with independent background processing**, intentionally designed for strong reliability guarantees without heavyweight infrastructure (no Kafka, Redis, Elasticsearch, or Kubernetes required on an 8 GB RAM laptop).

## Major Components

1. **Device Simulator (`simulator/`)**: Independent Python `asyncio` process generating concurrent temperature, heartbeat, battery, and hardware-error telemetry with deterministic RNG seeds, persistent SQLite offline buffering (`WAL` mode), automatic reconnect, and batch replay.
2. **FastAPI API Process (`backend/app/main.py`)**: Versioned REST API (`/api/v1/*`), device ingestion with `X-Device-Key` verification, operator authentication (Argon2id + short-lived JWT + rotating revocable HttpOnly refresh tokens), request size limits, rate limiting, structured JSON logging, and SSE streaming (`/api/v1/stream`).
3. **PostgreSQL 16 Storage (`backend/app/models/entities.py`)**: Single ACID source of truth storing normalized entities, unique event idempotency constraints, durable job queue (`event_jobs`), partial unique index for active incident correlation, atomic notification outbox, audit trail, and `LISTEN/NOTIFY` event bus.
4. **Independent Background Worker (`backend/app/workers/runner.py`)**: Runs three coordinated async loops:
   - `event_worker`: Claims jobs via `SELECT ... FOR UPDATE SKIP LOCKED` with lease expiry recovery, `lease_token` fencing, exponential backoff + jitter, and DLQ handling.
   - `notification_worker`: Delivers `notification_outbox` items independently (`in_app_only`, `smtp`/Mailpit, or `simulate_failure` for resilience demos).
   - `inactivity_worker`: Periodically evaluates `inactivity` rules respecting startup grace periods and never-connected device policy.
5. **Real-Time SSE Broker (`backend/app/realtime/broker.py`)**: Bridges PostgreSQL `LISTEN opspulse_realtime` across independent API and worker OS processes into bounded per-client `asyncio.Queue`s. Because `pg_notify` fires strictly on transaction `COMMIT`, dashboards never observe rolled-back phantom events.
6. **React 18 + TypeScript Operations Dashboard (`frontend/`)**: Strict TypeScript, Tailwind CSS dark/light token design system, route-based lazy loading, TanStack Query server state with single-flight token refresh lock, Zustand bounded live stream buffer, Recharts visualizations, and `Ctrl+K` global command palette.

See [architecture-diagram.md](architecture-diagram.md) for Mermaid diagrams and [decisions/README.md](decisions/README.md) for ADRs.
