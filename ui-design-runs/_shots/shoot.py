from playwright.sync_api import sync_playwright
from pathlib import Path

OUT = Path(r"C:\ProjectYeb\P1D\ui-design-runs\_shots")
OUT.mkdir(parents=True, exist_ok=True)
URL = "http://127.0.0.1:11111/"

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    for name, w, h, mobile in [("desktop", 1440, 900, False), ("mobile", 390, 844, True)]:
        ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1,
                                  is_mobile=mobile, has_touch=mobile)
        page = ctx.new_page()
        page.goto(URL, wait_until="domcontentloaded")
        page.evaluate("localStorage.setItem('slimtrack.v2.data.default', JSON.stringify({onboardingDone:true}))")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_timeout(1200)
        page.screenshot(path=str(OUT / f"{name}-viewport.png"))
        page.screenshot(path=str(OUT / f"{name}-full.png"), full_page=True)
        print(name, page.title(), page.viewport_size)
        ctx.close()
    browser.close()
