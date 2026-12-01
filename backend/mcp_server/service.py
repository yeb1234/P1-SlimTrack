"""Business aggregation layer.

Each function answers ONE business question ("今天怎么样", "最近瘦了吗")
by composing several backend endpoints and adding derived insight (rates,
ratios, alerts) so the model does not have to compute from raw rows.

Aggregation happens here rather than in the backend on purpose: the MCP layer
is a read-mostly façade and multi-day queries are small (<= 30 requests to a
localhost service). If the range grows, add a range endpoint server-side.
"""

import os
from datetime import datetime, timedelta
from typing import Optional

from .client import AI_TIMEOUT, BackendClient
from .context import BUSINESS_TZ, days_ago, resolve_days
from .schemas import (
    DailyContext, DietaryConstraints, GoalProgress, NutritionDay, NutritionHistory,
    NutritionState, ProfileBrief, SleepNight, SleepPattern, SleepState, WeightPoint,
    WeightState, WeightTrend,
)

_client = BackendClient(
    # Host-side stdio MCP talks to the published API port (P1 demo = 12401);
    # inside the app container compose pins this to the internal 8001.
    os.getenv("SLIMTRACK_API_BASE", "http://127.0.0.1:12401")
)
_user_clients: dict[str, BackendClient] = {}


def client(user_id: Optional[str] = None) -> BackendClient:
    """Return the anonymous client or a tenant-scoped internal MCP client."""
    if not user_id:
        return _client
    if user_id not in _user_clients:
        _user_clients[user_id] = BackendClient(_client.base_url, user_id=user_id)
    return _user_clients[user_id]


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
    return client(user_id).get(f"/profile/{user_id}").get("profile", {}) or {}


def nutrition_state(user_id: str, date: str) -> NutritionState:
    data = client(user_id).get("/nutrition-summary", {"user_id": user_id, "date": date})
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
    data = client(user_id).get("/sleep-summary", {"user_id": user_id, "date": date})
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
    data = client(user_id).get(
        f"/api/v1/users/{user_id}/events",
        {"event_type": "weight_recorded", "limit": limit},
    )
    return data.get("events", []) or []


def events_of_type(user_id: str, event_type: str, days: int = 30) -> list[dict]:
    """Domain events within the window (glucose / training / hrv / medication)."""
    data = client(user_id).get(
        f"/api/v1/users/{user_id}/events",
        {"event_type": event_type, "limit": 500},
    )
    cutoff = days_ago(days)
    rows = []
    for ev in data.get("events", []) or []:
        stamp = (ev.get("event_time") or "")[:10]
        if stamp and stamp >= cutoff:
            rows.append(ev)
    return rows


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
    data = client(user_id).get(f"/api/v1/users/{user_id}/dietary-preferences")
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


# ---------- modern signals: glucose / protein / training / recovery ----------

def build_glucose_context(user_id: str, days: int) -> "GlucoseContext":
    from .schemas import GlucoseContext

    days = resolve_days(days, default=14)
    rows = events_of_type(user_id, "glucose_reading", days)
    if not rows:
        return GlucoseContext(user_id=user_id, days=days,
                              summary=f"最近 {days} 天没有血糖读数（未佩戴 CGM 或未同步）")

    by_context: dict[str, list[float]] = {}
    peak, peak_ctx = 0.0, ""
    for ev in rows:
        p = ev.get("payload") or {}
        value = num(p.get("mmol_l"))
        if value is None:
            continue
        ctx = p.get("context") or "unspecified"
        by_context.setdefault(ctx, []).append(value)
        if value > peak:
            peak, peak_ctx = value, ctx

    averages = {k: round(sum(v) / len(v), 2) for k, v in by_context.items()}
    total_readings = sum(len(v) for v in by_context.values())
    overall = (round(sum(averages[k] * len(v) for k, v in by_context.items()) / total_readings, 2)
               if total_readings else None)

    flags: list[str] = []
    lunch = averages.get("post_lunch")
    if lunch and lunch >= 8.5:
        flags.append(f"午餐后 1h 均值 {lunch} mmol/L，超过 8.5 的目标上限")
    if overall and overall >= 7.0:
        flags.append(f"整体均值 {overall} mmol/L 偏高")
    if peak >= 10.0:
        flags.append(f"峰值 {peak} mmol/L 出现在 {peak_ctx}，已进入较高区间")

    label = {"post_breakfast": "早餐后", "post_lunch": "午餐后",
             "post_dinner": "晚餐后"}.get(peak_ctx, peak_ctx)
    summary = (
        f"最近 {days} 天 {len(rows)} 次读数，均值 {overall} mmol/L；"
        f"峰值 {peak}（{label}）"
        + ("；" + "；".join(flags) if flags else "")
    )
    return GlucoseContext(
        user_id=user_id, days=days, reading_count=len(rows),
        average_mmol=overall, peak_mmol=peak, peak_context=peak_ctx,
        by_context=averages, flags=flags, summary=summary,
    )


