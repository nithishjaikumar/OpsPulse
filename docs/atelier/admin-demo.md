# OpsPulse Atelier — Admin Demo & Workspace Isolation Guide

OpsPulse Atelier exposes **three distinct access experiences** while keeping total additional cost at **₹0 / \$0**:

| Access Mode | Entry Point | Role | Purpose | Isolation & Limits |
|---|---|---|---|---|
| **Viewer** | Login → **Viewer** tab → **Explore Live Demo** or **Continue with Google** | `demo` / `viewer` | **Observe the system** | Read-only monitoring, Rule Sandbox, safe Chaos Lab subset. |
| **Admin Demo** | Login → **Administrator** tab → **Explore Admin Demo →** | `admin_demo` | **Experience the system** | Credential-free, server-provisioned `eval-<12 hex>` workspace with real DB, worker, rules, incidents, SSE, and Chaos Lab. |
| **Administrator** | Login → **Administrator** tab → Email/Username + Password | `admin` | **Control the system** | Full authenticated owner permissions on `workspace_id='default'`. |

---

## Evaluator Quick Start (No Credentials Required)

1. Open **http://localhost:5174** (defaults to **Viewer** mode).
2. Click **Administrator** in the top-right access-mode selector (triggers the champagne-gold directional torch sweep).
3. Click **Explore Admin Demo →** below the sign-in button.
4. Confirm the **`ADMIN DEMO`** dashed champagne badge in the sidebar and **`Evaluation Workspace`** pill in the top header.
5. Open **Incidents** → acknowledge and resolve an incident (watch occurrence counts `×3`, timestamps, and MTTA/MTTR update live).
6. Open **Rules** → create, edit, toggle, or dry-run a rule in the **Rule Sandbox**.
7. Open **Chaos Lab** → execute workspace-scoped scenarios (`duplicate_delivery`, `out_of_order_delivery`, `event_burst`, `incident_correlation`, etc.).
8. Open **Settings** → **Reset Demo Workspace** to restore your evaluation sandbox at any time.

---

## Isolation & Security Architecture

- **Database Schema (Migration `0003_eval_workspaces`):**
  - Added `evaluation_workspaces` (`id`, `status`, `created_at`, `expires_at`, `last_active_at`, `last_reset_at`, `reset_count`).
  - Added `workspace_id VARCHAR(64) NOT NULL DEFAULT 'default'` (indexed) across all 13 tenant-scoped tables: `operators`, `devices`, `device_connection_history`, `events`, `event_jobs`, `rules`, `incidents`, `incident_correlations`, `incident_events`, `rule_evaluations`, `notification_outbox`, `notifications`, and `activity_log`.
  - Converted unique constraints and FKs to composite `(workspace_id, device_id)` / `(workspace_id, device_id, event_id)` / `(workspace_id, name)` / partial unique index `(workspace_id, device_id, rule_id)`.
- **Server-Side Authority:**
  - `POST /api/v1/auth/admin-demo` generates `eval-<12 hex>` server-side, seeds a bounded realistic dataset (5 devices, 4 rules, open/acknowledged/resolved incidents, historical delayed event, retryable sample job, in-app notifications), and issues an `HttpOnly` JWT carrying `role="admin_demo"` and `wid="eval-..."`.
  - `get_current_operator()` validates `(Operator.id, Operator.workspace_id)` **and** checks `evaluation_workspaces.expires_at > now()` on every request.
  - Client-supplied workspace IDs are **never** accepted. Cross-workspace ID lookups return **`404`**.
  - Device ingestion (`verify_device_api_key`) matches `(device_id, api_key_hash)` so evaluation API keys can never authorize writes to protected `'default'` devices.
- **SSE & Background Workers:**
  - `publish_realtime(..., workspace_id=ws)` attaches `workspace_id` to PostgreSQL `NOTIFY` envelopes; `RealtimeBroker.broadcast_local()` delivers strictly to matching subscribers and strips `workspace_id` before sending to the browser.
  - Event, inactivity, and notification workers skip expired workspaces, enforce per-workspace rules, and run `cleanup_expired_workspaces()` periodically (~every 60s). Evaluation notifications are strictly **simulated in-app only** (never SMTP).
- **Restricted Global Actions (403 for `admin_demo`):**
  - `PUT /api/v1/system/settings/notification-mode`
  - `PATCH /api/v1/auth/me/preferences`
  - `POST /api/v1/simulation/run/worker_failure_recovery`
  - `POST /api/v1/simulation/run/notification_failure_retry`
  - No privilege promotion, owner data access, credential rotation on protected devices, or shared worker control.

---

## Free-Tier Resource Bounds (`backend/app/core/config.py`)

