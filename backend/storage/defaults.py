"""Canonical default profile, shared by all storage backends.

Two distinct defaults live here on purpose:

* ``DEFAULT_PROFILE`` — the schema skeleton / merge fallback used by both storage
  backends and the scenario builder. Missing keys on an existing row are filled
  from it; it also keeps the legacy baseline values that existing fallbacks and
  tests rely on.
* ``blank_profile()`` — what a **newly registered** tenant actually starts from.
  Same key set, but every personal field is blank/zero, preference lists and
  history are empty. Registration must never copy the demo skeleton (that was
  the bug where every new account became the demo person).
"""

DEFAULT_PROFILE = {
    "name": "陈明",
    "gender": "男",
    "height": 176,
    "weight": 78.6,
    "goal_weight": 72.0,
    "age": 34,
    # Used for outdoor-training suitability; empty means "not set, assume default"
    "city": "",
    "activity_level": "中等活动",
    "tdee": "2,650",
    "daily_intake": "1,850",
    "weekly_loss_target": 0.5,
    "bmi": 25.4,
    "exercise_preferences": ["有氧", "力量训练", "骑行"],
    "product_preferences": ["ffit8", "鲨鱼菲特", "Optislim", "薄荷健康"],
    "dietary_preferences": "工作日午餐多外卖，晚餐希望清淡；不喜欢太甜的代餐",
    "favorite_foods": "鸡胸肉、牛肉、鸡蛋、豆腐、红薯、西兰花、无糖酸奶",
    "caution_notes": "大体重阶段先避免高冲击跑跳；工作日久坐，注意晚间暴食和补水不足；如出现连续快速涨重、浮肿、气短，先复核记录并及时就医。",
    "food_dislikes": [],
    "food_likes": [],
    "allergies": [],
    "dietary_restrictions": [],
    "conversation_history": [],
    "max_history": 30,
    "created_at": "",
    "updated_at": "",
    "meal_pattern": "",
}


def blank_profile() -> dict:
    """Fresh empty profile for a newly registered tenant.

    Same key set as :data:`DEFAULT_PROFILE`. Personal fields are blank/zero,
    preference lists are empty, conversation history is empty; only
    ``max_history`` keeps its default. Values chosen to survive every consumer
    that parses body metrics: numeric fields are ``0`` (falsy, skipped by the
    BMI/ratio guards), free-text fields are ``""``, lists are ``[]``.
    """
    return {
        "name": "",
        "gender": "",
        "height": 0,
        "weight": 0,
        "goal_weight": 0,
        "age": 0,
        "city": "",
        "activity_level": "",
        "tdee": "",
        "daily_intake": "",
        "weekly_loss_target": 0,
        "bmi": 0,
        "exercise_preferences": [],
        "product_preferences": [],
        "dietary_preferences": "",
        "favorite_foods": "",
        "caution_notes": "",
        "food_dislikes": [],
        "food_likes": [],
        "allergies": [],
        "dietary_restrictions": [],
        "conversation_history": [],
        "max_history": 30,
        "created_at": "",
        "updated_at": "",
        "meal_pattern": "",
    }