def build_protein_distribution(user_id: str, date: str) -> "ProteinDistribution":
    from .schemas import ProteinDistribution

    raw = client(user_id).get("/nutrition-summary", {"user_id": user_id, "date": date})
    entries = raw.get("entries", []) or []
    by_meal: dict[str, float] = {}
    for entry in entries:
        meal = entry.get("meal_type") or "other"
        grams = sum(num(f.get("protein")) or 0 for f in (entry.get("foods") or []))
        by_meal[meal] = round(by_meal.get(meal, 0) + grams, 1)

    total = round(sum(by_meal.values()), 1)
    profile = profile_brief(user_id)
    weight = num(profile.get("weight"))
    # 1.6 g/kg is the practical floor for recomp / aggressive deficit
    target = round(weight * 1.6, 0) if weight else None

    largest = max(by_meal, key=by_meal.get) if by_meal else ""
    share = round(by_meal[largest] / total, 2) if largest and total else None

    flags: list[str] = []
    if target and total < target * 0.8:
        flags.append(f"蛋白质 {total}g，仅达目标 {target:.0f}g 的 {total / target:.0%}")
    if share and share >= 0.5 and len(by_meal) > 1:
        flags.append(f"{largest} 一餐占了全天蛋白的 {share:.0%}，分配不均")

    summary = (f"{date} 蛋白质合计 {total}g"
               + (f" / 目标 {target:.0f}g" if target else "")
               + ("；" + "；".join(flags) if flags else "，分配合理"))
    return ProteinDistribution(
        user_id=user_id, date=date, total_g=total, target_g=target,
        by_meal=by_meal, largest_meal=largest, largest_share=share,
        flags=flags, summary=summary,
    )


def build_food_lookup(query: str) -> "FoodLookup":
    """Reference numbers instead of a guess."""
    from backend.domain.food import lookup as food_lookup

    from .schemas import FoodLookup

    results = food_lookup(query, limit=3)
    if not results:
        return FoodLookup(
            query=query,
            summary=(f"食物库里没有「{query}」。可以换一个更常见的说法，"
                     f"或者告诉我重量和大致成分，我按估算记录"),
        )

    top = results[0]
    per = top["per_100g"]
    text = f"{top['name']}：每 100g {per['kcal']}kcal、蛋白 {per['protein_g']}g"
    if top["portions"]:
        portion = top["portions"][0]
        text += f"；{portion['label']}（{portion['grams']}g）约 {portion['kcal']}kcal"
    return FoodLookup(query=query, matched=results, summary=text)


def build_exercise_estimate(user_id: str, kind: str, minutes: int) -> "ExerciseEstimate":
    from backend.domain.exercise import estimate as exercise_estimate
    from backend.domain.food import equivalents

    from .schemas import ExerciseEstimate

    weight = num(profile_brief(user_id).get("weight"))
    est = exercise_estimate(kind, minutes, weight or 0)
    equivalents_list = equivalents(est["kcal"], exclude="鸡胸肉")

    weight_note = (f"按 {est['weight_kg']:.0f}kg 估算" if not est["assumed_weight"]
                   else "未设置体重，按 65kg 估算")
    summary = (f"{est['label']} {est['minutes']} 分钟 ≈ {est['kcal']}kcal"
               f"（MET {est['met']}，{weight_note}）")
    return ExerciseEstimate(
        kind=est["kind"], label=est["label"], minutes=est["minutes"],
        weight_kg=est["weight_kg"], met=est["met"], kcal=est["kcal"],
        assumed_weight=est["assumed_weight"], equivalents=equivalents_list,
        summary=summary,
    )


