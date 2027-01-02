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
- **One-click public evaluation:** Open the dashboard and click **Explore Live Demo** (read-only Viewer) or switch to **Administrator → Explore Admin Demo** (isolated 18-device workspace). Local evaluation credentials are stripped from the production bundle (`import.meta.env.DEV` only) and rejected with **`401`** by Render (`SEED_KNOWN_LOCAL_ADMIN=false`).
- **Google OAuth 2.0:** Real Authorization Code + PKCE (`S256`) + RS256 JWKS verification via same-origin callback (`https://opspulse-e8x.pages.dev/api/v1/auth/google/callback`), defaulting new users to **`viewer`**. Because the OAuth consent screen is in **Testing mode**, Google Sign-In is restricted to authorized test users — recruiters and evaluators should use **Explore Live Demo** or **Explore Admin Demo**.
- **Release tags:** `v1.0.0-pre-redesign` (pre-redesign baseline rollback point) · `v2.0.0` (target final release tag, created after final Google Sign-In confirmation).

### Verified Live Production Results (`9212262`, `2027-01-03`)
- **CI & Deploy:** GitHub Actions CI green (`53349002893`), Cloudflare Pages live at https://opspulse-e8x.pages.dev (`index-CwFbnEvk.js`), Render Free backend live at https://opspulse-api-gh2m.onrender.com (Neon PostgreSQL `0003_eval_workspaces`, backup branch `backup-pre-v2-0-0`), all **4** background workers running (`event`, `eval_sim`, `inactivity`, `notification`).
- **Playwright (installed Chromium/Chrome):** Login load **`1,149.8 ms`**, JS heap **`8.73 MB`**, SSE **`200 text/event-stream`** on both Viewer and Admin Demo, hard-reload session persistence **`True`**, explicit logout slot release **`True`**, **`0` console errors**, **`0` page errors**, **`0` failed requests**, overflow-free at `1440×900`, `768×1024`, and `390×844`.
- **Admin Demo 18-Device Fleet & Lifecycle:**
  - `18` devices across `13` distinct locations (`16` actively simulated, `2` deliberately disconnected: `eval-del-01`, `eval-ind-01`).
  - `57`-bucket real PostgreSQL throughput curve (`~606` events seeded via single-RTT SQL batch + PostgreSQL `generate_series()`, preserving genuine SHA-256 hashes, correlated incidents, MTTA/MTTR metrics, and unique per-workspace device keys).
  - Bounded `eval_sim` worker keeps active devices online every `~44s` (`< 60s` inactivity rule) and safely prunes only oldest processed synthetic events (`650 → 620`), reserving `150–180` events for Chaos Lab inside the `800`-event cap.
  - **Lifecycle hardening:** `20`-minute idle expiration (excluding SSE pings), `60`-minute hard TTL, advisory-locked provisioning preventing cap races, session reuse on repeated clicks with an active cookie, single-RTT batched expired-workspace cleanup, and immediate slot release on logout (`401` verified immediately after logout).
- **Before vs. After Performance (`9212262`, cross-region Render US Oregon → Neon Singapore):**
  - Admin Demo provisioning (single warm call): `> 60,000 ms` (original) → `10,019.9 ms` (`04c033d`) → **`3,918.1 ms`** clean / **`4,100.6–4,789.3 ms`** with prior-slot cleanup (**`2.4×` faster**, `-59%` vs `10.0s`; `4,269.0 ms` for two **concurrent** workspaces; `4,077.8 ms` full browser click-to-dashboard)
  - Admin Demo full reset (wipe + re-seed 18 devices & 595 events): **`3,199.1 ms`**
  - Viewer Demo login: **`2,347.6 ms`** (non-Argon2id sentinel + removed redundant flushes)
  - Acknowledge user-perceived feedback & toast: `~6,764 ms` → **`< 60 ms`** optimistic badge + instant in-place `"Acknowledging incident…"` → `"Incident acknowledged"` toast (`3,090 ms` server confirmation)
  - Resolve user-perceived feedback & toast: `~6,255 ms` → **`< 60 ms`** optimistic badge + instant in-place `"Resolving incident…"` → `"Incident resolved"` toast (`3,545 ms` server confirmation)
  - Acknowledge / Resolve API median (`7c1a92f`): Ack `4,335.0 ms` → **`2,935.5 ms`** (`-32%`); Resolve `3,826.0 ms` → **`3,024.1 ms`** (`-21%`)
  - Hover cursor on Ack/Resolve: red `not-allowed` (global pending lock) → **`pointer`** across all other rows and **`cursor-progress`** on the single active row
  - *Zero-cost same-region recommendation (not yet applied):* Warm `/api/v1/auth/providers` (0 SQL queries) takes **`567.9 ms`**, while `GET /api/v1/devices` (1 SQL query) takes **`2,552.8 ms`** and `/health/ready` (`SELECT 1`) takes **`1,483.6 ms`**. This confirms remaining latency is pure cross-oceanic geography (**Render Free US Oregon ↔ Neon Free Singapore**, `~270–350 ms` per SQL packet). Moving **Render Free** to the **Singapore** region (matching existing Neon Singapore, **₹0**, zero DB migration or backup risk) would drop SQL RTT from `~300 ms` → `< 5 ms`, bringing estimated Admin Demo provisioning under **`1 s`** and Ack/Resolve API mutations to **`~200–450 ms`**.
- **Functional & Security Checks:** `duplicate_delivery` & `incident_correlation` Chaos scenarios **`passed`**; reset **`200`** (`18` devices restored); cross-workspace read **`404`**; global settings **`403`**; Viewer Demo writes **`403`**; known local admin credentials rejected **`401`**; first-party cookie rewrite **`HttpOnly; Secure; SameSite=Lax`** verified.
- **Google OAuth 2.0:** `google_oauth_configured: true` via Cloudflare same-origin proxy (`302` → `accounts.google.com`, PKCE `S256`, `state`, `nonce`, callback `https://opspulse-e8x.pages.dev/api/v1/auth/google/callback`); consent screen is in Testing mode (authorized test users only — recruiters use **Explore Live Demo** or **Explore Admin Demo**).

### Production Screenshots (`v2.0.0`)

| Viewer Login (Porcelain Light) | Admin Login + Torch Beam (Obsidian Dark) |
|---|---|
| ![Viewer Login](docs/release/screenshots-production/01-prod-login-viewer-light.png) | ![Admin Login Dark](docs/release/screenshots-production/03-prod-login-admin-dark.png) |

| Admin Demo Overview (Porcelain Light) | Admin Demo Overview (Obsidian Dark) |
|---|---|
| ![Admin Demo Light](docs/release/screenshots-production/06-prod-admin-demo-overview-light.png) | ![Admin Demo Dark](docs/release/screenshots-production/07-prod-admin-demo-overview-dark.png) |

| 18-Device Fleet Across 13 Locations | System Health (4 Live Workers) |
|---|---|
| ![18-Device Fleet](docs/release/screenshots-production/08-prod-admin-demo-devices-18.png) | ![System Health](docs/release/screenshots-production/10-prod-admin-demo-health.png) |

| Mobile Responsive (390×844) |
|---|
| ![Mobile Admin Demo](docs/release/screenshots-production/11-prod-mobile-admin-demo-light.png) |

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
