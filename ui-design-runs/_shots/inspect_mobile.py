from playwright.sync_api import sync_playwright
import json, datetime
URL="http://127.0.0.1:11111/"
with sync_playwright() as p:
    b=p.chromium.launch(channel="chrome", headless=True)
    ctx=b.new_context(viewport={"width":390,"height":844}, is_mobile=True, has_touch=True)
    pg=ctx.new_page(); pg.goto(URL, wait_until="networkidle")
    pg.evaluate("showPage('exercise')"); pg.wait_for_timeout(400)
    info=pg.evaluate("""() => {
      const g=document.querySelector('#exercise .metric-grid');
      const cs=getComputedStyle(g);
      return {cols:cs.gridTemplateColumns, display:cs.display, width:g.getBoundingClientRect().width,
        cards:[...g.children].map(c=>({w:c.getBoundingClientRect().width, span:getComputedStyle(c).gridColumn}))};
    }""")
    print(json.dumps(info, ensure_ascii=False, indent=1))
    ctx.close(); b.close()
