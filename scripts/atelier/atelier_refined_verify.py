"""Final refinement Playwright verification & 13+ required screenshots for OpsPulse Atelier."""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:5174"
API = "http://127.0.0.1:8001"
OUT = Path(r"D:\OpsPulse-Atelier\docs\atelier\screenshots-refined")
OUT.mkdir(parents=True, exist_ok=True)


def api_json(method: str, path: str, body=None, token=None):
    hdrs = {"Content-Type": "application/json"}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def check_sidebar_indicator_center(page, nav_href: str) -> dict:
    info = page.evaluate(
        """(href) => {
          const item = document.querySelector(`nav a[href='${href}']`);
          if (!item) return { ok: false, reason: 'nav item not found' };
          const bar = item.querySelector('span.bg-accent');
          if (!bar) return { ok: false, reason: 'active indicator bar not found' };
          const ir = item.getBoundingClientRect();
          const br = bar.getBoundingClientRect();
          const itemCy = ir.top + ir.height / 2;
          const barCy = br.top + br.height / 2;
          const delta = Math.abs(itemCy - barCy);
          const inside = br.top >= ir.top && br.bottom <= ir.bottom && br.left >= ir.left && br.right <= ir.right;
          return { ok: delta <= 2 && inside, delta_px: +delta.toFixed(2), inside, bar_h: +br.height.toFixed(1), item_h: +ir.height.toFixed(1) };
        }""",
        nav_href,
    )
    return info


