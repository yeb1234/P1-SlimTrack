"""User profile storage for SlimTrack."""

import json
import os
from datetime import datetime


PROFILES_DIR = os.path.join(os.path.dirname(__file__), "profiles")
os.makedirs(PROFILES_DIR, exist_ok=True)


DEFAULT_PROFILE = {
    "name": "",
    "gender": "",
    "height": None,
    "weight": None,
    "goal_weight": None,
    "age": None,
    "activity_level": "",
    "tdee": "",
    "daily_intake": "",
    "weekly_loss_target": None,
    "bmi": None,
    "exercise_preferences": [],
    "product_preferences": [],
    "dietary_preferences": "",
    "favorite_foods": "",
    "caution_notes": "",
    "water_goal_ml": 2000,
    "weighing_habit": "",
    "sleep_habit": "",
    "meal_pattern": "",
    "conversation_history": [],
    "max_history": 30,
    "created_at": "",
    "updated_at": "",
}


def _get_path(user_id: str) -> str:
    return os.path.join(PROFILES_DIR, f"{user_id}.json")


def get_profile(user_id: str = "default") -> dict:
    """Load a user profile from disk, or return an empty profile."""
    path = _get_path(user_id)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            existing = json.load(f)
        merged = {**DEFAULT_PROFILE, **existing}
        merged.setdefault("created_at", datetime.now().isoformat())
        return merged
    return {**DEFAULT_PROFILE, "created_at": datetime.now().isoformat()}


def save_profile(user_id: str, data: dict) -> dict:
    """Save a user profile to disk."""
    path = _get_path(user_id)
    existing = get_profile(user_id)
    existing.update(data)
    existing["updated_at"] = datetime.now().isoformat()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(existing, f, ensure_ascii=False, indent=2)
    return existing


def add_conversation_entry(user_id: str, role: str, content: str) -> None:
    """Append a conversation entry and trim the rolling history."""
    profile = get_profile(user_id)
    history = profile.get("conversation_history", [])
    history.append({
        "role": role,
        "content": content,
        "time": datetime.now().isoformat(),
    })
    max_hist = profile.get("max_history", 30)
    if len(history) > max_hist:
        history = history[-max_hist:]
    save_profile(user_id, {"conversation_history": history})


def update_basic_metrics(user_id: str, metrics: dict) -> dict:
    """Update syncable metrics from the frontend."""
    allowed_keys = [
        "name",
        "gender",
        "height",
        "weight",
        "goal_weight",
        "age",
        "activity_level",
        "tdee",
        "daily_intake",
        "weekly_loss_target",
        "bmi",
        "exercise_preferences",
        "product_preferences",
        "dietary_preferences",
        "favorite_foods",
        "caution_notes",
        "water_goal_ml",
        "weighing_habit",
        "sleep_habit",
        "meal_pattern",
    ]
    updates = {key: metrics[key] for key in allowed_keys if key in metrics}
    return save_profile(user_id, updates)
