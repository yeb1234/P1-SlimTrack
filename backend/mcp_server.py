"""SlimTrack MCP Server — Expose health tools to Claude and other MCP agents."""

import os
import httpx
from mcp.server.fastmcp import FastMCP

# Backend API base URL
API_BASE = os.getenv("SLIMTRACK_API_BASE", "http://127.0.0.1:8001")

mcp = FastMCP(
    "SlimTrack Health Assistant",
    instructions="健康管理 AI 助手 — 饮食记录、健康报告、运动建议、体重管理",
    port=9100,
)


def _post(path: str, data: dict, retries: int = 2) -> dict:
    """POST to backend API with retries."""
    with httpx.Client(timeout=120, trust_env=False) as client:
        for attempt in range(retries + 1):
            try:
                resp = client.post(f"{API_BASE}{path}", json=data)
                resp.raise_for_status()
                return resp.json()
            except (httpx.HTTPStatusError, httpx.ConnectError) as e:
                if attempt == retries:
                    raise
                import time
                time.sleep(1)


def _put(path: str, data: dict, retries: int = 2) -> dict:
    """PUT to backend API with retries."""
    with httpx.Client(timeout=30, trust_env=False) as client:
        for attempt in range(retries + 1):
            try:
                resp = client.put(f"{API_BASE}{path}", json=data)
                resp.raise_for_status()
                return resp.json()
            except (httpx.HTTPStatusError, httpx.ConnectError) as e:
                if attempt == retries:
                    raise
                import time
                time.sleep(1)


def _get(path: str, params: dict | None = None, retries: int = 2) -> dict:
    """GET from backend API with retries."""
    with httpx.Client(timeout=30, trust_env=False) as client:
        for attempt in range(retries + 1):
            try:
                resp = client.get(f"{API_BASE}{path}", params=params)
                resp.raise_for_status()
                return resp.json()
            except (httpx.HTTPStatusError, httpx.ConnectError) as e:
                if attempt == retries:
                    raise
                import time
                time.sleep(1)


# ─── Tools ───────────────────────────────────────────────


@mcp.tool()
def chat(message: str, user_id: str = "default") -> str:
    """与 SlimTrack 健康助手对话。可以问饮食建议、运动方案、健康问题等。

    Args:
        message: 用户消息
        user_id: 用户 ID，默认 default
    """
    data = _post("/chat", {"user_id": user_id, "message": message})
    return data.get("reply", "无回复")


@mcp.tool()
def generate_health_report(
    user_id: str = "default",
    detailed: bool = True,
    user_context: str = "",
    base_report: str = "",
) -> str:
    """生成 AI 健康评估报告。包含状态总结、饮食运动建议、风险提醒等。

    Args:
        user_id: 用户 ID
        detailed: 是否生成详细报告（True=详细，False=简洁）
        user_context: 用户当前数据摘要（体重、BMI、今日摄入等）
        base_report: 普通报告基底（用于增强）
    """
    payload: dict = {"user_id": user_id, "detailed": detailed}
    if user_context:
        payload["user_context"] = user_context
    if base_report:
        payload["base_report"] = base_report
    data = _post("/ai-health-report", payload)
    if data.get("success"):
        return data["report"]
    return f"生成失败: {data}"


@mcp.tool()
def log_nutrition(
    meal_type: str,
    foods: list[dict],
    date: str = "",
    user_id: str = "default",
    water_ml: int = 0,
    notes: str = "",
) -> str:
    """记录一餐饮食。

    Args:
        meal_type: 餐型 breakfast/lunch/dinner/snack
        foods: 食物列表，每项含 name, amount, unit, kcal, protein, carbs, fat
        date: 日期 YYYY-MM-DD，默认今天
        user_id: 用户 ID
        water_ml: 饮水量 ml
        notes: 备注
    """
    from datetime import date as dt_date
    date = date or dt_date.today().isoformat()
    data = _post("/nutrition-log", {
        "user_id": user_id,
        "date": date,
        "meal_type": meal_type,
        "foods": foods,
        "water_ml": water_ml,
        "notes": notes,
    })
    summary = data.get("daily_summary", {})
    return (
        f"已记录 {meal_type}，今日合计: "
        f"{summary.get('kcal', 0)}kcal, "
        f"蛋白质 {summary.get('protein', 0)}g, "
        f"碳水 {summary.get('carbs', 0)}g, "
        f"脂肪 {summary.get('fat', 0)}g, "
        f"饮水 {summary.get('water_ml', 0)}ml"
    )


