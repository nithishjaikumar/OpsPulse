# OpsPulse — Real-time operations. Reliable by design.

Enterprise Real-Time Operations & Incident Management Platform built for the **Appscrip Forward Deployed Engineer** assignment at **zero additional monetary cost**, optimized for constrained local hardware (Windows laptop, 8 GB RAM).

## Access Modes & Evaluator Guide (OpsPulse Atelier)

OpsPulse supports three distinct access modes enforced strictly on the backend:

- **Viewer — Observe the system:** Open login (defaults to **Viewer**) and click **Explore Live Demo →** (or **Continue with Google** when configured). Read-only monitoring, Rule Sandbox, and safe non-destructive Chaos Lab subset.
- **Admin Demo — Experience the system (no credentials required):**
  1. Open the app.
  2. Select **Administrator** in the top-right access-mode selector.
  3. Click **Explore Admin Demo →** below the sign-in button.
  4. Open **Incidents** → acknowledge and resolve an incident (with real occurrence aggregation & MTTA/MTTR).
  5. Open **Rules** → create/edit/toggle rules or test in the **Rule Sandbox**.
  6. Explore **Chaos Lab** (workspace-scoped scenarios) and **Settings → Reset Demo Workspace**.
  - *Isolation:* Each Admin Demo session runs inside its own server-generated PostgreSQL workspace (`eval-<12 hex>`, 60-minute TTL, auto-cleaned, SSE-isolated, simulated in-app notifications only). Owner data and global settings remain protected (`403`). See [docs/atelier/admin-demo.md](docs/atelier/admin-demo.md).
- **Administrator — Control the system:** Credential-based sign-in via `POST /api/v1/auth/login` with full authorized permissions on `workspace_id='default'`.

## Live Public Demo (Zero-Cost Cloud Stack)

```mermaid
flowchart LR
    Browser["Browser (Any Browser / 3P Cookies Blocked)"] -->|"HTTPS Same-Origin"| Pages["Cloudflare Pages\nopspulse-e8x.pages.dev"]
    Pages -->|"/api/* Functions Proxy\n(SameSite=Lax, CSRF, SSE)"| Render["Render Free Web Service\nopspulse-api-gh2m.onrender.com"]
    Render -->|"asyncpg + SSL / LISTEN-NOTIFY"| Neon["Neon Serverless PostgreSQL 16\n(pg_trgm + Durable Queue)"]
    Uptime["UptimeRobot Free\n(5-min HTTP Probes)"] -.->|"External Availability"| Pages
    Uptime -.->|"GET /health/ready"| Render
```

| Resource | URL | Notes |
|---|---|---|
| **Public Dashboard** | https://opspulse-e8x.pages.dev | Cloudflare Pages + same-origin Functions `/api/*` proxy (auto HTTPS) |
| **API & Swagger Docs** | https://opspulse-api-gh2m.onrender.com/docs | Render Free Web Service (`RUN_EMBEDDED_WORKER=true`, `RUN_EMBEDDED_SIMULATOR=true`) |
| **Health Probes** | [Live](https://opspulse-api-gh2m.onrender.com/health/live) · [Ready](https://opspulse-api-gh2m.onrender.com/health/ready) · [Metrics](https://opspulse-api-gh2m.onrender.com/metrics) | Prometheus-compatible metrics |
| **GitHub Repository** | https://github.com/nithishjaikumar/OpsPulse | Public repo, GitHub Actions CI green |

### External vs. Internal Monitoring
- **External availability (UptimeRobot Free Plan — 5-minute interval, email alerts):**
  - **OpsPulse Backend:** `https://opspulse-api-gh2m.onrender.com/health/ready` (`HTTP(s)`, **Up**)
  - **OpsPulse Frontend:** `https://opspulse-e8x.pages.dev` (`HTTP(s)`, **Up**)
- **Internal observability (inside OpsPulse):** Prometheus `/metrics`, PostgreSQL-backed worker heartbeats (`/api/v1/system/health`), queue depth/DLQ monitoring, and Event Journey traces.
- **Honest free-tier note:** External monitoring notifies on downtime/recovery and helps detect outages, but **does not guarantee 24/7 availability** or eliminate Render free-tier cold starts (~36–50s after 15m idle).

### Authentication & Cookie Security
- **Same-origin first-party cookies:** All production API, OAuth, and SSE requests flow through `https://opspulse-e8x.pages.dev/api/*` via Cloudflare Pages Functions ([`frontend/functions/api/[[path]].ts`](frontend/functions/api/[[path]].ts)). Cookies are rewritten to host-only **`HttpOnly; Secure; SameSite=Lax`** with **zero tokens in `localStorage`** and **no JWT in SSE query strings**.
- **One-click public evaluation:** Open the dashboard and click **Explore Demo Workspace (Restricted Role)**. Local evaluation credentials are stripped from the production bundle (`import.meta.env.DEV` only) and rejected with **`401`** by Render (`SEED_KNOWN_LOCAL_ADMIN=false`).
- **Google OAuth 2.0 (verified in production):** Real Authorization Code + PKCE (`S256`) + RS256 JWKS verification via same-origin callback (`https://opspulse-e8x.pages.dev/api/v1/auth/google/callback`), defaulting new users to **`viewer`**. Verified working by the repository owner in **normal Chrome** and **Chrome Incognito mode** (redirect loop & cross-site cookie issue resolved). Because the OAuth consent screen is in **Testing mode**, Google Sign-In is restricted to authorized test users — recruiters and evaluators should use **Explore Demo Workspace**.
- **Pre-redesign checkpoint tag:** `v1.0.0-pre-redesign` (stable technical baseline before upcoming visual redesign).

### Verified Live Production Results (`2027-01-01`, commit `9dd14a8`)
- **Playwright (installed Google Chrome):** Login load `2091.9 ms`, Demo login → Overview `6570.8 ms` (`kpi_settled=True`), JS heap `8.18 MB`, SSE `200 text/event-stream`, all 8 deep-link routes (`/devices`, `/events`, `/incidents`, `/rules`, `/chaos`, `/health`, `/notifications`, `/settings`) HTTP `200` + authenticated + content rendered, hard-reload session persistence `True`, logout `True`, `0` console errors, `0` page errors, `0` failed requests across **63** live API calls, `0` horizontal overflow at `1440×900`, `768×1024`, and `390×844`.
- **API Optimization (commit `2639a90`, cross-region Render US → Neon Singapore):**
  - `GET /health/live`: `1254 ms` → **`409–414 ms`**
  - `GET /api/v1/system/metrics`: `7288 ms` (cold) / `4319 ms` → **`1805–2501 ms`** (18 DB round-trips → 3)
  - `GET /api/v1/intelligence/anomalies`: `3686 ms` → **`2163–2169 ms`** (11 DB round-trips → 2 window query)
  - `GET /api/v1/system/health`: `3475 ms` / `2397 ms` → **`2141–2636 ms`** (6 DB round-trips → 2)
- **Functional & Security Checks:** `duplicate_delivery` & `conflicting_event_id` safe Chaos scenarios **passed**; destructive `worker_failure_recovery`, `POST /api/v1/devices`, `POST /api/v1/rules`, `PUT /api/v1/system/settings/notification-mode`, and `POST /api/v1/incidents/{id}/acknowledge` all returned **`403`** for `demo`; `GET /api/v1/auth/operators` scoped to self; rule dry-run & `pg_trgm` fuzzy search (`"temprature"`) verified live.
- **Google OAuth 2.0:** Implemented with PKCE S256 + RS256 JWKS verification; currently reports `google_oauth_configured: false` awaiting Google Cloud Console credentials.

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