def project_goal(user_id: str, days: int = 30) -> "GoalProjection":
    """Extrapolate the current rate to the goal date — or explain why it can't."""
    from .schemas import GoalProjection

    trend = build_weight_trend(user_id, days)
    goal = num(profile_brief(user_id).get("goal_weight"))
    latest = trend.latest_kg
    rate = trend.weekly_rate_kg

    if latest is None or goal is None:
        return GoalProjection(user_id=user_id, verdict="数据不足",
                              summary="缺少体重记录或目标体重，无法预测")
    remaining = round(latest - goal, 1)
    base = dict(user_id=user_id, current_kg=latest, goal_kg=goal,
                remaining_kg=remaining, weekly_rate_kg=rate)

    if abs(remaining) <= 0.3:
        return GoalProjection(**base, verdict="已达成", weeks_needed=0,
                              summary=f"当前 {latest}kg，目标 {goal}kg，已经达成")

    if rate is None or abs(rate) < 0.05:
        return GoalProjection(**base, verdict="无趋势",
                              advice="最近体重没有明显方向，先稳定记录 2 周再谈预测",
                              summary=f"距目标还差 {remaining}kg，但最近没有可用的变化速率")

    if (remaining > 0 and rate >= 0) or (remaining < 0 and rate <= 0):
        return GoalProjection(
            **base, verdict="方向相反",
            advice="当前趋势背离目标，先调整饮食或训练，再重新评估",
            summary=f"距目标 {remaining}kg，但最近每周 {rate:+.2f}kg，方向与目标相反",
        )

    weeks = round(abs(remaining / rate), 1)
    eta = (datetime.now(BUSINESS_TZ).date() + timedelta(days=round(weeks * 7))).isoformat()
    advice = ""
    if rate <= -0.8:
        advice = "按这个速度偏快，建议压到每周 0.5–0.8kg，减少肌肉流失"
    elif rate >= 0.8:
        advice = "增重速度偏快，注意脂肪占比"
    return GoalProjection(
        **base, weeks_needed=weeks, eta_date=eta, verdict="可预测", advice=advice,
        summary=(f"当前 {latest}kg → 目标 {goal}kg，还差 {remaining}kg；"
                 f"按每周 {rate:+.2f}kg 推算约 {weeks} 周，预计 {eta}"),
    )


def build_outdoor_conditions(user_id: str, city: str = "", date: str = "") -> "OutdoorConditions":
    """Weather is an input to training advice, not a separate topic."""
    from .schemas import OutdoorConditions

    params: dict = {"user_id": user_id}
    if city:
        params["city"] = city
    if date:
        params["date"] = date
    data = client(user_id).get("/api/v1/weather", params)
    return OutdoorConditions(
        city=data.get("city", ""),
        date=data.get("date", ""),
        temperature_c=num(data.get("temperature_c")) or 0,
        feels_like_c=num(data.get("feels_like_c")) or 0,
        humidity=int(num(data.get("humidity")) or 0),
        precipitation_mm=num(data.get("precipitation_mm")) or 0,
        wind_kph=num(data.get("wind_kph")) or 0,
        aqi=int(num(data.get("aqi"))) if data.get("aqi") is not None else None,
        uv_index=num(data.get("uv_index")),
        suitability=data.get("suitability", ""),
        best_window=data.get("best_window", ""),
        reasons=data.get("reasons") or [],
        source=data.get("source", ""),
        summary=data.get("summary", ""),
    )


def build_training_load(user_id: str, days: int) -> "TrainingLoad":
    from .schemas import TrainingLoad

    days = resolve_days(days, default=14)
    rows = events_of_type(user_id, "training_session", days)
    total_min = 0
    total_volume = 0.0
    by_kind: dict[str, int] = {}
    for ev in rows:
        p = ev.get("payload") or {}
        total_min += int(num(p.get("duration_min")) or 0)
        total_volume += num(p.get("volume_kg")) or 0
        kind = p.get("kind") or "other"
        by_kind[kind] = by_kind.get(kind, 0) + 1

    per_week = round(len(rows) / (days / 7), 1) if days else 0
    kinds = "、".join(f"{k} {v} 次" for k, v in by_kind.items()) or "无"
    summary = (f"最近 {days} 天训练 {len(rows)} 次（约每周 {per_week} 次），"
               f"共 {total_min} 分钟，累计容量 {total_volume:.0f}kg；{kinds}")
    return TrainingLoad(
        user_id=user_id, days=days, sessions=len(rows),
        total_minutes=total_min, total_volume_kg=round(total_volume),
        sessions_per_week=per_week, by_kind=by_kind, summary=summary,
    )


