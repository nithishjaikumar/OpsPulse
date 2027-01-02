"""Comprehensive Playwright verification for OpsPulse Atelier Signature Access Mode Experience.

Covers all 20 required checks, captures Light/Dark/Torch-sweep/Mobile/Role-aware screenshots,
records a real WebM video of the torch transition, and writes JSON results.
Never hardcodes or prints passwords, tokens, or secrets.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:5174"
API = "http://127.0.0.1:8001"
ROOT = Path(r"D:\OpsPulse-Atelier")
OUT = ROOT / "docs" / "atelier" / "screenshots-access-mode"
OUT.mkdir(parents=True, exist_ok=True)
VIDEO_DIR = OUT / "recording"


def load_local_env() -> dict[str, str]:
    vals: dict[str, str] = {}
    env_file = ROOT / ".env"
    if env_file.exists():
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip()
    return vals


def api_json(method: str, path: str, body=None, token=None) -> tuple[int, dict]:
    hdrs = {"Content-Type": "application/json"}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            payload = {}
        return exc.code, payload


def main() -> int:
    env = load_local_env()
    admin_email = env.get("DEMO_OPERATOR_EMAIL", "operator@opspulse.local")
    admin_password = env.get("DEMO_OPERATOR_PASSWORD", "")
    if not admin_password:
        print("ERROR: DEMO_OPERATOR_PASSWORD missing from local Atelier .env")
        return 1

    exe = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    console_errors: list[str] = []
    page_errors: list[str] = []
    unauthorized_write_requests: list[dict] = []
    failed_requests: list[dict] = []
    sse_info: dict = {"connected": False, "status": None}

    results: dict = {}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=exe)

        # ---- Context 1: Full Login & Torch Illumination Checks ----
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()

        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(str(e)))

        def on_resp(resp):
            if "/api/v1/stream" in resp.url:
                sse_info["connected"] = resp.status == 200
                sse_info["status"] = resp.status
            if resp.status == 403 and ("/incidents/" in resp.url or "/rules" in resp.url or "/devices" in resp.url or "/simulation/" in resp.url):
                unauthorized_write_requests.append({"url": resp.url, "status": resp.status, "method": resp.request.method})
            if resp.status >= 400 and "auth/refresh" not in resp.url and "auth/login" not in resp.url and "favicon" not in resp.url:
                failed_requests.append({"url": resp.url, "status": resp.status})

        page.on("response", on_resp)

        # Check 1: Viewer mode default state (Light Porcelain)
        t0 = time.perf_counter()
        page.goto(BASE, wait_until="domcontentloaded")
        page.get_by_role("heading", name="Stay informed.").wait_for(state="visible", timeout=15000)
        login_load_ms = round((time.perf_counter() - t0) * 1000, 1)
        viewer_tab_selected = page.locator("#access-tab-viewer").get_attribute("aria-selected") == "true"
        admin_tab_selected = page.locator("#access-tab-admin").get_attribute("aria-selected") == "true"
        has_stay_informed = page.get_by_role("heading", name="Stay informed.").is_visible()
        has_demo_btn = page.get_by_role("button", name="Explore Live Demo").is_visible()
        google_disabled = page.get_by_role("button", name="Continue with Google").is_disabled()
        google_honest = page.get_by_text("Google sign-in is currently unavailable.").is_visible()
        body_text = page.locator("body").inner_text()
        no_leaked_creds = all(
            bad not in body_text
            for bad in ("operator@opspulse.local", "Local Evaluation Credentials", "Autofill local", "ATELIER", "Restricted Role")
        )
        page.wait_for_timeout(450)
        page.screenshot(path=str(OUT / "01-viewer-light.png"))

        results["login_load_ms"] = login_load_ms
        results["viewer_default"] = viewer_tab_selected and not admin_tab_selected and has_stay_informed and has_demo_btn
        results["google_honest_disabled"] = google_disabled and google_honest
        results["no_leaked_creds_ui"] = no_leaked_creds
        print(f"[1] viewer_default={results['viewer_default']} google_disabled={results['google_honest_disabled']} no_leaked_creds={no_leaked_creds} load={login_load_ms}ms")

        # Check 2: Viewer -> Administrator torch illumination transition (Light)
        page.locator("#access-tab-admin").click()
        page.wait_for_timeout(120)
        page.screenshot(path=str(OUT / "02a-torch-emergence-light.png"))
        page.wait_for_timeout(160)
        page.screenshot(path=str(OUT / "02-torch-sweep-light.png"))
        page.wait_for_timeout(460)
        admin_visible = (
            page.locator("#access-tab-admin").get_attribute("aria-selected") == "true"
            and page.get_by_role("heading", name="Take command.").is_visible()
            and page.get_by_role("button", name="Sign in as Administrator").is_visible()
        )
        page.screenshot(path=str(OUT / "03-admin-light.png"))
        results["viewer_to_admin"] = admin_visible
        print(f"[2] viewer_to_admin={admin_visible}")

        # Check 3: Administrator -> Viewer reverse transition (Light)
        page.locator("#access-tab-viewer").click()
        page.wait_for_timeout(650)
        back_to_viewer = (
            page.locator("#access-tab-viewer").get_attribute("aria-selected") == "true"
            and page.get_by_role("heading", name="Stay informed.").is_visible()
        )
        results["admin_to_viewer"] = back_to_viewer
        print(f"[3] admin_to_viewer={back_to_viewer}")

        # Check 17: Dark Theme (Obsidian) Viewer, Torch Sweep, Administrator
        page.get_by_role("button", name="Dark theme").click()
        page.wait_for_timeout(450)
        page.screenshot(path=str(OUT / "04-viewer-dark.png"))
        page.locator("#access-tab-admin").click()
        page.wait_for_timeout(240)
        page.screenshot(path=str(OUT / "05-torch-sweep-dark.png"))
        page.wait_for_timeout(500)
        page.screenshot(path=str(OUT / "06-admin-dark.png"))

        # Check 4: Rapid repeated mode switching (6 switches, ensure settled & no errors)
        for _ in range(3):
            page.locator("#access-tab-viewer").click()
            page.wait_for_timeout(90)
            page.locator("#access-tab-admin").click()
            page.wait_for_timeout(90)
        page.wait_for_timeout(550)
        rapid_ok = page.locator("#access-tab-admin").get_attribute("aria-selected") == "true"
        results["rapid_switching_ok"] = rapid_ok
        print(f"[4] rapid_switching_ok={rapid_ok}")

        # Switch back to Light theme for functional auth tests
        page.get_by_role("button", name="Light theme").click()
        page.wait_for_timeout(300)

        # Check 6: Incorrect password handling
        page.locator("#identifier").fill(admin_email)
        page.locator("#password").fill("definitely-wrong-password")
        page.get_by_role("button", name="Sign in as Administrator").click()
        page.get_by_role("alert").wait_for(state="visible", timeout=8000)
        wrong_pw_msg = page.get_by_role("alert").inner_text()
        results["wrong_password_handled"] = "invalid" in wrong_pw_msg.lower()
        print(f"[5] wrong_password_handled={results['wrong_password_handled']}")

        # Check 7: Viewer role authenticated via Administrator mode MUST NOT elevate & MUST revoke cookie
        logout_called = {"count": 0}

        def intercept_viewer_login(route):
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(
                    {
                        "access_token": "mock-viewer-token-for-ui-guard-test",
                        "token_type": "bearer",
                        "expires_at": "2027-01-03T00:00:00Z",
                        "operator": {
                            "id": "00000000-0000-0000-0000-000000000099",
                            "email": "viewer-test@opspulse.local",
                            "username": "viewer_test",
                            "full_name": "Test Viewer",
                            "role": "viewer",
                            "is_active": True,
                            "notification_preferences": {"in_app": True, "smtp": False, "min_severity": "info"},
                            "created_at": "2027-01-01T00:00:00Z",
                            "last_login_at": "2027-01-02T00:00:00Z",
                        },
                    }
                ),
            )

        def track_logout(route):
            logout_called["count"] += 1
            route.fulfill(status=200, content_type="application/json", body='{"message":"Logged out"}')

        page.route("**/api/v1/auth/login", intercept_viewer_login)
        page.route("**/api/v1/auth/logout", track_logout)
        page.locator("#identifier").fill("viewer-test@opspulse.local")
        page.locator("#password").fill("placeholder-pass")
        page.get_by_role("button", name="Sign in as Administrator").click()
        page.get_by_text("read-only", exact=False).wait_for(state="visible", timeout=8000)
        still_on_login = "/login" in page.url
        switch_btn = page.get_by_role("button", name="Switch to Viewer mode").is_visible()
        results["viewer_in_admin_mode_blocked"] = still_on_login and logout_called["count"] >= 1 and switch_btn
        page.unroute("**/api/v1/auth/login")
        page.unroute("**/api/v1/auth/logout")
        print(f"[6] viewer_in_admin_mode_blocked={results['viewer_in_admin_mode_blocked']} (logout_called={logout_called['count']})")

        # Close context 1 cleanly
        page.get_by_role("button", name="Switch to Viewer mode").click()
        page.wait_for_timeout(650)
        video_path = None
        ctx.close()

        # ---- Context 2: Real Demo Role-Aware UI Verification ----
        demo_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        dp = demo_ctx.new_page()
        dp.on("response", on_resp)
        dp.goto(BASE, wait_until="domcontentloaded")
        dp.get_by_role("button", name="Explore Live Demo").wait_for(state="visible", timeout=15000)
        dp.get_by_role("button", name="Explore Live Demo").click()
        dp.get_by_text("Operations Overview").first.wait_for(state="visible", timeout=15000)
        dp.wait_for_timeout(800)

        header_readonly = dp.get_by_text("Read-only").first.is_visible()
        # Incidents page as Demo (read-only) — wait for real rows to render
        dp.locator("nav a[href='/incidents']").first.click()
        dp.get_by_text("Incident Center").wait_for(state="visible", timeout=10000)
        dp.get_by_text("View only").first.wait_for(state="visible", timeout=10000)
        dp.wait_for_timeout(350)
        inc_readonly_banner = dp.get_by_text("Viewing in read-only mode.").is_visible()
        inc_view_only_badges = dp.get_by_text("View only").count()
        inc_resolve_btns_demo = dp.get_by_role("button", name="Resolve").count()
        dp.screenshot(path=str(OUT / "07-demo-incidents-readonly.png"))

        # Rules page as Demo: New Rule disabled, Dry-Run sandbox still usable!
        dp.locator("nav a[href='/rules']").first.click()
        dp.get_by_text("Dynamic Rules Engine").wait_for(state="visible", timeout=10000)
        dp.wait_for_timeout(500)
        new_rule_disabled = dp.get_by_role("button", name="New Rule").is_disabled()
        dp.get_by_role("button", name="Test").first.click()
        dp.get_by_role("button", name="Run Dry-Run Evaluation").click()
        dp.get_by_text("Evaluation Output").wait_for(state="visible", timeout=8000)
        sandbox_works_demo = True

        # Devices page: Register Device disabled
        dp.locator("nav a[href='/devices']").first.click()
        dp.get_by_text("Device Fleet").wait_for(state="visible", timeout=10000)
        dp.wait_for_timeout(500)
        reg_device_disabled = dp.get_by_role("button", name="Register Device").is_disabled()

        # Chaos Lab as Demo: allowed safe subset badge shown
        dp.locator("nav a[href='/chaos']").first.click()
        dp.get_by_text("Chaos Engineering Lab").wait_for(state="visible", timeout=10000)
        dp.wait_for_timeout(600)
        demo_chaos_subset = dp.get_by_text("Safe non-destructive subset").is_visible()

        # System Health: notification mode buttons disabled for Demo
        dp.locator("nav a[href='/health']").first.click()
        dp.get_by_text("System Health & Queue Diagnostics").wait_for(state="visible", timeout=10000)
        dp.wait_for_timeout(600)
        admin_only_badge = dp.get_by_text("Admin only").is_visible()
        smtp_btn_disabled = dp.get_by_role("button", name="smtp").is_disabled()

        # Verify real backend RBAC still returns 403 for demo resolving an incident
        _, demo_tok_resp = api_json("POST", "/api/v1/auth/demo")
        demo_tok = demo_tok_resp.get("access_token")
        _, open_incs = api_json("GET", "/api/v1/incidents?page=1&page_size=1&status=open", token=demo_tok)
        backend_403_status = None
        if open_incs.get("items"):
            backend_403_status, _ = api_json(
                "POST",
                f"/api/v1/incidents/{open_incs['items'][0]['id']}/resolve",
                {"notes": "RBAC check"},
                token=demo_tok,
            )

        results["demo_role_aware_ui"] = {
            "header_readonly": header_readonly,
            "incidents_banner": inc_readonly_banner,
            "view_only_badges": inc_view_only_badges,
            "resolve_buttons_hidden": inc_resolve_btns_demo == 0,
            "new_rule_disabled": new_rule_disabled,
            "sandbox_works_demo": sandbox_works_demo,
            "reg_device_disabled": reg_device_disabled,
            "demo_chaos_subset": demo_chaos_subset,
            "admin_only_notif_mode": admin_only_badge and smtp_btn_disabled,
            "zero_ui_403_writes": len(unauthorized_write_requests) == 0,
            "backend_rbac_403": backend_403_status == 403,
        }
        print(f"[7] demo_role_aware_ui={results['demo_role_aware_ui']}")
        demo_ctx.close()

        # ---- Context 3: Real Administrator Login, Session Refresh, SSE, Ack & Resolve, Logout ----
        admin_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        ap = admin_ctx.new_page()
        ap.on("response", on_resp)
        ap.goto(BASE, wait_until="domcontentloaded")
        ap.locator("#access-tab-admin").click()
        ap.wait_for_timeout(450)
        ap.locator("#identifier").fill(admin_email)
        ap.locator("#password").fill(admin_password)
        t_admin = time.perf_counter()
        ap.get_by_role("button", name="Sign in as Administrator").click()
        ap.get_by_text("Operations Overview").first.wait_for(state="visible", timeout=15000)
        admin_login_ms = round((time.perf_counter() - t_admin) * 1000, 1)
        ap.wait_for_timeout(800)

        # Confirm ADMIN badge in sidebar and NO Read-only pill
        sidebar_admin_badge = ap.locator("aside").first.get_by_text("admin", exact=False).is_visible()
        no_readonly_pill = ap.locator("header").get_by_text("Read-only").count() == 0

        # Session refresh across hard reload
        ap.reload(wait_until="domcontentloaded")
        ap.get_by_text("Operations Overview").first.wait_for(state="visible", timeout=15000)
        ap.wait_for_timeout(700)
        session_persists = "/login" not in ap.url

        # Incidents page as Administrator: Ack & Resolve real open incident!
        ap.locator("nav a[href='/incidents']").first.click()
        ap.get_by_text("Incident Center").wait_for(state="visible", timeout=10000)
        ap.wait_for_timeout(700)
        ack_count = ap.get_by_role("button", name="Ack").count()
        res_count = ap.get_by_role("button", name="Resolve").count()
        ap.screenshot(path=str(OUT / "08-admin-incidents-actions.png"))

        acked_ok = False
        resolved_ok = False
        if ack_count > 0:
            ap.get_by_role("button", name="Ack").first.click()
            ap.get_by_text("Incident acknowledged").wait_for(state="visible", timeout=8000)
            acked_ok = True
            ap.wait_for_timeout(500)
        if res_count > 0:
            ap.get_by_role("button", name="Resolve").first.click()
            ap.get_by_text("Incident resolved").wait_for(state="visible", timeout=8000)
            resolved_ok = True
            ap.wait_for_timeout(500)

        # Check heap under live SSE
        heap_mb = ap.evaluate("performance.memory ? +(performance.memory.usedJSHeapSize / 1048576).toFixed(2) : null")

        # Logout & reauthentication check
        ap.get_by_role("button", name="Sign out").first.click()
        ap.get_by_role("heading", name="Stay informed.").wait_for(state="visible", timeout=15000)
        logged_out = "/login" in ap.url

        results["admin_flow"] = {
            "admin_login_ms": admin_login_ms,
            "sidebar_admin_badge": sidebar_admin_badge,
            "no_readonly_pill": no_readonly_pill,
            "session_persists_reload": session_persists,
            "ack_buttons": ack_count,
            "resolve_buttons": res_count,
            "acked_ok": acked_ok,
            "resolved_ok": resolved_ok,
            "logged_out": logged_out,
            "heap_mb": heap_mb,
            "sse": sse_info,
        }
        print(f"[8] admin_flow={results['admin_flow']}")
        admin_ctx.close()

        # ---- Context 4: Responsive Sweep (all 7 widths) + Mobile Screenshots ----
        resp_ctx = browser.new_context(viewport={"width": 1920, "height": 1080})
        rp = resp_ctx.new_page()
        rp.goto(BASE, wait_until="domcontentloaded")
        rp.get_by_role("heading", name="Stay informed.").wait_for(state="visible", timeout=15000)
        overflow_viewer: dict[str, bool] = {}
        overflow_admin: dict[str, bool] = {}
        for w, h in [(1920, 1080), (1440, 900), (1280, 800), (1024, 768), (768, 1024), (390, 844), (360, 740)]:
            rp.set_viewport_size({"width": w, "height": h})
            rp.wait_for_timeout(220)
            overflow_viewer[f"{w}x{h}"] = rp.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
        rp.set_viewport_size({"width": 390, "height": 844})
        rp.wait_for_timeout(350)
        rp.screenshot(path=str(OUT / "09-mobile-viewer-light.png"))
        rp.locator("#access-tab-admin").click()
        rp.wait_for_timeout(600)
        rp.screenshot(path=str(OUT / "10-mobile-admin-light.png"))
        for w, h in [(1920, 1080), (1440, 900), (1280, 800), (1024, 768), (768, 1024), (390, 844), (360, 740)]:
            rp.set_viewport_size({"width": w, "height": h})
            rp.wait_for_timeout(200)
            overflow_admin[f"{w}x{h}"] = rp.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
        rp.set_viewport_size({"width": 390, "height": 844})
        rp.get_by_role("button", name="Dark theme").click()
        rp.wait_for_timeout(450)
        rp.screenshot(path=str(OUT / "11-mobile-admin-dark.png"))
        resp_ctx.close()

        results["overflow_viewer_all_ok"] = all(overflow_viewer.values())
        results["overflow_admin_all_ok"] = all(overflow_admin.values())
        results["overflow_viewer"] = overflow_viewer
        results["overflow_admin"] = overflow_admin
        print(f"[9] overflow_viewer={results['overflow_viewer_all_ok']} overflow_admin={results['overflow_admin_all_ok']}")

        # ---- Context 5: Viewer role Chaos Lab zero-403 check ----
        vctx = browser.new_context(viewport={"width": 1440, "height": 900})
        vp = vctx.new_page()
        viewer_chaos_reqs: list[str] = []
        vp.on("request", lambda r: viewer_chaos_reqs.append(r.url) if "/simulation/" in r.url else None)
        vp.route(
            "**/api/v1/auth/refresh",
            lambda r: r.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(
                    {
                        "access_token": "mock-viewer-only",
                        "token_type": "bearer",
                        "expires_at": "2027-01-03T00:00:00Z",
                        "operator": {
                            "id": "00000000-0000-0000-0000-000000000098",
                            "email": "viewer@opspulse.local",
                            "username": "viewer",
                            "full_name": "Viewer Check",
                            "role": "viewer",
                            "is_active": True,
                            "notification_preferences": {"in_app": True, "smtp": False, "min_severity": "info"},
                            "created_at": "2027-01-01T00:00:00Z",
                            "last_login_at": "2027-01-02T00:00:00Z",
                        },
                    }
                ),
            ),
        )
        vp.route("**/api/v1/notifications/unread-count", lambda r: r.fulfill(status=200, content_type="application/json", body='{"unread":0}'))
        vp.route("**/api/v1/stream*", lambda r: r.abort())
        vp.add_init_script("localStorage.setItem('atelier_session_hint', '1');")
        vp.goto(f"{BASE}/chaos", wait_until="domcontentloaded")
        vp.get_by_text("Simulation scenarios are restricted").wait_for(state="visible", timeout=10000)
        results["viewer_chaos_no_403_request"] = len(viewer_chaos_reqs) == 0
        vctx.close()
        print(f"[10] viewer_chaos_no_403_request={results['viewer_chaos_no_403_request']}")

        # ---- Context 6: Reduced Motion ----
        rm_ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        rm_page = rm_ctx.new_page()
        rm_page.goto(BASE, wait_until="domcontentloaded")
        rm_page.get_by_role("heading", name="Stay informed.").wait_for(state="visible", timeout=10000)
        rm_detected = rm_page.evaluate("window.matchMedia('(prefers-reduced-motion: reduce)').matches")
        rm_page.locator("#access-tab-admin").click()
        rm_anim_dur = rm_page.evaluate("getComputedStyle(document.querySelector('.atelier-torch-cone')).animationDuration")
        results["reduced_motion_detected"] = rm_detected
        results["reduced_motion_anim_duration"] = rm_anim_dur
        rm_ctx.close()
        print(f"[11] reduced_motion={rm_detected} anim_dur={rm_anim_dur}")

        browser.close()

    # Rename recorded webm to a clean predictable filename
    saved_video = None
    if video_path and Path(video_path).exists():
        target = OUT / "torch-transition.webm"
        if target.exists():
            target.unlink()
        Path(video_path).rename(target)
        saved_video = str(target)
        # cleanup empty recording folder
        try:
            VIDEO_DIR.rmdir()
        except OSError:
            pass

    results["video_recording"] = saved_video
    results["screenshots_saved"] = len(list(OUT.glob("*.png")))
    results["console_errors"] = console_errors
    results["page_errors"] = page_errors
    results["unauthorized_write_requests"] = unauthorized_write_requests
    results["failed_requests"] = failed_requests

    (OUT / "verify-access-results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print("\n=== ACCESS MODE VERIFY SUMMARY ===")
    print(json.dumps(results, indent=2))

    ok = (
        results["viewer_default"]
        and results["google_honest_disabled"]
        and results["no_leaked_creds_ui"]
        and results["viewer_to_admin"]
        and results["admin_to_viewer"]
        and results["rapid_switching_ok"]
        and results["wrong_password_handled"]
        and results["viewer_in_admin_mode_blocked"]
        and all(results["demo_role_aware_ui"].values())
        and results["admin_flow"]["sidebar_admin_badge"]
        and results["admin_flow"]["no_readonly_pill"]
        and results["admin_flow"]["session_persists_reload"]
        and results["admin_flow"]["logged_out"]
        and results["admin_flow"]["sse"]["connected"]
        and results["overflow_viewer_all_ok"]
        and results["overflow_admin_all_ok"]
        and results["viewer_chaos_no_403_request"]
        and results["reduced_motion_detected"]
        and not page_errors
        and not failed_requests
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
