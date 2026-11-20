from pathlib import Path
from playwright.sync_api import sync_playwright

html = Path(r"C:\ProjectYeb\P1D\docs\deploy\SlimTrack-IP演示部署教程.html").resolve()
out = html.parent / "_preview"
out.mkdir(exist_ok=True)
errors = []

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1440, "height": 1000}, device_scale_factor=1)
    page.on("console", lambda msg: errors.append(f"console {msg.type}: {msg.text}") if msg.type == "error" else None)
    page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
    page.goto(html.as_uri(), wait_until="load")
    page.screenshot(path=str(out / "desktop-top.png"), full_page=False)
    page.screenshot(path=str(out / "desktop-full.png"), full_page=True)
    page.set_viewport_size({"width": 390, "height": 844})
    page.screenshot(path=str(out / "mobile-top.png"), full_page=False)
    print("title:", page.title())
    print("h1:", page.locator("h1").inner_text())
    print("port_rows:", page.locator(".port-table tbody tr").count())
    print("checkboxes:", page.locator(".check input[type=checkbox]").count())
    print("copy_buttons:", page.locator(".copy").count())
    print("errors:", errors)
    browser.close()
print("screenshots:", out)