def build_recovery_status(user_id: str, days: int) -> "RecoveryStatus":
    from .schemas import RecoveryStatus

    days = resolve_days(days, default=14)
    sleep = build_sleep_pattern(user_id, days)

    hrv_values, hr_values = [], []
    for ev in events_of_type(user_id, "hrv_reading", days):
        p = ev.get("payload") or {}
        hrv = num(p.get("rmssd_ms"))
        if hrv is not None:
            hrv_values.append(hrv)
        hr = num(p.get("resting_hr"))
        if hr is not None:
            hr_values.append(hr)

    avg_hrv = round(sum(hrv_values) / len(hrv_values), 1) if hrv_values else None
    avg_hr = round(sum(hr_values) / len(hr_values), 1) if hr_values else None
    short_nights = sum(1 for n in sleep.nights if n.hours < 6.5)

    flags: list[str] = []
    if sleep.logged_nights and sleep.average_hours < 6.5:
        flags.append(f"平均睡眠 {sleep.average_hours}h，低于 6.5h")
    if short_nights:
        flags.append(f"{short_nights}/{sleep.logged_nights} 晚不足 6.5h")
    if avg_hrv is not None and avg_hrv < 35:
        flags.append(f"HRV 均值 {avg_hrv}ms 偏低，恢复不足")

    summary = (f"最近 {days} 天平均睡眠 {sleep.average_hours}h"
               + (f"，HRV {avg_hrv}ms" if avg_hrv is not None else "")
               + (f"，静息心率 {avg_hr} bpm" if avg_hr is not None else "")
               + ("；" + "；".join(flags) if flags else "，恢复状态正常"))
    return RecoveryStatus(
        user_id=user_id, days=days, average_sleep_hours=sleep.average_hours,
        average_hrv_ms=avg_hrv, average_resting_hr=avg_hr,
        short_sleep_nights=short_nights, flags=flags, summary=summary,
    )


def build_medication_context(user_id: str) -> "MedicationContext":
    from .schemas import MedicationContext

    rows = events_of_type(user_id, "medication_taken", 400)
    by_drug: dict[str, dict] = {}
    for ev in sorted(rows, key=lambda e: e.get("event_time") or ""):
        p = ev.get("payload") or {}
        drug = p.get("drug") or "unknown"
        item = by_drug.setdefault(drug, {"drug": drug, "doses": 0, "last_taken": "",
                                         "dose_mg": p.get("dose_mg"),
                                         "latest_week": p.get("week")})
        item["doses"] += 1
        item["last_taken"] = (ev.get("event_time") or "")[:10]
        item["dose_mg"] = p.get("dose_mg") or item.get("dose_mg")
        item["latest_week"] = p.get("week") or item.get("latest_week")

    meds = list(by_drug.values())
    last = max((m["last_taken"] for m in meds), default="")
    if meds:
        parts = [f"{m['drug']} {m['doses']} 次" for m in meds]
        summary = f"用药记录：{'；'.join(parts)}，最近一次 {last}"
    else:
        summary = "没有用药记录"
    return MedicationContext(user_id=user_id, medications=meds, last_taken=last, summary=summary)


