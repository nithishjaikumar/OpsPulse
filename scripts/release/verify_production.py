"""Non-destructive live production verification for OpsPulse v2.0.0.

Tests through the canonical Cloudflare Pages same-origin proxy (https://opspulse-e8x.pages.dev)
and direct Render health endpoints (https://opspulse-api-gh2m.onrender.com).
Never modifies owner workspace data, never prints secrets.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
from playwright.sync_api import sync_playwright

FE = os.environ.get("OPSPULSE_FE_URL", "https://opspulse-e8x.pages.dev").rstrip("/")
API = os.environ.get("OPSPULSE_API_URL", "https://opspulse-api-gh2m.onrender.com").rstrip("/")
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "release" / "screenshots-production"
OUT.mkdir(parents=True, exist_ok=True)


def _snap(page, path: Path) -> None:
    try:
        page.screenshot(path=str(path), animations="allow", timeout=30000)
    except (OSError, RuntimeError):
        page.wait_for_timeout(800)
        page.screenshot(path=str(path), animations="allow", timeout=30000)


async def _safe_logout(c: httpx.AsyncClient, token: str) -> int:
    try:
        r = await c.post(f"{FE}/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"})
        return r.status_code
    except httpx.HTTPError:
        return -1


async def _api_and_security_checks() -> dict:
    tokens_to_cleanup: list[str] = []
    cleanup_statuses: list[int] = []
    async with httpx.AsyncClient(timeout=120.0, follow_redirects=False) as c:
        try:
            # 1. Health probes
            t0 = time.perf_counter()
            live = await c.get(f"{API}/health/live")
            live_ms = round((time.perf_counter() - t0) * 1000, 1)
            ready = await c.get(f"{API}/health/ready")
            prov_proxy = await c.get(f"{FE}/api/v1/auth/providers")

            # 2. Verify Google OAuth initiation redirects correctly to Google with PKCE S256 & canonical callback
            g_start = await c.get(f"{FE}/api/v1/auth/google/start")
            g_loc = g_start.headers.get("location", "")
            g_parsed = urlparse(g_loc)
            g_qs = parse_qs(g_parsed.query)
            google_check = {
                "status_code": g_start.status_code,
                "redirects_to_google": g_parsed.netloc == "accounts.google.com",
                "pkce_s256": g_qs.get("code_challenge_method", [""])[0] == "S256",
                "has_state": bool(g_qs.get("state")),
                "has_nonce": bool(g_qs.get("nonce")),
                "redirect_uri": g_qs.get("redirect_uri", [""])[0],
            }

            # 3. Verify known local admin credentials are REJECTED in production (401)
            bad_local = await c.post(
                f"{FE}/api/v1/auth/login",
                json={"identifier": "operator@opspulse.local", "password": "OpsPulse!Local2026"},
            )

            # 4. Viewer Demo (read-only) via same-origin proxy
            tv0 = time.perf_counter()
            vd = await c.post(f"{FE}/api/v1/auth/demo")
            viewer_ms = round((time.perf_counter() - tv0) * 1000, 1)
            assert vd.status_code == 200, vd.text
            vd_hdr = {"Authorization": f"Bearer {vd.json()['access_token']}"}
            vd_write_status = (
                await c.post(
                    f"{FE}/api/v1/devices",
                    json={"device_id": "x-nope", "name": "No", "device_type": "thermal_sensor", "location": "X"},
                    headers=vd_hdr,
                )
            ).status_code
            vd_reset_status = (await c.post(f"{FE}/api/v1/auth/admin-demo/reset", headers=vd_hdr)).status_code

            # 5. Concurrent Admin Demo workspace provisioning (A & B) with isolated cookie jars
            ta0 = time.perf_counter()
            async with (
                httpx.AsyncClient(timeout=120.0, follow_redirects=False) as ca,
                httpx.AsyncClient(timeout=120.0, follow_redirects=False) as cb,
            ):
                ra, rb = await asyncio.gather(
                    ca.post(f"{FE}/api/v1/auth/admin-demo"),
                    cb.post(f"{FE}/api/v1/auth/admin-demo"),
                )
            c.cookies.clear()
            admin_demo_ms = round((time.perf_counter() - ta0) * 1000, 1)
            assert ra.status_code == 200 and rb.status_code == 200, (ra.text, rb.text)
            da, db = ra.json(), rb.json()
            tokens_to_cleanup.extend([da["access_token"], db["access_token"]])
            ws_a, ws_b = da["operator"]["workspace_id"], db["operator"]["workspace_id"]
            assert ws_a != ws_b and ws_a.startswith("eval-") and ws_b.startswith("eval-")
            hdr_a = {"Authorization": f"Bearer {da['access_token']}"}
            hdr_b = {"Authorization": f"Bearer {db['access_token']}"}

            # Verify cookie rewrite from Cloudflare Pages Functions proxy
            raw_cookies_a = ra.headers.get_list("set-cookie")
            first_party_cookie_ok = any(
                "opspulse_access=" in ck and "httponly" in ck.lower() and "secure" in ck.lower() and "samesite=lax" in ck.lower()
                for ck in raw_cookies_a
            )

            # 6. Verify 18-device fleet, 13 locations, 16 online / 2 offline, 57 buckets, metrics latency
            tm0 = time.perf_counter()
            ma = (await c.get(f"{FE}/api/v1/system/metrics", headers=hdr_a)).json()
            metrics_ms = round((time.perf_counter() - tm0) * 1000, 1)
            devs_a = (await c.get(f"{FE}/api/v1/devices?page=1&page_size=50", headers=hdr_a)).json()["items"]
            locs_a = sorted({d["location"] for d in devs_a})
            offline_ids = sorted(d["device_id"] for d in devs_a if d["connection_status"] == "offline")

            # 7. Cross-workspace incident ack/resolve isolation & global settings 403
            incs_a = (await c.get(f"{FE}/api/v1/incidents?status=open&page_size=10", headers=hdr_a)).json()["items"]
            inc_id_a = incs_a[0]["id"]
            ack_status = (await c.post(f"{FE}/api/v1/incidents/{inc_id_a}/acknowledge", json={"notes": "prod verify"}, headers=hdr_a)).status_code
            res_status = (await c.post(f"{FE}/api/v1/incidents/{inc_id_a}/resolve", json={"notes": "prod verify resolved"}, headers=hdr_a)).status_code
            cross_read_b = (await c.get(f"{FE}/api/v1/incidents/{inc_id_a}", headers=hdr_b)).status_code
            global_setting_403 = (
                await c.put(f"{FE}/api/v1/system/settings/notification-mode", json={"mode": "simulate_failure"}, headers=hdr_a)
            ).status_code

            # 8. Safe Chaos Lab scenarios inside Session A
            tc1 = time.perf_counter()
            c1_resp = await c.post(f"{FE}/api/v1/simulation/run/duplicate_delivery", headers=hdr_a)
            c1 = c1_resp.json() if c1_resp.status_code == 200 else {"status": f"http_{c1_resp.status_code}"}
            c1_ms = round((time.perf_counter() - tc1) * 1000, 1)

            tc2 = time.perf_counter()
            c2_resp = await c.post(f"{FE}/api/v1/simulation/run/incident_correlation", headers=hdr_a)
            c2 = c2_resp.json() if c2_resp.status_code == 200 else {"status": f"http_{c2_resp.status_code}"}
            c2_ms = round((time.perf_counter() - tc2) * 1000, 1)

            # 9. Reset Demo Workspace works cleanly
            reset_r = await c.post(f"{FE}/api/v1/auth/admin-demo/reset", headers=hdr_a)

            # 10. System health workers check
            health_a = (await c.get(f"{FE}/api/v1/system/health", headers=hdr_a)).json()
            worker_types = sorted({w["worker_type"] for w in health_a.get("workers", []) if w["status"] == "running"})

            # 11. Explicit logout immediately invalidates token (401) & releases workspace slot
            lo_a = await _safe_logout(c, da["access_token"])
            tokens_to_cleanup.remove(da["access_token"])
            after_logout_status = (await c.get(f"{FE}/api/v1/system/metrics", headers=hdr_a)).status_code

            return {
                "health": {
                    "live_status": live.status_code,
                    "live_ms": live_ms,
                    "ready_status": ready.status_code,
                    "ready_body": ready.json(),
                    "worker_types_running": worker_types,
                },
                "providers_via_proxy": prov_proxy.json(),
                "google_oauth_start": google_check,
                "local_admin_rejected_status": bad_local.status_code,
                "first_party_cookie_ok": first_party_cookie_ok,
                "viewer_demo": {
                    "login_ms": viewer_ms,
                    "create_device_status": vd_write_status,
                    "admin_demo_reset_status": vd_reset_status,
                },
                "admin_demo": {
                    "concurrent_provision_ms": admin_demo_ms,
                    "metrics_ms": metrics_ms,
                    "ws_a": ws_a,
                    "ws_b": ws_b,
                    "devices_total": len(devs_a),
                    "online": sum(1 for d in devs_a if d["connection_status"] == "online"),
                    "offline": sum(1 for d in devs_a if d["connection_status"] == "offline"),
                    "offline_ids": offline_ids,
                    "locations_count": len(locs_a),
                    "throughput_buckets": len(ma.get("throughput_series", [])),
                    "events_total": ma["events"]["total_received"],
                    "ack_status": ack_status,
                    "resolve_status": res_status,
                    "cross_workspace_read_status": cross_read_b,
                    "global_setting_status": global_setting_403,
                    "chaos_duplicate_delivery": c1.get("status"),
                    "chaos_duplicate_delivery_ms": c1_ms,
                    "chaos_incident_correlation": c2.get("status"),
                    "chaos_incident_correlation_ms": c2_ms,
                    "reset_status": reset_r.status_code,
                    "logout_status": lo_a,
                    "after_logout_metrics_status": after_logout_status,
                    "cleanup_statuses": cleanup_statuses,
                },
            }
        finally:
            for tok in tokens_to_cleanup:
                cleanup_statuses.append(await _safe_logout(c, tok))


def _wait_overview(page) -> None:
    page.get_by_text("Operations Overview").first.wait_for(state="visible", timeout=35000)
    page.get_by_text("Event Throughput (Last 60m)").wait_for(state="visible", timeout=25000)
    page.locator(".recharts-area-curve").first.wait_for(state="visible", timeout=25000)
    page.wait_for_timeout(1400)


def _set_theme(page, target: str) -> None:
    page.get_by_role("button", name="Dark theme" if target == "dark" else "Light theme").click()
    page.wait_for_timeout(600)


def _browser_checks() -> dict:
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

        ctx_v = browser.new_context(viewport={"width": 1440, "height": 900})
        pv = ctx_v.new_page()
        _wire(pv, "viewer")
        t0 = time.perf_counter()
        pv.goto(FE, wait_until="domcontentloaded")
        pv.get_by_role("heading", name="Stay informed.").wait_for(state="visible", timeout=25000)
        login_load_ms = round((time.perf_counter() - t0) * 1000, 1)
        pv.wait_for_timeout(600)
        _snap(pv, OUT / "01-prod-login-viewer-light.png")

        google_btn_enabled = not pv.get_by_role("button", name="Continue with Google").is_disabled()

        pv.locator("#access-tab-admin").click()
        pv.wait_for_timeout(850)
        _snap(pv, OUT / "02-prod-login-admin-light.png")
        _set_theme(pv, "dark")
        _snap(pv, OUT / "03-prod-login-admin-dark.png")
        _set_theme(pv, "light")
        pv.locator("#access-tab-viewer").click()
        pv.wait_for_timeout(750)

        pv.get_by_role("button", name="Explore Live Demo").click()
        _wait_overview(pv)
        _snap(pv, OUT / "04-prod-viewer-overview-light.png")
        _set_theme(pv, "dark")
        _snap(pv, OUT / "05-prod-viewer-overview-dark.png")
        ctx_v.close()

        ctx_ad = browser.new_context(viewport={"width": 1440, "height": 900})
        pad = ctx_ad.new_page()
        _wire(pad, "admin_demo")
        pad.goto(FE, wait_until="domcontentloaded")
        pad.locator("#access-tab-admin").click()
        pad.wait_for_timeout(750)
        pad.get_by_role("button", name="Explore Admin Demo").click()
        _wait_overview(pad)
        heap_mb = pad.evaluate("performance.memory ? +(performance.memory.usedJSHeapSize / 1048576).toFixed(2) : null")
        _snap(pad, OUT / "06-prod-admin-demo-overview-light.png")
        _set_theme(pad, "dark")
        _snap(pad, OUT / "07-prod-admin-demo-overview-dark.png")
        _set_theme(pad, "light")

        for slug, wait_txt, fname in [
            ("/devices", "eval-amd-01", "08-prod-admin-demo-devices-18.png"),
            ("/incidents", "eval-blr-01", "09-prod-admin-demo-incidents.png"),
            ("/health", "worker-1-emb", "10-prod-admin-demo-health.png"),
        ]:
            pad.locator(f"nav a[href='{slug}']").first.click()
            pad.get_by_text(wait_txt).first.wait_for(state="visible", timeout=25000)
            pad.wait_for_timeout(800)
            _snap(pad, OUT / fname)

        pad.locator("nav a[href='/']").first.click()
        _wait_overview(pad)
        for w, h in [(1440, 900), (768, 1024), (390, 844)]:
            pad.set_viewport_size({"width": w, "height": h})
            pad.wait_for_timeout(300)
            overflow_ok[f"{w}x{h}"] = pad.evaluate(
                "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
            )
        pad.set_viewport_size({"width": 390, "height": 844})
        pad.wait_for_timeout(450)
        _snap(pad, OUT / "11-prod-mobile-admin-demo-light.png")

        # Hard-reload persistence check
        pad.reload(wait_until="domcontentloaded")
        pad.get_by_text("Operations Overview").first.wait_for(state="visible", timeout=25000)
        reload_persisted = True
        # Always sign out of the Playwright Admin Demo workspace so its slot is released immediately
        try:
            pad.set_viewport_size({"width": 1440, "height": 900})
            pad.get_by_role("button", name="Sign out").first.click()
            pad.get_by_role("heading", name="Stay informed.").wait_for(state="visible", timeout=15000)
            browser_logout_ok = True
        except (OSError, RuntimeError, TimeoutError):
            browser_logout_ok = False
        ctx_ad.close()
        browser.close()

    return {
        "login_load_ms": login_load_ms,
        "google_btn_enabled": google_btn_enabled,
        "heap_mb": heap_mb,
        "reload_persisted": reload_persisted,
        "browser_logout_ok": browser_logout_ok,
        "sse": sse_status,
        "overflow_ok": overflow_ok,
        "console_errors": console_errors,
        "page_errors": page_errors,
        "failed_requests": failed_requests,
        "screenshots_count": len(list(OUT.glob("*.png"))),
    }


def main() -> int:
    api = asyncio.run(_api_and_security_checks())
    browser = _browser_checks()
    report = {"api": api, "browser": browser}
    (ROOT / "docs" / "release" / "production-verify-results.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, indent=2))
    ok = (
        api["health"]["ready_status"] == 200
        and api["providers_via_proxy"]["google_oauth_configured"] is True
        and api["providers_via_proxy"]["admin_demo_enabled"] is True
        and api["google_oauth_start"]["redirects_to_google"] is True
        and api["google_oauth_start"]["pkce_s256"] is True
        and api["local_admin_rejected_status"] == 401
        and api["first_party_cookie_ok"] is True
        and api["viewer_demo"]["create_device_status"] == 403
        and api["viewer_demo"]["admin_demo_reset_status"] == 403
        and api["admin_demo"]["devices_total"] == 18
        and api["admin_demo"]["locations_count"] == 13
        and api["admin_demo"]["cross_workspace_read_status"] == 404
        and api["admin_demo"]["global_setting_status"] == 403
        and api["admin_demo"]["chaos_duplicate_delivery"] == "passed"
        and api["admin_demo"]["chaos_incident_correlation"] == "passed"
        and api["admin_demo"]["reset_status"] == 200
        and api["admin_demo"]["logout_status"] == 200
        and api["admin_demo"]["after_logout_metrics_status"] == 401
        and browser["google_btn_enabled"] is True
        and browser["reload_persisted"] is True
        and browser["browser_logout_ok"] is True
        and all(v["connected"] for v in browser["sse"].values())
        and all(browser["overflow_ok"].values())
        and not browser["console_errors"]
        and not browser["page_errors"]
        and not browser["failed_requests"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
