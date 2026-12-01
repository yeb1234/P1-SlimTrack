"""Write tools.

Idempotency: logging the same weight/sleep twice for the same day is a common
LLM retry pattern. Those two tools check the day first and return
`duplicate=true` instead of appending a second row. Meals and water are
intentionally append-only (you can log several snacks a day).
"""

from typing import Optional

from mcp.types import ToolAnnotations

from . import service
from .context import resolve_date, resolve_user_id
from .schemas import DietaryConstraints, ProfileBrief, WriteResult
from .server import mcp

WRITE = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
)
APPEND = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False
)


def _same_day_weight(user_id: str, date: str) -> Optional[float]:
    for ev in service.weight_events(user_id, limit=120):
        payload = ev.get("payload") or {}
        if (payload.get("date") or ev.get("event_time", "")[:10]) == date:
            return service.num(payload.get("value_kg"))
    return None


@mcp.tool(title="记录体重", annotations=WRITE, structured_output=True)
def log_weight(weight: float, date: str = "", note: str = "",
               user_id: str = "") -> WriteResult:
    """记录体重（kg）。同一天重复记录相同数值不会产生重复数据。

    Args:
        weight: 体重 kg，合理范围 20-300
        date: 日期 YYYY-MM-DD，默认今天
        note: 备注，可选
        user_id: 租户 ID
    """
    uid, day = resolve_user_id(user_id), resolve_date(date)
    if not 20 <= float(weight) <= 300:
        raise ValueError("weight 需在 20-300 kg 之间")

    existing = _same_day_weight(uid, day)
    if existing is not None and abs(existing - float(weight)) < 1e-6:
        return WriteResult(
            ok=True, action="log_weight", user_id=uid, date=day, recorded=False,
            duplicate=True,
            summary=f"{day} 已记录过 {weight}kg，未重复写入",
        )

    service.client(uid).post("/api/v1/users/events", {
        "user_id": uid,
        "event_type": "weight_recorded",
        "event_time": f"{day}T12:00:00+08:00",
        "source": "mcp",
        "payload": {"value_kg": float(weight), "date": day, **({"note": note} if note else {})},
    })
    verb = "更新为" if existing is not None else "记录"
    return WriteResult(
        ok=True, action="log_weight", user_id=uid, date=day, recorded=True,
        summary=f"已{verb} {day} 体重：{weight}kg",
    )


@mcp.tool(title="记录一餐", annotations=APPEND, structured_output=True)
def log_meal(
    meal_type: str,
    foods: list[dict],
    date: str = "",
    water_ml: int = 0,
    notes: str = "",
    user_id: str = "",
) -> WriteResult:
    """记录一餐饮食（可同时记饮水）。每餐可多次记录，不做去重。

    Args:
        meal_type: breakfast / lunch / dinner / snack
        foods: 食物列表，每项含 name, kcal；可选 amount, unit, protein, carbs, fat
        date: 日期 YYYY-MM-DD，默认今天
        water_ml: 本餐饮水 ml，可选
        notes: 备注
        user_id: 租户 ID
    """
    uid, day = resolve_user_id(user_id), resolve_date(date)
    meal = (meal_type or "").strip().lower()
    if meal not in ("breakfast", "lunch", "dinner", "snack"):
        raise ValueError("meal_type 必须是 breakfast/lunch/dinner/snack")
    if not foods and water_ml <= 0:
        raise ValueError("foods 与 water_ml 至少填一项")
    if water_ml < 0:
        raise ValueError("water_ml 不能为负")

    data = service.client(uid).post("/nutrition-log", {
        "user_id": uid, "date": day, "meal_type": meal,
        "foods": foods or [], "water_ml": int(water_ml), "notes": notes,
    })
    s = data.get("daily_summary", {}) or {}
    return WriteResult(
        ok=True, action="log_meal", user_id=uid, date=day, recorded=True,
        summary=(f"已记录 {day} {meal}，今日累计 {s.get('kcal', 0)}kcal / "
                 f"蛋白 {s.get('protein', 0)}g / 饮水 {s.get('water_ml', 0)}ml"),
    )


@mcp.tool(title="记录饮水", annotations=APPEND, structured_output=True)
def log_water(water_ml: int, date: str = "", user_id: str = "") -> WriteResult:
    """记录饮水（ml），累加到当日总量。

    Args:
        water_ml: 本次饮水量 ml，1-3000
        date: 日期 YYYY-MM-DD，默认今天
        user_id: 租户 ID
    """
    uid, day = resolve_user_id(user_id), resolve_date(date)
    if not 1 <= int(water_ml) <= 3000:
        raise ValueError("water_ml 需在 1-3000 之间")

    data = service.client(uid).post("/nutrition-log", {
        "user_id": uid, "date": day, "meal_type": "snack",
        "foods": [], "water_ml": int(water_ml),
    })
    total = (data.get("daily_summary", {}) or {}).get("water_ml", 0)
    return WriteResult(
        ok=True, action="log_water", user_id=uid, date=day, recorded=True,
        summary=f"已记录饮水 {water_ml}ml，今日累计 {total}ml",
    )