def compare_periods(user_id: str, current_days: int, previous_days: int) -> "PeriodComparison":
    """Two adjacent windows, same metric set — the backbone of "why did it change"."""
    from .schemas import PeriodComparison

    cur_n = resolve_days(current_days, default=7, maximum=60)
    prev_n = resolve_days(previous_days, default=7, maximum=60)

    # Fetch training once and bucket by day; querying inside the per-day loop
    # turned this into 30+ round trips.
    train_by_day: dict[str, int] = {}
    for ev in events_of_type(user_id, "training_session", cur_n + prev_n + 1):
        day = (ev.get("event_time") or "")[:10]
        if day:
            train_by_day[day] = train_by_day.get(day, 0) + 1

    def window(offset_from: int, offset_to: int) -> dict:
        # offset 0 = today; window covers [offset_to, offset_from)
        kcal, protein, sleep_h, sessions = [], [], [], 0
        for i in range(offset_from, offset_to):
            d = days_ago(i)
            nut = nutrition_state(user_id, d)
            if nut.kcal > 0:
                kcal.append(nut.kcal)
                protein.append(nut.protein_g)
            sl = sleep_state(user_id, d)
            if sl.entry_count:
                sleep_h.append(sl.hours)
            sessions += train_by_day.get(d, 0)
        return {
            "avg_kcal": round(sum(kcal) / len(kcal), 0) if kcal else 0,
            "avg_protein_g": round(sum(protein) / len(protein), 1) if protein else 0,
            "avg_sleep_h": round(sum(sleep_h) / len(sleep_h), 2) if sleep_h else 0,
            "training_sessions": sessions,
            "logged_days": len(kcal),
        }

    cur = window(0, cur_n)
    prev = window(cur_n, cur_n + prev_n)
    deltas = {k: round((cur[k] or 0) - (prev[k] or 0), 2) for k in cur}

    summary = (
        f"最近 {cur_n} 天 vs 前 {prev_n} 天："
        f"摄入 {cur['avg_kcal']:.0f}（{deltas['avg_kcal']:+.0f}）kcal，"
        f"蛋白 {cur['avg_protein_g']:.0f}（{deltas['avg_protein_g']:+.0f}）g，"
        f"睡眠 {cur['avg_sleep_h']:.1f}（{deltas['avg_sleep_h']:+.1f}）h，"
        f"训练 {cur['training_sessions']}（{deltas['training_sessions']:+.0f}）次"
    )
    return PeriodComparison(
        user_id=user_id, current_days=cur_n, previous_days=prev_n,
        metrics={"current": cur, "previous": prev}, deltas=deltas, summary=summary,
    )


