"""Phase 10 Visual Regression & Full E2E Verification for integrated OpsPulse (5173/8000).

Captures screenshots in docs/integration/screenshots/ and verifies:
- Source parity hashes between D:/OpsPulse and D:/OpsPulse-Atelier for transferred UI files
- Login (Viewer/Admin Light/Dark) + Torch switch + Admin Demo 18-device fleet
- Overview graph in all 6 mode/theme combinations (Viewer, Admin Demo, Admin x Light/Dark)
- Key operational pages (Devices, Device Detail, Events, Incidents, Rules, Chaos Lab, Health, Notifications, Settings, Mobile)
- SSE connectivity, workspace isolation, zero console/page/HTTP errors, overflow checks
- Admin Demo DB storage footprint & provision latency
Never prints credentials, tokens, or secrets.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

BASE = "http://localhost:5173"
API = "http://127.0.0.1:8000"
ROOT = Path(r"D:\OpsPulse")
ATELIER = Path(r"D:\OpsPulse-Atelier")
OUT = ROOT / "docs" / "integration" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)


def _load_env(root: Path) -> dict[str, str]:
    vals: dict[str, str] = {}
    env_file = root / ".env"
    if env_file.exists():
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip()
    return vals


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _source_parity() -> dict:
    # Compare all Atelier UI/asset files excluding the 4 deliberately adjusted integration files
    rel_paths = [
        "frontend/public/assets/atelier-dark-hero.jpg",
        "frontend/public/assets/atelier-light-hero.jpg",
        "frontend/src/App.tsx",
        "frontend/src/components/AccessModeSwitch.tsx",
        "frontend/src/components/AtelierBrand.tsx",
        "frontend/src/components/CommandPalette.tsx",
        "frontend/src/components/ui.tsx",
        "frontend/src/features/EventJourneyDrawer.tsx",
        "frontend/src/layouts/AppShell.tsx",
        "frontend/src/pages/ChaosLabPage.tsx",
        "frontend/src/pages/DeviceDetailPage.tsx",
        "frontend/src/pages/DevicesPage.tsx",
        "frontend/src/pages/IncidentDetailPage.tsx",
        "frontend/src/pages/IncidentsPage.tsx",
        "frontend/src/pages/LoginPage.tsx",
        "frontend/src/pages/NotificationsPage.tsx",
        "frontend/src/pages/OverviewPage.tsx",
        "frontend/src/pages/RulesPage.tsx",
        "frontend/src/pages/SettingsPage.tsx",
        "frontend/src/pages/SystemHealthPage.tsx",
        "frontend/src/styles/index.css",
        "frontend/src/types/api.ts",
        "frontend/src/utils/permissions.ts",
        "frontend/tailwind.config.js",
    ]
    identical = []
    differing = []
    for rp in rel_paths:
        a = ROOT / rp
        b = ATELIER / rp
        if a.exists() and b.exists() and _sha256(a) == _sha256(b):
            identical.append(rp)
        else:
            differing.append(rp)
    return {
        "checked": len(rel_paths),
        "identical_count": len(identical),
        "differing_files": differing,
    }


def _api_checks(admin_email: str, admin_pw: str) -> dict:
    with httpx.Client(base_url=API, timeout=20.0) as client:
        # 1. Providers check
        providers = client.get("/api/v1/auth/providers").json()

        # 2. Provision fresh Admin Demo workspace & measure latency
        t0 = time.perf_counter()
        ad = client.post("/api/v1/auth/admin-demo")
        provision_ms = round((time.perf_counter() - t0) * 1000, 1)
        assert ad.status_code == 200, ad.text
        ad_data = ad.json()
        ws = ad_data["operator"]["workspace_id"]
        ad_hdr = {"Authorization": f"Bearer {ad_data['access_token']}"}

        t1 = time.perf_counter()
        ad_m = client.get("/api/v1/system/metrics", headers=ad_hdr).json()
        metrics_ms = round((time.perf_counter() - t1) * 1000, 1)

        devs = client.get("/api/v1/devices?page=1&page_size=50", headers=ad_hdr).json()["items"]
        locs = sorted({d["location"] for d in devs})
        online_cnt = sum(1 for d in devs if d["connection_status"] == "online")
        offline_cnt = sum(1 for d in devs if d["connection_status"] == "offline")
        unknown_cnt = sum(1 for d in devs if d["connection_status"] == "unknown")
        all_have_last_contact = all(d["last_contact_at"] is not None for d in devs)

        # 3. Real Admin
        adm = client.post("/api/v1/auth/login", json={"identifier": admin_email, "password": admin_pw})
        assert adm.status_code == 200, adm.text
        adm_hdr = {"Authorization": f"Bearer {adm.json()['access_token']}"}
        adm_devs = [d["device_id"] for d in client.get("/api/v1/devices?page=1&page_size=50", headers=adm_hdr).json()["items"]]
        adm_m = client.get("/api/v1/system/metrics", headers=adm_hdr).json()

        # Isolation check
        isolation_clean = (
            all(not d["device_id"].startswith("dev-") for d in devs)
            and all(not did.startswith("eval-") for did in adm_devs)
        )

        # Throughput series stats
        def _stats(series: list[dict]) -> dict:
            if not series:
                return {"buckets": 0}
            vals = [b["received"] for b in series]
            return {
                "buckets": len(series),
                "min": min(vals),
                "max": max(vals),
                "last": vals[-1],
                "sum_received": sum(vals),
            }

        # Live Chaos Lab check inside Admin Demo
        before = ad_m["events"]["total_received"]
        cr = client.post("/api/v1/simulation/run/incident_correlation", headers=ad_hdr)
        assert cr.status_code == 200 and cr.json()["status"] == "passed", cr.text
        ad_m2 = client.get("/api/v1/system/metrics", headers=ad_hdr).json()
        after = ad_m2["events"]["total_received"]

        return {
            "providers": providers,
            "workspace_id": ws,
            "provision_ms": provision_ms,
            "metrics_ms": metrics_ms,
            "devices": {
                "total": len(devs),
                "online": online_cnt,
                "offline": offline_cnt,
                "unknown": unknown_cnt,
                "locations_count": len(locs),
                "locations": locs,
                "all_derived_from_accepted_events": all_have_last_contact,
            },
            "admin_demo_series": _stats(ad_m.get("throughput_series", [])),
            "admin_series": _stats(adm_m.get("throughput_series", [])),
            "admin_total_devices": adm_m["devices"]["total"],
            "isolation_clean": isolation_clean,
            "chaos_live_delta": after - before,
        }


def _wait_overview(page) -> None:
    page.get_by_text("Operations Overview").first.wait_for(state="visible", timeout=20000)
    page.get_by_text("Event Throughput (Last 60m)").wait_for(state="visible", timeout=15000)
    page.locator(".recharts-area-curve").first.wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(1200)


def _set_theme(page, target: str) -> None:
    page.get_by_role("button", name="Dark theme" if target == "dark" else "Light theme").click()
    page.wait_for_timeout(550)


def _snap(page, path: Path) -> None:
    try:
        page.screenshot(path=str(path), animations="allow", timeout=30000)
    except OSError:
        page.wait_for_timeout(800)
        page.screenshot(path=str(path), animations="allow", timeout=30000)
    except RuntimeError:
        page.wait_for_timeout(800)
        page.screenshot(path=str(path), animations="allow", timeout=30000)


def main() -> int:
    env = _load_env(ROOT)
    admin_email = env.get("DEMO_OPERATOR_EMAIL", "operator@opspulse.local")
    admin_pw = env.get("DEMO_OPERATOR_PASSWORD", "")
    assert admin_pw, "DEMO_OPERATOR_PASSWORD missing in D:\\OpsPulse\\.env"

    parity = _source_parity()
    api_report = _api_checks(admin_email, admin_pw)

    exe = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[dict] = []
    sse_status: dict[str, dict] = {}
    overflow_ok: dict[str, bool] = {}

    def _wire(page, label: str):
        sse_status[label] = {"connected": False, "status": None}
        page.on("console", lambda m: console_errors.append(f"[{label}] {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(f"[{label}] {e}"))

        def on_resp(resp):
            if "/api/v1/stream" in resp.url:
                sse_status[label] = {"connected": resp.status == 200, "status": resp.status}
            if resp.status >= 400 and "auth/refresh" not in resp.url and "favicon" not in resp.url:
                failed_requests.append({"label": label, "url": resp.url, "status": resp.status})

        page.on("response", on_resp)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=exe, args=["--disable-dev-shm-usage", "--disable-gpu"])

        # ---- 1. Login screens + Viewer Light/Dark ----
        ctx_v = browser.new_context(viewport={"width": 1440, "height": 900})
        pv = ctx_v.new_page()
        _wire(pv, "viewer")
        pv.goto(BASE, wait_until="domcontentloaded")
        pv.get_by_role("heading", name="Stay informed.").wait_for(state="visible", timeout=15000)
        pv.wait_for_timeout(450)
        _snap(pv, OUT / "01-login-viewer-light.png")

        pv.locator("#access-tab-admin").click()
        pv.wait_for_timeout(850)
        _snap(pv, OUT / "02-login-admin-light.png")

        _set_theme(pv, "dark")
        _snap(pv, OUT / "03-login-admin-dark.png")
        pv.locator("#access-tab-viewer").click()
        pv.wait_for_timeout(850)
        _snap(pv, OUT / "04-login-viewer-dark.png")

        _set_theme(pv, "light")
        pv.get_by_role("button", name="Explore Live Demo").click()
        _wait_overview(pv)
        _snap(pv, OUT / "05-overview-viewer-light.png")
        _set_theme(pv, "dark")
        _snap(pv, OUT / "06-overview-viewer-dark.png")
        ctx_v.close()

        # ---- 2. Admin Demo (18-device fleet) — Overview + ALL key pages + Mobile ----
        ctx_ad = browser.new_context(viewport={"width": 1440, "height": 900})
        pad = ctx_ad.new_page()
        _wire(pad, "admin_demo")
        pad.goto(BASE, wait_until="domcontentloaded")
        pad.locator("#access-tab-admin").click()
        pad.wait_for_timeout(750)
        pad.get_by_role("button", name="Explore Admin Demo").click()
        _wait_overview(pad)
        _snap(pad, OUT / "07-overview-admin-demo-light.png")
        _set_theme(pad, "dark")
        _snap(pad, OUT / "08-overview-admin-demo-dark.png")
        _set_theme(pad, "light")

        # Key pages
        for slug, wait_txt, fname in [
            ("/devices", "Device Fleet", "09-admin-demo-devices-18.png"),
            ("/events", "Event Explorer", "10-admin-demo-events.png"),
            ("/incidents", "Incident Center", "11-admin-demo-incidents.png"),
            ("/rules", "Dynamic Rules Engine", "12-admin-demo-rules.png"),
            ("/chaos", "Chaos Engineering Lab", "13-admin-demo-chaos.png"),
            ("/health", "System Health & Queue Diagnostics", "14-admin-demo-health.png"),
            ("/notifications", "Notification Center", "15-admin-demo-notifications.png"),
            ("/settings", "Reset Demo Workspace", "16-admin-demo-settings.png"),
        ]:
            pad.locator(f"nav a[href='{slug}']").first.click()
            pad.get_by_text(wait_txt).first.wait_for(state="visible", timeout=15000)
            pad.wait_for_timeout(650)
            _snap(pad, OUT / fname)

        # Mobile checks
        pad.locator("nav a[href='/']").first.click()
        _wait_overview(pad)
        for w, h in [(1440, 900), (1024, 768), (768, 1024), (390, 844), (360, 740)]:
            pad.set_viewport_size({"width": w, "height": h})
            pad.wait_for_timeout(250)
            overflow_ok[f"{w}x{h}"] = pad.evaluate(
                "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
            )
        pad.set_viewport_size({"width": 390, "height": 844})
        pad.wait_for_timeout(400)
        _snap(pad, OUT / "17-mobile-admin-demo-overview.png")
        ctx_ad.close()

        # ---- 3. Real Administrator — Light & Dark Overview ----
        ctx_adm = browser.new_context(viewport={"width": 1440, "height": 900})
        padm = ctx_adm.new_page()
        _wire(padm, "admin")
        padm.goto(BASE, wait_until="domcontentloaded")
        padm.locator("#access-tab-admin").click()
        padm.wait_for_timeout(750)
        padm.locator("#identifier").fill(admin_email)
        padm.locator("#password").fill(admin_pw)
        padm.get_by_role("button", name="Sign in as Administrator").click()
        _wait_overview(padm)
        _snap(padm, OUT / "18-overview-admin-light.png")
        _set_theme(padm, "dark")
        _snap(padm, OUT / "19-overview-admin-dark.png")
        ctx_adm.close()

        browser.close()

    # Measure storage footprint of the newly created 18-device workspace
    import psycopg

    dsn = env["DATABASE_SYNC_URL"].replace("postgresql+psycopg://", "postgresql://")
    ws_id = api_report["workspace_id"]
    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT table_name FROM information_schema.columns WHERE table_schema='public' AND column_name='workspace_id' ORDER BY table_name"
        )
        tbls = [r[0] for r in cur.fetchall()]
        tot_bytes = 0
        breakdown = {}
        for t in tbls:
            cur.execute(f"SELECT count(*), COALESCE(sum(pg_column_size({t}.*)),0) FROM {t} WHERE workspace_id=%s", (ws_id,))
            c, b = cur.fetchone()
            if c:
                breakdown[t] = {"rows": c, "kb": round(b / 1024, 1)}
            tot_bytes += b

    report = {
        "source_parity": parity,
        "api": api_report,
        "storage": {
            "total_kb": round(tot_bytes / 1024, 1),
            "max_15_workspaces_mb": round(tot_bytes * 15 / 1024 / 1024, 2),
            "breakdown": breakdown,
        },
        "sse": sse_status,
        "overflow_ok": overflow_ok,
        "console_errors": console_errors,
        "page_errors": page_errors,
        "failed_requests": failed_requests,
        "screenshots_count": len(list(OUT.glob("*.png"))),
    }
    (ROOT / "docs" / "integration" / "verify-results.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, indent=2))
    failed = (
        bool(console_errors)
        or bool(page_errors)
        or bool(failed_requests)
        or not api_report["isolation_clean"]
        or not api_report["devices"]["all_derived_from_accepted_events"]
        or api_report["devices"]["total"] != 18
        or api_report["devices"]["locations_count"] != 13
        or not all(overflow_ok.values())
        or not all(v["connected"] for v in sse_status.values())
        or api_report["admin_demo_series"]["buckets"] < 50
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
