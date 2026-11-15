"""Business aggregation layer.

Each function answers ONE business question ("今天怎么样", "最近瘦了吗")
by composing several backend endpoints and adding derived insight (rates,
ratios, alerts) so the model does not have to compute from raw rows.

Aggregation happens here rather than in the backend on purpose: the MCP layer
is a read-mostly façade and multi-day queries are small (<= 30 requests to a
localhost service). If the range grows, add a range endpoint server-side.
"""

import os
from datetime import datetime
from typing import Optional

from .client import AI_TIMEOUT, BackendClient
from .context import BUSINESS_TZ, days_ago, resolve_days
from .schemas import (
    DailyContext, DietaryConstraints, GoalProgress, NutritionDay, NutritionHistory,
    NutritionState, ProfileBrief, SleepNight, SleepPattern, SleepState, WeightPoint,
    WeightState, WeightTrend,
)

_client = BackendClient(os.getenv("SLIMTRACK_API_BASE", "http://127.0.0.1:8001"))


def client() -> BackendClient:
    return _client


def num(value) -> Optional[float]:
    """Parse numbers that may arrive as '2,650' or '1850 kcal'."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        cleaned = str(value).replace(",", "").replace("kcal", "").strip()
        return float(cleaned)
    except (TypeError, ValueError):
        return None


def hour_now() -> int:
    return datetime.now(BUSINESS_TZ).hour


# ---------- building blocks ----------

def profile_brief(user_id: str) -> dict:
    return client().get(f"/profile/{user_id}").get("profile", {}) or {}


def nutrition_state(user_id: str, date: str) -> NutritionState:
    data = client().get("/nutrition-summary", {"user_id": user_id, "date": date})
    s = data.get("daily_summary", {}) or {}
    return NutritionState(
        date=date,
        entry_count=len(data.get("entries", []) or []),
        kcal=num(s.get("kcal")) or 0,
        protein_g=num(s.get("protein")) or 0,
        carbs_g=num(s.get("carbs")) or 0,
        fat_g=num(s.get("fat")) or 0,
        water_ml=int(num(s.get("water_ml")) or 0),
    )


def sleep_state(user_id: str, date: str) -> SleepState:
    data = client().get("/sleep-summary", {"user_id": user_id, "date": date})
    s = data.get("sleep_summary", {}) or {}
    return SleepState(
        date=date,
        hours=num(s.get("sleep_hours")) or 0,
        quality=s.get("quality", "") or "",
        bed_time=s.get("bed_time", "") or "",
        wake_time=s.get("wake_time", "") or "",
        entry_count=len(data.get("entries", []) or []),
    )


def weight_events(user_id: str, limit: int = 200) -> list[dict]:
    data = client().get(
        f"/api/v1/users/{user_id}/events",
        {"event_type": "weight_recorded", "limit": limit},
    )
    return data.get("events", []) or []


def _points_from_events(events: list[dict]) -> list[WeightPoint]:
    """One point per day (last write wins); sorted ascending by date."""
    by_date: dict[str, float] = {}
    for ev in events:
        payload = ev.get("payload") or {}
        kg = num(payload.get("value_kg"))
        if kg is None:
            continue
        day = (payload.get("date") or ev.get("event_time", "")[:10])[:10]
        if len(day) != 10:
            continue
        by_date[day] = kg
    return [WeightPoint(date=d, kg=by_date[d]) for d in sorted(by_date)]


# ---------- business questions ----------

def build_daily_context(user_id: str, date: str) -> DailyContext:
    profile = profile_brief(user_id)
    nutrition = nutrition_state(user_id, date)
    sleep = sleep_state(user_id, date)

    points = _points_from_events(weight_events(user_id))
    latest = points[-1] if points else None

    def change_over(days: int) -> Optional[float]:
        if not points or not latest:
            return None
        cutoff = days_ago(days)
        past = [p for p in points if p.date <= cutoff]
        if not past:
            return None
        return round(latest.kg - past[-1].kg, 2)

    height = num(profile.get("height"))
    weight_now = latest.kg if latest else num(profile.get("weight"))
    bmi = round(weight_now / (height / 100) ** 2, 1) if weight_now and height else num(profile.get("bmi"))
    goal = num(profile.get("goal_weight"))
    intake_target = num(profile.get("daily_intake"))
    water_goal = int(num(profile.get("water_goal_ml")) or 2000)

    nutrition.water_goal_ml = water_goal
    nutrition.water_ratio = round(nutrition.water_ml / water_goal, 2) if water_goal else None
    nutrition.intake_target_kcal = intake_target
    nutrition.intake_ratio = round(nutrition.kcal / intake_target, 2) if intake_target else None

    weight_state = WeightState(
        latest_kg=weight_now,
        date=latest.date if latest else None,
        bmi=bmi,
        goal_kg=goal,
        remaining_kg=round(weight_now - goal, 1) if weight_now and goal else None,
        change_7d_kg=change_over(7),
        change_30d_kg=change_over(30),
    )

    goals = GoalProgress(
        target_weight_kg=goal,
        current_weight_kg=weight_now,
        remaining_kg=weight_state.remaining_kg,
        weekly_target_kg=num(profile.get("weekly_loss_target")),
        target_intake_kcal=intake_target,
        consumed_kcal=nutrition.kcal,
    )

    alerts = _alerts(nutrition, sleep, weight_state, profile)

    summary = (
        f"{date}：体重 {weight_now or '未记录'}kg"
        f"（目标 {goal or '-'}kg），摄入 {nutrition.kcal:.0f}/{intake_target or '-'}kcal，"
        f"饮水 {nutrition.water_ml}/{water_goal}ml，睡眠 {sleep.hours or 0}h。"
        + (f" 注意：{'；'.join(alerts)}" if alerts else "")
    )

    return DailyContext(
        user_id=user_id,
        date=date,
        summary=summary,
        profile=ProfileBrief(
            name=profile.get("name", ""),
            gender=profile.get("gender", ""),
            age=int(num(profile.get("age")) or 0) or None,
            height_cm=height,
            weight_kg=weight_now,
            goal_weight_kg=goal,
            bmi=bmi,
            activity_level=profile.get("activity_level", "") or "",
            tdee_kcal=str(profile.get("tdee", "") or ""),
            daily_intake_kcal=str(profile.get("daily_intake", "") or ""),
            exercise_preferences=profile.get("exercise_preferences") or [],
            product_preferences=profile.get("product_preferences") or [],
            caution_notes=profile.get("caution_notes", "") or "",
        ),
        weight=weight_state,
        nutrition=nutrition,
        sleep=sleep,
        goals=goals,
        alerts=alerts,
    )


def _alerts(nutrition: NutritionState, sleep: SleepState,
            weight: WeightState, profile: dict) -> list[str]:
    """Rule-based flags — cheap, explainable, and independent of the LLM."""
    alerts: list[str] = []
    hour = hour_now()

    if nutrition.intake_target_kcal and hour >= 18 and nutrition.intake_ratio is not None:
        if nutrition.intake_ratio < 0.5:
            alerts.append(f"今日摄入仅达目标 {nutrition.intake_ratio:.0%}，明显偏低")
    if hour >= 15 and nutrition.water_ratio is not None and nutrition.water_ratio < 0.5:
        alerts.append(f"饮水仅达标 {nutrition.water_ratio:.0%}")
    if sleep.hours and sleep.hours < 6:
        alerts.append(f"昨夜睡眠 {sleep.hours}h，低于 6h")
    if weight.change_7d_kg is not None and weight.change_7d_kg < -1.2:
        alerts.append(f"近 7 天掉秤 {abs(weight.change_7d_kg)}kg，速度偏快，注意肌肉流失")
    if weight.bmi and weight.bmi < 18.5 and weight.remaining_kg and weight.remaining_kg > 0:
        alerts.append("BMI 已偏低，继续减重可能不健康")
    caution = (profile.get("caution_notes") or "").strip()
    if caution:
        alerts.append(f"档案风险备注：{caution[:60]}")
    return alerts


def build_weight_trend(user_id: str, days: int) -> WeightTrend:
    days = resolve_days(days, default=30)
    points = _points_from_events(weight_events(user_id, limit=500))
    cutoff = days_ago(days)
    points = [p for p in points if p.date >= cutoff]

    if not points:
        return WeightTrend(user_id=user_id, days=days,
                           summary=f"最近 {days} 天没有体重记录")

    start, latest = points[0], points[-1]
    change = round(latest.kg - start.kg, 2)
    span_days = max(1, (datetime.fromisoformat(latest.date)
                        - datetime.fromisoformat(start.date)).days)
    rate = round(change / span_days * 7, 2)

    direction = "下降" if change < 0 else ("上升" if change > 0 else "持平")
    summary = (
        f"最近 {days} 天共 {len(points)} 次记录：{start.date} {start.kg}kg → "
        f"{latest.date} {latest.kg}kg，{direction} {abs(change)}kg，"
        f"折合每周 {rate:+.2f}kg"
    )
    return WeightTrend(
        user_id=user_id, days=days, points=points,
        start_kg=start.kg, latest_kg=latest.kg,
        change_kg=change, weekly_rate_kg=rate, summary=summary,
    )


def build_nutrition_history(user_id: str, days: int) -> NutritionHistory:
    days = resolve_days(days, default=7)
    rows: list[NutritionDay] = []
    for i in range(days):
        d = days_ago(i)
        state = nutrition_state(user_id, d)
        rows.append(NutritionDay(
            date=d, kcal=state.kcal, protein_g=state.protein_g,
            carbs_g=state.carbs_g, fat_g=state.fat_g, water_ml=state.water_ml,
        ))
    rows.reverse()                       # oldest -> newest
    logged = [r for r in rows if r.kcal > 0]
    avg_kcal = round(sum(r.kcal for r in logged) / len(logged), 0) if logged else 0
    avg_protein = round(sum(r.protein_g for r in logged) / len(logged), 1) if logged else 0
    avg_water = int(sum(r.water_ml for r in rows) / len(rows)) if rows else 0

    summary = (
        f"最近 {days} 天有 {len(logged)} 天记录饮食，"
        f"日均 {avg_kcal:.0f}kcal / 蛋白质 {avg_protein:.1f}g / 饮水 {avg_water}ml"
        if logged else f"最近 {days} 天没有饮食记录"
    )
    return NutritionHistory(
        user_id=user_id, days=days, average_kcal=avg_kcal,
        average_protein_g=avg_protein, average_water_ml=avg_water,
        logged_days=len(logged), days_data=rows, summary=summary,
    )


def build_sleep_pattern(user_id: str, days: int) -> SleepPattern:
    days = resolve_days(days, default=7)
    nights: list[SleepNight] = []
    for i in range(days):
        d = days_ago(i)
        state = sleep_state(user_id, d)
        if state.entry_count:
            nights.append(SleepNight(date=d, hours=state.hours, quality=state.quality))
    nights.reverse()
    avg = round(sum(n.hours for n in nights) / len(nights), 2) if nights else 0
    summary = (
        f"最近 {days} 天有 {len(nights)} 晚记录，平均 {avg}h"
        + ("，低于建议的 7h" if nights and avg < 7 else "")
        if nights else f"最近 {days} 天没有睡眠记录"
    )
    return SleepPattern(user_id=user_id, days=days, average_hours=avg,
                        logged_nights=len(nights), nights=nights, summary=summary)


def build_dietary_constraints(user_id: str) -> DietaryConstraints:
    data = client().get(f"/api/v1/users/{user_id}/dietary-preferences")
    dislikes = [d for d in (data.get("food_dislikes") or []) if d]
    dislikes = [{"food": d} if isinstance(d, str) else d for d in dislikes]
    likes = [l for l in (data.get("food_likes") or []) if l]
    likes = [{"food": l} if isinstance(l, str) else l for l in likes]
    allergies = data.get("allergies") or []
    restrictions = data.get("dietary_restrictions") or []
    prefs = data.get("dietary_preferences") or ""
    favorites = data.get("favorite_foods") or ""

    parts = []
    if allergies:
        parts.append("过敏：" + "、".join(allergies))
    if restrictions:
        parts.append("禁忌：" + "、".join(restrictions))
    if dislikes:
        parts.append("不吃：" + "、".join(d.get("food", "") for d in dislikes if d.get("food")))
    if likes:
        parts.append("偏好：" + "、".join(l.get("food", "") for l in likes if l.get("food")))
    summary = "；".join(parts) if parts else "未设置饮食约束"

    return DietaryConstraints(
        user_id=user_id, dislikes=dislikes, likes=likes,
        allergies=list(allergies), restrictions=list(restrictions),
        preferences_text=prefs, favorite_foods=favorites, summary=summary,
    )


__all__ = [
    "AI_TIMEOUT", "client", "num",
    "build_daily_context", "build_weight_trend", "build_nutrition_history",
    "build_sleep_pattern", "build_dietary_constraints", "profile_brief",
    "weight_events", "nutrition_state", "sleep_state",
]
