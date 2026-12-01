"""MCP server v2 tests.

Verifies the information architecture itself, not just "does it error":
- every tool exposes an outputSchema and sensible annotations
- read tools answer a business question with structured fields
- write tools are idempotent where claimed
- resources and prompts are registered and readable

Usage:
    python backend/tests/integration/test_mcp_tools.py          # tools/resources/prompts
    python backend/tests/integration/test_mcp_tools.py --llm    # + the three AI tools
"""
import asyncio
import logging
import sys
import uuid

sys.path.insert(0, ".")

logging.getLogger("httpx").setLevel(logging.WARNING)

from backend.mcp_server import mcp  # noqa: E402
from backend.mcp_server import tools_read  # noqa: E402
from backend.mcp_server.schemas import DailyContext, SleepPattern, WeightTrend  # noqa: E402

UID = "mcp2_" + uuid.uuid4().hex[:6]
TODAY = "2026-11-15"
RUN_LLM = "--llm" in sys.argv
FAILED = []


def check(name, cond, extra=""):
    if cond:
        print(f"PASS {name}")
    else:
        FAILED.append(name)
        print(f"FAIL {name} {extra}")


async def call(name, **args):
    """Invoke through the MCP layer so schema validation is exercised too."""
    result = await mcp.call_tool(name, args)
    if isinstance(result, tuple):
        return result[1]
    return result


async def test_registry():
    tools = await mcp.list_tools()
    names = {t.name for t in tools}
    check("28 tools registered", len(tools) == 28, str(len(tools)))
    check("all tools have outputSchema", all(t.outputSchema for t in tools),
          [t.name for t in tools if not t.outputSchema])

    read_only = {t.name for t in tools if t.annotations and t.annotations.readOnlyHint}
    check("19 read-only tools annotated", len(read_only) == 19, sorted(read_only))
    check("no write tool marked read-only", "log_weight" not in read_only)

    idem = {t.name for t in tools if t.annotations and t.annotations.idempotentHint}
    check("idempotent tools annotated", {"log_weight", "log_sleep"} <= idem, sorted(idem))

    open_world = {t.name for t in tools if t.annotations and t.annotations.openWorldHint}
    check("AI tools flagged openWorld", open_world == {
        "generate_health_report", "get_exercise_plan", "ask_assistant"}, sorted(open_world))

    check("legacy CRUD tools removed",
          not ({"get_user_snapshot", "set_food_dislike", "get_nutrition_summary"} & names))

    tpl = await mcp.list_resource_templates()
    check("6 resource templates", len(tpl) == 6, [t.uriTemplate for t in tpl])
    res = await mcp.list_resources()
    check("health resource present", any("health" in str(r.uri) for r in res))
    prompts = await mcp.list_prompts()
    check("4 prompts", len(prompts) == 4, [p.name for p in prompts])


async def test_read_tools():
    profile = await call("get_profile", user_id=UID)
    check("profile returns name", bool(profile.get("name")), profile)
    check("profile is structured, not prose", "weight_kg" in profile)

    ctx = await call("get_daily_context", user_id=UID, date=TODAY)
    DailyContext(**ctx)                      # validates the documented shape
    check("daily context has summary", bool(ctx["summary"]))
    check("daily context splits nutrition/sleep", "nutrition" in ctx and "sleep" in ctx)
    check("daily context returns alerts list", isinstance(ctx["alerts"], list))

    trend = await call("get_weight_trend", user_id=UID, days=30)
    WeightTrend(**trend)
    check("weight trend shape", trend["days"] == 30)

    nutrition = await call("get_nutrition_history", user_id=UID, days=3)
    check("nutrition history has 3 days", len(nutrition["days_data"]) == 3, nutrition["summary"])

    sleep = await call("get_sleep_pattern", user_id=UID, days=3)
    SleepPattern(**sleep)
    check("sleep pattern shape", sleep["days"] == 3)

    dietary = await call("get_dietary_constraints", user_id=UID)
    check("dietary lists present", all(k in dietary for k in
                                       ("dislikes", "likes", "allergies", "restrictions")))

    rec = await call("get_weight_recommendation", height=176, weight=78.6, age=34)
    check("weight recommendation returns bmi", rec["current_bmi"] is not None, rec)

    events = await call("get_recent_events", user_id=UID, limit=5)
    check("events returns count", "count" in events and "events" in events)