@mcp.tool(title="记录睡眠", annotations=WRITE, structured_output=True)
def log_sleep(
    sleep_hours: float,
    date: str = "",
    quality: str = "",
    bed_time: str = "",
    wake_time: str = "",
    notes: str = "",
    user_id: str = "",
) -> WriteResult:
    """记录睡眠。同一天重复记录相同时长不会产生重复数据。

    Args:
        sleep_hours: 睡眠时长（小时），0-24
        date: 日期 YYYY-MM-DD，默认今天
        quality: good / fair / poor
        bed_time: 入睡时间 HH:MM
        wake_time: 起床时间 HH:MM
        notes: 备注
        user_id: 租户 ID
    """
    uid, day = resolve_user_id(user_id), resolve_date(date)
    if not 0 < float(sleep_hours) <= 24:
        raise ValueError("sleep_hours 需在 0-24 之间")
    if quality and quality not in ("good", "fair", "poor"):
        raise ValueError("quality 必须是 good/fair/poor")

    existing = service.sleep_state(uid, day)
    if existing.entry_count and abs(existing.hours - float(sleep_hours)) < 1e-6:
        return WriteResult(
            ok=True, action="log_sleep", user_id=uid, date=day, recorded=False,
            duplicate=True,
            summary=f"{day} 已记录过 {sleep_hours}h 睡眠，未重复写入",
        )

    data = service.client(uid).post("/sleep-log", {
        "user_id": uid, "date": day, "sleep_hours": float(sleep_hours),
        "quality": quality, "bed_time": bed_time, "wake_time": wake_time, "notes": notes,
    })
    s = data.get("sleep_summary", {}) or {}
    quality_cn = {"good": "好", "fair": "一般", "poor": "差"}.get(s.get("quality", ""), "")
    return WriteResult(
        ok=True, action="log_sleep", user_id=uid, date=day, recorded=True,
        summary=(f"已记录 {day} 睡眠 {s.get('sleep_hours', sleep_hours)}h"
                 + (f"，质量 {quality_cn}" if quality_cn else "")
                 + (f"，{s.get('bed_time')}-{s.get('wake_time')}" if s.get("bed_time") else "")),
    )


@mcp.tool(title="更新饮食约束", annotations=WRITE, structured_output=True)
def update_dietary_constraints(
    dislikes: Optional[list[dict]] = None,
    likes: Optional[list[dict]] = None,
    allergies: Optional[list[str]] = None,
    restrictions: Optional[list[str]] = None,
    preferences_text: str = "",
    user_id: str = "",
) -> DietaryConstraints:
    """更新忌口/偏好/过敏/饮食禁忌。只改传入的字段，其余保持不变。

    Args:
        dislikes: 不喜欢的食物，如 [{"food":"香菜","substitute":"葱","reason":"味道"}]
        likes: 喜欢的食物，如 [{"food":"鸡胸肉","reason":"高蛋白"}]
        allergies: 过敏原，如 ["花生","海鲜"]
        restrictions: 饮食禁忌，如 ["不吃辣","乳糖不耐"]
        preferences_text: 自由文本偏好说明
        user_id: 租户 ID
    """
    uid = resolve_user_id(user_id)
    payload: dict = {"user_id": uid}
    if dislikes is not None:
        payload["food_dislikes"] = [
            {"food": d} if isinstance(d, str) else d for d in dislikes if d
        ]
    if likes is not None:
        payload["food_likes"] = [
            {"food": l} if isinstance(l, str) else l for l in likes if l
        ]
    if allergies is not None:
        payload["allergies"] = allergies
    if restrictions is not None:
        payload["dietary_restrictions"] = restrictions
    if preferences_text:
        payload["dietary_preferences"] = preferences_text

    if len(payload) > 1:
        service.client(uid).put("/api/v1/users/dietary-preferences", payload)
    return service.build_dietary_constraints(uid)


@mcp.tool(title="调整目标", annotations=WRITE, structured_output=True)
def update_goals(
    goal_weight_kg: Optional[float] = None,
    daily_intake_kcal: Optional[float] = None,
    activity_level: str = "",
    user_id: str = "",
) -> ProfileBrief:
    """调整目标体重、每日摄入目标或活动水平。只改传入的字段。

    Args:
        goal_weight_kg: 目标体重 kg
        daily_intake_kcal: 每日摄入目标 kcal，建议不低于 1200
        activity_level: 久坐 / 轻度 / 中等 / 活跃 等
        user_id: 租户 ID
    """
    uid = resolve_user_id(user_id)
    data: dict = {}
    if goal_weight_kg is not None:
        if not 30 <= float(goal_weight_kg) <= 200:
            raise ValueError("goal_weight_kg 需在 30-200 之间")
        data["goal_weight"] = float(goal_weight_kg)
    if daily_intake_kcal is not None:
        if float(daily_intake_kcal) < 1200:
            raise ValueError("每日摄入不应低于 1200 kcal")
        data["daily_intake"] = str(int(daily_intake_kcal))
    if activity_level:
        data["activity_level"] = activity_level

    if data:
        service.client(uid).post("/sync-metrics", {"user_id": uid, "data": data})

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
