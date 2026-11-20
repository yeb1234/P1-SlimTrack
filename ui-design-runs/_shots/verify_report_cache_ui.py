"""Report cache probe: no-cache GET-only, then local fallback cache restore without POST."""
from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:12301/"

with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    ctx = b.new_context(viewport={"width": 1440, "height": 900})
    pg = ctx.new_page()
    errors, console_errors, report_calls = [], [], []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
    pg.on("response", lambda r: report_calls.append({"method": r.request.method, "status": r.status, "url": r.url}) if "/ai-health-report" in r.url else None)

    pg.goto(URL, wait_until="networkidle")
    pg.evaluate("openAuthDialog()")
    pg.fill("#authUser", "admin")
    pg.fill("#authPass", "AdminDemo@2026")
    pg.click("button.auth-primary")
    pg.wait_for_function("typeof authState !== 'undefined' && !!authState.token", timeout=15000)
    pg.wait_for_function("getApiUserId() !== 'default'", timeout=15000)
    pg.wait_for_timeout(1200)

    # No cache: report page should only read queue stats, never POST generate.
    pg.evaluate("localStorage.removeItem(reportCacheKey()); showPage('report')")
    pg.wait_for_timeout(600)
    no_cache = pg.evaluate("""() => ({
      content: document.getElementById('reportContent')?.style.display || 'none',
      status: document.getElementById('reportGenStatus')?.textContent || '',
      cache: !!localStorage.getItem(reportCacheKey()),
      weight: getCurrentWeight(),
      weightEntries: weightLog.length
    })""")
    no_cache_posts = [r for r in report_calls if r["method"] == "POST"]

    # Build a local fallback report and save it as the same-day cache. No network call.
    pg.evaluate("""() => {
      renderBaseReport({reveal:false});
      const sig = getCurrentReportCacheSignature(buildBaseReportContext(), buildUserContext());
      const text = buildLocalDeepReportText('演示缓存：上游限流时使用本地兜底');
      saveCachedAiReport(sig, text, true, '');
      return {sigLength: sig.length, textLength: text.length};
    }""")
    pg.reload(wait_until="networkidle")
    pg.wait_for_timeout(1200)
    pg.evaluate("showPage('report')")
    pg.wait_for_timeout(600)
    cached = pg.evaluate("""() => ({
      content: document.getElementById('reportContent')?.style.display || 'none',
      aiText: (document.getElementById('aiReportText')?.innerText || '').slice(0, 60),
      bodyText: (document.getElementById('reportContent')?.innerText || '').slice(0, 180),
      status: document.getElementById('reportGenStatus')?.textContent || '',
      stale: document.getElementById('reportStaleBanner')?.style.display || 'none',
      cache: !!localStorage.getItem(reportCacheKey())
    })""")
    cached_posts = [r for r in report_calls if r["method"] == "POST"]
    pg.evaluate("localStorage.removeItem(reportCacheKey())")
    pg.screenshot(path=r"C:\ProjectYeb\P1D\ui-design-runs\_shots\report-cache-restore.png", full_page=True)
    print({"no_cache": no_cache, "no_cache_posts": no_cache_posts, "cached": cached,
           "cached_posts": cached_posts, "pageerrors": errors, "console_errors": console_errors})
    ctx.close(); b.close()
