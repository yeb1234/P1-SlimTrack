from playwright.sync_api import sync_playwright
from pathlib import Path
import json, datetime

OUT = Path(r"C:\ProjectYeb\P1D\ui-design-runs\_shots")
URL = "http://127.0.0.1:11111/"
today = datetime.date.today().isoformat()

sample = {
    "state": {
        "name": "陈明", "gender": "男", "weight": 78.6, "goalWeight": 72,
        "height": 176, "age": 34, "activityIdx": 2, "speedIdx": 1,
        "exercisePreferences": ["快走", "力量训练"], "productPreferences": [],
        "dietaryPreferences": "工作日外卖为主", "favoriteFoods": "牛肉面、米饭",
        "foodDislikes": "香菜", "cautionNotes": "父亲有 2 型糖尿病",
        "manualDailyIntake": None, "hasOldGoal": False,
        "hasManualGoalOverride": False, "waterGoal": 2000, "isEmptyProfile": False,
    },
    "weightLog": [
        {"date": "2026-08-01", "w": 84.2},
        {"date": "2026-09-01", "w": 82.6},
        {"date": "2026-10-01", "w": 80.9},
        {"date": "2026-11-01", "w": 79.4},
        {"date": "2026-11-10", "w": 78.6},
    ],
    "waterLog": {today: 1200},
    "dietLog": {},
    "sleepLog": {today: {"hours": 7.5, "quality": "good", "bed_time": "23:30", "wake_time": "07:00"}},
    "onboardingDone": True,
}

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    for name, w, h, mobile in [("desktop2", 1440, 900, False), ("mobile2", 390, 844, True)]:
        ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1,
                                  is_mobile=mobile, has_touch=mobile)
        page = ctx.new_page()
        page.goto(URL, wait_until="domcontentloaded")
        page.evaluate("v => localStorage.setItem('slimtrack.v2.data.default', v)", json.dumps(sample))
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(1500)
        page.screenshot(path=str(OUT / f"{name}-viewport.png"))
        page.screenshot(path=str(OUT / f"{name}-full.png"), full_page=True)
        page.evaluate("toggleChat()")
        page.wait_for_timeout(700)
        page.screenshot(path=str(OUT / f"{name}-chat.png"))
        print(name, page.viewport_size)
        ctx.close()
    browser.close()