def diagnose_plateau(user_id: str, days: int = 30) -> "PlateauDiagnosis":
    """Rule-based multi-factor attribution for a stalled weight.

    The point is to give the model *ranked, evidenced* candidates rather than
    letting it guess "你可能是平台期，再坚持一下".
    """
    from .schemas import PlateauDiagnosis

    days = resolve_days(days, default=30, maximum=90)
    trend = build_weight_trend(user_id, days)
    change = trend.change_kg

    if trend.latest_kg is None or len(trend.points) < 3:
        return PlateauDiagnosis(user_id=user_id, verdict="记录不足",
                                summary=f"最近 {days} 天只有 {len(trend.points)} 次体重记录，无法判断")

    # Use the ACTUAL span between the first and last record, not the requested
    # window: with 14 days of data in a 30-day window, dividing by 30/7 made a
    # 1.25kg/week loss look like 0.58kg/week and the "losing too fast" branch
    # never fired.
    span_days = 1
    if len(trend.points) >= 2:
        span_days = max(1, (datetime.fromisoformat(trend.points[-1].date)
                            - datetime.fromisoformat(trend.points[0].date)).days)
    weekly = (change / (span_days / 7)) if change is not None else 0

    # Losing more than 1kg/week is not a plateau — it is a safety problem, and
    # it's the exact pattern behind GLP-1 muscle loss. Catch it explicitly.
    if weekly <= -1.0:
        protein = build_protein_distribution(user_id, days_ago(0))
        training = build_training_load(user_id, min(days, 14))
        actions = []
        if protein.target_g and protein.total_g < protein.target_g * 0.8:
            actions.append(f"蛋白质提到 {protein.target_g:.0f}g（现在 {protein.total_g:.0f}g），每餐都要有")
        if training.sessions == 0:
            actions.append("每周至少 2 次力量训练，减重期保住肌肉比掉秤速度更重要")
        actions.append("把速度压到每周 0.5-0.8kg，掉太快会同时丢肌肉和头发")
        return PlateauDiagnosis(
            user_id=user_id, verdict="下降过快", weight_change_30d_kg=change,
            causes=[{"factor": "减重速度超标",
                     "weight": 0.5,
                     "evidence": f"折合每周 {weekly:+.2f}kg，超过安全的 0.8kg/周"}],
            actions=actions,
            summary=(f"最近 {days} 天体重变化 {change:+.1f}kg（每周 {weekly:+.2f}kg），"
                     f"下降过快，肌肉与营养流失风险高"),
        )

    if change is not None and abs(change) >= 1.0:
        return PlateauDiagnosis(
            user_id=user_id, verdict="未停滞", weight_change_30d_kg=change,
            summary=f"最近 {days} 天体重变化 {change:+.1f}kg，仍在变化中，暂不构成平台期",
        )

    profile = profile_brief(user_id)
    tdee = num(profile.get("tdee"))
    intake_target = num(profile.get("daily_intake"))
    nutrition = build_nutrition_history(user_id, min(days, 14))
    recovery = build_recovery_status(user_id, min(days, 14))
    training = build_training_load(user_id, min(days, 14))
    protein = build_protein_distribution(user_id, days_ago(0))

    causes: list[dict] = []

    # 1) 摄入是否真的低（很多人"觉得吃得少"）
    if nutrition.average_kcal and tdee:
        ratio = nutrition.average_kcal / tdee
        if ratio >= 0.92:
            causes.append({
                "factor": "热量缺口不存在",
                "weight": 0.45,
                "evidence": f"日均摄入 {nutrition.average_kcal:.0f}kcal，TDEE {tdee:.0f}kcal，"
                            f"缺口仅 {(1 - ratio) * 100:.0f}%",
            })

    # 2) 睡眠
    if recovery.average_sleep_hours and recovery.average_sleep_hours < 6.5:
        causes.append({
            "factor": "睡眠不足",
            "weight": 0.30,
            "evidence": f"平均 {recovery.average_sleep_hours}h，{recovery.short_sleep_nights} 晚不足 6.5h",
        })

    # 3) 无抗阻训练（代谢适应 / 肌肉流失）
    if training.sessions == 0:
        causes.append({
            "factor": "缺少抗阻训练",
            "weight": 0.12,
            "evidence": "最近窗口内没有力量训练记录，减重容易同时掉肌肉",
        })

    # 4) 蛋白质不足
    if protein.target_g and protein.total_g < protein.target_g * 0.8:
        causes.append({
            "factor": "蛋白质不足",
            "weight": 0.13,
            "evidence": protein.flags[0] if protein.flags else f"{protein.total_g}g / {protein.target_g:.0f}g",
        })

    causes.sort(key=lambda c: c["weight"], reverse=True)

    actions = []
    if any(c["factor"] == "热量缺口不存在" for c in causes):
        actions.append(f"把日均摄入压到 {int((tdee or 0) * 0.8)}kcal 左右，先记录 3 天不带评价地吃")
    if any(c["factor"] == "睡眠不足" for c in causes):
        actions.append("本周先把睡眠稳定到 7h：固定起床时间，睡前 1 小时离屏")
    if any(c["factor"] == "缺少抗阻训练" for c in causes):
        actions.append("每周 2 次全身力量训练，每次 40 分钟，保住肌肉")
    if any(c["factor"] == "蛋白质不足" for c in causes):
        actions.append(f"蛋白质提到 {protein.target_g:.0f}g，按每餐均分")
    if not actions:
        actions.append("数据看不出明显原因，建议连续记录体重与饮食 7 天后再判断")

    verdict = "真平台期" if causes else "数据不足以下结论"
    summary = (
        f"最近 {days} 天体重变化 {change:+.1f}kg，判定：{verdict}。"
        + ("主要因素：" + "；".join(f"{c['factor']}（{c['evidence']}）" for c in causes[:3])
           if causes else "各项指标未见明显异常")
    )
    return PlateauDiagnosis(
        user_id=user_id, verdict=verdict, weight_change_30d_kg=change,
        causes=causes[:3], actions=actions, summary=summary,
    )


__all__ = [
    "AI_TIMEOUT", "client", "num",
    "build_daily_context", "build_weight_trend", "build_nutrition_history",
    "build_sleep_pattern", "build_dietary_constraints", "profile_brief",
    "weight_events", "nutrition_state", "sleep_state", "events_of_type",
    "build_glucose_context", "build_protein_distribution", "build_training_load",
    "build_recovery_status", "build_medication_context",
    "compare_periods", "diagnose_plateau", "build_outdoor_conditions",
    "build_food_lookup", "build_exercise_estimate", "project_goal",
]
