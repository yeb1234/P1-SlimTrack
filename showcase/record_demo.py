"""Record three short P1 SlimTrack demo clips and posters.

Uses Playwright's page video recording so the capture is deterministic and does not
depend on the desktop environment. Login is performed through the API; the token is
injected into localStorage before navigation, so no password appears in any clip.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(r"C:\ProjectYeb\P1D")
SHOWCASE = ROOT / "showcase"
RAW = SHOWCASE / "_raw"
VIDEOS = SHOWCASE / "videos"
POSTERS = SHOWCASE / "posters"
for p in (RAW, VIDEOS, POSTERS):
    p.mkdir(parents=True, exist_ok=True)

APP = "http://127.0.0.1:12301/"
API = "http://127.0.0.1:12401/api/v2/auth/login"


def login() -> dict:
    body = json.dumps({"username": "admin", "password": "AdminDemo@2026"}).encode()
    req = urllib.request.Request(API, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode())
    if not data.get("access_token") or not data.get("user_id"):
        raise RuntimeError("login did not return token/user_id")
    return data


def inject_auth(page, auth: dict) -> None:
    state = json.dumps({"token": auth["access_token"], "userId": auth["user_id"], "username": "admin"}, ensure_ascii=False)
    page.add_init_script(
        "try { localStorage.setItem('slimtrack.auth', " + json.dumps(state) + "); } catch (e) {}"
    )


def capture(browser, auth: dict, name: str, action: str, poster_name: str, scroll_to: int = 0, trim: float = 1.5) -> None:
    context = browser.new_context(
        viewport={"width": 1280, "height": 720},
        device_scale_factor=1,
        record_video_dir=str(RAW),
        record_video_size={"width": 1280, "height": 720},
        locale="zh-CN",
    )
    page = context.new_page()
    inject_auth(page, auth)
    page.goto(APP, wait_until="networkidle")
    page.wait_for_function("typeof authState !== 'undefined' && !!authState.token", timeout=15000)
    page.wait_for_function("typeof showPage === 'function'", timeout=15000)
    page.wait_for_timeout(1200)
    page.evaluate(action)
    page.wait_for_timeout(1100)
    if scroll_to:
        page.evaluate(f"window.scrollTo({{top: {scroll_to}, behavior: 'smooth'}})")
        page.wait_for_timeout(1800)
    page.screenshot(path=str(POSTERS / poster_name), full_page=False)
    page.wait_for_timeout(3200)
    context.close()

    files = sorted(RAW.glob("*.webm"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        raise RuntimeError(f"no webm recorded for {name}")
    raw = files[0]
    target_raw = RAW / f"{name}.webm"
    shutil.move(str(raw), str(target_raw))

    mp4 = VIDEOS / f"{name}.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(target_raw), "-ss", str(trim), "-t", "8.0",
            "-vf", "fps=30,scale=1280:720",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            "-an", str(mp4),
        ],
        check=True,
        capture_output=True,
    )
    print(name, "raw", target_raw.stat().st_size, "mp4", mp4.stat().st_size)


def main() -> None:
    auth = login()
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        capture(browser, auth, "01-dashboard", "showPage('dashboard', false, false)", "01-dashboard.png", scroll_to=300)
        capture(browser, auth, "02-sleep", "showPage('sleep', false, false)", "02-sleep.png", scroll_to=260, trim=2.2)
        capture(
            browser,
            auth,
            "03-report",
            """() => {
              renderBaseReport({reveal:false});
              const sig = getCurrentReportCacheSignature(buildBaseReportContext(), buildUserContext());
              const text = buildLocalDeepReportText('上游受限时自动使用本地专属版');
              saveCachedAiReport(sig, text, true, '');
              showPage('report', false, false);
            }""",
            "03-report.png",
            scroll_to=280,
            trim=2.2,
        )
        browser.close()
    print("videos", [(p.name, p.stat().st_size) for p in sorted(VIDEOS.glob("*.mp4"))])


if __name__ == "__main__":
    main()
