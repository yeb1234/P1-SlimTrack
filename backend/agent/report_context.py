"""Assemble the fact base for an AI report, server-side.

Why this exists: `/ai-health-report` used to rely on whatever `user_context`
the client sent. In practice clients sent a thin snapshot (or nothing), so the
report had no numbers to cite and defaulted to generic advice. This module
reads the real store in-process and produces a compact, factual brief that
includes the signals a 2026 user actually cares about — protein distribution,
training load, glucose response, medication — not just calories and weight.
"""

from datetime import datetime, timedelta, timezone

from backend.db.data_store import read_events
from backend.db.storage import get_storage
from backend.db.profiles import get_profile

BUSINESS_TZ = timezone(timedelta(hours=8))


def _today() -> str:
    return datetime.now(BUSINESS_TZ).date().isoformat()


def _days_ago(n: int) -> str:
    return (datetime.now(BUSINESS_TZ).date() - timedelta(days=n)).isoformat()


def num(value) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).replace(",", "").replace("kcal", "").strip())
    except (TypeError, ValueError):
        return None


def _meal_totals(entries: list[dict]) -> tuple[float, float, dict]:
    kcal = protein = 0.0
    by_meal: dict[str, float] = {}
    for entry in entries:
        meal = entry.get("meal_type") or "other"
        for food in entry.get("foods") or []:
            k = num(food.get("kcal")) or 0
            p = num(food.get("protein")) or 0
            kcal += k
            protein += p
            by_meal[meal] = round(by_meal.get(meal, 0) + p, 1)
    return round(kcal), round(protein, 1), by_meal


