# OpsPulse Atelier — Isolated Local Development Guide

## Isolation Architecture

OpsPulse Atelier runs inside an **independent Git worktree** and **independent local runtime** so the original `D:\OpsPulse` project and production deployments (`opspulse-e8x.pages.dev` / `opspulse-api-gh2m.onrender.com` / Neon) are **never modified or contacted**.

| Resource | Original `D:\OpsPulse` | Atelier `D:\OpsPulse-Atelier` |
|---|---|---|
| Git branch | `main` (`444cdd5`, tag `v1.0.0-pre-redesign`) | `redesign/atelier` |
| Frontend URL | `http://127.0.0.1:5173` | **`http://localhost:5174`** *(distinct origin & cookie jar!)* |
| Backend API | `http://127.0.0.1:8000` | **`http://127.0.0.1:8001`** |
| PostgreSQL cluster | `127.0.0.1:5433` (`opspulse`) | **`127.0.0.1:5434` (`opspulse_atelier`)** |
| Env file | `D:\OpsPulse\.env` | `D:\OpsPulse-Atelier\.env` *(unique secret, empty Google OAuth)* |
| `localStorage` keys | `opspulse_*` | **`atelier_*`** (`atelier_theme_pref`, `atelier_session_hint`, `atelier_sidebar_collapsed`) |
| Simulator buffer | `D:\OpsPulse\.local\sim_buffer.db` | `D:\OpsPulse-Atelier\.local\atelier_sim_buffer.db` |
| Logs & PIDs | `D:\OpsPulse\.local\` | `D:\OpsPulse-Atelier\.local\logs\` & `pids.json` |

## Starting & Stopping Atelier

```powershell
# Start isolated PostgreSQL (5434), Alembic, Seed, API (8001), Worker, Frontend (5174), Simulator
powershell -ExecutionPolicy Bypass -File D:\OpsPulse-Atelier\scripts\atelier\start_atelier.ps1 -WithSimulator

# Or use Vite hot-reload dev mode (shows DEV-only local credential card on /login)
powershell -ExecutionPolicy Bypass -File D:\OpsPulse-Atelier\scripts\atelier\start_atelier.ps1 -WithSimulator -DevFrontend

# Stop ONLY Atelier processes (leaves original OpsPulse on 5173/8000/5433 untouched)
powershell -ExecutionPolicy Bypass -File D:\OpsPulse-Atelier\scripts\atelier\stop_atelier.ps1
```

## Access (Isolated Local Only)
- **Login & Preview:** `http://localhost:5174` *(defaults to **Viewer** mode; top-right switches to **Administrator**)*
- **Swagger API Docs:** `http://127.0.0.1:8001/docs`
- **Viewer Demo (Read-only):** Login → **Viewer** → **Explore Live Demo →**
- **Admin Demo (Isolated Interactive Sandbox, no credentials):** Login → **Administrator** → **Explore Admin Demo →** *(see [admin-demo.md](admin-demo.md))*
- **Local Owner Administrator:** Login → **Administrator** → enter local `DEMO_OPERATOR_EMAIL` / `DEMO_OPERATOR_PASSWORD` from `D:\OpsPulse-Atelier\.env`.

## Safely Removing Atelier (If Discarded)
```powershell
powershell -ExecutionPolicy Bypass -File D:\OpsPulse-Atelier\scripts\atelier\stop_atelier.ps1
git -C D:\OpsPulse worktree remove D:\OpsPulse-Atelier --force
git -C D:\OpsPulse branch -D redesign/atelier
```
Original `D:\OpsPulse`, tag `v1.0.0-pre-redesign`, and live production remain completely unaffected.

## Future Merge Procedure (Only After Explicit Approval)
1. Visually review both Porcelain (Light) and Obsidian (Dark) editions locally on `http://localhost:5174`.
2. Commit Atelier changes on `redesign/atelier`.
3. Rebase or merge into `main` inside `D:\OpsPulse` only when explicitly approved (never overwrite `.env` or production configs).
4. Push `main` so GitHub Actions CI, Cloudflare Pages, and Render verify and deploy together.
