import json
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:11111/"
USER = "demo_b"
PASS = "secret123"
OUT = Path(r"C:\ProjectYeb\P1D\ui-design-runs\_shots\audit_core_features")
OUT.mkdir(parents=True, exist_ok=True)

summary_js = """() => ({
  name: state.name || '',
  empty: state.isEmptyProfile === true,
  weights: weightLog.length,
  sleep: Object.keys(sleepLog || {}).length,
  diet: Object.keys(dietLog || {}).length,
  water: Object.keys(waterLog || {}).length,
  current: state.currentWeight || 0,
  goal: state.goalWeight || 0,
  onboarding: getComputedStyle(document.getElementById('onboarding')).display,
  active: document.querySelector('.page.active')?.id || '',
  demo: getDemoFlag(),
  errors: window.__auditErrors || []
})"""

results = {}
with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
    page = ctx.new_page()
    errors = []
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("dialog", lambda dialog: dialog.accept())

    page.goto(URL, wait_until="networkidle")
    page.evaluate("openAuthDialog()")
    page.fill("#authUser", USER)
    page.fill("#authPass", PASS)
    page.click("button.auth-primary")
    page.wait_for_function("typeof authState !== 'undefined' && !!authState.token", timeout=10000)
    page.wait_for_function("getApiUserId() !== 'default'", timeout=10000)
    page.wait_for_timeout(1200)
    # A tenant that was emptied by an earlier run can still land on the
    # onboarding overlay; hide it so the nav buttons are clickable.
    page.evaluate("document.getElementById('onboarding').style.display='none'")
    page.evaluate("window.__auditErrors = []")
    results["login"] = page.evaluate("() => ({user: getApiUserId(), token: !!authState.token})")

    # 1) Navigation across every top nav page.
    nav = {}
    for label, expected in [("概览", "dashboard"), ("档案", "profile"), ("记录", "log"),
                            ("睡眠", "sleep"), ("饮食", "diet"), ("运动", "exercise"),
                            ("产品", "products"), ("健康报告", "report")]:
        page.click(f"button.nav-btn:has-text('{label}')")
        page.wait_for_timeout(250)
        nav[expected] = page.evaluate("document.querySelector('.page.active')?.id")
    results["nav"] = nav

    # 2) Local demo load.
    page.evaluate("showPage('profile')")
    page.wait_for_timeout(300)
    page.evaluate("loadDemoScenario()")
    page.wait_for_timeout(1200)
    local_after_demo = page.evaluate(summary_js)
    results["demo1_local"] = local_after_demo

    # Wait for the profile-only sync, then reload and compare; this detects
    # whether demo data is persisted to the tenant backend or only localStorage.
    page.wait_for_timeout(2200)
    page.reload(wait_until="networkidle")
    page.wait_for_timeout(1800)
    after_reload = page.evaluate(summary_js)
    results["demo1_after_reload"] = after_reload

    # 3) Export backup and inspect its shape.
    page.evaluate("showPage('profile')")
    page.wait_for_timeout(300)
    with page.expect_download() as dl_info:
        page.click("button.backup-btn.primary")
    dl = dl_info.value
    export_path = OUT / "demo_b_backup.json"
    dl.save_as(str(export_path))
    backup = json.loads(export_path.read_text(encoding="utf-8"))
    results["export"] = {
        "keys": sorted(backup.keys()),
        "weights": len(backup.get("weightLog") or []),
        "has_sleep_top": "sleepLog" in backup,
        "sleep_top": len(backup.get("sleepLog") or {}),
        "sleep_storage": len((backup.get("storageData") or {}).get("sleepLog") or {}),
        "diet_top": len(backup.get("dietLog") or {}),
        "water_top": len(backup.get("waterLog") or {}),
    }

    # 4) Import the exported backup after wiping local state only.
    page.evaluate("resetToEmptyState({syncBackend:false, clearChatLayout:false}); persistData();")
    page.wait_for_timeout(200)
    before_import = page.evaluate(summary_js)
    page.set_input_files("#importFileInput", str(export_path))
    page.wait_for_timeout(900)
    after_import = page.evaluate(summary_js)
    results["import"] = {"before": before_import, "after": after_import}

    # 5) Clear after a server-backed demo load, then reload. This checks whether
    # the destructive button is truly destructive for a signed-in tenant.
    page.evaluate("fetch('/api/v2/demos/demo1/load', {method:'POST', headers: authHeaders()})")
    page.wait_for_timeout(1200)
    page.reload(wait_until="networkidle")
    page.wait_for_timeout(1500)
    before_clear = page.evaluate(summary_js)
    page.evaluate("clearAllData()")
    page.wait_for_timeout(500)
    after_clear = page.evaluate(summary_js)
    page.reload(wait_until="networkidle")
    page.wait_for_timeout(1800)
    after_clear_reload = page.evaluate(summary_js)
    results["clear"] = {"before": before_clear, "after": after_clear, "after_reload": after_clear_reload}

    results["console_errors"] = errors
    print(json.dumps(results, ensure_ascii=False, indent=2))
    ctx.close()
    browser.close()

(OUT / "audit_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