async def test_write_tools():
    first = await call("log_weight", weight=71.2, date=TODAY, user_id=UID)
    check("log_weight records", first["recorded"] is True, first)
    again = await call("log_weight", weight=71.2, date=TODAY, user_id=UID)
    check("log_weight is idempotent",
          again["duplicate"] is True and again["recorded"] is False, again)

    updated = await call("log_weight", weight=70.8, date=TODAY, user_id=UID)
    check("log_weight allows a changed value", updated["recorded"] is True, updated)

    meal = await call("log_meal", meal_type="breakfast",
                      foods=[{"name": "鸡蛋", "kcal": 78, "protein": 6}],
                      date=TODAY, user_id=UID)
    check("log_meal records", meal["recorded"] is True, meal)
    check("log_meal summary carries daily total", "今日累计" in meal["summary"], meal["summary"])

    water = await call("log_water", water_ml=250, date=TODAY, user_id=UID)
    check("log_water accumulates", "累计" in water["summary"], water["summary"])

    sleep1 = await call("log_sleep", sleep_hours=7.5, date=TODAY, user_id=UID)
    check("log_sleep records", sleep1["recorded"] is True, sleep1)
    sleep2 = await call("log_sleep", sleep_hours=7.5, date=TODAY, user_id=UID)
    check("log_sleep is idempotent", sleep2["duplicate"] is True, sleep2)

    diet = await call("update_dietary_constraints",
                      allergies=["花生"], restrictions=["不吃辣"], user_id=UID)
    check("update_dietary_constraints applies", "花生" in diet["allergies"], diet["summary"])

    goals = await call("update_goals", goal_weight_kg=68.0, user_id=UID)
    check("update_goals applies", goals["goal_weight_kg"] == 68.0, goals)

    ctx = await call("get_daily_context", user_id=UID, date=TODAY)
    check("writes are reflected in context",
          ctx["weight"]["latest_kg"] == 70.8 and ctx["sleep"]["hours"] == 7.5, ctx)


async def test_validation():
    try:
        tools_read.get_profile(user_id="bad id!")
        check("invalid user_id rejected", False)
    except ValueError:
        check("invalid user_id rejected", True)

    for name, kwargs in [
        ("out-of-range weight rejected", {"weight": 500}),
        ("out-of-range sleep rejected", {"sleep_hours": 30}),
        ("invalid meal_type rejected", {"meal_type": "brunch", "foods": []}),
    ]:
        tool = {"out-of-range weight rejected": "log_weight",
                "out-of-range sleep rejected": "log_sleep",
                "invalid meal_type rejected": "log_meal"}[name]
        try:
            await call(tool, user_id=UID, **kwargs)
            check(name, False)
        except Exception:
            check(name, True)


async def test_resources_and_prompts():
    health = await mcp.read_resource("slimtrack://health")
    text = health if isinstance(health, str) else str(health)
    check("health resource readable", "status" in text, text[:120])

    profile = await mcp.read_resource(f"slimtrack://users/{UID}/profile")
    text = profile if isinstance(profile, str) else str(profile)
    check("profile resource readable", "name" in text, text[:120])

    today = await mcp.read_resource(f"slimtrack://users/{UID}/today")
    text = today if isinstance(today, str) else str(today)
    check("today resource readable", "summary" in text, text[:120])

    trend = await mcp.read_resource(f"slimtrack://users/{UID}/weight/30")
    text = trend if isinstance(trend, str) else str(trend)
    check("weight resource readable", "points" in text, text[:120])

    prompt = await mcp.get_prompt("daily_review", {"user_id": UID})
    body = str(prompt)
    check("daily_review prompt embeds data", "数据" in body, body[:120])

    plateau = await mcp.get_prompt("plateau_breakthrough", {"user_id": UID})
    body = str(plateau)
    check("plateau prompt renders", "平台期" in body, body[:120])


async def test_ai_tools():
    print("\n-- AI tools (slow / may be rate limited) --")
    cases = [
        ("health report", lambda: call("generate_health_report", detailed=False, user_id=UID)),
        ("exercise plan", lambda: call("get_exercise_plan", user_id=UID)),
        ("assistant", lambda: call("ask_assistant",
                                   message="用一句话说明减脂期早餐的重点", user_id=UID)),
    ]
    for label, factory in cases:
        try:
            out = await factory()
            check(f"{label} generated", len(out.get("content", "")) > 20, out.get("summary"))
        except Exception as exc:
            print(f"SKIP {label}: {exc}")


async def main():
    print(f"mcp v2 tests — user={UID} llm={RUN_LLM}\n")
    await test_registry()
    await test_read_tools()
    await test_write_tools()
    await test_validation()
    await test_resources_and_prompts()
    if RUN_LLM:
        await test_ai_tools()

    print("\n%s" % ("ALL MCP v2 CHECKS PASSED" if not FAILED else f"FAILED: {FAILED}"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
