"""规范默认档案，供所有存储后端共享。

这里刻意保留两种不同默认值：

* ``DEFAULT_PROFILE``——schema 骨架 / 合并兜底，两个存储后端和场景构建器
  都用它。已有行缺失的 key 由它补齐；它还保留现有兜底和测试依赖的旧基线值。
* ``blank_profile()``——**新注册**租户真正的起点。key 集合相同，但所有
  个人字段为空/零，偏好列表和历史为空。注册绝不能复制 demo 骨架（那正是
  以前每个新账号都变成 demo 用户的 bug）。
"""

DEFAULT_PROFILE = {
    "name": "陈明",
    "gender": "男",
    "height": 176,
    "weight": 78.6,
    "goal_weight": 72.0,
    "age": 34,
    # 用于户外训练适宜度；空表示“未设置，按默认处理”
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
    """新注册租户的全新空档案。

    key 集合和 :data:`DEFAULT_PROFILE` 相同。个人字段为空/零，偏好列表为空，
    对话历史为空；只有 ``max_history`` 保留默认值。取值刻意兼容所有解析身体
    指标的消费方：数值字段为 ``0``（falsy，会被 BMI/比例守卫跳过），自由文本
    为 ``""``，列表为 ``[]``。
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
