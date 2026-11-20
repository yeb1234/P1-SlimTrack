from playwright.sync_api import sync_playwright
import json

URL = "http://127.0.0.1:11111/"
errors = []
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    page = b.new_page(viewport={"width": 1440, "height": 900})
    page.on("console", lambda m: errors.append(("console", m.type, m.text)) if m.type in ("error", "warning") else None)
    page.on("pageerror", lambda e: errors.append(("pageerror", str(e))))
    page.goto(URL, wait_until="networkidle")
    page.wait_for_timeout(1200)
    for pid in ["dashboard", "profile", "log", "sleep", "diet", "exercise", "products", "report"]:
        page.evaluate(f"showPage('{pid}')")
        page.wait_for_timeout(350)
    print(json.dumps(errors, ensure_ascii=False, indent=1))
    b.close()