| Setting | Default | Purpose |
|---|---|---|
| `ADMIN_DEMO_SESSION_EXPIRE_MINUTES` | `60` | Automatic expiry of evaluation workspace & token |
| `MAX_ACTIVE_ADMIN_DEMO_WORKSPACES` | `15` | Caps concurrent evaluation sandboxes (`503` when full) |
| `ADMIN_DEMO_MAX_DEVICES_PER_WORKSPACE` | `20` | Prevents device bloat |
| `ADMIN_DEMO_MAX_RULES_PER_WORKSPACE` | `25` | Prevents rule bloat |
| `ADMIN_DEMO_MAX_EVENTS_PER_WORKSPACE` | `800` | Caps storage inside Neon free tier (initial 56m baseline ~603 events across 18 devices) |
| `ADMIN_DEMO_SIM_ENABLED` | `true` | Enables single-loop bounded simulator for active `eval-*` workspaces |
| `ADMIN_DEMO_SIM_INTERVAL_SECONDS` | `11.0` | Gentle tick cadence (`4` devices/tick → all 16 active devices report every ~44s, `< 60s` inactivity rule) |
| `ADMIN_DEMO_SIM_SOFT_CAP` | `650` | Prunes oldest eligible processed synthetic/baseline events back to `620`, preserving `150–180` reserved events for Chaos Lab |
| `ADMIN_DEMO_CREATE_RATE_LIMIT_PER_MIN` | `10` | Per-IP workspace creation rate limit |
| `ADMIN_DEMO_RESET_RATE_LIMIT_PER_MIN` | `6` | Per-workspace reset rate limit |
| `ADMIN_DEMO_CHAOS_RATE_LIMIT_PER_MIN` | `20` | Per-workspace Chaos Lab rate limit |

### Telemetry Simulation Opt-In & Safe Retention
- The single-loop `eval_workspace_worker` runs inside the existing worker process (or API lifespan when `RUN_EMBEDDED_WORKER=true`), guarded by a PostgreSQL transaction-scoped advisory lock (`pg_try_advisory_xact_lock`) so duplicate simulator ticks never occur.
- Only enabled non-chaos devices inside active, unexpired `eval-*` workspaces with explicit `metadata_json.simulate_telemetry = true` receive simulated telemetry. The 2 intentionally disconnected demo devices (`eval-del-01`, `eval-ind-01`) and newly registered user devices default to `false` and remain honestly `offline`/`unknown` until real events arrive (or `simulate_telemetry: true` is explicitly set).
- `prune_workspace_events()` strictly scopes to `eval-*` workspaces (refuses `'default'`), removes only oldest processed `baseline_history` / `eval_workspace_simulator` events, and **never** deletes pending/processing events, active/retry/DLQ jobs, incident-linked evidence, matched rule-evaluation records, or user/Chaos Lab events.
- Expired workspaces are automatically purged every ~5 ticks and their in-memory cursors dropped — zero orphan tasks or leaks.

---

## Migration, Deployment & Rollback Plan

1. **Before deploying to Neon/Render/Cloudflare:**
   - Take a Neon branch/snapshot or `pg_dump` backup.
   - Run `alembic upgrade head` (applies `0003_eval_workspaces`, backfilling all existing records to `workspace_id='default'`).
   - Deploy Render backend (ensure `DEMO_MODE=true`, `SEED_KNOWN_LOCAL_ADMIN=false`, `RUN_EMBEDDED_WORKER=true`, `RUN_EMBEDDED_SIMULATOR=true`).
   - Deploy Cloudflare Pages frontend (same-origin `/api/*` proxy continues working unchanged).
2. **Rollback Plan:**
   - Set `DEMO_MODE=false` or revert Render/Cloudflare to `v1.0.0-pre-redesign` / `ddd2b6e`.
   - If rolling back schema: `alembic downgrade 0002_auth_intelligence_search` (safely deletes only `WHERE workspace_id <> 'default'` before restoring original global constraints; owner `'default'` records remain intact).
   - Local Atelier backup saved at `D:\OpsPulse-Atelier\.local\opspulse_atelier_pre_0003.sql`.

---

## Known Limitations
- Google OAuth is intentionally unconfigured in isolated local Atelier (empty env vars; production OAuth remains untouched).
- `ADMIN DEMO` sessions intentionally have no long-lived refresh token; they persist cleanly across hard reloads via their `HttpOnly` `opspulse_access` cookie until the 60-minute workspace expiry.
- In-memory per-process rate limiters reset on API restart (appropriate for single-instance free-tier hosting).
- No video recording generated locally (`ffmpeg` is not installed); sequential PNG captures verify the torch transition and workflows.
