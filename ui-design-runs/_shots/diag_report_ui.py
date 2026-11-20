from playwright.sync_api import sync_playwright
import json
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
    pg.wait_for_timeout(2500)
    info = pg.evaluate("""() => {
      const keys = Object.keys(localStorage).filter(k => k.includes('slimtrack.report.cache'));
      return {
        authToken: (authState && authState.token || '').length,
        apiUser: getApiUserId(),
        stateName: state.name,
        cacheKey: reportCacheKey(),
        reportCacheKeys: keys,
        cacheSizes: keys.map(k => [k, (localStorage.getItem(k) || '').length]),
        readiness: getReportReadiness(),
        buttonText: document.getElementById('genAiBtn')?.textContent,
        buttonDisabled: document.getElementById('genAiBtn')?.disabled,
        status: document.getElementById('reportGenStatus')?.textContent
      };
    }""")
    print(json.dumps(info, ensure_ascii=False, indent=2))
    print("errors", errors)
    ctx.close(); b.close()
