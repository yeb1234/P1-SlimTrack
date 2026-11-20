from playwright.sync_api import sync_playwright
import json, time
URL = "http://127.0.0.1:11111/"
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    ctx = b.new_context(viewport={"width": 1440, "height": 900})
    pg = ctx.new_page()
    events = []
    pg.on("console", lambda m: events.append(("console", m.type, m.text)))
    pg.on("request", lambda r: events.append(("request", r.method, r.url)) if "ai-health-report" in r.url else None)
    pg.on("response", lambda r: events.append(("response", r.status, r.url)) if "ai-health-report" in r.url else None)
    pg.on("requestfailed", lambda r: events.append(("failed", r.url, r.failure)))
    pg.on("pageerror", lambda e: events.append(("pageerror", str(e))))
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
    pg.wait_for_timeout(400)
    pg.evaluate("Object.keys(localStorage).filter(k => k.includes('slimtrack.report.cache')).forEach(k => localStorage.removeItem(k))")
    print("before", pg.evaluate("""() => ({user:getApiUserId(), keys:Object.keys(localStorage).filter(k=>k.includes('report.cache')), readiness:getReportReadiness(), btn:document.getElementById('genAiBtn')?.textContent})"""))
    pg.click("#genAiBtn")
    for i in range(5):
        pg.wait_for_timeout(2000)
        print(i, pg.evaluate("document.getElementById('reportGenStatus')?.textContent"))
    print(json.dumps(events, ensure_ascii=False, indent=2, default=str))
    print(pg.evaluate("""() => ({status: document.getElementById('reportGenStatus')?.textContent, src: document.getElementById('reportMonth')?.textContent, len: (document.getElementById('aiReportText')?.innerText||'').length, cacheKeys: Object.keys(localStorage).filter(k=>k.includes('report.cache'))})"""))
    ctx.close(); b.close()