@mcp.tool()
def get_nutrition_summary(date: str = "", user_id: str = "default") -> str:
    """获取某日营养摘要（热量、蛋白质、碳水、脂肪、饮水）。

    Args:
        date: 日期 YYYY-MM-DD，默认今天
        user_id: 用户 ID
    """
    params: dict = {"user_id": user_id}
    if date:
        params["date"] = date
    data = _get("/nutrition-summary", params)
    s = data.get("daily_summary", {})
    entries = data.get("entries", [])
    return (
        f"日期: {date or '今天'}\n"
        f"记录数: {len(entries)}\n"
        f"热量: {s.get('kcal', 0)}kcal\n"
        f"蛋白质: {s.get('protein', 0)}g\n"
        f"碳水: {s.get('carbs', 0)}g\n"
        f"脂肪: {s.get('fat', 0)}g\n"
        f"饮水: {s.get('water_ml', 0)}ml"
    )


@mcp.tool()
def get_weight_recommendation(
    height: float,
    weight: float,
    age: int,
    gender: str = "male",
    activity_level: str = "moderate",
) -> str:
    """根据身高体重等计算推荐体重范围（基于 BMI、Hamwi、Devine 等公式）。

    Args:
        height: 身高 cm
        weight: 当前体重 kg
        age: 年龄
        gender: 性别 male/female
        activity_level: 活动水平 sedentary/light/moderate/active
    """
    data = _post("/recommend-weight", {
        "height": height, "weight": weight, "age": age,
        "gender": gender, "activity_level": activity_level,
    })
    return (
        f"当前 BMI: {data.get('current_bmi')}\n"
        f"标准体重: {data.get('standard_weight')}kg\n"
        f"健康范围: {data.get('healthy_range')}kg\n"
        f"可达目标: {data.get('achievable_target', '无')}\n"
        f"建议: {data.get('achievable_desc')}\n"
        f"难度: {data.get('difficulty')}"
    )


@mcp.tool()
def get_exercise_advice(user_id: str = "default") -> str:
    """获取 AI 生成的个性化运动方案建议。

    Args:
        user_id: 用户 ID
    """
    data = _post("/exercise-advice", {"user_id": user_id})
    return data.get("advice", "无建议")


@mcp.tool()
def get_dietary_preferences(user_id: str = "default") -> str:
    """获取用户的饮食喜好（不喜欢的食物及替代、喜欢的食物、过敏原、饮食禁忌）。
    用这个工具来了解用户不吃什么、喜欢吃什么、用什么替代。

    Args:
        user_id: 用户 ID
    """
    data = _get(f"/api/v1/users/{user_id}/dietary-preferences")
    dislikes = data.get("food_dislikes", [])
    likes = data.get("food_likes", [])
    allergies = data.get("allergies", [])
    restrictions = data.get("dietary_restrictions", [])

    lines = ["=== 饮食喜好 ==="]

    if dislikes:
        lines.append("\n❌ 不喜欢的食物:")
        for d in dislikes:
            sub = f" → 替代: {d['substitute']}" if d.get("substitute") else ""
            reason = f" ({d['reason']})" if d.get("reason") else ""
            lines.append(f"  - {d['food']}{sub}{reason}")

    if likes:
        lines.append("\n✅ 喜欢的食物:")
        for l in likes:
            reason = f" ({l['reason']})" if l.get("reason") else ""
            lines.append(f"  - {l['food']}{reason}")

    if allergies:
        lines.append(f"\n⚠️ 过敏原: {', '.join(allergies)}")

    if restrictions:
        lines.append(f"\n🚫 饮食禁忌: {', '.join(restrictions)}")

    if data.get("dietary_preferences"):
        lines.append(f"\n📝 其他偏好: {data['dietary_preferences']}")

    if data.get("favorite_foods"):
        lines.append(f"🍽️ 喜欢的食材: {data['favorite_foods']}")

    if not any([dislikes, likes, allergies, restrictions]):
        lines.append("暂未设置饮食喜好")

    return "\n".join(lines)


