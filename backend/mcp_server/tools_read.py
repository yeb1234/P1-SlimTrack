"""Read-only tools — one per business question, not one per database table.

All carry readOnlyHint so clients may call them in parallel and without
confirmation prompts.
"""

from mcp.types import ToolAnnotations

from . import service
from .context import resolve_date, resolve_days, resolve_user_id
from .schemas import (
    DailyContext, DietaryConstraints, EventList, ExerciseEstimate, FoodLookup,
    GlucoseContext, GoalProjection, MedicationContext, NutritionHistory,
    OutdoorConditions, PeriodComparison, PlateauDiagnosis, ProfileBrief,
    ProteinDistribution, RecoveryStatus, SleepPattern, TrainingLoad,
    WeightRecommendation, WeightTrend,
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
    data = service.client(uid).get(f"/api/v1/users/{uid}/events", params)
    events = data.get("events", []) or []
    return EventList(
        user_id=uid,
        count=len(events),
        summary=f"共 {len(events)} 条事件" + (f"（类型 {event_type}）" if event_type else ""),
        events=events,
    )


@mcp.tool(title="血糖与餐后反应", annotations=READ_ONLY, structured_output=True)
def get_glucose_context(days: int = 14, user_id: str = "") -> GlucoseContext:
    """回答"为什么餐后困/血糖高"——按餐次分组的血糖均值、峰值与超标提示。

    需要用户有 CGM 或指尖血糖记录（glucose_reading 事件），没有则明确返回"无读数"。

    Args:
        days: 回看天数，默认 14，上限 60
        user_id: 租户 ID
    """
    return service.build_glucose_context(resolve_user_id(user_id), resolve_days(days, 14, 60))


@mcp.tool(title="蛋白质分配", annotations=READ_ONLY, structured_output=True)
def get_protein_distribution(date: str = "", user_id: str = "") -> ProteinDistribution:
    """回答"蛋白质够不够、分配对不对"——总量、目标（1.6g/kg）与按餐分布。

    何时用：增肌减脂、用药期肌肉保护、掉发乏力等与蛋白摄入相关的问题。

    Args:
        date: 日期 YYYY-MM-DD，默认今天
        user_id: 租户 ID
    """
    return service.build_protein_distribution(resolve_user_id(user_id), resolve_date(date))


@mcp.tool(title="食物营养查询", annotations=READ_ONLY, structured_output=True)
def lookup_food(query: str) -> FoodLookup:
    """查一份食物的热量与三大营养素（每 100g + 常见份量）。

    **估算热量前必须先调这个**，不要凭印象报价：模型对"一碗牛肉面多少卡"的
    估计区间能差一倍，而这个数字会一路进入当日摄入、热量缺口和周报。
    查不到时如实告诉用户，并请对方提供重量。

    Args:
        query: 食物名，如"牛肉面""鸡胸肉""奶茶"，可以带量词（"一碗牛肉面"）
    """
    return service.build_food_lookup(query)


@mcp.tool(title="运动消耗估算", annotations=READ_ONLY, structured_output=True)
def estimate_exercise_calories(kind: str, minutes: int, user_id: str = "") -> ExerciseEstimate:
    """按 MET 计算一次运动的消耗，并换算成食物等价。

    Args:
        kind: 运动类型，如"跑步""快走""力量训练""跳绳"
        minutes: 时长（分钟），1-300
        user_id: 租户 ID，用于取体重
    """
    return service.build_exercise_estimate(resolve_user_id(user_id), kind, minutes)


@mcp.tool(title="目标达成预测", annotations=READ_ONLY, structured_output=True)
def project_goal(days: int = 30, user_id: str = "") -> GoalProjection:
    """按最近的实际变化速率，推算还要多久到目标体重。

    会区分四种情况：已达成、无趋势、方向相反、可预测——不要自己心算日期。

    Args:
        days: 用于估算速率的窗口，默认 30
        user_id: 租户 ID
    """
    return service.project_goal(resolve_user_id(user_id), resolve_days(days, 30))


@mcp.tool(title="户外运动条件", annotations=READ_ONLY, structured_output=True)
def get_outdoor_conditions(city: str = "", date: str = "", user_id: str = "") -> OutdoorConditions:
    """给户外运动建议前必须调用：返回天气 + good/caution/avoid 判定 + 最佳时段。

    不要凭记忆回答天气。高温、降水、空气质量不达标时，应改给室内替代方案。
    未接入实时天气时返回 source="simulated"，要如实告诉用户这是演示数据。

    Args:
        city: 城市，留空则用用户档案里的城市
        date: 日期 YYYY-MM-DD，默认今天
        user_id: 租户 ID
    """
    return service.build_outdoor_conditions(resolve_user_id(user_id), city, resolve_date(date) if date else "")


@mcp.tool(title="训练负荷", annotations=READ_ONLY, structured_output=True)
def get_training_load(days: int = 14, user_id: str = "") -> TrainingLoad:
    """统计训练次数、时长、容量与每周频率。

    Args:
        days: 回看天数，默认 14，上限 60
        user_id: 租户 ID
    """
    return service.build_training_load(resolve_user_id(user_id), resolve_days(days, 14, 60))


@mcp.tool(title="恢复状态", annotations=READ_ONLY, structured_output=True)
def get_recovery_status(days: int = 14, user_id: str = "") -> RecoveryStatus:
    """回答"我恢复得怎么样"——睡眠均值、HRV、静息心率与不足夜数。

    Args:
        days: 回看天数，默认 14，上限 60
        user_id: 租户 ID
    """
    return service.build_recovery_status(resolve_user_id(user_id), resolve_days(days, 14, 60))


@mcp.tool(title="用药记录", annotations=READ_ONLY, structured_output=True)
def get_medication_context(user_id: str = "") -> MedicationContext:
    """读取用药记录（如 GLP-1），含最近一次时间与周数。

    Args:
        user_id: 租户 ID
    """
    return service.build_medication_context(resolve_user_id(user_id))


@mcp.tool(title="周期对比", annotations=READ_ONLY, structured_output=True)
def compare_periods(current_days: int = 7, previous_days: int = 7,
                    user_id: str = "") -> PeriodComparison:
    """回答"这周和上周比有什么变化"——摄入、蛋白、睡眠、训练的逐项差值。

    何时用：需要判断"变化发生在哪"的归因型提问，比分别调四个趋势工具更省。

    Args:
        current_days: 当前窗口天数，默认 7
        previous_days: 对照窗口天数，默认 7
        user_id: 租户 ID
    """
    return service.compare_periods(
        resolve_user_id(user_id), resolve_days(current_days, 7, 30), resolve_days(previous_days, 7, 30)
    )


@mcp.tool(title="平台期归因", annotations=READ_ONLY, structured_output=True)
def diagnose_plateau(days: int = 30, user_id: str = "") -> PlateauDiagnosis:
    """回答"为什么我不掉秤了"——按证据排序给出 1-3 个可能原因和对应动作。

    服务端规则先做归因（热量缺口/睡眠/训练/蛋白），模型只负责解释，不要自行猜测原因。

    Args:
        days: 判断窗口，默认 30，上限 90
        user_id: 租户 ID
    """
    return service.diagnose_plateau(resolve_user_id(user_id), resolve_days(days, 30, 90))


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
