"""Validate the self-contained showcase page: DOM, video loading, interactions and smoke screenshots."""
from pathlib import Path
from playwright.sync_api import sync_playwright

HTML = Path(r"C:\ProjectYeb\P1D\showcase\项目演示台.html")
PREVIEW = Path(r"C:\ProjectYeb\P1D\showcase\_preview")
PREVIEW.mkdir(parents=True, exist_ok=True)
URL = HTML.as_uri()

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    context = browser.new_context(viewport={"width": 1440, "height": 1000}, locale="zh-CN")
    page = context.new_page()
    errors, console_errors = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
    page.goto(URL, wait_until="load")
    page.wait_for_timeout(1000)
    page.wait_for_function("document.querySelectorAll('[data-project]').length === 20", timeout=15000)
    page.wait_for_function("(() => { const v = document.querySelector('#demoVideo'); return v && v.readyState >= 1; })()", timeout=15000)

    checks = page.evaluate("""() => {
      const video = document.querySelector('#demoVideo');
      const tabs = [...document.querySelectorAll('.clip-tab')];
      return {
        title: document.title,
        h1: document.querySelector('h1')?.innerText || '',
        projectButtons: document.querySelectorAll('.project-btn').length,
        shelfCards: document.querySelectorAll('.shelf-card').length,
        clipTabs: tabs.length,
        activeProject: document.querySelector('.project-btn[aria-current="true"]')?.dataset.project || '',
        activeClip: tabs.findIndex(t => t.getAttribute('aria-selected') === 'true'),
        videoReadyState: video?.readyState,
        videoDuration: video?.duration,
        videoError: video?.error?.message || '',
        videoSourcePrefix: (video?.currentSrc || '').slice(0, 24),
        scrollWidth: document.documentElement.scrollWidth,
        clientWidth: document.documentElement.clientWidth
      };
    }""")

    page.screenshot(path=str(PREVIEW / "desktop-top.png"), full_page=False)
    page.screenshot(path=str(PREVIEW / "desktop-full.png"), full_page=True)
    page.evaluate("window.scrollTo(0, 0)")
    page.locator('.clip-tab').nth(1).click()
    page.wait_for_timeout(800)
    clip2 = page.evaluate("""() => ({
      activeClip: [...document.querySelectorAll('.clip-tab')].findIndex(t => t.getAttribute('aria-selected') === 'true'),
      title: document.querySelector('.copy-title')?.innerText || '',
      duration: document.querySelector('#demoVideo')?.duration,
      readyState: document.querySelector('#demoVideo')?.readyState,
      errors: []
    })""")
    page.screenshot(path=str(PREVIEW / "desktop-clip2.png"), full_page=False)

    page.locator('.project-btn[data-project="zb01"]').click()
    page.wait_for_timeout(500)
    empty = page.evaluate("""() => ({
      empty: !!document.querySelector('.empty-stage'),
      text: (document.querySelector('.empty-stage')?.innerText || '').slice(0, 120),
      active: document.querySelector('.project-btn[aria-current="true"]')?.dataset.project || ''
    })""")
    page.screenshot(path=str(PREVIEW / "desktop-empty.png"), full_page=False)

    page.locator('[data-back-p1]').first.click()
    page.wait_for_timeout(500)
    back = page.evaluate("""() => ({
      active: document.querySelector('.project-btn[aria-current="true"]')?.dataset.project || '',
      hasVideo: !!document.querySelector('#demoVideo')
    })""")

    mobile = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1, locale="zh-CN")
    mp = mobile.new_page()
    mobile_errors = []
    mp.on("pageerror", lambda e: mobile_errors.append(str(e)))
    mp.goto(URL, wait_until="load")
    mp.wait_for_timeout(1000)
    mp.wait_for_function("document.querySelectorAll('[data-project]').length === 20", timeout=15000)
    mobile_state = mp.evaluate("""() => ({
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
      railWidth: document.querySelector('.rail')?.getBoundingClientRect().width,
      videoWidth: document.querySelector('.video-frame')?.getBoundingClientRect().width,
      videoHeight: document.querySelector('.video-frame')?.getBoundingClientRect().height,
      projectButtons: document.querySelectorAll('.project-btn').length
    })""")
    mp.screenshot(path=str(PREVIEW / "mobile-top.png"), full_page=False)
    mp.screenshot(path=str(PREVIEW / "mobile-full.png"), full_page=True)

    print({
        "checks": checks,
        "clip2": clip2,
        "empty": empty,
        "back": back,
        "pageerrors": errors,
        "console_errors": console_errors,
        "mobile": mobile_state,
        "mobile_pageerrors": mobile_errors
    })
    mobile.close(); context.close(); browser.close()