def main() -> int:
    exe = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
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

        # 0. Verify legacy 'system' theme preference migrates safely to 'light'
        page.goto(f"{BASE}/login", wait_until="domcontentloaded")
        page.evaluate("localStorage.setItem('atelier_theme_pref', 'system')")
        page.goto(BASE, wait_until="domcontentloaded")
        page.locator("#identifier").wait_for(state="visible", timeout=15000)
        migrated_pref = page.evaluate("localStorage.getItem('atelier_theme_pref')")
        root_opens_login = "/login" in page.url
        body_login = page.locator("body").inner_text()
        no_forbidden_login = all(
            bad not in body_login
            for bad in ("ATELIER", "Restricted Role", "Local OAuth off", "Autofill local", "OpsPulse!Local2026", "Monitor.\nDetect.")
        )
        google_disabled = page.get_by_role("button", name="Continue with Google").is_disabled()
        google_honest = page.get_by_text("Google sign-in is currently unavailable.").is_visible()
        has_demo_copy = (
            page.get_by_role("button", name="Explore Live Demo").is_visible()
            and page.get_by_text("Experience OpsPulse without creating an account.").is_visible()
        )
        page.wait_for_timeout(500)
        page.screenshot(path=str(OUT / "01-login-light.png"), full_page=False)

        # 2. Dark Login
        page.get_by_role("button", name="Dark theme").click()
        page.wait_for_timeout(450)
        page.screenshot(path=str(OUT / "02-login-dark.png"), full_page=False)
        page.get_by_role("button", name="Light theme").click()
        page.wait_for_timeout(300)

        print(f"[1] root_opens_login={root_opens_login} migrated_system_to={migrated_pref} no_forbidden={no_forbidden_login} google_disabled={google_disabled} google_honest={google_honest} demo_copy={has_demo_copy}")

        # 3. Capture Approved Horizontal Champagne-Gold Loader (Light & Dark)
        #    using Playwright route throttling ONLY (zero artificial delay inside app code!)
        def hold_refresh(route):
            time.sleep(2.2)
            route.abort()

        page.evaluate("localStorage.setItem('atelier_session_hint', '1')")
        for pref, fname in [("light", "03-loader-light.png"), ("dark", "04-loader-dark.png")]:
            page.evaluate(f"localStorage.setItem('atelier_theme_pref', '{pref}')")
            page.route("**/api/v1/auth/refresh", hold_refresh)
            page.goto(BASE, wait_until="domcontentloaded")
            page.get_by_text("Loading workspace...").wait_for(state="visible", timeout=8000)
            page.wait_for_timeout(550)
            page.screenshot(path=str(OUT / fname), full_page=False)
            page.unroute("**/api/v1/auth/refresh")
            # wait briefly for aborted refresh to settle back to login
            page.wait_for_timeout(1900)

        page.evaluate("localStorage.removeItem('atelier_session_hint'); localStorage.setItem('atelier_theme_pref', 'light')")

        # 4. Explore Live Demo button works end-to-end
        page.goto(BASE, wait_until="domcontentloaded")
        page.get_by_role("button", name="Explore Live Demo").wait_for(state="visible", timeout=15000)
        t_login = time.perf_counter()
        page.get_by_role("button", name="Explore Live Demo").click()
        page.get_by_text("Operations Overview").first.wait_for(state="visible", timeout=15000)
        page.get_by_text("reporting healthy").or_(page.get_by_text("online ·")).first.wait_for(state="visible", timeout=15000)
        demo_login_ms = round((time.perf_counter() - t_login) * 1000, 1)
        page.wait_for_timeout(900)
        heap_mb = page.evaluate("performance.memory ? +(performance.memory.usedJSHeapSize / 1048576).toFixed(2) : null")
        print(f"[2] Explore Live Demo -> Overview={demo_login_ms}ms | heap={heap_mb}MB | SSE={sse_info}")

        # 5. Check Incident Response EMPTY state (before acknowledging/resolving)
        has_awaiting = page.get_by_text("Awaiting incident data").is_visible()
        print(f"[3] Incident Response empty state visible={has_awaiting}")
        page.screenshot(path=str(OUT / "05-overview-light.png"), full_page=False)
        page.screenshot(path=str(OUT / "09-incident-response-empty.png"), full_page=False)

        # 6. Sidebar active indicator mathematical center check on System Health (Light & Dark)
        page.locator("nav a[href='/health']").first.click()
        page.wait_for_timeout(550)
        ind_light = check_sidebar_indicator_center(page, "/health")
        sidebar_box = page.locator("aside").first.bounding_box()
        if sidebar_box:
            page.screenshot(
                path=str(OUT / "07-sidebar-indicator-light.png"),
                clip={"x": sidebar_box["x"], "y": sidebar_box["y"], "width": sidebar_box["width"] + 20, "height": sidebar_box["height"]},
            )
        page.get_by_role("button", name="Dark theme").click()
        page.wait_for_timeout(450)
        ind_dark = check_sidebar_indicator_center(page, "/health")
        if sidebar_box:
            page.screenshot(
                path=str(OUT / "08-sidebar-indicator-dark.png"),
                clip={"x": sidebar_box["x"], "y": sidebar_box["y"], "width": sidebar_box["width"] + 20, "height": sidebar_box["height"]},
            )
        print(f"[4] Sidebar indicator center Light={ind_light} | Dark={ind_dark}")

        # 7. Dark Operations Overview
        page.locator("nav a[href='/']").first.click()
        page.wait_for_timeout(700)
        page.screenshot(path=str(OUT / "06-overview-dark.png"), full_page=False)

        # 8. Rules alignment check (1440px)
        page.get_by_role("button", name="Light theme").click()
        page.locator("nav a[href='/rules']").first.click()
        page.wait_for_timeout(650)
        page.screenshot(path=str(OUT / "14-rules-aligned.png"), full_page=False)

        # 9. Settings showing ONLY Light & Dark (no System!)
        page.locator("nav a[href='/settings']").first.click()
        page.wait_for_timeout(550)
        settings_text = page.locator("main").inner_text()
        has_only_two_themes = (
            "Porcelain (Light)" in settings_text
            and "Obsidian (Dark)" in settings_text
            and "automatic system" not in settings_text.lower()
            and page.get_by_role("button", name="System theme").count() == 0
        )
        page.screenshot(path=str(OUT / "11-settings-light-dark.png"), full_page=False)
        print(f"[5] Settings has ONLY Light & Dark={has_only_two_themes}")

        # 10. Real MTTA / MTTR verification in isolated Atelier DB (5434)
        #     Acknowledge & resolve ONE open incident as admin, then reload Overview!
        admin_tok = api_json("POST", "/api/v1/auth/login", {"identifier": "operator@opspulse.local", "password": "OpsPulse!Local2026"})["access_token"]
        incs = api_json("GET", "/api/v1/incidents?page=1&page_size=1&status=open", token=admin_tok)["items"]
        mtta_val = None
        mttr_val = None
        if incs:
            iid = incs[0]["id"]
            api_json("POST", f"/api/v1/incidents/{iid}/acknowledge", {"note": "Atelier MTTA verification"}, token=admin_tok)
            time.sleep(1.1)
            api_json("POST", f"/api/v1/incidents/{iid}/resolve", {"resolution_notes": "Atelier MTTR verification"}, token=admin_tok)
            m = api_json("GET", "/api/v1/system/metrics", token=admin_tok)
            mtta_val = m["incidents"]["mtta_seconds"]
            mttr_val = m["incidents"]["mttr_seconds"]
        page.locator("nav a[href='/']").first.click()
        page.wait_for_timeout(1200)
        # Force refetch metrics
        page.reload(wait_until="domcontentloaded")
        page.get_by_text("Incident Response").first.wait_for(state="visible", timeout=15000)
        page.wait_for_timeout(900)
        mtta_visible = page.get_by_text("MTTA").first.is_visible() and page.get_by_text("MTTR").first.is_visible()
        page.screenshot(path=str(OUT / "10-incident-response-data.png"), full_page=False)
        print(f"[6] Real Incident Response metrics: mtta_s={mtta_val}, mttr_s={mttr_val}, card_visible={mtta_visible}")

        # 11. Responsive overflow sweep across ALL 7 required widths
        overflow: dict[str, bool] = {}
        for w, h in [(1920, 1080), (1440, 900), (1280, 800), (1024, 768), (768, 1024), (390, 844), (360, 740)]:
            page.set_viewport_size({"width": w, "height": h})
            page.wait_for_timeout(280)
            overflow[f"{w}x{h}"] = page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
        print(f"[7] Responsive overflow all_ok={all(overflow.values())} | {overflow}")

        # 12. Mobile dashboard (390x844)
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(450)
        page.screenshot(path=str(OUT / "13-mobile-dashboard.png"), full_page=False)

        # 13. Logout + Mobile login (390x844)
        page.set_viewport_size({"width": 1440, "height": 900})
        page.get_by_role("button", name="Sign out").first.click()
        page.get_by_role("button", name="Explore Live Demo").wait_for(state="visible", timeout=15000)
        logged_out = True
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(400)
        page.screenshot(path=str(OUT / "12-mobile-login.png"), full_page=False)

        # 14. Reduced-motion check
        rm_ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        rm_page = rm_ctx.new_page()
        rm_page.goto(BASE, wait_until="domcontentloaded")
        rm_active = rm_page.evaluate("window.matchMedia('(prefers-reduced-motion: reduce)').matches")
        rm_ctx.close()

        browser.close()

    summary = {
        "root_opens_login": root_opens_login,
        "migrated_system_to": migrated_pref,
        "no_forbidden_login_labels": no_forbidden_login,
        "google_disabled_when_unconfigured": google_disabled,
        "google_honest_message": google_honest,
        "demo_copy_exact": has_demo_copy,
        "demo_login_to_overview_ms": demo_login_ms,
        "heap_mb": heap_mb,
        "sse": sse_info,
        "incident_response_empty_seen": has_awaiting,
        "incident_response_mtta_s": mtta_val,
        "incident_response_mttr_s": mttr_val,
        "incident_response_live_card": mtta_visible,
        "sidebar_indicator_light": ind_light,
        "sidebar_indicator_dark": ind_dark,
        "settings_only_two_themes": has_only_two_themes,
        "logged_out": logged_out,
        "reduced_motion_detected": rm_active,
        "overflow_no_scroll": overflow,
        "screenshots_saved": len(list(OUT.glob("*.png"))),
        "console_errors": console_errors,
        "page_errors": page_errors,
        "failed_requests": failed_requests,
    }
    (OUT / "verify-refined-results.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n=== REFINED VERIFY SUMMARY ===")
    print(json.dumps(summary, indent=2))

    ok = (
        root_opens_login
        and migrated_pref == "light"
        and no_forbidden_login
        and google_disabled
        and google_honest
        and has_demo_copy
        and ind_light.get("ok")
        and ind_dark.get("ok")
        and has_only_two_themes
        and mtta_visible
        and logged_out
        and all(overflow.values())
        and not page_errors
        and not failed_requests
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
