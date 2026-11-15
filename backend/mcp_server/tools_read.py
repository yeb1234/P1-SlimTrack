"""Read-only tools — one per business question, not one per database table.

All carry readOnlyHint so clients may call them in parallel and without
confirmation prompts.
"""

from mcp.types import ToolAnnotations

from . import service
from .context import resolve_date, resolve_days, resolve_user_id
from .schemas import (
    DailyContext, DietaryConstraints, EventList, NutritionHistory, ProfileBrief,
    SleepPattern, WeightRecommendation, WeightTrend,
)
from .server import mcp

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)


@mcp.tool(title="今日健康全貌", annotations=READ_ONLY, structured_output=True)
def get_daily_context(date: str = "", user_id: str = "") -> DailyContext:
    """回答"我今天状态怎么样？"——一次拿到体重、摄入、饮水、睡眠、目标进度和风险提示。

    何时用：用户问今天/某天的整体情况、进度如何、有没有问题。
    何时不用：只问单一指标时用更具体的工具（如 get_sleep_pattern）更省 token。

    Args:
        date: 日期 YYYY-MM-DD，默认今天
        user_id: 租户 ID，默认使用服务配置的当前用户
    """
    return service.build_daily_context(resolve_user_id(user_id), resolve_date(date))


@mcp.tool(title="体重趋势", annotations=READ_ONLY, structured_output=True)
def get_weight_trend(days: int = 30, user_id: str = "") -> WeightTrend:
    """回答"我最近瘦了吗？"——返回按天去重的体重序列、总变化和每周变化速率。

    何时用：问减重进展、平台期、掉秤速度是否正常。
    何时不用：只想看最新体重时用 get_daily_context。

    Args:
        days: 回看天数，默认 30，上限 180
        user_id: 租户 ID
    """
    return service.build_weight_trend(resolve_user_id(user_id), resolve_days(days, 30))


@mcp.tool(title="饮食历史", annotations=READ_ONLY, structured_output=True)
def get_nutrition_history(days: int = 7, user_id: str = "") -> NutritionHistory:
    """回答"我这周吃得怎么样？"——逐日热量/蛋白/碳水/脂肪/饮水与日均值。

    Args:
        days: 回看天数，默认 7，上限 30
        user_id: 租户 ID
    """
    return service.build_nutrition_history(resolve_user_id(user_id), resolve_days(days, 7, 30))


@mcp.tool(title="睡眠模式", annotations=READ_ONLY, structured_output=True)
def get_sleep_pattern(days: int = 7, user_id: str = "") -> SleepPattern:
    """回答"我最近睡得好吗？"——逐晚睡眠时长与平均时长。

    Args:
        days: 回看天数，默认 7，上限 30
        user_id: 租户 ID
    """
    return service.build_sleep_pattern(resolve_user_id(user_id), resolve_days(days, 7, 30))


@mcp.tool(title="饮食约束", annotations=READ_ONLY, structured_output=True)
def get_dietary_constraints(user_id: str = "") -> DietaryConstraints:
    """获取不能吃/不爱吃/过敏/禁忌——给饮食建议前必须先看这个。

    Args:
        user_id: 租户 ID
    """
    return service.build_dietary_constraints(resolve_user_id(user_id))


@mcp.tool(title="用户档案", annotations=READ_ONLY, structured_output=True)
def get_profile(user_id: str = "") -> ProfileBrief:
    """获取身高、体重、目标、活动水平、TDEE、运动与产品偏好、风险备注。

    Args:
        user_id: 租户 ID
    """
    uid = resolve_user_id(user_id)
    p = service.profile_brief(uid)
    return ProfileBrief(
        name=p.get("name", ""), gender=p.get("gender", ""),
        age=int(service.num(p.get("age")) or 0) or None,
        height_cm=service.num(p.get("height")),
        weight_kg=service.num(p.get("weight")),
        goal_weight_kg=service.num(p.get("goal_weight")),
        bmi=service.num(p.get("bmi")),
        activity_level=p.get("activity_level", "") or "",
        tdee_kcal=str(p.get("tdee", "") or ""),
        daily_intake_kcal=str(p.get("daily_intake", "") or ""),
        exercise_preferences=p.get("exercise_preferences") or [],
        product_preferences=p.get("product_preferences") or [],
        caution_notes=p.get("caution_notes", "") or "",
    )


@mcp.tool(title="事件流", annotations=READ_ONLY, structured_output=True)
def get_recent_events(event_type: str = "", limit: int = 20, user_id: str = "") -> EventList:
    """查询原始事件流（weight_recorded / nutrition_logged / report_generated 等）。

    何时用：需要审计某类操作、排查数据、或上面聚合工具没有覆盖的细节。
    何时不用：常规健康问答优先用聚合工具。

    Args:
        event_type: 事件类型过滤，留空返回全部
        limit: 条数，1-100，默认 20
        user_id: 租户 ID
    """
    uid = resolve_user_id(user_id)
    params = {"limit": max(1, min(int(limit), 100))}
    if event_type:
        params["event_type"] = event_type
    data = service.client().get(f"/api/v1/users/{uid}/events", params)
    events = data.get("events", []) or []
    return EventList(
        user_id=uid,
        count=len(events),
        summary=f"共 {len(events)} 条事件" + (f"（类型 {event_type}）" if event_type else ""),
        events=events,
    )


@mcp.tool(title="体重区间建议", annotations=READ_ONLY, structured_output=True)
def get_weight_recommendation(
    height: float, weight: float, age: int,
    gender: str = "male", activity_level: str = "moderate",
) -> WeightRecommendation:
    """纯计算：给出标准体重、健康 BMI 区间和可达目标。不读取用户档案。

    Args:
        height: 身高 cm
        weight: 当前体重 kg
        age: 年龄
        gender: male / female
        activity_level: sedentary / light / moderate / active
    """
    data = service.client().post("/recommend-weight", {
        "height": height, "weight": weight, "age": age,
        "gender": gender, "activity_level": activity_level,
    })
    return WeightRecommendation(
        current_bmi=service.num(data.get("current_bmi")),
        standard_weight_kg=service.num(data.get("standard_weight")),
        healthy_range_kg=str(data.get("healthy_range") or ""),
        achievable_target_kg=service.num(data.get("achievable_target")),
        difficulty=str(data.get("difficulty") or ""),
        advice=str(data.get("achievable_desc") or ""),
        summary=(f"BMI {data.get('current_bmi')}，标准体重 {data.get('standard_weight')}kg，"
                 f"健康范围 {data.get('healthy_range')}kg"),
    )