@mcp.tool()
def set_food_dislike(
    food: str,
    substitute: str = "",
    reason: str = "",
    user_id: str = "default",
) -> str:
    """设置用户不喜欢的食物，可以指定替代品。用于记录用户的食物偏好。

    Args:
        food: 不喜欢的食物名称（如"三文鱼"）
        substitute: 替代食物（如"牛排"）
        reason: 原因（如"不喜欢腥味"）
        user_id: 用户 ID
    """
    with httpx.Client(timeout=30, trust_env=False) as client:
        resp = client.post(
            f"{API_BASE}/api/v1/users/food-dislike",
            params={"user_id": user_id},
            json={"food": food, "substitute": substitute, "reason": reason},
        )
        resp.raise_for_status()
        data = resp.json()
    return f"已记录: 不喜欢 {food}" + (f"，替代为 {substitute}" if substitute else "")


@mcp.tool()
def set_dietary_preferences(
    food_dislikes: str = "",
    food_likes: str = "",
    allergies: str = "",
    dietary_restrictions: str = "",
    user_id: str = "default",
) -> str:
    """批量设置饮食喜好。传入 JSON 数组字符串。

    Args:
        food_dislikes: 不喜欢的食物 JSON，如 '[{"food":"三文鱼","substitute":"牛排","reason":"不喜欢"}]'
        food_likes: 喜欢的食物 JSON，如 '[{"food":"鸡胸肉","reason":"高蛋白"}]'
        allergies: 过敏原 JSON，如 '["海鲜","花生"]'
        dietary_restrictions: 饮食禁忌 JSON，如 '["不吃辣","乳糖不耐"]'
        user_id: 用户 ID
    """
    import json

    def _parse_json(val):
        """Handle both str JSON and already-parsed list."""
        if isinstance(val, list):
            return val
        if isinstance(val, str) and val.strip():
            return json.loads(val)
        return None

    payload: dict = {"user_id": user_id}
    parsed = _parse_json(food_dislikes)
    if parsed is not None:
        payload["food_dislikes"] = parsed
    parsed = _parse_json(food_likes)
    if parsed is not None:
        payload["food_likes"] = parsed
    parsed = _parse_json(allergies)
    if parsed is not None:
        payload["allergies"] = parsed
    parsed = _parse_json(dietary_restrictions)
    if parsed is not None:
        payload["dietary_restrictions"] = parsed
    _put("/api/v1/users/dietary-preferences", payload)
    return "饮食喜好已更新"


@mcp.tool()
def get_user_profile(user_id: str = "default") -> str:
    """获取用户档案（身高、体重、目标、偏好等）。

    Args:
        user_id: 用户 ID
    """
    data = _get(f"/profile/{user_id}")
    p = data.get("profile", {})
    return (
        f"姓名: {p.get('name', '未设置')}\n"
        f"性别: {p.get('gender', '未设置')}\n"
        f"身高: {p.get('height', '未设置')}cm\n"
        f"体重: {p.get('weight', '未设置')}kg\n"
        f"目标: {p.get('goal_weight', '未设置')}kg\n"
        f"BMI: {p.get('bmi', '未设置')}\n"
        f"年龄: {p.get('age', '未设置')}\n"
        f"活动水平: {p.get('activity_level', '未设置')}\n"
        f"TDEE: {p.get('tdee', '未设置')}\n"
        f"每日摄入: {p.get('daily_intake', '未设置')}\n"
        f"运动喜好: {p.get('exercise_preferences', [])}\n"
        f"产品喜好: {p.get('product_preferences', [])}\n"
        f"饮食禁忌: {p.get('dietary_preferences', '无')}\n"
        f"注意事项: {p.get('caution_notes', '无')}"
    )


@mcp.tool()
def get_user_snapshot(user_id: str = "default") -> str:
    """获取用户完整快照（档案、身体状态、习惯、事件汇总）。

    Args:
        user_id: 用户 ID
    """
    data = _get(f"/api/v1/users/{user_id}/snapshot")
    snapshot = data.get("snapshot", {})
    import json
    return json.dumps(snapshot, ensure_ascii=False, indent=2)


@mcp.tool()
def log_weight(
    weight: float,
    date: str = "",
    user_id: str = "default",
) -> str:
    """记录一条体重数据。

    Args:
        weight: 体重 kg
        date: 日期 YYYY-MM-DD，默认今天
        user_id: 用户 ID
    """
    from datetime import date as dt_date
    event_date = date or dt_date.today().isoformat()
    data = _post("/api/v1/users/events", {
        "user_id": user_id,
        "event_type": "weight_recorded",
        "event_time": f"{event_date}T12:00:00+08:00",
        "source": "mcp",
        "payload": {"value_kg": weight, "date": event_date},
    })
    return f"已记录 {event_date} 体重: {weight}kg"


