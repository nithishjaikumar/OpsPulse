# OpsPulse — Real-time operations. Reliable by design.

Enterprise Real-Time Operations & Incident Management Platform built for the **Appscrip Forward Deployed Engineer** assignment at **zero additional monetary cost**, optimized for constrained local hardware (Windows laptop, 8 GB RAM).

## Problem Statement

Clients operating distributed fleets of devices face continuous event streams, flaky connectivity, offline buffering, delayed replays, duplicate deliveries, alert storms, worker crashes, and notification outages. **OpsPulse** ensures operators can monitor devices live, configure dynamic detection rules, correlate incidents reliably, inspect explainable rule traces, and recover gracefully from failures.

## Key Features

- **Idempotent Ingestion (`POST /api/v1/events` & `/events/batch`)** — Database-enforced `UNIQUE(device_id, event_id)`, SHA-256 payload conflict detection (`409 Conflict`), device API key auth (`X-Device-Key`), and atomic `events` + `event_jobs` persistence.
- **Durable PostgreSQL Processing Queue** — `SELECT ... FOR UPDATE SKIP LOCKED`, processing leases, automatic crash recovery, `lease_token` fencing against stale workers, exponential backoff with jitter, dead-letter queue (DLQ), and manual retry controls.
- **Dynamic Declarative Rules Engine** — Threshold (`gt`, `gte`, `lt`, `lte`, `eq`, `ne`), periodic Device Inactivity Monitor, and Event-Type matching with zero arbitrary code execution, **explainable rule evaluation traces**, and a **dry-run testing sandbox**.
- **Correlated Incident Management** — Enforces at most one active incident per `(device_id, rule_id)` via PostgreSQL partial unique index; `open → acknowledged → resolved` transitions validated server-side with full audit trail.
- **Real-Time SSE Dashboard** — Cross-process push via PostgreSQL `LISTEN/NOTIFY` into bounded client queues; automatic reconnect with exponential backoff and authoritative state reconciliation.
- **Atomic Notification Outbox** — Independent delivery worker supporting local in-app inbox, optional Mailpit SMTP, and controllable simulated failure/recovery.
- **Concurrent Device Simulator** — Python `asyncio` simulator with **persistent SQLite offline buffering**, automatic reconnection, batch replay, duplicates, out-of-order delivery, bursts, and malformed payload scenarios.
- **Chaos Engineering Lab** — 12 real failure scenarios (guarded by `DEMO_MODE=true`) that execute against PostgreSQL/workers and report actual observed outcomes.
- **Security & Observability** — Argon2id password hashing, JWT + revocable rotating HttpOnly refresh cookies, rate limiting, strict CORS, body size limits, structured JSON logs with correlation IDs, `/health/live`, `/health/ready`, `/api/v1/system/health`, and `/api/v1/system/metrics`.
- **P2 Polish** — Dark/light theme tokens, `Ctrl+K` global command palette, Event Journey Tracker drawer, CSV exports, and MTTA/MTTR metrics.

## Application Screenshots

| Operations Overview (Live SSE + Throughput) | Event Journey & Rule Trace |
|---|---|
| ![OpsPulse Overview](docs/screenshots/02-overview-desktop.png) | ![Event Journey Drawer](docs/screenshots/05-events-journey-desktop.png) |

| Dynamic Rules Engine & Dry-Run Sandbox | Chaos Engineering Lab |
|---|---|
| ![Rules Engine](docs/screenshots/07-rules-sandbox-desktop.png) | ![Chaos Lab](docs/screenshots/08-chaos-lab-desktop.png) |

| Device Detail & Connection History | System Health & Worker Heartbeats |
|---|---|
| ![Device Detail](docs/screenshots/04-device-detail-desktop.png) | ![System Health](docs/screenshots/09-system-health-desktop.png) |

| Light Theme (Settings) | Mobile Responsive (390×844) |
|---|---|
| ![Light Theme](docs/screenshots/11-settings-light-desktop.png) | ![Mobile Overview](docs/screenshots/13-overview-mobile.png) |

