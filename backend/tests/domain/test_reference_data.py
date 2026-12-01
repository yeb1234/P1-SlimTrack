"""Reference-data tools: food lookup, exercise expenditure, goal projection.

These exist to replace guesses. So the tests assert the numbers, not just that
the function returns something.
"""
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, ".")

from backend.domain.exercise import estimate, match_kind  # noqa: E402
from backend.domain.food import lookup, normalize  # noqa: E402

BASE = os.getenv("SLIMTRACK_BASE_URL", "http://127.0.0.1:12401")
FAILED = []


def check(name, cond, extra=""):
    if cond:
        print(f"PASS {name}")
    else:
        FAILED.append(name)
        print(f"FAIL {name} {extra}")


def seed_scenario(demo: str, user_id: str) -> None:
    """Load a scenario into the isolated test DB before projecting from it."""
    body = json.dumps({"user_id": user_id, "confirm": True}).encode()
    req = urllib.request.Request(
        f"{BASE}/api/v1/demos/{demo}/load", data=body,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            assert resp.status == 200, f"seed {demo} failed: HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        raise AssertionError(f"seed {demo} failed: HTTP {exc.code}") from exc


def test_food_lookup():
    r = lookup("牛肉面")
    check("命中牛肉面", r and r[0]["name"] == "牛肉面", r)
    check("牛肉面按碗给出热量", r[0]["portions"][0]["kcal"] == 540,
          r[0]["portions"] if r else None)
    check("牛肉面每 100g 热量", r[0]["per_100g"]["kcal"] == 90, r[0]["per_100g"])

    check("量词被去掉", normalize("一碗牛肉面") == "牛肉面", normalize("一碗牛肉面"))
    check("带量词也能命中", lookup("一碗牛肉面")[0]["name"] == "牛肉面")
    check("带克数也能命中", lookup("鸡胸肉 150g")[0]["name"] == "鸡胸肉")

    check("别名可命中", lookup("白米饭")[0]["name"] == "米饭", lookup("白米饭"))
    check("未收录时返回空", lookup("外星食物") == [], lookup("外星食物"))
    check("空查询返回空", lookup("") == [])

    # 常见份量的热量必须落在合理区间，防止数据录错一位
    rice = lookup("米饭")[0]["portions"][0]
    check("一碗米饭热量合理", 150 <= rice["kcal"] <= 200, rice)
    chicken = lookup("鸡胸肉")[0]["portions"][0]
    check("一块鸡胸热量合理", 200 <= chicken["kcal"] <= 300, chicken)


def test_exercise():
    e = estimate("跑步", 30, 76)
    check("跑步 30 分钟约 372kcal", e["kcal"] == 372, e)
    check("MET 正确", e["met"] == 9.8, e["met"])
    check("别名可命中", match_kind("昨晚慢跑了")[0] == "跑步", match_kind("昨晚慢跑了"))

    e2 = estimate("力量训练", 45, 76)
    check("力量训练 45 分钟约 285kcal", e2["kcal"] == 285, e2)

    e3 = estimate("不认识的运动", 30, 76)
    check("未知运动按中等强度降级", e3["met"] == 5.0, e3["met"])

    e4 = estimate("跑步", 30, 0)
    check("无体重时按 65kg 并标记", e4["assumed_weight"] is True and e4["weight_kg"] == 65.0, e4)

    e5 = estimate("跑步", 999, 76)
    check("时长上限 300 分钟", e5["minutes"] == 300, e5["minutes"])

    # 消耗应当随体重线性放大
    light = estimate("跑步", 30, 60)["kcal"]
    heavy = estimate("跑步", 30, 90)["kcal"]
    check("体重大消耗多", heavy > light, (light, heavy))


def test_goal_projection():
    from backend.mcp_server import service as S

    seed_scenario("glp1", "demo_glp1")
    seed_scenario("recomp", "demo_recomp")
    seed_scenario("sleep_stress", "demo_sleep_stress")

    g = S.project_goal("demo_glp1", 30)
    check("GLP-1 判定可预测", g.verdict == "可预测", g.verdict)
    check("GLP-1 给出预计日期", bool(g.eta_date), g.eta_date)
    check("GLP-1 剩余体重约 14kg", abs((g.remaining_kg or 0) - 14.0) < 0.5, g.remaining_kg)
    check("速度过快时给提醒", "偏快" in (g.advice or ""), g.advice)

    g2 = S.project_goal("demo_recomp", 30)
    check("体重已达标判定已达成", g2.verdict == "已达成", g2.verdict)

    g3 = S.project_goal("demo_sleep_stress", 30)
    check("方向相反能识别", g3.verdict == "方向相反", g3.verdict)
    check("方向相反给建议", bool(g3.advice), g3.advice)

    g4 = S.project_goal("nobody_here_xyz", 30)
    check("无记录判定数据不足", g4.verdict == "数据不足", g4.verdict)


if __name__ == "__main__":
    test_food_lookup()
    test_exercise()
    test_goal_projection()
    print("\n%s" % ("ALL REFERENCE-DATA CHECKS PASSED" if not FAILED else f"FAILED: {FAILED}"))
    sys.exit(1 if FAILED else 0)
