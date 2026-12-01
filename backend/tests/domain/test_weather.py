"""Weather → outdoor suitability tests (no LLM needed).

The value of this module is the verdict, not the numbers, so the tests pin the
verdict under four conditions a real user hits: heat, rain, smog, clear.
"""
import os
import sys

sys.path.insert(0, ".")

BASE = os.getenv("SLIMTRACK_BASE_URL", "http://127.0.0.1:12401")

from backend.domain.weather import assess, simulate  # noqa: E402

FAILED = []


def check(name, cond, extra=""):
    if cond:
        print(f"PASS {name}")
    else:
        FAILED.append(name)
        print(f"FAIL {name} {extra}")


def test_rules():
    level, reasons, window = assess(34, 37, 0, 8, 40, 9)
    check("热天判 avoid", level == "avoid", (level, reasons))
    check("热天给出原因", any("中暑" in r for r in reasons), reasons)
    check("热天推荐早晚时段", "06:00" in window or "19:30" in window, window)

    level, reasons, _ = assess(24, 24, 8.5, 10, 45, 3)
    check("雨天判 avoid", level == "avoid", (level, reasons))
    check("雨天原因提到降水", any("降水" in r for r in reasons), reasons)

    level, reasons, _ = assess(22, 22, 0, 8, 180, 4)
    check("雾霾判 avoid", level == "avoid", (level, reasons))
    check("雾霾原因提到空气质量", any("空气质量" in r for r in reasons), reasons)

    level, reasons, _ = assess(22, 22, 0, 8, 45, 4)
    check("舒适天气判 good", level == "good", (level, reasons))
    check("舒适天气无告警", reasons == [], reasons)

    level, _reason, _ = assess(30, 31, 0, 8, 50, 6)
    check("偏热判 caution", level == "caution", level)

    level, _reason, window = assess(2, 0, 0, 8, 50, 2)
    check("寒冷判 caution", level == "caution", level)
    check("寒冷推荐正午时段", "10:00" in window, window)

    # 最严的一项决定结论：晴天 + 大风 -> caution，不能因为晴就 good
    level, reasons, _ = assess(22, 22, 0, 55, 45, 4)
    check("大风会拉低判定", level == "avoid", (level, reasons))


def test_simulator_is_deterministic():
    a = simulate("北京", "2026-11-15")
    b = simulate("北京", "2026-11-15")
    check("同城同日结果稳定", a == b, (a, b))
    check("标注为模拟数据", a["source"] == "simulated", a["source"])

    c = simulate("广州", "2026-11-15")
    check("不同城市结果不同", a["temperature_c"] != c["temperature_c"],
          (a["temperature_c"], c["temperature_c"]))

    # 冬季北京应该明显冷于夏季
    winter = simulate("北京", "2026-01-15")["temperature_c"]
    summer = simulate("北京", "2026-07-15")["temperature_c"]
    check("季节趋势正确", summer > winter + 10, (winter, summer))


def test_endpoint():
    import json
    import urllib.request
    from urllib.parse import quote

    with urllib.request.urlopen(
        f"{BASE}/api/v1/weather?city={quote('上海')}", timeout=20
    ) as r:
        body = json.load(r)
    check("端点返回城市", body.get("city") == "上海", body.get("city"))
    check("端点返回判定", body.get("suitability") in ("good", "caution", "avoid"), body.get("suitability"))
    check("端点返回最佳时段", bool(body.get("best_window")), body.get("best_window"))
    check("端点标注数据来源", body.get("source") in ("live", "simulated"), body.get("source"))

    with urllib.request.urlopen(
        f"{BASE}/api/v1/weather?user_id=demo_cgm", timeout=20
    ) as r:
        body2 = json.load(r)
    check("未传 city 时用档案城市", bool(body2.get("city")), body2.get("city"))


if __name__ == "__main__":
    test_rules()
    test_simulator_is_deterministic()
    test_endpoint()
    print("\n%s" % ("ALL WEATHER CHECKS PASSED" if not FAILED else f"FAILED: {FAILED}"))
    sys.exit(1 if FAILED else 0)
