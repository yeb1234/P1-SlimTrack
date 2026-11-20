"""Admin UI probe: does the report button use v2 and survive a 202 queue?"""
from pathlib import Path
import json
import time

from playwright.sync_api import sync_playwright

OUT = Path(r"C:\ProjectYeb\P1D\ui-design-runs\_shots\admin-audit")
OUT.mkdir(parents=True, exist_ok=True)
URL = "http://127.0.0.1:11111/"

with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    ctx = b.new_context(viewport={"width": 1440, "height": 900})
    pg = ctx.new_page()
    errors = []
    report_calls = []
    console_events = []
    pg.on("console", lambda m: console_events.append((m.type, m.text)))
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("response", lambda r: report_calls.append({"status": r.status, "url": r.url})
          if "/ai-health-report" in r.url else None)

    pg.goto(URL, wait_until="networkidle")
    pg.evaluate("openAuthDialog()")
    pg.fill("#authUser", "admin")
    pg.fill("#authPass", "AdminDemo@2026")
    pg.click("button.auth-primary")
    pg.wait_for_function("typeof authState !== 'undefined' && !!authState.token", timeout=10000)
    pg.wait_for_function("getApiUserId() !== 'default'", timeout=10000)
    pg.wait_for_timeout(1200)
    pg.evaluate("showPage('report')")
    pg.evaluate("renderBaseReport({reveal:false})")
    pg.wait_for_timeout(500)
    pg.evaluate("Object.keys(localStorage).filter(k => k.includes('slimtrack.report.cache')).forEach(k => localStorage.removeItem(k))")
    print("before", pg.evaluate("""() => ({
      user: getApiUserId(),
      keys: Object.keys(localStorage).filter(k => k.includes('report.cache')),
      readiness: getReportReadiness(),
      button: document.getElementById('genAiBtn')?.textContent,
      status: document.getElementById('reportGenStatus')?.textContent
    })"""))
    pg.click("#genAiBtn")

    status = ""
    content_visible = "none"
    for _ in range(65):
        pg.wait_for_timeout(4000)
        status = pg.evaluate("document.getElementById('reportGenStatus')?.textContent || ''")
        content_visible = pg.evaluate("document.getElementById('reportContent')?.style.display || 'none'")
        if content_visible != "none" and "当前展示" in status and "正在" not in status:
            break

    info = pg.evaluate("""() => ({
      status: document.getElementById('reportGenStatus')?.textContent || '',
      contentDisplay: document.getElementById('reportContent')?.style.display || 'none',
      source: document.getElementById('reportMonth')?.textContent || '',
      aiTextLength: (document.getElementById('aiReportText')?.innerText || '').length,
      cachedLocal: localStorage.getItem(reportCacheKey()) ? true : false
    })""")
    info["reportCalls"] = report_calls
    info["errors"] = errors
    info["console"] = console_events
    print(json.dumps(info, ensure_ascii=False, indent=2))
    pg.screenshot(path=str(OUT / "admin-report-v2-poll.png"), full_page=True)
    ctx.close()
    b.close()