@mcp.tool()
def get_weight_history(user_id: str = "default", limit: int = 30) -> str:
    """获取体重记录历史，按时间倒序。

    Args:
        user_id: 用户 ID
        limit: 返回条数，默认 30
    """
    data = _get(f"/api/v1/users/{user_id}/events", {"event_type": "weight_recorded", "limit": limit})
    events = data.get("events", [])
    if not events:
        return "暂无体重记录"
    lines = ["体重记录（最新在前）："]
    for e in reversed(events):
        payload = e.get("payload", {})
        date = payload.get("date", e.get("event_time", "")[:10])
        w = payload.get("value_kg", "?")
        lines.append(f"  {date}: {w}kg")
    return "\n".join(lines)


@mcp.tool()
def log_water(
    water_ml: int,
    date: str = "",
    user_id: str = "default",
) -> str:
    """记录饮水量（累加到当日总量）。

    Args:
        water_ml: 饮水量 ml
        date: 日期 YYYY-MM-DD，默认今天
        user_id: 用户 ID
    """
    from datetime import date as dt_date
    log_date = date or dt_date.today().isoformat()
    data = _post("/nutrition-log", {
        "user_id": user_id,
        "date": log_date,
        "meal_type": "snack",
        "foods": [],
        "water_ml": water_ml,
    })
    summary = data.get("daily_summary", {})
    return f"已记录饮水 {water_ml}ml，今日合计: {summary.get('water_ml', 0)}ml"


@mcp.tool()
def get_events(user_id: str = "default", event_type: str = "", limit: int = 20) -> str:
    """查询用户事件流（体重记录、饮食记录、报告生成等）。

    Args:
        user_id: 用户 ID
        event_type: 事件类型过滤（weight_recorded/nutrition_logged/water_logged/report_generated/demo_loaded 等），留空返回全部
        limit: 返回条数，默认 20
    """
    params = {"limit": limit}
    if event_type:
        params["event_type"] = event_type
    data = _get(f"/api/v1/users/{user_id}/events", params)
    events = data.get("events", [])
    if not events:
        return "暂无事件记录"
    lines = [f"事件记录（共 {len(events)} 条）："]
    for e in events:
        etype = e.get("event_type", "?")
        time = e.get("event_time", "?")[:16]
        payload = e.get("payload", {})
        summary = ""
        if etype == "weight_recorded":
            summary = f"体重 {payload.get('value_kg', '?')}kg"
        elif etype == "nutrition_logged":
            foods = payload.get("foods", [])
            names = "、".join(f.get("name", "") for f in foods[:3])
            summary = f"{payload.get('meal_type', '')} {names}"
        elif etype == "water_logged":
            summary = f"+{payload.get('amount_ml', '?')}ml"
        elif etype == "report_generated":
            summary = f"模式 {payload.get('mode', '?')}"
        elif etype == "demo_loaded":
            summary = f"Demo {payload.get('demo_id', '?')}"
        lines.append(f"  [{time}] {etype} {summary}")
    return "\n".join(lines)


@mcp.tool()
def get_today_overview(user_id: str = "default") -> str:
    """一站式获取今日概况：体重、营养摄入、饮水、目标对比。

    Args:
        user_id: 用户 ID
    """
    from datetime import date as dt_date
    today = dt_date.today().isoformat()

    # Get profile
    profile_data = _get(f"/profile/{user_id}")
    p = profile_data.get("profile", {})

    # Get nutrition summary
    nutrition_data = _get("/nutrition-summary", {"user_id": user_id, "date": today})
    s = nutrition_data.get("daily_summary", {})

    # Get sleep summary
    sleep_data = _get("/sleep-summary", {"user_id": user_id, "date": today})
    sl = sleep_data.get("sleep_summary", {})

    # Get latest weight from events
    events_data = _get(f"/api/v1/users/{user_id}/events", {"event_type": "weight_recorded", "limit": 1})
    weight_events = events_data.get("events", [])
    latest_weight = weight_events[-1].get("payload", {}).get("value_kg", "?") if weight_events else p.get("weight", "?")

    # Build overview
    lines = [
        f"=== 今日概况 ({today}) ===",
        f"",
        f"体重: {latest_weight}kg / 目标 {p.get('goal_weight', '?')}kg",
        f"BMI: {p.get('bmi', '?')}",
        f"",
        f"营养摄入:",
        f"  热量: {s.get('kcal', 0)}kcal / 推荐 {p.get('daily_intake', '?')}kcal",
        f"  蛋白质: {s.get('protein', 0)}g",
        f"  碳水: {s.get('carbs', 0)}g",
        f"  脂肪: {s.get('fat', 0)}g",
        f"  饮水: {s.get('water_ml', 0)}ml",
        f"",
        f"睡眠:",
        f"  时长: {sl.get('sleep_hours', 0)}h",
    ]
    if sl.get("quality"):
        lines.append(f"  质量: {sl['quality']}")
    if sl.get("bed_time"):
        lines.append(f"  入睡: {sl['bed_time']}  起床: {sl.get('wake_time', '?')}")
    return "\n".join(lines)


