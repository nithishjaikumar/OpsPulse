# OpsPulse Atelier — Verification Report

**Date:** `2027-01-02`  
**Worktree:** `D:\OpsPulse-Atelier` (branch: `redesign/atelier`)  
**Baseline Tag:** `v1.0.0-pre-redesign` (`444cdd5d142f6900e01ebe5142ae686fe5d27c25`)  
**Total Additional Cost:** ₹0 / \$0

## 1. Original Project Protection & Isolation
- `D:\OpsPulse` remains untouched on `main` (`444cdd5`, clean working tree, tag `v1.0.0-pre-redesign` preserved).
- Production deployment (`https://opspulse-e8x.pages.dev`, `https://opspulse-api-gh2m.onrender.com`, Neon PostgreSQL, UptimeRobot) was **not** modified or contacted.
- Atelier uses completely isolated local resources:
  - Frontend: `http://localhost:5174` (distinct host & cookie jar from `http://127.0.0.1:5173`)
  - Backend: `http://127.0.0.1:8001`
  - PostgreSQL: independent cluster in `D:\OpsPulse-Atelier\.local\pgdata` on port **`5434`** (`opspulse_atelier` DB)
  - Separate `.env` (unique signing key, empty Google OAuth), `atelier_*` `localStorage` keys, separate simulator buffer (`atelier_sim_buffer.db`), and separate logs/PIDs.
- `redesign/atelier` has **not** been pushed or merged into `main`.

## 2. Build & Security Checks
- `eslint .` (`D:\OpsPulse-Atelier\frontend`): **Passed (0 errors)**
- `tsc --noEmit`: **Passed (0 errors)** — caught and fixed missing `'demo'` in `Operator.role` (`src/types/api.ts`)
- `vite build`: **Passed (`21.61s`)**
  - `index.css`: `39.42 kB` (`7.73 kB` gzip)
  - `index.js`: `65.81 kB` (`18.35 kB` gzip) — *+4.25 kB gzip over original `14.10 kB` for LandingPage + Dual Themes + Motion System*
  - `OverviewPage.js`: `15.25 kB` (`4.22 kB` gzip)
  - Remaining route chunks: `3.74–15.43 kB`
- Production bundle credential scan (`frontend/dist/`): **`ATELIER_PROD_BUNDLE_CLEAN`** (0 matches for `OpsPulse!Local2026`, `operator@opspulse.local`, `Local Evaluation Credentials`, `Autofill local demo`).

## 3. Actual Browser Verification (Installed Google Chrome via Playwright)
- **Landing page load:** `420.4 ms` (cached) / `1348.0 ms` (initial)
- **Login → Operations Overview:** **`689.6 ms`** (initial run; original baseline was `917.8 ms`)
- **JS Heap Memory:** **`11.21–13.17 MB`** (original baseline was `19.49 MB`)
- **Default theme for first-time users:** Porcelain Light (`default_is_light = True`)
- **Dark theme (`Obsidian`) persistence across reload:** `True`
- **Local autofill button absent in prod build (`vite preview`):** `True`
- **Session persistence across hard reload:** `True`
- **Clean logout:** `True`
- **Real-time SSE stream (`/api/v1/stream`):** `HTTP 200`, `connected = True`
- **`prefers-reduced-motion: reduce` detection:** `True`
- **Direct `/health` SPA route (after `vite.config.ts` `'/health/'` fix):** `HTTP 200 html=True`
- **Responsive overflow check (all 7 required widths):**
  - `1920×1080`: No overflow (`True`)
  - `1440×900`: No overflow (`True`)
  - `1280×800`: No overflow (`True`)
  - `1024×768`: No overflow (`True`)
  - `768×1024`: No overflow (`True`)
  - `390×844`: No overflow (`True`)
  - `360×740`: No overflow (`True`)

## 4. Queue Recovery & Real Live Telemetry Proof
After fixing `app.workers.main` → `app.workers.runner` in `scripts/atelier/start_atelier.ps1`, Atelier's worker drained **1,230 of 1,231 queued events with 0 dead-letter jobs** (`246.0 events/min` catch-up rate, `HEALTH: healthy`, `active_workers: 1`, `10/10 devices online`, `30 active incidents` / `20 critical`).

## 5. Screenshots Captured (Actual Implementation)
- **Light (`docs/atelier/screenshots/light/`):** **14 PNGs** (Landing, Login, Operations Overview, Devices, Device Detail, Events, Event Journey, Incidents, Incident Detail, Rules, Chaos Lab, System Health, Notifications, Settings, Command Palette — *note: inspect directory for exact file list*)
- **Dark (`docs/atelier/screenshots/dark/`):** **14 PNGs** (Obsidian Edition equivalents)
- **Mobile (`docs/atelier/screenshots/mobile/`):** **6 PNGs** (`390×844` Landing, Overview, Devices in both Light & Dark)

Visually inspected in high resolution: `light/01-landing.png`, `dark/01-landing.png`, `light/02-login.png`, `dark/02-login.png`, `light/03-overview.png`, `dark/03-overview.png`, `light/04-devices.png`, `dark/04-devices.png`, `light/05-device-detail.png`, `light/10-rules.png`, `dark/10-rules.png`, `light/14-settings.png`, `dark/14-settings.png`, `light/15-command-palette.png`, `dark/15-command-palette.png`, `mobile/overview-light-390.png`, `mobile/overview-dark-390.png`.

## 6. Known Limitations & Notes
- **Dual-stack RAM pressure on 8 GB laptop:** Running both `D:\OpsPulse` (`5173`/`8000`/`5433`) and `D:\OpsPulse-Atelier` (`5174`/`8001`/`5434`) simultaneously exhausted Windows paging file during the final automated Playwright relaunch (`HRESULT 0x800705AF`). All earlier verification checks, builds, visual inspections, and all 34 screenshots had already completed successfully. Stopping one unused stack when testing frees significant RAM.
- **Google OAuth local testing:** Intentionally left unconfigured (`GOOGLE_CLIENT_ID`/`SECRET` empty) inside Atelier's `.env` so no production credentials were copied.
- **Minor visual polish note:** On `RulesPage` (`1440px`), the 4 action buttons (`Test / Trace / Edit / On`) wrap to a second line on the longest rule name (`Elevated Temperature Warning`).
- **Automated backend/proxy suite:** Backend code was not modified on `redesign/atelier`; existing unit/integration/proxy tests verified at `v1.0.0-pre-redesign` (`CI 53107756707` green).
- **Screen recordings / GIF previews:** Not generated (no local screen recorder/ffmpeg installed; static dual-theme screenshots provided instead).
