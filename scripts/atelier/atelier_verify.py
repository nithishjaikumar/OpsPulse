"""Comprehensive Playwright verification & dual-theme screenshot capture for OpsPulse Atelier."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:5174"
ATELIER_ROOT = Path(r"D:\OpsPulse-Atelier")
LIGHT_DIR = ATELIER_ROOT / "docs" / "atelier" / "screenshots" / "light"
DARK_DIR = ATELIER_ROOT / "docs" / "atelier" / "screenshots" / "dark"
MOBILE_DIR = ATELIER_ROOT / "docs" / "atelier" / "screenshots" / "mobile"
for d in (LIGHT_DIR, DARK_DIR, MOBILE_DIR):
    d.mkdir(parents=True, exist_ok=True)


def pick_browser() -> str | None:
    for p in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ):
        if Path(p).exists():
            return p
    return None


def capture_authed_spa(page, out_dir: Path) -> None:
    """Navigate exclusively via real SPA sidebar links (single SSE connection, zero refresh races)."""
    # Overview
    page.locator("nav a[href='/']").first.click()
    page.get_by_text("Operations Overview").first.wait_for(state="visible", timeout=15000)
    page.get_by_text("reporting healthy").or_(page.get_by_text("online ·")).first.wait_for(
        state="visible", timeout=15000
    )
    page.wait_for_timeout(1200)
    page.screenshot(path=str(out_dir / "03-overview.png"), full_page=False)

    # Command palette
    page.keyboard.press("Control+k")
    page.wait_for_timeout(350)
    page.screenshot(path=str(out_dir / "15-command-palette.png"), full_page=False)
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)

    # Main pages
    for route, fname in [
        ("/devices", "04-devices.png"),
        ("/events", "06-events.png"),
        ("/incidents", "08-incidents.png"),
        ("/rules", "10-rules.png"),
        ("/chaos", "11-chaos-lab.png"),
        ("/health", "12-system-health.png"),
        ("/notifications", "13-notifications.png"),
        ("/settings", "14-settings.png"),
    ]:
        page.locator(f"nav a[href='{route}']").first.click()
        page.wait_for_timeout(750)
        page.screenshot(path=str(out_dir / fname), full_page=False)

    # Device detail
    page.locator("nav a[href='/devices']").first.click()
    page.wait_for_timeout(650)
    dev_link = page.locator("a[href='/devices/dev-blr-01']").first
    if dev_link.count() > 0:
        dev_link.click()
        page.wait_for_timeout(800)
        page.screenshot(path=str(out_dir / "05-device-detail.png"), full_page=False)

    # Event Journey drawer
    page.locator("nav a[href='/events']").first.click()
    page.wait_for_timeout(750)
    first_row = page.locator("tbody tr").first
    if first_row.count() > 0:
        first_row.click()
        page.wait_for_timeout(600)
        page.screenshot(path=str(out_dir / "07-event-journey.png"), full_page=False)
        close_btn = page.get_by_label("Close journey drawer")
        if close_btn.count() > 0:
            close_btn.click()

    # Incident detail
    page.locator("nav a[href='/incidents']").first.click()
    page.wait_for_timeout(750)
    inc_link = page.locator("a[href^='/incidents/']").first
    if inc_link.count() > 0:
        inc_link.click()
        page.wait_for_timeout(750)
        page.screenshot(path=str(out_dir / "09-incident-detail.png"), full_page=False)


def main() -> int:
    exe = pick_browser()
    print(f"[atelier-qa] Browser: {exe}")

    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[dict] = []
    sse_info: dict = {"connected": False, "status": None}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=exe)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()

        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(str(e)))

        def on_resp(resp):
            if "/api/v1/stream" in resp.url:
                sse_info["connected"] = resp.status == 200
                sse_info["status"] = resp.status
            if resp.status >= 400 and "auth/refresh" not in resp.url and "favicon" not in resp.url:
                failed_requests.append({"url": resp.url, "status": resp.status})

        page.on("response", on_resp)

        # 1. Landing page unauthenticated (Porcelain Light default + Obsidian Dark)
        t0 = time.perf_counter()
        page.goto(BASE, wait_until="domcontentloaded", timeout=30000)
        page.get_by_text("Monitor.").first.wait_for(state="visible", timeout=15000)
        landing_load_ms = round((time.perf_counter() - t0) * 1000, 1)
        default_is_light = page.evaluate("!document.documentElement.classList.contains('dark')")
        page.wait_for_timeout(800)
        page.screenshot(path=str(LIGHT_DIR / "01-landing.png"), full_page=False)

        page.get_by_role("button", name="Dark theme").click()
        page.wait_for_timeout(450)
        page.screenshot(path=str(DARK_DIR / "01-landing.png"), full_page=False)
        page.get_by_role("button", name="Light theme").click()
        page.wait_for_timeout(300)
        print(f"[1] Landing load={landing_load_ms}ms | default_is_light={default_is_light}")

        # 2. Login page unauthenticated (Light & Dark)
        page.get_by_role("link", name="Sign In").first.click()
        page.locator("#identifier").wait_for(state="visible", timeout=15000)
        page.wait_for_timeout(500)
        page.screenshot(path=str(LIGHT_DIR / "02-login.png"), full_page=False)
        page.get_by_role("button", name="Dark theme").click()
        page.wait_for_timeout(400)
        page.screenshot(path=str(DARK_DIR / "02-login.png"), full_page=False)
        page.get_by_role("button", name="Light theme").click()
        page.wait_for_timeout(300)

        # 3. Verify local autofill button absent from production bundle
        autofill_absent = page.get_by_role("button", name="Autofill local demo credentials").count() == 0
        print(f"[1b] Local autofill button absent in prod build={autofill_absent}")

        # 4. Sign in via local operator credentials & measure login -> Overview
        page.locator("#identifier").fill("operator@opspulse.local")
        page.locator("#password").fill("OpsPulse!Local2026")
        t_login = time.perf_counter()
        page.get_by_role("button", name="Sign in to OpsPulse").click()
        page.get_by_text("Operations Overview").first.wait_for(state="visible", timeout=15000)
        page.get_by_text("reporting healthy").or_(page.get_by_text("online ·")).first.wait_for(
            state="visible", timeout=15000
        )
        login_to_dash_ms = round((time.perf_counter() - t_login) * 1000, 1)
        page.wait_for_timeout(1200)
        heap_mb = page.evaluate(
            "performance.memory ? +(performance.memory.usedJSHeapSize / 1048576).toFixed(2) : null"
        )
        print(f"[2] Login->Overview={login_to_dash_ms}ms | heap={heap_mb}MB | SSE={sse_info}")

        # 5. Session persistence across hard reload
        page.reload(wait_until="domcontentloaded", timeout=30000)
        page.get_by_text("Operations Overview").first.wait_for(state="visible", timeout=15000)
        reload_authed = page.get_by_text("Operations Overview").first.is_visible()
        print(f"[3] Reload session persisted={reload_authed}")

        # 6. Light suite (Porcelain)
        capture_authed_spa(page, LIGHT_DIR)
        print(f"[4] Light suite captured ({len(list(LIGHT_DIR.glob('*.png')))} PNGs)")

        # 7. Switch to Dark (Obsidian) via UI control & verify persistence across reload
        page.get_by_role("button", name="Dark theme").click()
        page.wait_for_timeout(400)
        page.reload(wait_until="domcontentloaded", timeout=30000)
        page.get_by_text("Operations Overview").first.wait_for(state="visible", timeout=15000)
        dark_persisted = page.evaluate("document.documentElement.classList.contains('dark')")
        capture_authed_spa(page, DARK_DIR)
        print(f"[5] Dark suite captured ({len(list(DARK_DIR.glob('*.png')))} PNGs) | persisted={dark_persisted}")

        # 8. Responsive overflow sweep across all 7 required widths
        overflow: dict[str, bool] = {}
        page.locator("nav a[href='/']").first.click()
        page.wait_for_timeout(500)
        for w, h in [(1920, 1080), (1440, 900), (1280, 800), (1024, 768), (768, 1024), (390, 844), (360, 740)]:
            page.set_viewport_size({"width": w, "height": h})
            page.wait_for_timeout(300)
            no_ov = page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
            overflow[f"{w}x{h}"] = no_ov
            print(f"[6] Viewport {w}x{h} no_overflow={no_ov}")

        # 9. Mobile screenshots (390x844 — Overview & Devices in Light & Dark)
        page.set_viewport_size({"width": 390, "height": 844})
        for pref in ("light", "dark"):
            page.evaluate(
                f"localStorage.setItem('atelier_theme_pref', '{pref}'); "
                f"document.documentElement.classList.toggle('dark', '{pref}' === 'dark');"
            )
            page.wait_for_timeout(400)
            page.screenshot(path=str(MOBILE_DIR / f"overview-{pref}-390.png"), full_page=False)

        # 10. Direct /health SPA route check (verifies vite.config.ts /health/ fix!)
        page.set_viewport_size({"width": 1440, "height": 900})
        hr = page.goto(f"{BASE}/health", wait_until="domcontentloaded", timeout=30000)
        page.get_by_text("System Health").first.wait_for(state="visible", timeout=15000)
        health_route_http = hr.status if hr else None
        print(f"[7] Direct /health SPA route HTTP={health_route_http}")

        # 11. Logout cleanly
        page.get_by_role("button", name="Sign out").first.click()
        page.get_by_role("button", name="Sign in to OpsPulse").wait_for(state="visible", timeout=15000)
        logged_out = True
        print(f"[8] Logout clean={logged_out}")

        # 12. Reduced-motion check
        rm_ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        rm_page = rm_ctx.new_page()
        rm_page.goto(BASE, wait_until="domcontentloaded", timeout=30000)
        rm_active = rm_page.evaluate("window.matchMedia('(prefers-reduced-motion: reduce)').matches")
        rm_ctx.close()
        print(f"[9] prefers-reduced-motion active={rm_active}")

        browser.close()

    summary = {
        "base_url": BASE,
        "landing_load_ms": landing_load_ms,
        "login_to_dash_ms": login_to_dash_ms,
        "default_is_light": default_is_light,
        "autofill_absent_in_prod": autofill_absent,
        "dark_persisted": dark_persisted,
        "reload_authed": reload_authed,
        "health_route_http": health_route_http,
        "logged_out": logged_out,
        "reduced_motion_detected": rm_active,
        "heap_mb": heap_mb,
        "sse": sse_info,
        "overflow_no_scroll": overflow,
        "light_screenshots": len(list(LIGHT_DIR.glob("*.png"))),
        "dark_screenshots": len(list(DARK_DIR.glob("*.png"))),
        "mobile_screenshots": len(list(MOBILE_DIR.glob("*.png"))),
        "console_errors": console_errors,
        "page_errors": page_errors,
        "failed_requests": failed_requests,
    }
    (ATELIER_ROOT / "docs" / "atelier" / "verify-results.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print("\n=== ATELIER VERIFY SUMMARY ===")
    print(json.dumps(summary, indent=2))
    return 0 if (
        default_is_light
        and autofill_absent
        and dark_persisted
        and reload_authed
        and health_route_http == 200
        and logged_out
        and not page_errors
        and not failed_requests
        and all(overflow.values())
    ) else 1


if __name__ == "__main__":
    sys.exit(main())
