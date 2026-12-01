"""面向可复用 SlimTrack 产品 API 的结构化数据存储。

与具体存储解耦，并带缓存。公开函数保持原有签名；持久化统一走 storage
工厂。
"""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from backend.core import cache
from backend.core.config import CACHE_SNAPSHOT_TTL
from backend.db.storage import get_storage
from backend.db.profiles import get_profile, save_profile


PROFILE_INFO_KEYS = ["name", "gender", "age", "height"]
BODY_STATE_KEYS = [
    "weight", "goal_weight", "bmi", "activity_level", "tdee",
    "daily_intake", "weekly_loss_target",
]
HABIT_KEYS = [
    "exercise_preferences", "product_preferences", "dietary_preferences",
    "favorite_foods", "caution_notes", "water_goal_ml", "weighing_habit",
    "sleep_habit", "meal_pattern",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_events(user_id: str) -> list[dict]:
    return cache.get_or_set(
        cache.events_key(user_id),
        lambda: get_storage().events.read(user_id),
    )


def write_events(user_id: str, events: list[dict]) -> None:
    get_storage().events.replace(user_id, events)
    cache.delete(cache.events_key(user_id))
    cache.delete(cache.snapshot_key(user_id))


def build_user_snapshot(user_id: str) -> dict:
    """开销较大的聚合，用较短 TTL 缓存。"""
    return cache.get_or_set(
        cache.snapshot_key(user_id),
        lambda: _build_snapshot(user_id),
        ttl=CACHE_SNAPSHOT_TTL,
    )


def _build_snapshot(user_id: str) -> dict:
    profile = get_profile(user_id)
    events = read_events(user_id)
    return {
        "user_id": user_id,
        "profile": {
            "name": profile.get("name"), "gender": profile.get("gender"),
            "age": profile.get("age"), "height_cm": profile.get("height"),
        },
        "body_state": {
            "current_weight_kg": profile.get("weight"),
            "goal_weight_kg": profile.get("goal_weight"),
            "bmi": profile.get("bmi"),
            "activity_level": profile.get("activity_level"),
            "tdee_kcal": profile.get("tdee"),
            "daily_intake_kcal": profile.get("daily_intake"),
            "weekly_loss_target_kg": profile.get("weekly_loss_target"),
        },
        "habits": {
            "exercise_preferences": profile.get("exercise_preferences", []),
            "product_preferences": profile.get("product_preferences", []),
            "dietary_preferences": profile.get("dietary_preferences", ""),
            "favorite_foods": profile.get("favorite_foods", ""),
            "caution_notes": profile.get("caution_notes", ""),
            "water_goal_ml": profile.get("water_goal_ml", 2000),
            "weighing_habit": profile.get("weighing_habit", ""),
            "sleep_habit": profile.get("sleep_habit", ""),
            "meal_pattern": profile.get("meal_pattern", ""),
        },
        "event_summary": summarize_events(events),
        "updated_at": profile.get("updated_at") or profile.get("created_at"),
    }


def build_user_data(user_id: str, days: int = 30) -> dict:
    """返回当前租户的面板式历史数据。

    档案快照只带身体状态/习惯；UI 还需要体重、饮食、饮水和睡眠序列。把这些
    数据放在同一道 token 校验后面，跨设备登录和租户隔离才是真的，而不是
    浏览器本地的假象。
    """
    # 浏览器要重新渲染录入表单，需要完整档案；
    # 对话历史另行获取，塞进来只会让响应变胖。
    profile = {k: v for k, v in get_profile(user_id).items() if k != "conversation_history"}
    events = read_events(user_id)

    # 体重：每个日期取最新事件（重新称重应替换，不是追加）。
    weights: dict[str, float] = {}
    for event in events:
        event_type = event.get("event_type")
        payload = event.get("payload") or {}
        if event_type == "weight_deleted":
            stamp = str(payload.get("date") or event.get("event_time") or "")[:10]
            if stamp:
                weights.pop(stamp, None)
            continue
        if event_type == "weight_log_cleared":
            weights.clear()
            continue
        if event_type != "weight_recorded":
            continue
        value = payload.get("value_kg")
        if value is None:
            continue
        stamp = str(event.get("event_time") or event.get("created_at") or "")[:10]
        if not stamp:
            continue
        try:
            weights[stamp] = float(value)
        except (TypeError, ValueError):
            continue
    weight_log = [{"date": d, "w": weights[d]} for d in sorted(weights)]

    end = datetime.now(timezone(timedelta(hours=8))).date()
    start = end - timedelta(days=max(1, days) - 1)
    storage = get_storage()
    nutrition_rows = storage.nutrition.list_range(user_id, start.isoformat(), end.isoformat())
    sleep_rows = storage.sleep.list_range(user_id, start.isoformat(), end.isoformat())

    diet_log: dict[str, list[dict]] = {}
    water_log: dict[str, int] = {}
    # legacy/v2 写入路径是只追加的。UI 每个日期只编辑一个餐次桶，
    # 重放每一行会在刷新后复制早餐或重复计水。
    # 所以按 (date, meal_type) 保留最新行，饮水按日期保留最新读数。
    latest_meal: dict[tuple[str, str], dict] = {}
    for row in nutrition_rows:
        date = row.get("date")
        if not date:
            continue
        water_ml = int(row.get("water_ml") or 0)
        if water_ml:
            water_log[date] = water_ml
        meal_type = row.get("meal_type")
        if meal_type and meal_type != "water" and (row.get("foods") or []):
            latest_meal[(date, meal_type)] = row

    for (date, meal_type), row in latest_meal.items():
        diet_log.setdefault(date, []).append({
            "mealType": meal_type,
            "foods": row.get("foods") or [],
            "time": row.get("time") or f"{date}T12:00:00+08:00",
        })

    sleep_log: dict[str, dict] = {}
    for row in sleep_rows:
        date = row.get("date")
        if not date:
            continue
        sleep_log[date] = {
            "hours": row.get("sleep_hours") or 0,
            "quality": row.get("quality") or "",
            "bed_time": row.get("bed_time") or "",
            "wake_time": row.get("wake_time") or "",
        }

    return {
        "profile": profile,
        "weightLog": weight_log,
        "dietLog": diet_log,
        "waterLog": water_log,
        "sleepLog": sleep_log,
        "demoId": profile.get("demo_scenario") or "",
    }


def summarize_events(events: list[dict]) -> dict:
    by_type: dict[str, int] = {}
    latest_by_type: dict[str, dict] = {}
    for event in events:
        event_type = event.get("event_type", "unknown")
        by_type[event_type] = by_type.get(event_type, 0) + 1
        latest_by_type[event_type] = event
    return {"total": len(events), "by_type": by_type, "latest_by_type": latest_by_type}


def update_profile_section(user_id: str, section: str, data: dict) -> dict:
    if section == "profile":
        mapping = {"height_cm": "height"}
        allowed = PROFILE_INFO_KEYS
    elif section == "body_state":
        mapping = {
            "current_weight_kg": "weight", "goal_weight_kg": "goal_weight",
            "tdee_kcal": "tdee", "daily_intake_kcal": "daily_intake",
            "weekly_loss_target_kg": "weekly_loss_target",
        }
        allowed = BODY_STATE_KEYS
    elif section == "habits":
        mapping = {}
        allowed = HABIT_KEYS
    else:
        raise ValueError(f"Unsupported profile section: {section}")
    patch = {}
    for key, value in data.items():
        target_key = mapping.get(key, key)
        if target_key in allowed:
            patch[target_key] = value
    if not patch:
        return get_profile(user_id)
    return save_profile(user_id, patch)      # 原子合并，不是整体覆盖


def _build_stored_event(user_id: str, event: dict) -> dict:
    return {
        "event_id": event.get("event_id") or str(uuid4()),
        "user_id": user_id,
        "event_type": event["event_type"],
        "event_time": event.get("event_time") or now_iso(),
        "source": event.get("source", "api"),
        "payload": event.get("payload", {}),
        "confidence": event.get("confidence"),
        "warnings": event.get("warnings", []),
        "created_at": now_iso(),
    }


def append_event(user_id: str, event: dict) -> dict:
    # 每租户上限：一个失控客户端不能把共享表无限撑大。
    # 写入前检查，拒绝得干净。
    from backend.core.quotas import ensure_event_quota, note_event_written
    ensure_event_quota(user_id)

    stored = _build_stored_event(user_id, event)
    get_storage().events.append(user_id, stored)
    note_event_written(user_id)
    cache.delete(cache.events_key(user_id))
    apply_event_to_profile(user_id, stored)
    cache.delete(cache.snapshot_key(user_id))
    return stored


def append_events_batch(user_id: str, raw_events: list[dict]) -> list[dict]:
    """批量插入：一次数据库往返、一次缓存失效、一次档案合并。

    逐事件路径对*每一行*都要 INSERT + 2 次缓存删除 + 可能的档案写入。20 行
    批量就是 20 次往返、最多 20 次档案写入；这里改成累积 patch 后只写一次。
    """
    from backend.core.quotas import ensure_event_quota, note_event_written
    ensure_event_quota(user_id)

    stored = [_build_stored_event(user_id, raw) for raw in raw_events]
    get_storage().events.append_many(user_id, stored)
    for _ in stored:
        note_event_written(user_id)
    cache.delete(cache.events_key(user_id))
    cache.delete(cache.snapshot_key(user_id))

    patch: dict = {}
    for ev in stored:
        payload = ev.get("payload") or {}
        event_type = ev["event_type"]
        if event_type == "weight_recorded" and "value_kg" in payload:
            patch["weight"] = payload["value_kg"]
        elif event_type == "goal_updated" and "goal_weight_kg" in payload:
            patch["goal_weight"] = payload["goal_weight_kg"]
        elif event_type == "habit_updated":
            patch.update({k: v for k, v in payload.items() if k in HABIT_KEYS})

    if "weight" in patch:
        height = patch.get("height") or get_profile(user_id).get("height")
        try:
            if height:
                patch["bmi"] = round(
                    float(patch["weight"]) / (float(height) / 100) ** 2, 1
                )
        except (TypeError, ValueError, ZeroDivisionError):
            pass

    if patch:
        save_profile(user_id, patch)
    return stored


def apply_event_to_profile(user_id: str, event: dict) -> None:
    payload = event.get("payload", {})
    event_type = event.get("event_type")
    if event_type == "weight_recorded" and "value_kg" in payload:
        patch = {"weight": payload["value_kg"]}
        # 保持 BMI 一致：只更新体重的体重事件会留下
        # 过期 BMI（实际见过 70.4kg 配 BMI 25.4）。
        height = get_profile(user_id).get("height")
        try:
            if height:
                patch["bmi"] = round(float(payload["value_kg"]) / (float(height) / 100) ** 2, 1)
        except (TypeError, ValueError, ZeroDivisionError):
            pass
        save_profile(user_id, patch)
    elif event_type == "goal_updated" and "goal_weight_kg" in payload:
        save_profile(user_id, {"goal_weight": payload["goal_weight_kg"]})
    elif event_type == "habit_updated":
        update_profile_section(user_id, "habits", payload)
