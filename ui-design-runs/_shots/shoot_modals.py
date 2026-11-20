from playwright.sync_api import sync_playwright
from pathlib import Path

OUT = Path(r"C:\ProjectYeb\P1D\ui-design-runs\_shots\pages")
URL = "http://127.0.0.1:11111/"

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    for prefix, w, h, mobile in [("d", 1440, 900, False), ("m", 390, 844, True)]:
        ctx = browser.new_context(viewport={"width": w, "height": h}, is_mobile=mobile, has_touch=mobile)
        page = ctx.new_page()
        page.goto(URL, wait_until="networkidle")
        page.wait_for_timeout(1200)
        page.screenshot(path=str(OUT / f"{prefix}-onboarding.png"))
        page.evaluate("document.getElementById('onboarding').style.display='none'")
        page.evaluate("openAuthDialog()")
        page.wait_for_timeout(500)
        page.screenshot(path=str(OUT / f"{prefix}-auth.png"))
        page.evaluate("closeAuthDialog(); toggleChat()")
        page.wait_for_timeout(800)
        page.screenshot(path=str(OUT / f"{prefix}-chat.png"))
        ctx.close()
    browser.close()
print("modals done")
