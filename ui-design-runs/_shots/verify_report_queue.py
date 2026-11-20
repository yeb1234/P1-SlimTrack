from playwright.sync_api import sync_playwright
URL = "http://127.0.0.1:11111/"
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    ctx = b.new_context(viewport={"width": 1440, "height": 900})
    pg = ctx.new_page()
    pg.goto(URL, wait_until="networkidle")
    pg.evaluate("openAuthDialog()")
    pg.fill("#authUser", "admin")
    pg.fill("#authPass", "AdminDemo@2026")
    pg.click("button.auth-primary")
    pg.wait_for_function("typeof authState !== 'undefined' && !!authState.token", timeout=10000)
    pg.wait_for_function("getApiUserId() !== 'default'", timeout=10000)
    pg.wait_for_timeout(1200)
    pg.evaluate("showPage('report')")
    pg.wait_for_timeout(1200)
    print(pg.evaluate("document.getElementById('reportQueueStatus')?.textContent || ''"))
    ctx.close(); b.close()
