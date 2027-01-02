"""Full Playwright E2E + Visual Verification for OpsPulse Atelier Admin Demo Experience."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:5174"
ROOT = Path(r"D:\OpsPulse-Atelier")
OUT = ROOT / "docs" / "atelier" / "screenshots-admin-demo"
OUT.mkdir(parents=True, exist_ok=True)


def main() -> int:
    exe = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[dict] = []
    results: dict = {}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=exe)

        # ---- Context A: Login Visuals (Viewer + Admin Light/Dark) + Admin Demo Session A ----
        ctx_a = browser.new_context(viewport={"width": 1440, "height": 900})
        pa = ctx_a.new_page()
        pa.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        pa.on("pageerror", lambda e: page_errors.append(str(e)))
        sse_a = {"connected": False, "status": None}

        def on_resp_a(resp):
            if "/api/v1/stream" in resp.url:
                sse_a["connected"] = resp.status == 200
                sse_a["status"] = resp.status
            if resp.status >= 400 and "auth/refresh" not in resp.url and "favicon" not in resp.url:
                failed_requests.append({"url": resp.url, "status": resp.status})

        pa.on("response", on_resp_a)

        # 1. Viewer Light (default)
        pa.goto(BASE, wait_until="domcontentloaded")
        pa.get_by_role("heading", name="Stay informed.").wait_for(state="visible", timeout=15000)
        pa.wait_for_timeout(450)
        pa.screenshot(path=str(OUT / "01-login-viewer-light.png"))
        viewer_default = pa.locator("#access-tab-viewer").get_attribute("aria-selected") == "true"

        # 2. Admin Light with Explore Admin Demo button
        pa.locator("#access-tab-admin").click()
        pa.wait_for_timeout(650)
        has_admin_demo_btn = pa.get_by_role("button", name="Explore Admin Demo").is_visible()
        has_admin_demo_sub = pa.get_by_text("Experience the complete operational workflow. No credentials required.").is_visible()
        pa.screenshot(path=str(OUT / "02-login-admin-light.png"))

        # 3. Admin Dark with Explore Admin Demo button
        pa.get_by_role("button", name="Dark theme").click()
        pa.wait_for_timeout(450)
        pa.screenshot(path=str(OUT / "03-login-admin-dark.png"))

        # 4. Back to Light and verify responsive overflow across all 7 widths in Admin mode
        pa.get_by_role("button", name="Light theme").click()
        pa.wait_for_timeout(300)
        overflow_admin: dict[str, bool] = {}
        for w, h in [(1920, 1080), (1440, 900), (1280, 800), (1024, 768), (768, 1024), (390, 844), (360, 740)]:
            pa.set_viewport_size({"width": w, "height": h})
            pa.wait_for_timeout(200)
            overflow_admin[f"{w}x{h}"] = pa.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
        pa.set_viewport_size({"width": 390, "height": 844})
        pa.wait_for_timeout(350)
        pa.screenshot(path=str(OUT / "09-mobile-login-admin-light.png"))
        pa.get_by_role("button", name="Dark theme").click()
        pa.wait_for_timeout(400)
        pa.screenshot(path=str(OUT / "10-mobile-login-admin-dark.png"))
        pa.get_by_role("button", name="Light theme").click()
        pa.set_viewport_size({"width": 1440, "height": 900})
        pa.wait_for_timeout(300)

        # 5. Click Explore Admin Demo (NO credentials!)
        t0 = time.perf_counter()
        pa.get_by_role("button", name="Explore Admin Demo").click()
        pa.get_by_text("Operations Overview").first.wait_for(state="visible", timeout=20000)
        pa.get_by_text("ADMIN DEMO").first.wait_for(state="visible", timeout=10000)
        pa.get_by_text("Evaluation Workspace").first.wait_for(state="visible", timeout=10000)
        pa.get_by_text("reporting healthy").or_(pa.get_by_text("online ·")).first.wait_for(state="visible", timeout=10000)
        admin_demo_boot_ms = round((time.perf_counter() - t0) * 1000, 1)
        pa.wait_for_timeout(800)
        heap_mb = pa.evaluate("performance.memory ? +(performance.memory.usedJSHeapSize / 1048576).toFixed(2) : null")
        pa.screenshot(path=str(OUT / "04-admin-demo-overview-light.png"))

        # Dark Overview screenshot
        pa.get_by_role("button", name="Dark theme").click()
        pa.wait_for_timeout(450)
        pa.screenshot(path=str(OUT / "05-admin-demo-overview-dark.png"))
        pa.get_by_role("button", name="Light theme").click()
        pa.wait_for_timeout(300)

        # 6. Session persistence across hard reload
        pa.reload(wait_until="domcontentloaded")
        pa.get_by_text("Operations Overview").first.wait_for(state="visible", timeout=15000)
        pa.get_by_text("ADMIN DEMO").first.wait_for(state="visible", timeout=10000)
        reload_ok = True

        # 7. Incidents in Session A: Acknowledge & Resolve with notes
        pa.locator("nav a[href='/incidents']").first.click()
        pa.get_by_text("Incident Center").wait_for(state="visible", timeout=10000)
        pa.get_by_role("button", name="Ack").first.wait_for(state="visible", timeout=10000)
        open_before_a = pa.get_by_role("button", name="Ack").count()
        pa.screenshot(path=str(OUT / "06-admin-demo-incidents-before.png"))

        pa.get_by_role("button", name="Ack").first.click()
        pa.get_by_text("Incident acknowledged").wait_for(state="visible", timeout=10000)
        pa.wait_for_timeout(400)
        pa.get_by_role("button", name="Resolve").first.click()
        pa.get_by_text("Incident resolved").wait_for(state="visible", timeout=10000)
        pa.wait_for_timeout(500)
        pa.screenshot(path=str(OUT / "07-admin-demo-incidents-resolved.png"))
        open_after_a = pa.get_by_role("button", name="Ack").count()

        # 8. Start independent Session B in a SEPARATE browser context -> verify isolation!
        ctx_b = browser.new_context(viewport={"width": 1440, "height": 900})
        pb = ctx_b.new_page()
        pb.goto(BASE, wait_until="domcontentloaded")
        pb.locator("#access-tab-admin").click()
        pb.wait_for_timeout(550)
        pb.get_by_role("button", name="Explore Admin Demo").click()
        pb.get_by_text("Operations Overview").first.wait_for(state="visible", timeout=20000)
        pb.locator("nav a[href='/incidents']").first.click()
        pb.get_by_text("Incident Center").wait_for(state="visible", timeout=10000)
        pb.get_by_role("button", name="Ack").first.wait_for(state="visible", timeout=10000)
        open_in_b = pb.get_by_role("button", name="Ack").count()
        ctx_b.close()

        # 9. Verify Rules, Chaos Lab, System Health (Admin-only mode disabled), Settings Reset
        pa.locator("nav a[href='/rules']").first.click()
        pa.get_by_text("Dynamic Rules Engine").wait_for(state="visible", timeout=10000)
        pa.wait_for_timeout(400)
        new_rule_enabled = not pa.get_by_role("button", name="New Rule").is_disabled()

        pa.locator("nav a[href='/chaos']").first.click()
        pa.get_by_text("Chaos Engineering Lab").wait_for(state="visible", timeout=10000)
        pa.wait_for_timeout(500)
        ws_scoped_badge = pa.get_by_text("Workspace-scoped scenarios").is_visible()

        pa.locator("nav a[href='/health']").first.click()
        pa.get_by_text("System Health & Queue Diagnostics").wait_for(state="visible", timeout=10000)
        pa.wait_for_timeout(500)
        notif_mode_admin_only = pa.get_by_text("Admin only").is_visible() and pa.get_by_role("button", name="smtp").is_disabled()

        pa.locator("nav a[href='/settings']").first.click()
        pa.get_by_text("Reset Demo Workspace").wait_for(state="visible", timeout=10000)
        pa.wait_for_timeout(650)
        pa.screenshot(path=str(OUT / "08-admin-demo-settings-reset.png"))
        pa.get_by_role("button", name="Reset Demo Workspace").click()
        pa.get_by_role("button", name="Confirm Reset").wait_for(state="visible", timeout=8000)
        pa.get_by_role("button", name="Confirm Reset").click()
        pa.get_by_text("Demo workspace reset").wait_for(state="visible", timeout=15000)
        reset_ui_ok = True

        # Mobile dashboard screenshot
        pa.locator("nav a[href='/']").first.click()
        pa.get_by_text("Operations Overview").first.wait_for(state="visible", timeout=10000)
        pa.set_viewport_size({"width": 390, "height": 844})
        pa.wait_for_timeout(500)
        pa.screenshot(path=str(OUT / "11-mobile-admin-demo-overview.png"))

        # Logout
        pa.set_viewport_size({"width": 1440, "height": 900})
        pa.get_by_role("button", name="Sign out").first.click()
        pa.get_by_role("heading", name="Stay informed.").wait_for(state="visible", timeout=15000)
        logged_out = "/login" in pa.url
        ctx_a.close()

        # Reduced-motion check
        rm_ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        rm_page = rm_ctx.new_page()
        rm_page.goto(BASE, wait_until="domcontentloaded")
        rm_detected = rm_page.evaluate("window.matchMedia('(prefers-reduced-motion: reduce)').matches")
        rm_ctx.close()
        browser.close()

    results = {
        "viewer_default": viewer_default,
        "has_admin_demo_btn": has_admin_demo_btn,
        "has_admin_demo_sub": has_admin_demo_sub,
        "admin_demo_boot_ms": admin_demo_boot_ms,
        "heap_mb": heap_mb,
        "sse": sse_a,
        "reload_ok": reload_ok,
        "open_before_a": open_before_a,
        "open_after_a": open_after_a,
        "open_in_independent_session_b": open_in_b,
        "cross_session_isolated": open_in_b == open_before_a and open_after_a < open_before_a,
        "new_rule_enabled": new_rule_enabled,
        "ws_scoped_chaos_badge": ws_scoped_badge,
        "notif_mode_admin_only": notif_mode_admin_only,
        "reset_ui_ok": reset_ui_ok,
        "logged_out": logged_out,
        "reduced_motion_detected": rm_detected,
        "overflow_admin_all_ok": all(overflow_admin.values()),
        "overflow_admin": overflow_admin,
        "screenshots_saved": len(list(OUT.glob("*.png"))),
        "console_errors": console_errors,
        "page_errors": page_errors,
        "failed_requests": failed_requests,
    }
    (OUT / "verify-admin-demo-results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))

    ok = (
        viewer_default
        and has_admin_demo_btn
        and has_admin_demo_sub
        and sse_a["connected"]
        and reload_ok
        and results["cross_session_isolated"]
        and new_rule_enabled
        and ws_scoped_badge
        and notif_mode_admin_only
        and reset_ui_ok
        and logged_out
        and rm_detected
        and results["overflow_admin_all_ok"]
        and not page_errors
        and not failed_requests
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