# ─── Sleep Tools ─────────────────────────────────────────


@mcp.tool()
def log_sleep(
    sleep_hours: float,
    date: str = "",
    user_id: str = "default",
    quality: str = "",
    bed_time: str = "",
    wake_time: str = "",
    notes: str = "",
) -> str:
    """记录睡眠数据。

    Args:
        sleep_hours: 睡眠时长（小时），如 7.5
        date: 日期 YYYY-MM-DD，默认今天
        user_id: 用户 ID
        quality: 睡眠质量 good/fair/poor，可选
        bed_time: 入睡时间 HH:MM，可选
        wake_time: 起床时间 HH:MM，可选
        notes: 备注
    """
    from datetime import date as dt_date
    date = date or dt_date.today().isoformat()
    data = _post("/sleep-log", {
        "user_id": user_id,
        "date": date,
        "sleep_hours": sleep_hours,
        "quality": quality,
        "bed_time": bed_time,
        "wake_time": wake_time,
        "notes": notes,
    })
    summary = data.get("sleep_summary", {})
    quality_str = {"good": "好", "fair": "一般", "poor": "差"}.get(summary.get("quality", ""), summary.get("quality", ""))
    return (
        f"已记录 {date} 睡眠: {summary.get('sleep_hours', 0)}h"
        + (f"，质量: {quality_str}" if quality_str else "")
        + (f"，{summary.get('bed_time', '')}-{summary.get('wake_time', '')}" if summary.get("bed_time") else "")
    )


@mcp.tool()
def get_sleep_summary(date: str = "", user_id: str = "default") -> str:
    """获取某日睡眠摘要。

    Args:
        date: 日期 YYYY-MM-DD，默认今天
        user_id: 用户 ID
    """
    params: dict = {"user_id": user_id}
    if date:
        params["date"] = date
    data = _get("/sleep-summary", params)
    sl = data.get("sleep_summary", {})
    entries = data.get("entries", [])
    quality_map = {"good": "好", "fair": "一般", "poor": "差"}
    quality_str = quality_map.get(sl.get("quality", ""), sl.get("quality", ""))
    lines = [
        f"日期: {date or '今天'}",
        f"记录数: {len(entries)}",
        f"睡眠时长: {sl.get('sleep_hours', 0)}h",
    ]
    if quality_str:
        lines.append(f"质量: {quality_str}")
    if sl.get("bed_time"):
        lines.append(f"入睡: {sl['bed_time']}  起床: {sl.get('wake_time', '?')}")
    return "\n".join(lines)


# ─── Resources ───────────────────────────────────────────


@mcp.resource("slimtrack://health")
def health_check() -> str:
    """SlimTrack 后端健康状态。"""
    data = _get("/health")
    return f"SlimTrack Backend: {data.get('status', 'unknown')}"


# ─── Prompts ─────────────────────────────────────────────


@mcp.prompt()
def diet_analysis_prompt(food_description: str) -> str:
    """生成饮食分析提示词。

    Args:
        food_description: 食物描述（如"午餐吃了鸡胸肉200g配西兰花"）
    """
    return (
        f"用户说：{food_description}\n\n"
        "请作为健康助手：1) 估算热量和宏量营养素 2) 评价搭配是否合理 "
        "3) 给出 1-2 条具体改进建议。用简短友好的语气。"
    )


@mcp.prompt()
def weekly_plan_prompt() -> str:
    """生成本周健康计划提示词。"""
    return (
        "请根据用户档案，生成一份本周健康计划，包括：\n"
        "1. 每日饮食建议（早中晚+加餐）\n"
        "2. 运动安排（结合用户运动喜好）\n"
        "3. 饮水提醒计划\n"
        "4. 本周可达成的小目标"
    )


if __name__ == "__main__":
    mcp.run(transport="stdio")