## Tech Stack (100% Free & Open Source)

| Layer | Technology |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.x Async, Alembic, Argon2id, PyJWT |
| Database & Queue | PostgreSQL 16 (portable local binary on Windows OR Docker Compose), `LISTEN/NOTIFY`, `SKIP LOCKED` |
| Worker | Independent Python asyncio process (event processor, notification outbox worker, inactivity monitor) |
| Simulator | Python asyncio + httpx + persistent SQLite WAL offline buffer |
| Frontend | React 18, TypeScript (strict), Vite, Tailwind CSS, TanStack Query, Zustand, Recharts, Lucide |
| Testing & CI | pytest, pytest-asyncio, Ruff, ESLint, TypeScript `tsc`, GitHub Actions |

## Quick Start (Native Windows — Low RAM Recommended)

```powershell
# 1. Copy environment config (already done if present)
Copy-Item .env.example .env

# 2. Download & initialize lightweight portable PostgreSQL 16 (stored in .local\)
powershell -ExecutionPolicy Bypass -File scripts\setup\install_postgres_local.ps1

# 3. Single-command start (migrations + seed + API + worker + production frontend)
powershell -ExecutionPolicy Bypass -File scripts\demo\start_all.ps1 -WithSimulator

# 4. Stop all services cleanly
powershell -ExecutionPolicy Bypass -File scripts\demo\stop_all.ps1
```

### Optional Docker Compose

```powershell
docker compose up --build
# With Mailpit local SMTP UI (http://localhost:8025):
docker compose --profile mail up --build
```

## Access & Local Demo Credentials

- **Dashboard**: `http://127.0.0.1:5173`
- **API & Swagger Docs**: `http://127.0.0.1:8000/docs`
- **Demo Operator**: `operator@opspulse.local` (or username `admin`)
- **Demo Password**: `OpsPulse!Local2026` *(local development seed only)*

## Device Simulator Commands

```powershell
# Continuous 10-device fleet simulation
.\.venv\Scripts\python.exe -m simulator.main --interval 3.0 --seed 42

# Deterministic scenario runners
.\.venv\Scripts\python.exe -m simulator.main --scenario duplicate
.\.venv\Scripts\python.exe -m simulator.main --scenario disconnect-replay
.\.venv\Scripts\python.exe -m simulator.main --scenario out-of-order
.\.venv\Scripts\python.exe -m simulator.main --scenario burst
.\.venv\Scripts\python.exe -m simulator.main --scenario malformed
.\.venv\Scripts\python.exe -m simulator.main --scenario thermal-spike
```

## Testing & Verification Commands

```powershell
# Unit tests (run from repository root)
$env:PYTHONPATH = "$PWD;$PWD\backend"
.\.venv\Scripts\python.exe -m pytest backend\tests\unit -v

# PostgreSQL integration tests (requires running PostgreSQL on port 5433)
.\.venv\Scripts\python.exe -m pytest backend\tests\integration -v

# Live HTTP benchmark
.\.venv\Scripts\python.exe scripts\benchmark\benchmark_ops.py

# Backend lint & Frontend checks
.\.venv\Scripts\ruff.exe check backend simulator scripts
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run build
```

## Documentation Index

- [Requirements Traceability Matrix](docs/requirements-traceability.md)
- [Architecture Notes](docs/architecture.md) & [Mermaid Diagrams](docs/architecture-diagram.md)
- [Architecture Decision Records (ADRs)](docs/decisions/README.md)
- [Database Design](docs/database-design.md)
- [API Contracts](docs/api-contracts.md)
- [Communication Protocol & Event Schema](docs/protocol.md)
- [Reliability Guarantees & Known Limitations](docs/reliability.md)
- [Production Deployment Guide](docs/deployment.md)
- [Testing & Verification Report](docs/testing.md)
- [Benchmark Results](docs/benchmark-results.md)

## Cost Statement

Zero additional paid APIs, subscriptions, cloud accounts, or credit card registrations were required or used. Every component runs locally using free open-source software.
