from pathlib import Path
from playwright.sync_api import sync_playwright

html = Path(r"C:\ProjectYeb\P1D\docs\deploy\SlimTrack-IP演示部署教程.html").resolve()
out = html.parent / "_preview"
out.mkdir(exist_ok=True)

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1440, "height": 1000}, device_scale_factor=1)
    page.goto(html.as_uri(), wait_until="load")
    for section in ["code", "up", "demo", "ops", "final"]:
        page.locator(f"#{section}").screenshot(path=str(out / f"desktop-{section}.png"))
    page.set_viewport_size({"width": 390, "height": 844})
    page.locator("#code").screenshot(path=str(out / "mobile-code.png"))
    page.locator("#final").screenshot(path=str(out / "mobile-final.png"))
    print("done")
    browser.close()
