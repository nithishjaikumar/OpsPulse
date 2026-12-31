# OpsPulse — Zero-Cost Public Deployment & Google OAuth Playbook

This playbook deploys **OpsPulse** publicly at **₹0 / \$0** with **zero credit card required**.

---

## 1. Verified Free-Tier Stack (No Credit Card Required)

| Layer | Provider | Free Limits | Important Limitation |
|---|---|---|---|
| **PostgreSQL** | **Neon** (`neon.tech`) | 0.5–1 GB storage/project, 100 CU-hrs/mo, `pg_trgm` supported, permanent free tier | Suspends after 5m idle (~1s wake-up) |
| **Backend + Embedded Worker + Bounded Simulator** | **Render** (`render.com`, Free Web Service) | HTTPS subdomain, FastAPI/Python, long-lived SSE supported | Spins down after 15m idle (~50s cold wake); **continuous monitoring stops while sleeping** |
| **Frontend** | **Cloudflare Pages** (`pages.dev`) | Unlimited bandwidth, global CDN, auto HTTPS | Static SPA (uses `public/_redirects` for React Router deep links) |

> **Why not Render Postgres?** Render's free PostgreSQL database expires after 30 days. Using **Neon** avoids that expiration completely.

---

## 2. Publish Repository to GitHub

From `d:\OpsPulse` (clean local Git repo ready at HEAD — zero secrets, zero binaries, no PDF):

1. Create an empty repository named **`OpsPulse`** on GitHub (https://github.com/new) — do **not** initialize with README/license.
2. Run:
   ```powershell
   git remote add origin https://github.com/<YOUR_GITHUB_USERNAME>/OpsPulse.git
   git branch -M main
   git push -u origin main
   ```
3. Open the **Actions** tab on GitHub to confirm the **OpsPulse CI** workflow (`.github/workflows/ci.yml`) runs and passes.

---

## 3. Provision Neon PostgreSQL (Free Tier)

1. Sign up/sign in at https://neon.tech (no credit card required).
2. Create project **`opspulse`** (PostgreSQL 16).
3. Copy the pooled/direct connection string:
   `postgresql://USER:PASSWORD@HOST/neondb?sslmode=require`
4. Prepare two env values for Render:
   - `DATABASE_URL`: `postgresql+asyncpg://USER:PASSWORD@HOST/neondb?ssl=require`
   - `DATABASE_SYNC_URL`: `postgresql+psycopg://USER:PASSWORD@HOST/neondb?sslmode=require`

---

## 4. Deploy Backend on Render (Free Web Service)

1. Sign up/sign in at https://render.com (connect your GitHub account).
2. Click **New → Blueprint** and select your **`OpsPulse`** repo — Render reads [render.yaml](../render.yaml) automatically!
   *(Or manually create a **Web Service** on **Free** plan with Root Directory `backend`, Build `pip install .`, Start `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`, Health Check `/health/ready`.)*
3. Set these env vars in Render (secrets generated automatically where marked `generateValue: true`):
   - `DATABASE_URL` = *(Neon asyncpg URL)*
   - `DATABASE_SYNC_URL` = *(Neon psycopg URL)*
   - `ENVIRONMENT` = `production`
   - `DEMO_MODE` = `true`
   - `RUN_EMBEDDED_WORKER` = `true`
   - `RUN_EMBEDDED_SIMULATOR` = `true` *(keeps demo alive independently of your laptop!)*
   - `SEED_KNOWN_LOCAL_ADMIN` = `false` *(prevents `OpsPulse!Local2026` in public env!)*
   - `COOKIE_SECURE` = `true`
   - `CORS_ORIGINS` = `https://<your-pages-project>.pages.dev` *(update after step 5)*
   - `FRONTEND_BASE_URL` = `https://<your-pages-project>.pages.dev` *(update after step 5)*
4. After first deploy succeeds, run the seed script once from Render Shell or locally pointing at Neon (with `SEED_KNOWN_LOCAL_ADMIN=false`):
   ```bash
   python ../scripts/seed/seed_data.py
   ```
   Verify `https://<render-url>/health/ready` returns `{"status":"ready","database":"ok"}`.

---

## 5. Deploy Frontend on Cloudflare Pages (Free Tier)

1. Sign up/sign in at https://dash.cloudflare.com → **Workers & Pages → Create → Pages → Connect to Git**.
2. Select **`OpsPulse`**.
3. Configure build:
   - Framework preset: `Vite`
   - Root directory: `frontend`
   - Build command: `npm run build`
   - Build output directory: `dist`
4. Add environment variable:
   - `VITE_API_BASE_URL` = `https://<your-render-service>.onrender.com`
5. Deploy! Note your live `https://<project>.pages.dev` URL.
6. Go back to Render and update `CORS_ORIGINS` and `FRONTEND_BASE_URL` to match your exact Cloudflare Pages URL, then redeploy Render.

---

## 6. Configure Google Sign-In (OAuth 2.0 + PKCE)

Follow [google-oauth-setup.md](google-oauth-setup.md) using **both** redirect URIs:
- Local: `http://127.0.0.1:8000/api/v1/auth/google/callback`
- Public: `https://<your-render-service>.onrender.com/api/v1/auth/google/callback`

Paste `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` into:
- Your local `.env` (never commit!)
- Render → Environment → Secret variables

---

## 7. Post-Deployment Verification Checklist

- [ ] Open `https://<project>.pages.dev` in an incognito browser window.
- [ ] Click **Explore Demo Workspace (Restricted Role)** → lands on Overview with `DEMO` role badge.
- [ ] Confirm Demo user cannot access admin endpoints (`PUT /api/v1/system/settings/notification-mode` → `403`, destructive Chaos scenarios → `403`).
- [ ] Test **Continue with Google** → provisions least-privilege `viewer` role.
- [ ] Verify live events arrive from embedded simulator (independent of your laptop).
- [ ] Trigger safe Chaos scenarios (`duplicate_delivery`, `correlated_gateway_failure`, `anomaly_detection_check`).
- [ ] Refresh `/incidents` directly to verify `_redirects` SPA routing.
- [ ] Let Render idle for 15+ minutes, reopen URL, verify wake-up and durable queue recovery.

---

## 8. 3–5 Minute Interview Demo Script

1. **Login & Auth Architecture (30s):** Show Google OAuth (PKCE), Argon2id email/password, and restricted one-click Demo Workspace (`RBAC`).
2. **Overview & Live SSE (45s):** Real KPIs, throughput chart, PostgreSQL `LISTEN/NOTIFY` SSE stream (`Live` green badge), `Ctrl+K` fuzzy `pg_trgm` search (`"temprature"`).
3. **Devices & Event Journey (45s):** Show online device with critical incident (connectivity ≠ severity), open an event row → 8-stage Event Journey & rule trace.
4. **Rules Engine & Dry-Run Sandbox (30s):** Edit/trace rule, run zero-mutation dry-run evaluation.
5. **Incidents & Shared-Gateway Correlation (45s):** Show suspected shared-gateway correlation cards (`gw-blr-core 85%`), acknowledge & resolve with audit trail.
6. **Anomaly Detection & Read-Only Replay (30s):** Show `z=118.75σ ANOMALY` on System Health and read-only Replay tab on Events.
7. **Chaos Lab & Architecture (45s):** Run `worker_failure_recovery` / `concurrent_duplicate` live (`16/16 PASSED`), explain strict lock ordering deadlock fix (`300/300` burst, `0` deadlocks), SQLite WAL offline buffer, and zero-cost trade-offs.
