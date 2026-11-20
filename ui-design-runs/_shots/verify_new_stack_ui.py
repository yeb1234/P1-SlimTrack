"""P1 new-stack UI probe: login, tab restore, report cache display, no POST."""
from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:12301/"
CACHE_KEY_PREFIX = "slimtrack.report.cache.v1."

with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    ctx = b.new_context(viewport={"width": 1440, "height": 900})
    pg = ctx.new_page()
    errors = []
    console_errors = []
    report_responses = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
    pg.on(
        "response",
        lambda r: report_responses.append({"method": r.request.method, "status": r.status, "url": r.url})
        if "/ai-health-report" in r.url
        else None,
    )

    pg.goto(URL, wait_until="networkidle")
    pg.evaluate("openAuthDialog()")
    pg.fill("#authUser", "admin")
    pg.fill("#authPass", "AdminDemo@2026")
    pg.click("button.auth-primary")
    pg.wait_for_function("typeof authState !== 'undefined' && !!authState.token", timeout=15000)
    pg.wait_for_function("getApiUserId() !== 'default'", timeout=15000)
    pg.wait_for_timeout(1200)

    # Tab restore: sleep -> reload must stay on sleep, no pageerror.
    pg.click("button.nav-btn:has-text('睡眠')")
    pg.wait_for_timeout(300)
    before = pg.evaluate(
        "() => ({active: document.querySelector('.page.active')?.id, saved: localStorage.getItem('slimtrack.current.page.' + getApiUserId())})"
    )
    pg.reload(wait_until="networkidle")
    pg.wait_for_timeout(1200)
    after = pg.evaluate(
        "() => ({active: document.querySelector('.page.active')?.id, init: document.documentElement.getAttribute('data-init-page'), saved: localStorage.getItem('slimtrack.current.page.' + getApiUserId())})"
    )

    # Report cache: create same-day synthetic cache, then reload and open report.
    pg.evaluate("showPage('report')")
    pg.evaluate("renderBaseReport({reveal:false})")
    pg.wait_for_timeout(200)
    cache = pg.evaluate(
        """() => {
          const sig = getCurrentReportCacheSignature(buildBaseReportContext(), buildUserContext());
          const payload = {signature: sig, reportText: 'UI cache probe: 今日报告无需重新生成。', fallbackUsed: false,
                           reportId: '', savedDate: getTodayLocalDate(), savedAt: Date.now()};
          localStorage.setItem(reportCacheKey(), JSON.stringify(payload));
          return {key: reportCacheKey(), savedDate: payload.savedDate, sigLength: sig.length};
        }"""
    )
    pg.reload(wait_until="networkidle")
    pg.wait_for_timeout(1200)
    pg.evaluate("showPage('report')")
    pg.wait_for_timeout(500)
    report_view = pg.evaluate(
        """() => ({
          content: document.getElementById('reportContent')?.style.display || 'none',
          aiText: (document.getElementById('aiReportText')?.innerText || '').slice(0, 40),
          status: document.getElementById('reportGenStatus')?.textContent || '',
          cacheExists: !!localStorage.getItem(reportCacheKey())
        })"""
    )
    post_calls = [r for r in report_responses if r["method"] == "POST"]
    # Clean up only our synthetic probe cache.
    pg.evaluate("localStorage.removeItem(reportCacheKey())")
    pg.screenshot(path=r"C:\ProjectYeb\P1D\ui-design-runs\_shots\new-stack-ui.png", full_page=True)

    print({
        "tab_before": before,
        "tab_after": after,
        "report_cache": cache,
        "report_view": report_view,
        "report_post_calls": post_calls,
        "pageerrors": errors,
        "console_errors": console_errors,
    })
    ctx.close()
    b.close()
