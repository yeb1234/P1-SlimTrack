from playwright.sync_api import sync_playwright
from pathlib import Path
import json

OUT = Path(r"C:\ProjectYeb\P1D\ui-design-runs\_shots\demo-audit")
URL = "http://127.0.0.1:11111/"

with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    for demo, fn in [("demo1", "getDemoScenarioData"), ("demo2", "getDemoScenarioData2")]:
        ctx = b.new_context(viewport={"width": 1440, "height": 900})
        pg = ctx.new_page()
        errors = []
        requests = []
        responses = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("request", lambda r: requests.append({"method": r.method, "url": r.url, "body": r.post_data[:400] if r.post_data else None}) if "/ai-health-report" in r.url else None)
        pg.on("response", lambda r: responses.append({"url": r.url, "status": r.status}) if "/ai-health-report" in r.url else None)
        pg.goto(URL, wait_until="networkidle")
        pg.evaluate("localStorage.removeItem('slimtrack.v2.aiReportCache')")
        pg.evaluate(f"applyDataSnapshot({fn}(), {{syncBackend:false, persist:false}})")
        pg.evaluate("showPage('report')")
        pg.wait_for_timeout(400)
        pg.evaluate("generateReport('llm')")
        pg.wait_for_timeout(15000)
        info = pg.evaluate("""() => ({
          readiness: getReportReadiness(),
          status: (document.getElementById('reportGenStatus')||{}).textContent,
          contentVisible: (document.getElementById('reportContent')||{}).style.display,
          contentText: (document.getElementById('reportContent')||{}).innerText.slice(0, 900),
          source: (typeof reportSource !== 'undefined') ? reportSource : null,
          buttons: (document.getElementById('genAiBtn')||{}).textContent
        })""")
        print("=====", demo, "=====")
        print("requests:", json.dumps(requests, ensure_ascii=False))
        print("responses:", json.dumps(responses, ensure_ascii=False))
        print("info:", json.dumps(info, ensure_ascii=False, indent=1))
        print("errors:", errors)
        pg.screenshot(path=str(OUT / f"{demo}-report.png"), full_page=True)
        ctx.close()
    b.close()
print("report audit done")
