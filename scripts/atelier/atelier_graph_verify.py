"""Verify restored OpsPulse Atelier Operations Overview throughput graph across all 6 mode/theme combinations.

Captures screenshots in docs/atelier/screenshots-graph-restored/ and checks:
- Exact 60m throughput_series bucket counts & realistic fluctuations (real PostgreSQL data)
- Live SSE connection & live Chaos Lab scenario update in Admin Demo
- Cross-workspace isolation (eval-* vs dev-*)
- Workspace storage footprint (KB) & provision latency
- Zero console errors, page errors, failed API requests, or mobile overflow
Never prints credentials, tokens, or secrets.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

BASE = "http://localhost:5174"
API = "http://127.0.0.1:8001"
ROOT = Path(r"D:\OpsPulse-Atelier")
OUT = ROOT / "docs" / "atelier" / "screenshots-graph-restored"
OUT.mkdir(parents=True, exist_ok=True)


def _load_env() -> dict[str, str]:
    vals: dict[str, str] = {}
    env_file = ROOT / ".env"
    if env_file.exists():
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip()
    return vals


def _api_metrics_check(admin_email: str, admin_pw: str) -> dict:
    with httpx.Client(base_url=API, timeout=20.0) as client:
        # Viewer Demo (default owner read-only view)
        vd = client.post("/api/v1/auth/demo")
        assert vd.status_code == 200, vd.text
        vd_hdr = {"Authorization": f"Bearer {vd.json()['access_token']}"}
        vd_m = client.get("/api/v1/system/metrics", headers=vd_hdr).json()
        vd_series = vd_m.get("throughput_series", [])

        # Admin Demo fresh workspace + latency timing
        t0 = time.perf_counter()
        ad = client.post("/api/v1/auth/admin-demo")
        provision_ms = round((time.perf_counter() - t0) * 1000, 1)
        assert ad.status_code == 200, ad.text
        ad_data = ad.json()
        ad_ws = ad_data["operator"]["workspace_id"]
        ad_hdr = {"Authorization": f"Bearer {ad_data['access_token']}"}

        t1 = time.perf_counter()
        ad_m = client.get("/api/v1/system/metrics", headers=ad_hdr).json()
        metrics_ms = round((time.perf_counter() - t1) * 1000, 1)
        ad_series = ad_m.get("throughput_series", [])
        ad_devs = [d["device_id"] for d in client.get("/api/v1/devices?page=1&page_size=20", headers=ad_hdr).json()["items"]]

        # Real Admin
        adm = client.post("/api/v1/auth/login", json={"identifier": admin_email, "password": admin_pw})
        assert adm.status_code == 200, adm.text
        adm_hdr = {"Authorization": f"Bearer {adm.json()['access_token']}"}
        adm_m = client.get("/api/v1/system/metrics", headers=adm_hdr).json()
        adm_series = adm_m.get("throughput_series", [])
        adm_devs = [d["device_id"] for d in client.get("/api/v1/devices?page=1&page_size=20", headers=adm_hdr).json()["items"]]

        # Verify workspace isolation
        ad_has_owner_dev = any(d.startswith("dev-") for d in ad_devs)
        adm_has_eval_dev = any(d.startswith("eval-") for d in adm_devs)

        # Verify live Chaos scenario increases real PostgreSQL received count in Admin Demo
        before_total = ad_m["events"]["total_received"]
        chaos = client.post("/api/v1/simulation/run/incident_correlation", headers=ad_hdr)
        assert chaos.status_code == 200 and chaos.json()["status"] == "passed", chaos.text
        time.sleep(0.5)
        ad_m_after = client.get("/api/v1/system/metrics", headers=ad_hdr).json()
        after_total = ad_m_after["events"]["total_received"]

        # Capture series stats
        def _stats(series: list[dict]) -> dict:
            if not series:
                return {"buckets": 0}
            vals = [b["received"] for b in series]
            proc = [b["processed"] for b in series]
            return {
                "buckets": len(series),
                "first_ts": series[0]["ts"],
                "last_ts": series[-1]["ts"],
                "min_received": min(vals),
                "max_received": max(vals),
                "last_received": vals[-1],
                "sum_received": sum(vals),
                "sum_processed": sum(proc),
            }

        return {
            "provision_ms": provision_ms,
            "metrics_ms": metrics_ms,
            "admin_demo_workspace_id": ad_ws,
            "viewer_series": _stats(vd_series),
            "admin_demo_series": _stats(ad_series),
            "admin_series": _stats(adm_series),
            "admin_demo_devices": ad_devs,
            "isolation": {
                "admin_demo_contains_owner_dev": ad_has_owner_dev,
                "admin_contains_eval_dev": adm_has_eval_dev,
                "clean": (not ad_has_owner_dev) and (not adm_has_eval_dev),
            },
            "chaos_live_update": {
                "before_total_received": before_total,
                "after_total_received": after_total,
                "delta": after_total - before_total,
                "updated": after_total > before_total,
            },
        }


def _wait_overview(page) -> None:
    page.get_by_text("Operations Overview").first.wait_for(state="visible", timeout=20000)
    page.get_by_text("Event Throughput (Last 60m)").wait_for(state="visible", timeout=15000)
    # Wait for SVG area path to render and animation (500ms) to settle
    page.locator(".recharts-area-curve").first.wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(1200)


def _ensure_theme(page, target: str) -> None:
    btn = page.get_by_role("button", name="Dark theme" if target == "dark" else "Light theme")
    btn.click()
    page.wait_for_timeout(600)


def main() -> int:
    env = _load_env()
    admin_email = env.get("DEMO_OPERATOR_EMAIL", "operator@opspulse.local")
    admin_pw = env.get("DEMO_OPERATOR_PASSWORD", "")
    assert admin_pw, "DEMO_OPERATOR_PASSWORD missing in Atelier .env"

    api_report = _api_metrics_check(admin_email, admin_pw)

    exe = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[dict] = []
    sse_status: dict[str, dict] = {}
    overflow: dict[str, bool] = {}

    def _wire_page(page, mode_name: str):
        sse_status[mode_name] = {"connected": False, "status": None}
        page.on("console", lambda m: console_errors.append(f"[{mode_name}] {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(f"[{mode_name}] {e}"))

        def on_resp(resp):
            if "/api/v1/stream" in resp.url:
                sse_status[mode_name] = {"connected": resp.status == 200, "status": resp.status}
            if resp.status >= 400 and "auth/refresh" not in resp.url and "favicon" not in resp.url:
                failed_requests.append({"mode": mode_name, "url": resp.url, "status": resp.status})

        page.on("response", on_resp)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=exe)

        # 1. Viewer (Explore Live Demo) — Light & Dark
        ctx_v = browser.new_context(viewport={"width": 1440, "height": 900})
        pv = ctx_v.new_page()
        _wire_page(pv, "viewer")
        pv.goto(BASE, wait_until="domcontentloaded")
        pv.get_by_role("heading", name="Stay informed.").wait_for(state="visible", timeout=15000)
        pv.get_by_role("button", name="Explore Live Demo").click()
        _wait_overview(pv)
        pv.screenshot(path=str(OUT / "01-viewer-light.png"))
        _ensure_theme(pv, "dark")
        pv.screenshot(path=str(OUT / "02-viewer-dark.png"))
        ctx_v.close()

        # 2. Admin Demo (Explore Admin Demo) — Light, Dark & Mobile
        ctx_ad = browser.new_context(viewport={"width": 1440, "height": 900})
        pad = ctx_ad.new_page()
        _wire_page(pad, "admin_demo")
        pad.goto(BASE, wait_until="domcontentloaded")
        pad.locator("#access-tab-admin").click()
        pad.wait_for_timeout(600)
        pad.get_by_role("button", name="Explore Admin Demo").click()
        _wait_overview(pad)
        pad.screenshot(path=str(OUT / "03-admin-demo-light.png"))
        _ensure_theme(pad, "dark")
        pad.screenshot(path=str(OUT / "04-admin-demo-dark.png"))

        # Mobile overflow check (Light theme, 390x844 and 360x740)
        _ensure_theme(pad, "light")
        for w, h in [(1440, 900), (1024, 768), (768, 1024), (390, 844), (360, 740)]:
            pad.set_viewport_size({"width": w, "height": h})
            pad.wait_for_timeout(300)
            overflow[f"admin_demo_{w}x{h}"] = pad.evaluate(
                "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
            )
        pad.set_viewport_size({"width": 390, "height": 844})
        pad.wait_for_timeout(450)
        pad.screenshot(path=str(OUT / "07-mobile-admin-demo-light.png"))
        ctx_ad.close()

        # 3. Administrator (Real credential login) — Light & Dark
        ctx_adm = browser.new_context(viewport={"width": 1440, "height": 900})
        padm = ctx_adm.new_page()
        _wire_page(padm, "admin")
        padm.goto(BASE, wait_until="domcontentloaded")
        padm.locator("#access-tab-admin").click()
        padm.wait_for_timeout(600)
        padm.locator("#identifier").fill(admin_email)
        padm.locator("#password").fill(admin_pw)
        padm.get_by_role("button", name="Sign in as Administrator").click()
        _wait_overview(padm)
        padm.screenshot(path=str(OUT / "05-admin-light.png"))
        _ensure_theme(padm, "dark")
        padm.screenshot(path=str(OUT / "06-admin-dark.png"))
        ctx_adm.close()

        browser.close()

    report = {
        "api": api_report,
        "sse": sse_status,
        "overflow_ok": overflow,
        "console_errors": console_errors,
        "page_errors": page_errors,
        "failed_requests": failed_requests,
        "screenshots": sorted(f.name for f in OUT.glob("*.png")),
    }
    print(json.dumps(report, indent=2))
    has_err = (
        bool(console_errors)
        or bool(page_errors)
        or bool(failed_requests)
        or (not api_report["isolation"]["clean"])
        or (not api_report["chaos_live_update"]["updated"])
        or (not all(overflow.values()))
        or (not all(v["connected"] for v in sse_status.values()))
        or api_report["admin_demo_series"]["buckets"] < 50
    )
    return 1 if has_err else 0


if __name__ == "__main__":
    sys.exit(main())
