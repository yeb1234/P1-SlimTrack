from playwright.sync_api import sync_playwright
from pathlib import Path
import json
import time

OUT = Path(r"C:\ProjectYeb\P1D\ui-design-runs\_shots\admin-audit")
OUT.mkdir(parents=True, exist_ok=True)
URL = "http://127.0.0.1:11111/"

DUMP = """() => ({
  user: authState.username,
  name: state.name,
  weightCount: weightLog.length,
  sleepDays: Object.keys(sleepLog).length,
  dietDays: Object.keys(dietLog).length,
  isEmptyProfile: state.isEmptyProfile,
  sleepSlider: document.getElementById('sleep_hours_slider').value,
  sleepLabel: document.getElementById('sleep_hours_label').textContent,
  todaySleep: sleepLog[getTodayLocalDate()] || null,
  reportPeriod: document.getElementById('reportPeriod').textContent,
  lostLabel: document.querySelector('#rpt_lost')?.closest('.metric')?.querySelector('.metric-label')?.textContent || '',
  reportLost: document.getElementById('rpt_lost').textContent,
  demoFlag: getDemoFlag()
})"""

with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)

    # 1) admin: backend hydration + sleep form + report base
    ctx = b.new_context(viewport={"width": 1440, "height": 900})
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(URL, wait_until="networkidle")
    pg.evaluate("openAuthDialog()")
    pg.fill("#authUser", "admin")
    pg.fill("#authPass", "AdminDemo@2026")
    pg.click("button.auth-primary")
    pg.wait_for_timeout(1800)
    pg.evaluate("renderBaseReport({reveal:false})")
    pg.evaluate("showPage('sleep')")
    pg.wait_for_timeout(700)
    admin = pg.evaluate(DUMP)
    print("===== admin final =====")
    print(json.dumps(admin, ensure_ascii=False, indent=1))
    print("errors:", errors)
    pg.screenshot(path=str(OUT / "admin-report-base.png"), full_page=True)
    ctx.close()

    # 2) local default demo -> register new account must be empty
    ctx2 = b.new_context(viewport={"width": 1440, "height": 900})
    pg2 = ctx2.new_page()
    pg2.goto(URL, wait_until="networkidle")
    pg2.evaluate("applyDataSnapshot(getDemoScenarioData(), {syncBackend:false, persist:true})")
    pg2.wait_for_timeout(300)
    username = f"iso2{int(time.time())}"
    pg2.evaluate("openAuthDialog()")
    pg2.fill("#authUser", username)
    pg2.fill("#authPass", "IsoDemo2026")
    pg2.click("#authModal button:has-text('注册')")
    pg2.wait_for_timeout(1800)
    fresh = pg2.evaluate(DUMP)
    print("===== fresh after default demo =====")
    print(json.dumps(fresh, ensure_ascii=False, indent=1))
    ctx2.close()

    # 3) local default demo -> login admin must be replaced by backend demo1
    ctx3 = b.new_context(viewport={"width": 1440, "height": 900})
    pg3 = ctx3.new_page()
    pg3.goto(URL, wait_until="networkidle")
    pg3.evaluate("applyDataSnapshot(getDemoScenarioData2(), {syncBackend:false, persist:true})")
    pg3.wait_for_timeout(300)
    pg3.evaluate("openAuthDialog()")
    pg3.fill("#authUser", "admin")
    pg3.fill("#authPass", "AdminDemo@2026")
    pg3.click("button.auth-primary")
    pg3.wait_for_timeout(1800)
    pg3.evaluate("showPage('sleep')")
    pg3.wait_for_timeout(700)
    admin2 = pg3.evaluate(DUMP)
    print("===== admin after local demo2 =====")
    print(json.dumps(admin2, ensure_ascii=False, indent=1))
    ctx3.close()
    b.close()
print("final audit done")
