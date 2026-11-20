from playwright.sync_api import sync_playwright
from pathlib import Path
import json

OUT = Path(r"C:\ProjectYeb\P1D\ui-design-runs\_shots\admin-audit")
OUT.mkdir(parents=True, exist_ok=True)
URL = "http://127.0.0.1:11111/"

with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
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
    pg.evaluate("showPage('report')")
    pg.evaluate("renderBaseReport({reveal:false})")
    pg.wait_for_timeout(600)
    info = pg.evaluate("""() => ({
      period: document.getElementById('reportPeriod').textContent,
      date: document.getElementById('reportDate').textContent,
      lost: document.getElementById('rpt_lost').textContent,
      label: document.getElementById('rpt_lost').parentElement.querySelector('.metric-label')?.textContent || '',
      name: document.getElementById('reportName').textContent,
      score: document.getElementById('scoreNum').textContent,
      avgText: document.getElementById('insightWeight').textContent
    })""")
    print(json.dumps(info, ensure_ascii=False, indent=1))
    print("errors:", errors)
    pg.screenshot(path=str(OUT / "admin-report-base.png"), full_page=True)
    ctx.close()
    b.close()