def build_report_context(user_id: str, days: int = 14) -> str:
    """Return a compact factual brief (Chinese) for the report prompt."""
    storage = get_storage()
    profile = get_profile(user_id)
    dates = [_days_ago(i) for i in range(days - 1, -1, -1)]

    lines: list[str] = []

    # ---- profile ----
    weight_now = num(profile.get("weight"))
    height = num(profile.get("height"))
    goal = num(profile.get("goal_weight"))
    tdee = num(profile.get("tdee"))
    target_intake = num(profile.get("daily_intake"))
    bmi = num(profile.get("bmi"))
    if weight_now and height and not bmi:
        bmi = round(weight_now / (height / 100) ** 2, 1)
    lines.append(
        f"[画像] {profile.get('gender') or '-'} {profile.get('age') or '-'}岁 "
        f"{height or '-'}cm {weight_now or '-'}kg 目标{goal or '-'}kg BMI{bmi or '-'} "
        f"活动{profile.get('activity_level') or '-'} TDEE{tdee or '-'} 目标摄入{target_intake or '-'}"
    )

    # ---- weight trend ----
    weight_points: dict[str, float] = {}
    domain: dict[str, list] = {}
    for ev in read_events(user_id):
        etype = ev.get("event_type")
        payload = ev.get("payload") or {}
        stamp = (payload.get("date") or ev.get("event_time") or "")[:10]
        if etype == "weight_recorded":
            kg = num(payload.get("value_kg"))
            if kg and stamp:
                weight_points[stamp] = kg
        elif etype in ("glucose_reading", "training_session", "hrv_reading", "medication_taken"):
            domain.setdefault(etype, []).append((stamp, payload))

    ordered = sorted(weight_points.items())
    if len(ordered) >= 2:
        (d0, w0), (d1, w1) = ordered[0], ordered[-1]
        span = max(1, (datetime.fromisoformat(d1) - datetime.fromisoformat(d0)).days)
        weekly = (w1 - w0) / span * 7
        lines.append(
            f"[体重] {len(ordered)}次记录 {d0} {w0}kg → {d1} {w1}kg，"
            f"变化{w1 - w0:+.1f}kg，折合每周{weekly:+.2f}kg"
        )
    else:
        lines.append(f"[体重] 只有 {len(ordered)} 次记录，无法判断趋势")

    # ---- nutrition ----
    total_kcal = total_protein = 0.0
    logged_days = 0
    protein_by_meal: dict[str, float] = {}
    for d in dates:
        entries = storage.nutrition.list_by_date(user_id, d)
        if not entries:
            continue
        k, p, by_meal = _meal_totals(entries)
        if k <= 0:
            continue
        logged_days += 1
        total_kcal += k
        total_protein += p
        for meal, gram in by_meal.items():
            protein_by_meal[meal] = round(protein_by_meal.get(meal, 0) + gram / days, 1)

    protein_target = round(weight_now * 1.6) if weight_now else None
    if logged_days:
        avg_kcal = round(total_kcal / logged_days)
        avg_protein = round(total_protein / logged_days, 1)
        ratio = f"，达成目标 {avg_kcal / target_intake:.0%}" if target_intake else ""
        p_ratio = f"（目标 {protein_target}g，达成 {avg_protein / protein_target:.0%}）" if protein_target else ""
        lines.append(
            f"[饮食] {logged_days}/{days}天有记录，日均{avg_kcal}kcal{ratio}，"
            f"蛋白质{avg_protein}g{p_ratio}"
        )
        if protein_by_meal:
            dist = "、".join(f"{k}{v}g" for k, v in sorted(protein_by_meal.items()))
            lines.append(f"[蛋白分配] {dist}")
    else:
        lines.append(f"[饮食] 最近 {days} 天没有记录")

    # ---- sleep ----
    hours: list[float] = []
    for d in dates:
        summary = storage.sleep.list_by_date(user_id, d)
        if summary:
            h = num(summary[-1].get("sleep_hours"))
            if h:
                hours.append(h)
    if hours:
        short = sum(1 for h in hours if h < 6.5)
        lines.append(
            f"[睡眠] {len(hours)}晚记录，平均{sum(hours) / len(hours):.1f}h"
            + (f"，{short}晚不足6.5h" if short else "")
        )
    else:
        lines.append("[睡眠] 无记录")

    # ---- training ----
    sessions = [(d, p) for d, p in domain.get("training_session", []) if d >= dates[0]]
    if sessions:
        minutes = sum(int(num(p.get("duration_min")) or 0) for _, p in sessions)
        kinds = {}
        for _, p in sessions:
            kinds[p.get("kind") or "other"] = kinds.get(p.get("kind") or "other", 0) + 1
        lines.append(
            f"[训练] {len(sessions)}次，共{minutes}分钟，"
            + "、".join(f"{k}{v}次" for k, v in kinds.items())
        )
    else:
        lines.append("[训练] 无记录")

    # ---- glucose ----
    glucose = [(d, p) for d, p in domain.get("glucose_reading", []) if d >= dates[0]]
    if glucose:
        by_ctx: dict[str, list[float]] = {}
        for _, p in glucose:
            v = num(p.get("mmol_l"))
            if v is not None:
                by_ctx.setdefault(p.get("context") or "unspecified", []).append(v)
        avgs = {k: round(sum(v) / len(v), 1) for k, v in by_ctx.items()}
        peak = max((num(p.get("mmol_l")) or 0) for _, p in glucose)
        lines.append(
            f"[血糖] {len(glucose)}次读数，峰值{peak}mmol/L，分餐均值"
            + "、".join(f"{k}{v}" for k, v in avgs.items())
        )
    else:
        lines.append("[血糖] 无读数")

    # ---- hrv ----
    hrv = [num(p.get("rmssd_ms")) for day, p in domain.get("hrv_reading", [])
           if day >= dates[0] and num(p.get("rmssd_ms"))]
    if hrv:
        lines.append(f"[HRV] {len(hrv)}次，平均{sum(hrv) / len(hrv):.0f}ms")

    # ---- medication ----
    meds = [(d, p) for d, p in domain.get("medication_taken", []) if d]
    if meds:
        meds.sort(key=lambda x: x[0])
        last_day, last_payload = meds[-1]
        lines.append(
            f"[用药] {last_payload.get('drug') or '未知'} "
            f"{last_payload.get('dose_mg') or '-'}mg，最近{last_day}，共{len(meds)}次记录"
        )

    # ---- weather (an input to the training part of the report) ----
    try:
        from backend.domain.weather import get_outdoor_conditions
        w = get_outdoor_conditions((profile.get("city") or "").strip(), _today())
        line = (f"[天气] {w['city']} {w['temperature_c']:.0f}°C"
                f"（体感 {w['feels_like_c']:.0f}°C），{w['suitability']}，最佳时段 {w['best_window']}")
        if w["source"] == "simulated":
            line += "（演示数据，未接实时天气）"
        lines.append(line)
    except Exception:
        pass

    # ---- data quality ----
    weight_days = len([d for d in dates if d in weight_points])
    lines.append(
        f"[数据质量] 体重{weight_days}/{days}天，饮食{logged_days}/{days}天，"
        f"睡眠{len(hours)}/{days}天" + ("，训练与代谢数据缺失" if not sessions else "")
    )

    return "\n".join(lines)
