from playwright.sync_api import sync_playwright
from pathlib import Path
import json

OUT = Path(r"C:\ProjectYeb\P1D\ui-design-runs\_shots\demo-audit")
OUT.mkdir(parents=True, exist_ok=True)
URL = "http://127.0.0.1:11111/"

DUMP = """() => {
  const keys = {
    weight: weightLog.length,
    dietDays: Object.keys(dietLog).length,
    dietMeals: Object.values(dietLog).reduce((n, d) => n + (d ? d.length : 0), 0),
    waterDays: Object.keys(waterLog).length,
    sleepDays: Object.keys(sleepLog).length,
  };
  return {
    state: state,
    keys,
    weightRange: weightLog.length ? [weightLog[0].date, weightLog[weightLog.length-1].date] : [],
    dietKeys: Object.keys(dietLog),
    waterKeys: Object.keys(waterLog),
    sleepKeys: Object.keys(sleepLog),
    sleepValues: sleepLog,
  };
}"""

with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    for demo, fn in [("demo1", "getDemoScenarioData"), ("demo2", "getDemoScenarioData2")]:
        ctx = b.new_context(viewport={"width": 1440, "height": 900})
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(URL, wait_until="networkidle")
        pg.evaluate(f"applyDataSnapshot({fn}(), {{syncBackend:false, persist:false}})")
        pg.wait_for_timeout(700)
        data = pg.evaluate(DUMP)
        print("=====", demo, "=====")
        print(json.dumps(data, ensure_ascii=False, indent=1))
        print("errors:", errors)
        for page_id in ["dashboard", "sleep", "diet"]:
            pg.evaluate(f"showPage('{page_id}')")
            pg.wait_for_timeout(600)
            pg.screenshot(path=str(OUT / f"{demo}-{page_id}.png"), full_page=(page_id != "dashboard"))
        ctx.close()
    b.close()
print("audit done")
