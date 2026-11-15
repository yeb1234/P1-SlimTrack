"""User Profile Manager — stores user preferences, habits, and conversation history in JSON files."""

import json
import os
from datetime import datetime
from typing import Optional

PROFILES_DIR = os.path.join(os.path.dirname(__file__), "profiles")
os.makedirs(PROFILES_DIR, exist_ok=True)

DEFAULT_PROFILE = {
    # Basic info (synced from frontend)
    "name": "陈明",
    "gender": "男",
    "height": 176,
    "weight": 78.6,
    "goal_weight": 72.0,
    "age": 34,
    "activity_level": "中等活动",
    "tdee": "2,650",
    "daily_intake": "1,850",
    "weekly_loss_target": 0.5,
    "bmi": 25.4,

    # User habits & preferences (set on frontend profile page)
    "exercise_preferences": ["有氧", "力量训练", "骑行"],     # e.g. ["有氧", "力量", "HIIT", "瑜伽", "游泳", "骑行"]
    "product_preferences": ["ffit8", "鲨鱼菲特", "Optislim", "薄荷健康"],      # e.g. ["ffit8", "WonderLab", "鲨鱼菲特", "Optislim", "OPTIFAST", "艾多美", "薄荷健康"]
    "dietary_preferences": "工作日午餐多外卖，晚餐希望清淡；不喜欢太甜的代餐",      # e.g. "不吃辣，乳糖不耐，海鲜过敏"
    "favorite_foods": "鸡胸肉、牛肉、鸡蛋、豆腐、红薯、西兰花、无糖酸奶",           # e.g. "鸡胸肉，西兰花，红薯"
    "caution_notes": "大体重阶段先避免高冲击跑跳；工作日久坐，注意晚间暴食和补水不足；如出现连续快速涨重、浮肿、气短，先复核记录并及时就医。",

    # Structured food dislikes / substitutions
    "food_dislikes": [],       # [{"food": "三文鱼", "substitute": "牛排", "reason": "不喜欢"}]
    "food_likes": [],          # [{"food": "鸡胸肉", "reason": "高蛋白低脂"}]
    "allergies": [],           # ["海鲜", "花生"]
    "dietary_restrictions": [], # ["不吃辣", "乳糖不耐"]

    # Conversation memory (last 30 messages)
    "conversation_history": [],
    "max_history": 30,

    # Metadata
    "created_at": "",
    "updated_at": ""
}


def _get_path(user_id: str) -> str:
    return os.path.join(PROFILES_DIR, f"{user_id}.json")


def get_profile(user_id: str = "default") -> dict:
    """Load user profile from disk. Returns default if not exists."""
    path = _get_path(user_id)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            existing = json.load(f)
        merged = {**DEFAULT_PROFILE, **existing}
        merged.setdefault("created_at", datetime.now().isoformat())
        return merged
    return {**DEFAULT_PROFILE, "created_at": datetime.now().isoformat()}


def save_profile(user_id: str, data: dict):
    """Save user profile to disk."""
    path = _get_path(user_id)
    existing = get_profile(user_id)
    # Merge: keep existing fields unless overwritten
    existing.update(data)
    existing["updated_at"] = datetime.now().isoformat()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(existing, f, ensure_ascii=False, indent=2)
    return existing


def add_conversation_entry(user_id: str, role: str, content: str):
    """Append a conversation entry and trim to max_history."""
    profile = get_profile(user_id)
    history = profile.get("conversation_history", [])
    history.append({
        "role": role,
        "content": content,
        "time": datetime.now().isoformat()
    })
    max_hist = profile.get("max_history", 30)
    if len(history) > max_hist:
        history = history[-max_hist:]
    profile["conversation_history"] = history
    save_profile(user_id, {"conversation_history": history})


def update_basic_metrics(user_id: str, metrics: dict):
    """Update syncable metrics from the frontend (weight, goal, bmi, etc.)"""
    profile = get_profile(user_id)
    allowed_keys = [
        "name", "gender", "height", "weight", "goal_weight", "age",
        "activity_level", "tdee", "daily_intake",
        "weekly_loss_target", "bmi",
        "exercise_preferences", "product_preferences",
        "dietary_preferences", "favorite_foods", "food_dislikes", "caution_notes"
    ]
    for k in allowed_keys:
        if k in metrics:
            profile[k] = metrics[k]
    save_profile(user_id, profile)
    return profile
