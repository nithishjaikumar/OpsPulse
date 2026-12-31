"""Real browser E2E test, visual screenshot capture, responsive & performance audit via Playwright.

Uses the locally installed Chromium-based browser (Chrome or Edge) — zero paid services, zero extra browser downloads.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
SHOTS_DIR = ROOT / "docs" / "screenshots"
SHOTS_DIR.mkdir(parents=True, exist_ok=True)
BASE_URL = "http://127.0.0.1:5173"


def pick_browser_executable() -> str | None:
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ]
    for path in candidates:
        if Path(path).exists():
            return path
    return None


def main() -> None:
    exe = pick_browser_executable()
    print(f"[audit] Using browser executable: {exe or 'playwright default'}")

    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[dict] = []
    api_requests: list[dict] = []
    nav_timings: dict[str, float] = {}
    overflow_checks: dict[str, bool] = {}

    with sync_playwright() as p:
        launch_args = {"headless": True}
        if exe:
            launch_args["executable_path"] = exe
        browser = p.chromium.launch(**launch_args)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()

        page.on(
            "console",
            lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
        )
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        def on_response(resp):
            url = resp.url
            if "/api/" in url or "/health/" in url:
                api_requests.append({"url": url.replace(BASE_URL, ""), "status": resp.status})
            if resp.status >= 400 and "auth/refresh" not in url:
                failed_requests.append({"url": url.replace(BASE_URL, ""), "status": resp.status})

        page.on("response", on_response)

        # 1. Login page load & screenshot
        t0 = time.perf_counter()
        page.goto(BASE_URL, wait_until="networkidle")
        page.get_by_role("button", name="Autofill local demo credentials").wait_for(state="visible", timeout=10000)
        login_page_load_ms = round((time.perf_counter() - t0) * 1000, 1)
        page.screenshot(path=str(SHOTS_DIR / "01-login-desktop.png"), full_page=False)
        print(f"[login] page load: {login_page_load_ms}ms")

        # 2. Autofill & measure REAL login-to-dashboard render time
        page.get_by_role("button", name="Autofill local demo credentials").click()
        reqs_before_login = len(api_requests)
        t_login = time.perf_counter()
        page.get_by_role("button", name="Sign in to OpsPulse").click()
        page.get_by_text("Total Devices").wait_for(state="visible", timeout=10000)
        page.get_by_text("Event Throughput").wait_for(state="visible", timeout=10000)
        # Wait for live KPI numbers (not skeletons)
        page.get_by_text("Fleet Health").wait_for(state="visible", timeout=10000)
        login_to_dashboard_ms = round((time.perf_counter() - t_login) * 1000, 1)
        page.wait_for_timeout(1200)  # allow SSE + chart animation settle before screenshot
        login_api_count = len(api_requests) - reqs_before_login
        page.screenshot(path=str(SHOTS_DIR / "02-overview-desktop.png"), full_page=False)
        overflow_checks["overview_desktop_1440"] = page.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        )
        print(f"[overview] login->dashboard={login_to_dashboard_ms}ms | api_calls={login_api_count} | no_overflow={overflow_checks['overview_desktop_1440']}")

        # Check live SSE indicator
        live_badge = page.get_by_text("Live", exact=True).first
        sse_connected = live_badge.is_visible()
        print(f"[sse] live indicator visible: {sse_connected}")

        # 3. Ctrl+K Command Palette check
        page.keyboard.press("Control+k")
        page.get_by_placeholder("Search devices, incidents, rules, or jump to page...").wait_for(state="visible", timeout=5000)
        page.keyboard.press("Escape")
        print("[cmdk] Ctrl+K palette opened and closed cleanly")

        # 4. Device Fleet + Detail
        t = time.perf_counter()
        page.get_by_role("link", name="Device Fleet").click()
        page.get_by_text("Server Rack A1 Thermal").wait_for(state="visible", timeout=10000)
        nav_timings["devices_ms"] = round((time.perf_counter() - t) * 1000, 1)
        page.screenshot(path=str(SHOTS_DIR / "03-devices-desktop.png"))
        overflow_checks["devices_desktop_1440"] = page.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        )

        t = time.perf_counter()
        page.get_by_role("link", name="Server Rack A1 Thermal").click()
        page.get_by_text("Historical Temperature Telemetry").wait_for(state="visible", timeout=10000)
        page.wait_for_timeout(600)
        nav_timings["device_detail_ms"] = round((time.perf_counter() - t) * 1000, 1)
        page.screenshot(path=str(SHOTS_DIR / "04-device-detail-desktop.png"))

        # 5. Live Events + Event Journey drawer
        t = time.perf_counter()
        page.get_by_role("link", name="Live Events").click()
        page.get_by_text("Event Explorer").wait_for(state="visible", timeout=10000)
        page.locator("tbody tr").first.wait_for(state="visible", timeout=10000)
        nav_timings["events_ms"] = round((time.perf_counter() - t) * 1000, 1)
        page.locator("tbody tr").first.click()
        page.get_by_text("Event Journey & Rule Trace").wait_for(state="visible", timeout=10000)
        page.get_by_text("Processing Lifecycle").wait_for(state="visible", timeout=10000)
        page.wait_for_timeout(400)
        page.screenshot(path=str(SHOTS_DIR / "05-events-journey-desktop.png"))
        page.get_by_label("Close journey drawer").click()

        # 6. Incidents + Acknowledge + Resolve flow check
        t = time.perf_counter()
        page.get_by_role("link", name="Incidents").click()
        page.get_by_text("Incident Center").wait_for(state="visible", timeout=10000)
        page.locator("tbody tr").first.wait_for(state="visible", timeout=10000)
        nav_timings["incidents_ms"] = round((time.perf_counter() - t) * 1000, 1)
        page.screenshot(path=str(SHOTS_DIR / "06-incidents-desktop.png"))

        # Test clicking Ack on an open incident if available
        ack_btns = page.get_by_role("button", name="Ack")
        ack_tested = False
        if ack_btns.count() > 0:
            ack_btns.first.click()
            page.wait_for_timeout(500)
            ack_tested = True
        print(f"[incidents] ack button tested: {ack_tested}")

        # 7. Rules Engine + Dry-Run Sandbox + Trace Modal + Edit Modal check
        t = time.perf_counter()
        page.get_by_role("link", name="Rules Engine").click()
        page.get_by_text("Dynamic Rules Engine").wait_for(state="visible", timeout=10000)
        page.get_by_text("High Temperature Critical", exact=True).wait_for(state="visible", timeout=10000)
        nav_timings["rules_ms"] = round((time.perf_counter() - t) * 1000, 1)
        # Click Test on first rule, run dry-run
        page.get_by_label("Test rule High Temperature Critical").click()
        page.get_by_role("button", name="Run Dry-Run Evaluation").click()
        page.get_by_text("Evaluation Output").wait_for(state="visible", timeout=10000)
        page.wait_for_timeout(300)
        page.screenshot(path=str(SHOTS_DIR / "07-rules-sandbox-desktop.png"))
        # Verify Trace modal opens and closes
        page.get_by_label("View evaluations for High Temperature Critical").click()
        page.get_by_text("Rule Evaluation Trace — High Temperature Critical").wait_for(state="visible", timeout=10000)
        page.get_by_label("Close dialog").click()
        # Verify Edit modal opens and closes
        page.get_by_label("Edit rule High Temperature Critical").click()
        page.get_by_text("Edit Rule — High Temperature Critical").wait_for(state="visible", timeout=10000)
        page.get_by_label("Close dialog").click()
        print("[rules] dry-run, trace modal, and edit modal verified")

        # 8. Chaos Lab — execute real Duplicate Event Delivery scenario in UI
        t = time.perf_counter()
        page.get_by_role("link", name="Chaos Lab").click()
        page.get_by_text("Chaos Engineering Lab").wait_for(state="visible", timeout=10000)
        page.get_by_text("Duplicate Event Delivery", exact=True).wait_for(state="visible", timeout=10000)
        nav_timings["chaos_ms"] = round((time.perf_counter() - t) * 1000, 1)
        page.get_by_role("button", name="Run Scenario").first.click()
        page.get_by_text("PASSED").first.wait_for(state="visible", timeout=15000)
        page.wait_for_timeout(300)
        page.screenshot(path=str(SHOTS_DIR / "08-chaos-lab-desktop.png"))
        print("[chaos] real scenario executed via UI -> PASSED")

        # 9. System Health
        t = time.perf_counter()
        page.get_by_role("link", name="System Health").click()
        page.get_by_text("System Health & Queue Diagnostics").wait_for(state="visible", timeout=10000)
        page.get_by_text("Background Worker Heartbeats", exact=True).wait_for(state="visible", timeout=10000)
        nav_timings["health_ms"] = round((time.perf_counter() - t) * 1000, 1)
        page.wait_for_timeout(400)
        page.screenshot(path=str(SHOTS_DIR / "09-system-health-desktop.png"))

        # 10. Notifications
        t = time.perf_counter()
        page.get_by_role("link", name="Notifications").click()
        page.get_by_text("Notification Center").wait_for(state="visible", timeout=10000)
        nav_timings["notifications_ms"] = round((time.perf_counter() - t) * 1000, 1)
        page.wait_for_timeout(400)
        page.screenshot(path=str(SHOTS_DIR / "10-notifications-desktop.png"))

        # 11. Settings + Light Theme verification
        t = time.perf_counter()
        page.get_by_role("link", name="Settings").click()
        page.get_by_text("Operator Profile & Alert Preferences").wait_for(state="visible", timeout=10000)
        nav_timings["settings_ms"] = round((time.perf_counter() - t) * 1000, 1)
        page.get_by_role("button", name="Switch to Light", exact=True).click()
        page.wait_for_timeout(300)
        page.screenshot(path=str(SHOTS_DIR / "11-settings-light-desktop.png"))
        page.get_by_role("button", name="Switch to Dark", exact=True).click()
        page.wait_for_timeout(200)

        # Memory check
        js_heap_mb = page.evaluate(
            "performance.memory ? +(performance.memory.usedJSHeapSize / 1048576).toFixed(2) : null"
        )

        # 12. Tablet viewport (768 x 1024)
        page.set_viewport_size({"width": 768, "height": 1024})
        page.get_by_role("link", name="Overview").click()
        page.wait_for_timeout(800)
        overflow_checks["overview_tablet_768"] = page.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        )
        page.screenshot(path=str(SHOTS_DIR / "12-overview-tablet.png"))

        # 13. Mobile viewport (390 x 844) + Mobile menu drawer check
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(800)
        overflow_checks["overview_mobile_390"] = page.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        )
        page.screenshot(path=str(SHOTS_DIR / "13-overview-mobile.png"))
        # Verify mobile hamburger opens sidebar cleanly
        page.get_by_label("Open navigation menu").click()
        page.wait_for_timeout(300)
        page.get_by_label("Close navigation menu").click()

        browser.close()

    report = {
        "login_page_load_ms": login_page_load_ms,
        "login_to_dashboard_ms": login_to_dashboard_ms,
        "login_api_calls": login_api_count,
        "total_api_calls_audit": len(api_requests),
        "sse_connected": sse_connected,
        "js_heap_mb": js_heap_mb,
        "nav_timings_ms": nav_timings,
        "no_horizontal_overflow": overflow_checks,
        "console_errors": console_errors,
        "page_errors": page_errors,
        "failed_requests": failed_requests,
        "screenshots_saved": sorted(f.name for f in SHOTS_DIR.glob("*.png")),
    }
    out = ROOT / ".local" / "browser_audit.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("\n=== BROWSER AUDIT REPORT ===")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
