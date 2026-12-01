"""Structured data store for reusable SlimTrack product APIs.

Storage-agnostic + cache-backed. Public functions keep their original
signatures; persistence goes through the storage factory.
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
    """Expensive aggregation — cached with a shorter TTL."""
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
    """Dashboard-shaped history for this tenant.

    The profile snapshot only carries body state / habits; the UI also needs
    weight, meals, water and sleep series. Keeping them behind the same token
    check is what makes cross-device login and tenant isolation real rather
    than a browser-local illusion.
    """
    # The full profile is what the browser needs to re-render the entry form;
    # conversation history is fetched separately and would only bloat the
    # response.
    profile = {k: v for k, v in get_profile(user_id).items() if k != "conversation_history"}
    events = read_events(user_id)

    # Weight: newest event per date wins (a re-weigh should replace, not add).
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
    # The legacy/v2 write path is append-only. The UI edits one meal bucket per
    # date, so replaying every row would duplicate breakfast or double water
    # after a reload. Keep the newest row per (date, meal_type), and the newest
    # water reading per date.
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
    return save_profile(user_id, patch)      # atomic merge, not full overwrite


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
    # Per-tenant ceiling: one runaway client must not grow the shared table
    # without bound. Checked before the write, so the rejection is clean.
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
    """Batch insert: one DB round trip, one invalidation, one profile merge.

    The per-event path does INSERT + 2 cache deletes + possibly a profile write
    for *each* row. For a 20-row batch that is 20 round trips and up to 20
    profile writes; here the patch is accumulated and written once.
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
        # Keep BMI consistent: a weight event that only updates weight leaves
        # the profile displaying a stale BMI (observed: 70.4kg with BMI 25.4).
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
