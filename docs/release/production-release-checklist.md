# OpsPulse — Production Release Readiness Checklist (₹0 Stack)

> **Status:** Prepared locally on `integration/atelier-final` — **NOT deployed**. Awaiting explicit owner approval before merging into `main`, pushing, or applying production migrations.

## 1. Existing Production Infrastructure (Reused — ₹0 Additional Cost)
| Layer | Provider | Canonical Identifier / URL | Key Free-Tier Constraints |
| --- | --- | --- | --- |
| Source & CI | GitHub Actions | `https://github.com/nithishjaikumar/OpsPulse` | Public repo, free CI minutes |
| Frontend + Proxy | Cloudflare Pages + Functions | `https://opspulse-e8x.pages.dev` | Unlimited static bandwidth; 100k Function req/day |
| Backend + Workers + Sim | Render Free Web Service | `https://opspulse-api-gh2m.onrender.com` | 512 MB RAM, 750 free hrs/mo, sleeps after ~15m idle (~50s wake-up) |
| Database | Neon Serverless PostgreSQL | Existing `neondb` | 0.5 GB storage, 100 CU-hr/mo compute |
| Identity | Google Cloud OAuth 2.0 | Existing OAuth Client (Testing mode) | Free; test users restricted until OAuth verification |
| External Monitoring | UptimeRobot Free | 2 HTTP(s) monitors (5-min interval) | Alerts on downtime; does **not** guarantee 24/7 uptime |

## 2. Exact Required Production Environment Variables (Render)
*(Keep existing secret values untouched — do not overwrite with empty local values.)*
- `ENVIRONMENT=production`
- `DEMO_MODE=true`
- `SEED_KNOWN_LOCAL_ADMIN=false`
- `RUN_EMBEDDED_WORKER=true`
- `RUN_EMBEDDED_SIMULATOR=true`
- `EMBEDDED_SIMULATOR_INTERVAL_SECONDS=10`
- `COOKIE_SECURE=true`
- `COOKIE_SAMESITE=none` *(rewritten to first-party `SameSite=Lax; Secure; HttpOnly` by `frontend/functions/api/[[path]].ts`)*
- `DATABASE_URL` (`postgresql+asyncpg://...ssl=require`)
- `DATABASE_SYNC_URL` (`postgresql+psycopg://...sslmode=require`)
- `JWT_SECRET_KEY` (existing Render generated secret)
- `DEMO_OPERATOR_PASSWORD` (existing Render generated secret)
- `CORS_ORIGINS=https://opspulse-e8x.pages.dev`
- `FRONTEND_BASE_URL=https://opspulse-e8x.pages.dev`
- `GOOGLE_CLIENT_ID` (existing Render secret — never commit)
- `GOOGLE_CLIENT_SECRET` (existing Render secret — never commit)
- `GOOGLE_REDIRECT_URI=https://opspulse-e8x.pages.dev/api/v1/auth/google/callback` *(same-origin Cloudflare Pages Functions proxy callback)*
- **Optional Admin Demo simulator tuning (defaults are already free-tier safe):**
  - `ADMIN_DEMO_SIM_ENABLED=true`
  - `ADMIN_DEMO_SIM_INTERVAL_SECONDS=11.0`
  - `ADMIN_DEMO_SIM_BATCH_SIZE=4`
  - `ADMIN_DEMO_SIM_SOFT_CAP=650`
  - `ADMIN_DEMO_SIM_TARGET_AFTER_PRUNE=620`
  - `ADMIN_DEMO_MAX_EVENTS_PER_WORKSPACE=800`
  - `MAX_ACTIVE_ADMIN_DEMO_WORKSPACES=15`

## 3. Approved Release Sequence (Execute ONLY After Approval)
1. **Backup production Neon PostgreSQL** (`pg_dump` or Neon point-in-time branch snapshot before any schema change).
2. **Verify migration compatibility:** `0003_eval_workspaces` has already been verified locally on both a fresh DB (`"" → 0003`) and a full `72,235`-event copy (`0002 → 0003 → 0002 → 0003`) with 100% owner data preserved.
3. **Merge & push:** Merge `integration/atelier-final` → `main` (keep tag `v1.0.0-pre-redesign` intact as rollback point), push to `origin/main`.
4. **Verify GitHub Actions CI** passes completely (Ruff, pytest, ESLint, typecheck, Vite build, proxy tests).
5. **Verify Render backend deployment:** `startCommand` runs `alembic upgrade head && uvicorn app.main:app ...`. Confirm:
   - `GET https://opspulse-api-gh2m.onrender.com/health/live` → `200`
   - `GET https://opspulse-api-gh2m.onrender.com/health/ready` → `200 {"status":"ready","database":"ok"}`
   - `GET https://opspulse-api-gh2m.onrender.com/api/v1/auth/providers` → `google_oauth_configured: true`, `admin_demo_enabled: true`
6. **Verify Cloudflare Pages deployment** (`https://opspulse-e8x.pages.dev`) serves the new build and `functions/api/[[path]].ts` proxies `/api/v1/auth/admin-demo`, `/api/v1/stream`, and Google OAuth callbacks cleanly.
7. **Run live smoke verification:**
   - Real Google Sign-In (normal Chrome + Incognito, refresh persistence, logout).
   - Viewer Demo (read-only enforced, SSE `200`).
   - Admin Demo (18 devices, 13 locations, 16 online / 2 offline, live simulator keeps devices online, Chaos Lab succeeds, Reset Demo Workspace works, cross-session isolation confirmed).
   - UptimeRobot monitors remain green (`Up`).
8. **Confirm public demo runs independently of local laptop.**

## 4. Rollback & Recovery Strategy
- **Do NOT blindly downgrade the production DB schema** if a deployment fails (especially if evaluation workspaces already wrote rows).
- **Frontend rollback:** Roll back Cloudflare Pages deployment to the previous production deployment (`444cdd5`) in the Cloudflare dashboard.
- **Backend rollback:** Revert `main` to `v1.0.0-pre-redesign` (`444cdd5`) and redeploy Render, or restore Neon from the pre-release branch snapshot/backup taken in Step 1.
- **Emergency Admin Demo kill-switch:** Set `ADMIN_DEMO_SIM_ENABLED=false` (or `DEMO_MODE=false`) in Render env vars without touching code or DB.
