"""Exercise every MCP tool against the running backend.

Usage:
    python tests/test_mcp_tools.py          # fast (non-LLM) tools
    python tests/test_mcp_tools.py --llm    # also run the three LLM tools
"""
import sys
import uuid

sys.path.insert(0, ".")

from backend import mcp_server as m

UID = "mcp_" + uuid.uuid4().hex[:6]
TODAY = "2026-11-15"
FAILED = []
RUN_LLM = "--llm" in sys.argv


def check(name, fn, *, allow_llm_error=False):
    try:
        out = fn()
    except Exception as exc:
        FAILED.append(name)
        print(f"FAIL {name}: {type(exc).__name__}: {exc}")
        return None
    text = out if isinstance(out, str) else str(out)
    bad = any(k in text for k in ("Traceback", "KeyError", "TypeError", "AttributeError"))
    if bad:
        FAILED.append(name)
        print(f"FAIL {name}: {text[:220]}")
        return text
    if "AI 服务暂时不可用" in text and not allow_llm_error:
        FAILED.append(name)
        print(f"FAIL {name}: LLM unavailable -> {text[:160]}")
        return text
    print(f"PASS {name}: {text[:110].replace(chr(10), ' ')}")
    return text


def main():
    print(f"mcp user={UID}  llm={RUN_LLM}\n")

    check("log_weight", lambda: m.log_weight(weight=70.4, user_id=UID))
    check("get_weight_history", lambda: m.get_weight_history(user_id=UID, limit=5))
    check("log_water", lambda: m.log_water(water_ml=300, user_id=UID))
    check("log_nutrition", lambda: m.log_nutrition(
        meal_type="breakfast",
        foods=[{"name": "燕麦", "amount": 50, "unit": "g", "kcal": 190,
                "protein": 7, "carbs": 33, "fat": 4}],
        user_id=UID, date=TODAY))
    check("get_nutrition_summary", lambda: m.get_nutrition_summary(date=TODAY, user_id=UID))
    check("log_sleep", lambda: m.log_sleep(sleep_hours=7.2, user_id=UID, date=TODAY,
                                           quality="good", bed_time="23:40", wake_time="07:00"))
    check("get_sleep_summary", lambda: m.get_sleep_summary(date=TODAY, user_id=UID))
    check("get_user_profile", lambda: m.get_user_profile(user_id=UID))
    check("get_user_snapshot", lambda: m.get_user_snapshot(user_id=UID))
    check("get_dietary_preferences", lambda: m.get_dietary_preferences(user_id=UID))
    check("set_food_dislike", lambda: m.set_food_dislike(food="苦瓜", user_id=UID,
                                                        substitute="黄瓜", reason="口味"))
    check("set_dietary_preferences", lambda: m.set_dietary_preferences(
        user_id=UID, allergies=["花生"], dietary_restrictions=["不吃辣"]))
    check("get_events", lambda: m.get_events(user_id=UID, limit=10))
    check("get_today_overview", lambda: m.get_today_overview(user_id=UID))
    check("get_weight_recommendation", lambda: m.get_weight_recommendation(
        height=176, weight=70.4, age=34, gender="male", activity_level="moderate"))
    check("health_check_tool", lambda: m.health_check())

    if RUN_LLM:
        print("\n-- LLM tools (slow / may be rate limited) --")
        check("chat", lambda: m.chat(message="用一句话说明今天该怎么安排晚餐", user_id=UID),
              allow_llm_error=True)
        check("generate_health_report", lambda: m.generate_health_report(
            user_id=UID, detailed=False), allow_llm_error=True)
        check("get_exercise_advice", lambda: m.get_exercise_advice(user_id=UID),
              allow_llm_error=True)

    print("\n%s" % ("ALL MCP TOOL CHECKS PASSED" if not FAILED else f"FAILED: {FAILED}"))
    sys.exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
