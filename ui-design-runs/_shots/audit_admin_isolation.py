from playwright.sync_api import sync_playwright
from pathlib import Path
import json
import time

OUT = Path(r"C:\ProjectYeb\P1D\ui-design-runs\_shots\admin-audit")
OUT.mkdir(parents=True, exist_ok=True)
URL = "http://127.0.0.1:11111/"

DUMP = """() => ({
  auth: authState,
  name: state.name,
  weight: state.weight,
  goalWeight: state.goalWeight,
  height: state.height,
  activityIdx: state.activityIdx,
  speedIdx: state.speedIdx,
  manualDailyIntake: state.manualDailyIntake,
  waterGoal: state.waterGoal,
  hasOldGoal: state.hasOldGoal,
  isEmptyProfile: state.isEmptyProfile,
  weightCount: weightLog.length,
  dietDays: Object.keys(dietLog).length,
  dietMeals: Object.values(dietLog).reduce((n, d) => n + (d ? d.length : 0), 0),
  waterDays: Object.keys(waterLog).length,
  sleepDays: Object.keys(sleepLog).length,
  demoFlag: getDemoFlag(),
  storageKey: storageKey(),
  bodyText: document.body.innerText.slice(0, 300)
})"""

with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)

    # ---- admin login through the real modal ----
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
    admin = pg.evaluate(DUMP)
    print("===== admin =====")
    print(json.dumps(admin, ensure_ascii=False, indent=1))
    print("errors:", errors)
    for page_id in ["dashboard", "sleep", "diet", "profile"]:
        pg.evaluate(f"showPage('{page_id}')")
        pg.wait_for_timeout(700)
        pg.screenshot(path=str(OUT / f"admin-{page_id}.png"), full_page=(page_id != "dashboard"))

    # The admin account's backend data must survive a second login.
    token = admin["auth"]["token"]
    admin_snapshot = pg.evaluate("""async (token) => {
      const r = await fetch('/api/v2/snapshot', {headers: {Authorization: 'Bearer ' + token}});
      const j = await r.json();
      return {
        weightCount: (j.data.weightLog || []).length,
        sleepDays: Object.keys(j.data.sleepLog || {}).length,
        dietDays: Object.keys(j.data.dietLog || {}).length,
        name: j.data.profile && j.data.profile.name,
        demoId: j.data.demoId
      };
    }""", token)
    print("admin backend:", json.dumps(admin_snapshot, ensure_ascii=False))
    ctx.close()

    # ---- brand-new account must start empty, not inherit admin/default ----
    ctx2 = b.new_context(viewport={"width": 1440, "height": 900})
    pg2 = ctx2.new_page()
    errors2 = []
    pg2.on("pageerror", lambda e: errors2.append(str(e)))
    pg2.goto(URL, wait_until="networkidle")
    username = f"iso{int(time.time())}"
    pg2.evaluate("openAuthDialog()")
    pg2.fill("#authUser", username)
    pg2.fill("#authPass", "IsoDemo2026")
    pg2.click("#authModal button:has-text('注册')")
    pg2.wait_for_timeout(1800)
    fresh = pg2.evaluate(DUMP)
    print("===== fresh", username, "=====")
    print(json.dumps(fresh, ensure_ascii=False, indent=1))
    print("errors:", errors2)

    # A fresh account writes a sleep row; admin's data must remain unchanged.
    token2 = fresh["auth"]["token"]
    write = pg2.evaluate("""async (token) => {
      const r = await fetch('/api/v2/sleep-log', {
        method: 'POST',
        headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + token},
        body: JSON.stringify({date: '2026-11-16', sleep_hours: 6.5, quality: 'fair'})
      });
      return {status: r.status, body: await r.json()};
    }""", token2)
    print("fresh write:", json.dumps(write, ensure_ascii=False))

    admin_after = pg2.evaluate("""async (token) => {
      const r = await fetch('/api/v2/snapshot', {headers: {Authorization: 'Bearer ' + token}});
      const j = await r.json();
      return {
        weightCount: (j.data.weightLog || []).length,
        sleepDays: Object.keys(j.data.sleepLog || {}).length,
        dietDays: Object.keys(j.data.dietLog || {}).length,
        name: j.data.profile && j.data.profile.name,
        demoId: j.data.demoId
      };
    }""", token)
    print("admin after fresh write:", json.dumps(admin_after, ensure_ascii=False))

    ctx2.close()
    b.close()
print("audit done")
