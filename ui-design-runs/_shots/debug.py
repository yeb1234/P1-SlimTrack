from playwright.sync_api import sync_playwright
from pathlib import Path

OUT = Path(r"C:\ProjectYeb\P1D\ui-design-runs\_shots")
URL = "http://127.0.0.1:11111/"

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    page.on("console", lambda m: print("CONSOLE", m.type, m.text[:200]))
    page.on("requestfailed", lambda r: print("FAILED", r.url, r.failure))
    page.on("response", lambda r: print("RESP", r.status, r.url) if "/api/" in r.url else None)
    page.goto(URL, wait_until="domcontentloaded")
    page.evaluate("localStorage.setItem('slimtrack.v2.data.default', JSON.stringify({onboardingDone:true}))")
    page.reload(wait_until="networkidle")
    page.wait_for_timeout(4000)
    print("HERO:", page.locator(".hero").inner_text()[:300].replace("\n", " | "))
    print("STATS:", page.locator(".summary-grid").inner_text()[:200].replace("\n", " | ") if page.locator(".summary-grid").count() else "no summary")
    page.screenshot(path=str(OUT / "desktop-debug.png"))
    browser.close()
