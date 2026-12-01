"""Modern demo scenarios — real data, not a frontend mock.

Each scenario writes a profile, 14 days of meals, sleep, weight and domain
events (medication / CGM / training / HRV) into the actual store, so the MCP
tools and the report generator can reason over it. The old demos lived only in
app.js, which meant the agent could not see them at all.

Design intent: four scenarios that cover the dimensions a 2026 user actually
brings up — medication, continuous monitoring, resistance training, recovery.
Overlap was deliberately avoided; each one has a single dominant diagnosis.
"""

import random
from datetime import datetime, timedelta, timezone

BUSINESS_TZ = timezone(timedelta(hours=8))


def _date(days_back: int) -> str:
    return (datetime.now(BUSINESS_TZ).date() - timedelta(days=days_back)).isoformat()


def _date_range(n: int) -> list[str]:
    """Oldest first, ending today."""
    return [_date(i) for i in reversed(range(n))]


def _food(name: str, kcal: float, protein: float, carbs: float, fat: float,
          amount: float = 100, unit: str = "g") -> dict:
    return {"name": name, "amount": amount, "unit": unit, "kcal": kcal,
            "protein": protein, "carbs": carbs, "fat": fat}


def _meal(date: str, meal_type: str, foods: list[dict], water_ml: int = 0) -> dict:
    return {"date": date, "meal_type": meal_type, "foods": foods,
            "water_ml": water_ml, "notes": ""}


# ─────────────────────────────────────────────────────────────
# S1 · GLP-1 用药期：掉秤快，但蛋白质和力量在流失
# ─────────────────────────────────────────────────────────────

def _scenario_glp1() -> dict:
    rng = random.Random(11)
    days = _date_range(14)
    meals, sleeps, weights, events = [], [], [], []

    start, end = 78.5, 76.1                      # -1.2kg/周，明显偏快
    for idx, day in enumerate(days):
        kg = round(start + (end - start) * idx / (len(days) - 1) + rng.uniform(-0.15, 0.15), 1)
        weights.append((day, kg))

        # 目标 ~1020kcal / 蛋白 62g：食欲被压制，正餐吃得很少，靠饼干垫
        meals.append(_meal(day, "breakfast", [
            _food("无糖豆浆", 65, 5, 2, 3.5, 250, "ml"),
            _food("水煮蛋", 78, 6.3, 0.6, 5.3, 1, "个")], water_ml=200))
        meals.append(_meal(day, "lunch", [
            _food("鸡胸肉", 83, 15.6, 0, 1.8, 60),
            _food("米饭", 174, 4, 39, 0.5, 150),
            _food("西兰花", 40, 3.4, 7, 0.4, 120)], water_ml=300))
        meals.append(_meal(day, "snack", [
            _food("苏打饼干", 280, 4, 40, 12, 60)], water_ml=100))
        meals.append(_meal(day, "dinner", [
            _food("清蒸鱼", 130, 18.5, 0, 5.5, 100),
            _food("杂粮饭", 96, 2.4, 21, 0.8, 80),
            _food("菠菜", 28, 3, 4.5, 0.3, 100),
            _food("橄榄油", 45, 0, 0, 5, 5)], water_ml=250))

        sleeps.append({"date": day, "sleep_hours": round(rng.uniform(6.8, 7.6), 1),
                       "quality": "fair" if idx % 3 else "good",
                       "bed_time": "23:40", "wake_time": "06:50", "notes": ""})
        events.append({
            "event_type": "weight_recorded", "event_time": f"{day}T07:10:00+08:00",
            "source": "demo", "payload": {"value_kg": kg, "date": day},
        })

    for idx, day in enumerate(days):
        if idx % 7 == 0:                          # 每周一次注射
            events.append({
                "event_type": "medication_taken", "event_time": f"{day}T20:00:00+08:00",
                "source": "demo",
                "payload": {"drug": "semaglutide", "dose_mg": 0.5,
                            "week": 8 + idx // 7, "site": "腹部"},
            })

    return {
        "profile": {
            "name": "周雅", "gender": "女", "age": 34, "height": 162,
            "weight": 76.1, "goal_weight": 62.0, "bmi": 29.0,
            "city": "上海",
            "activity_level": "久坐", "tdee": "1850", "daily_intake": "1500",
            "weekly_loss_target": 0.6,
            "exercise_preferences": [], "product_preferences": ["代餐奶昔"],
            "dietary_preferences": "用药后食欲差，吃一点就饱", "favorite_foods": "鱼、豆腐",
            "caution_notes": "司美格鲁肽第 8 周，自述乏力、掉发；BMI 偏高但已快速下降",
        },
        "meals": meals, "sleeps": sleeps, "weights": weights, "events": events,
    }


# ─────────────────────────────────────────────────────────────
# S2 · CGM 视角：下午犯困，问题在午餐的碳水结构
# ─────────────────────────────────────────────────────────────

def _scenario_cgm() -> dict:
    rng = random.Random(22)
    days = _date_range(14)
    meals, sleeps, weights, events = [], [], [], []

    start, end = 84.0, 83.2
    for idx, day in enumerate(days):
        kg = round(start + (end - start) * idx / (len(days) - 1) + rng.uniform(-0.2, 0.2), 1)
        weights.append((day, kg))

        # 目标 ~1670kcal / 蛋白 81g
        meals.append(_meal(day, "breakfast", [
            _food("全麦面包", 260, 8, 46, 4, 2, "片"),
            _food("鸡蛋", 78, 6.3, 0.6, 5.3, 1, "个"),
            _food("无糖豆浆", 52, 4, 1.6, 2.8, 200, "ml")], water_ml=200))
        # 午餐：前 7 天主食双份（碳水 ~122g），后 7 天开始减主食加蛋白 ——
        # 让"周期对比"工具能看出真实变化，而不是两周完全相同
        if idx < 7:
            meals.append(_meal(day, "lunch", [
                _food("米饭", 232, 5.2, 52, 0.6, 200),
                _food("牛肉面", 480, 20, 70, 12, 1, "碗"),
                _food("炒青菜", 55, 2, 4, 4.5, 120)], water_ml=200))
        else:
            meals.append(_meal(day, "lunch", [
                _food("米饭", 174, 4, 39, 0.5, 150),
                _food("牛肉面", 300, 14, 45, 8, 1, "碗"),
                _food("鸡胸肉", 110, 23, 0, 2, 80),
                _food("炒青菜", 55, 2, 4, 4.5, 120)], water_ml=200))
        meals.append(_meal(day, "snack", [
            _food("无糖酸奶", 90, 5, 7, 4, 150),
            _food("混合坚果", 90, 2, 3, 8, 15)], water_ml=100))
        meals.append(_meal(day, "dinner", [
            _food("杂粮饭", 144, 3.6, 31, 1.2, 120),
            _food("清炒虾仁", 120, 20, 2, 4, 120),
            _food("菠菜", 34, 3.6, 4.5, 0.4, 120),
            _food("紫菜汤", 35, 1, 4, 1.5, 1, "碗")], water_ml=300))

        sleeps.append({"date": day, "sleep_hours": round(rng.uniform(6.3, 7.1), 1),
                       "quality": "fair", "bed_time": "00:10", "wake_time": "06:40", "notes": ""})
        events.append({
            "event_type": "weight_recorded", "event_time": f"{day}T07:00:00+08:00",
            "source": "demo", "payload": {"value_kg": kg, "date": day},
        })

        # 餐后 1 小时指尖/皮下读数
        events.append({
            "event_type": "glucose_reading", "event_time": f"{day}T09:00:00+08:00",
            "source": "cgm", "payload": {"mmol_l": round(rng.uniform(5.8, 6.5), 1),
                                         "context": "post_breakfast"},
        })
        # 前 7 天午餐后冲到 9-10.4；后 7 天调整结构后回落到 8-9
        peak_low, peak_high = (8.9, 10.0) if idx < 7 else (7.6, 8.6)
        events.append({
            "event_type": "glucose_reading", "event_time": f"{day}T14:00:00+08:00",
            "source": "cgm", "payload": {"mmol_l": round(rng.uniform(peak_low, peak_high), 1),
                                         "context": "post_lunch"},
        })
        events.append({
            "event_type": "glucose_reading", "event_time": f"{day}T20:30:00+08:00",
            "source": "cgm", "payload": {"mmol_l": round(rng.uniform(6.6, 7.6), 1),
                                         "context": "post_dinner"},
        })

    return {
        "profile": {
            "name": "李哲", "gender": "男", "age": 41, "height": 178,
            "weight": 83.2, "goal_weight": 76.0, "bmi": 26.3,
            "city": "北京",
            "activity_level": "轻度", "tdee": "2350", "daily_intake": "1800",
            "weekly_loss_target": 0.5,
            "exercise_preferences": ["快走"], "product_preferences": [],
            "dietary_preferences": "工作日午餐外卖，喜欢面食",
            "favorite_foods": "牛肉面、米饭",
            "caution_notes": "父亲 2 型糖尿病；佩戴 CGM 第 3 周，主诉午后困倦",
        },
        "meals": meals, "sleeps": sleeps, "weights": weights, "events": events,
    }


# ─────────────────────────────────────────────────────────────
# S3 · 增肌减脂：体重不变但更"松"，蛋白质和碳水循环都反了
# ─────────────────────────────────────────────────────────────

def _scenario_recomp() -> dict:
    rng = random.Random(33)
    days = _date_range(14)
    meals, sleeps, weights, events = [], [], [], []

    for day in days:
        kg = round(72.0 + rng.uniform(-0.4, 0.4), 1)
        weights.append((day, kg))

        # 目标 ~2550kcal / 蛋白 69g：热量够，但蛋白集中在晚餐，早餐几乎为零
        meals.append(_meal(day, "breakfast", [
            _food("白粥", 90, 2, 20, 0.3, 300),
            _food("咸菜", 10, 0.5, 1, 0, 30),
            _food("油条", 250, 4, 30, 13, 1, "根")], water_ml=200))
        meals.append(_meal(day, "lunch", [
            _food("米线", 550, 12, 85, 18, 1, "碗"),
            _food("卤蛋", 78, 6.3, 0.6, 5.3, 1, "个")], water_ml=200))
        meals.append(_meal(day, "snack", [
            _food("面包", 280, 8, 48, 5, 100),
            _food("奶茶", 300, 5, 45, 10, 400, "ml")], water_ml=100))
        meals.append(_meal(day, "dinner", [
            _food("红烧肉", 600, 15, 10, 55, 150),
            _food("米饭", 232, 5.2, 52, 0.6, 200),
            _food("豆腐", 80, 8, 3, 4, 150),
            _food("炒青菜", 80, 3, 8, 4, 200)], water_ml=300))

        sleeps.append({"date": day, "sleep_hours": round(rng.uniform(5.8, 6.6), 1),
                       "quality": "poor" if rng.random() < 0.4 else "fair",
                       "bed_time": "01:20", "wake_time": "07:10", "notes": "睡前刷手机"})
        events.append({
            "event_type": "weight_recorded", "event_time": f"{day}T07:30:00+08:00",
            "source": "demo", "payload": {"value_kg": kg, "date": day},
        })

    # 前 7 天每周 3 练，后 7 天加到 4 练 —— 让训练负荷对比有变化
    train_days = {"mon", "wed", "sat"}
    for idx, day in enumerate(days):
        weekday = datetime.fromisoformat(day).strftime("%a").lower()
        active = train_days if idx < 7 else train_days | {"fri"}
        if weekday in active:
            events.append({
                "event_type": "training_session",
                "event_time": f"{day}T19:30:00+08:00", "source": "demo",
                "payload": {"kind": "strength", "duration_min": 55,
                            "volume_kg": round(rng.uniform(5200, 6800)),
                            "rpe": 8, "focus": "推" if idx % 2 else "拉"},
            })

    return {
        "profile": {
            "name": "张一鸣", "gender": "男", "age": 28, "height": 175,
            "weight": 72.0, "goal_weight": 72.0, "bmi": 23.5,
            "city": "深圳",
            "activity_level": "中等活动", "tdee": "2600", "daily_intake": "2300",
            "weekly_loss_target": 0.0,
            "exercise_preferences": ["力量训练"], "product_preferences": ["蛋白粉"],
            "dietary_preferences": "不忌口，但早餐习惯白粥",
            "favorite_foods": "牛排、意面",
            "caution_notes": "目标是从 22% 体脂降到 15%，体重保持；训练 6 个月",
        },
        "meals": meals, "sleeps": sleeps, "weights": weights, "events": events,
    }


# ─────────────────────────────────────────────────────────────
# S4 · 睡眠/压力型平台期：不是吃多了，是睡少了
# ─────────────────────────────────────────────────────────────

def _scenario_sleep_stress() -> dict:
    rng = random.Random(44)
    days = _date_range(14)
    meals, sleeps, weights, events = [], [], [], []

    for idx, day in enumerate(days):
        kg = round(68.0 + rng.uniform(-0.35, 0.35), 1)   # 6 周基本不动
        weights.append((day, kg))

        weekday = datetime.fromisoformat(day).strftime("%a").lower()
        if weekday in ("sat", "sun"):
            # 周末补偿性进食 ~2890kcal：工作日压得太狠，周均被拉到 ~1650
            meals.append(_meal(day, "brunch", [
                _food("奶茶", 420, 6, 62, 16, 500, "ml"),
                _food("炸鸡", 520, 28, 30, 30, 200)], water_ml=100))
            meals.append(_meal(day, "dinner", [
                _food("火锅（估）", 1400, 55, 80, 90, 1, "顿")], water_ml=200))
            meals.append(_meal(day, "snack", [
                _food("蛋糕", 350, 4, 45, 17, 1, "块"),
                _food("含糖饮料", 200, 0, 50, 0, 500, "ml")], water_ml=0))
        else:
            # 工作日 ~1150kcal，几乎靠意志力硬撑
            meals.append(_meal(day, "breakfast", [
                _food("黑咖啡", 5, 0, 1, 0, 250, "ml")], water_ml=150))
            meals.append(_meal(day, "lunch", [
                _food("鸡肉沙拉", 350, 25, 15, 20, 350),
                _food("全麦面包", 150, 5, 26, 2, 60)], water_ml=250))
            meals.append(_meal(day, "snack", [
                _food("苹果", 90, 0.5, 22, 0.3, 1, "个"),
                _food("混合坚果", 120, 3, 4, 11, 20),
                _food("无糖酸奶", 90, 5, 7, 4, 150)], water_ml=100))
            meals.append(_meal(day, "dinner", [
                _food("杂粮饭", 144, 3.6, 31, 1.2, 120),
                _food("清炒时蔬", 80, 3, 8, 4, 200),
                _food("豆腐", 120, 12, 4.5, 6, 150)], water_ml=200))

        # 睡眠碎片化
        hours = round(rng.uniform(4.9, 6.1), 1)
        sleeps.append({"date": day, "sleep_hours": hours, "quality": "poor",
                       "bed_time": "01:05", "wake_time": "06:50",
                       "notes": "夜醒 2-3 次，被孩子吵醒"})
        events.append({
            "event_type": "weight_recorded", "event_time": f"{day}T07:00:00+08:00",
            "source": "demo", "payload": {"value_kg": kg, "date": day},
        })
        events.append({
            "event_type": "hrv_reading", "event_time": f"{day}T07:05:00+08:00",
            "source": "wearable", "payload": {"rmssd_ms": round(rng.uniform(26, 36)),
                                              "resting_hr": round(rng.uniform(68, 76))},
        })

    return {
        "profile": {
            "name": "陈曦", "gender": "女", "age": 37, "height": 165,
            "weight": 68.0, "goal_weight": 60.0, "bmi": 25.0,
            "city": "杭州",
            "activity_level": "轻度", "tdee": "1900", "daily_intake": "1300",
            "weekly_loss_target": 0.4,
            "exercise_preferences": ["瑜伽"], "product_preferences": [],
            "dietary_preferences": "工作日吃很少，周末容易失控",
            "favorite_foods": "火锅、奶茶",
            "caution_notes": "两个孩子的妈妈，长期睡眠不足；减重停滞 6 周，自认吃得很少",
        },
        "meals": meals, "sleeps": sleeps, "weights": weights, "events": events,
    }


def _scenario_demo1() -> dict:
    """The exact Demo1「陈明」story, but written into the tenant store.

    This is deliberately not listed in the scenario picker: it is the seed
    behind the `admin` demo account, so the UI, Agent, MCP tools and report
    generator all read the same 14-day history.
    """
    days = _date_range(14)
    meals, sleeps, weights, events = [], [], [], []

    day_a = [
        ("breakfast", [
            _food("鸡蛋", 155, 13, 1.1, 11, 2, "个"),
            _food("燕麦", 195, 8.5, 33.2, 3.5, 50),
            _food("牛奶", 135, 7.5, 12.5, 8, 250, "ml")]),
        ("lunch", [
            _food("鸡胸肉", 301, 55.8, 0, 6.5, 180),
            _food("米饭", 139, 3.1, 31.1, 0.4, 120),
            _food("西兰花", 85, 7, 16.5, 1, 250),
            _food("橄榄油", 45, 0, 0, 5, 5, "ml")]),
        ("snack", [
            _food("无糖酸奶", 120, 7, 12, 3, 200),
            _food("ffit8蛋白棒", 180, 15, 18, 6, 1, "根")]),
        ("dinner", [
            _food("豆腐", 152, 16, 4, 8.4, 200),
            _food("鱼", 160, 28.8, 0, 4.8, 160),
            _food("红薯", 103, 1.9, 24.1, 0.1, 120)]),
    ]
    day_b = [
        ("breakfast", [
            _food("全麦面包", 260, 8, 46, 4, 2, "片"),
            _food("鸡蛋", 155, 13, 1.1, 11, 2, "个"),
            _food("无糖豆浆", 78, 6, 2.4, 4.2, 300, "ml")]),
        ("lunch", [
            _food("牛肉", 188, 30.3, 0.3, 6.8, 150),
            _food("米饭", 232, 5.2, 52, 0.6, 200),
            _food("西兰花", 68, 5.6, 13.2, 0.8, 200),
            _food("橄榄油", 45, 0, 0, 5, 5, "ml")]),
        ("snack", [
            _food("无糖酸奶", 120, 7, 12, 3, 200),
            _food("混合坚果", 120, 2, 4, 10, 20),
            _food("蛋白粉", 120, 24, 3, 1, 30)]),
        ("dinner", [
            _food("虾仁", 126, 27, 3, 0.9, 150),
            _food("豆腐", 114, 12, 3, 6.3, 150),
            _food("玉米", 144, 5.1, 28.5, 1.8, 150),
            _food("炒时蔬", 50, 3, 8, 4, 200)]),
    ]

    weight_values = [96.8, 96.1, 95.2, 94.4, 93.8, 93.0, 92.4, 91.2, 90.6, 89.4,
                     88.6, 87.9, 86.8, 85.9, 84.7, 83.6, 82.1, 80.2, 79.1, 78.6]
    for idx, kg in enumerate(weight_values):
        day = _date((len(weight_values) - 1 - idx) * 7)
        weights.append((day, kg))
        events.append({
            "event_type": "weight_recorded", "event_time": f"{day}T08:00:00+08:00",
            "source": "demo", "payload": {"value_kg": kg, "date": day},
        })

    water_values = [2400, 2500, 2300, 2600, 2450]
    sleep_values = [7.5, 7.2, 8.0, 7.4, 7.6, 7.1, 7.8, 7.3, 8.1, 7.0, 7.5, 7.2, 7.6, 7.4]
    for idx, day in enumerate(days):
        # Today (idx = 13) must land on the same Day A menu as the frontend
        # Demo1, so the dashboard reads 1,770 kcal / 2,400 ml, not an off-by-one
        # alternate day.
        menu = day_b if idx % 2 == 0 else day_a
        for meal_type, foods in menu:
            meals.append(_meal(day, meal_type, foods))
        meals.append(_meal(day, "water", [], water_ml=water_values[(len(days) - 1 - idx) % len(water_values)]))
        hours = sleep_values[idx % len(sleep_values)]
        sleeps.append({
            "date": day,
            "sleep_hours": hours,
            "quality": "good" if hours >= 7.3 else "fair",
            "bed_time": "23:10",
            "wake_time": "06:50",
            "notes": "",
        })

    return {
        "profile": {
            "name": "陈明", "gender": "男", "age": 34, "height": 176,
            "weight": 78.6, "goal_weight": 72.0, "bmi": 25.4,
            "city": "深圳",
            "activity_level": "中等活动", "tdee": "2668", "daily_intake": "1850",
            "weekly_loss_target": 0.5, "water_goal_ml": 2400,
            "exercise_preferences": ["有氧", "力量", "骑行"],
            "product_preferences": ["ffit8", "鲨鱼菲特", "Optislim", "薄荷健康"],
            "dietary_preferences": "工作日午餐多外卖，晚餐希望清淡；不喜欢太甜的代餐",
            "favorite_foods": "鸡胸肉、牛肉、鸡蛋、豆腐、红薯、西兰花、无糖酸奶",
            "food_dislikes": ["三文鱼", "香菜", "苦瓜"],
            "caution_notes": "大体重阶段先避免高冲击跑跳；工作日久坐，注意晚间暴食和补水不足；如出现连续快速涨重、浮肿、气短，先复核记录并及时就医。",
            "demo_scenario": "demo1",
        },
        "meals": meals, "sleeps": sleeps, "weights": weights, "events": events,
    }


SCENARIOS: dict[str, dict] = {
    "demo1": {
        "id": "demo1",
        "title": "Demo 1 · 陈明",
        "subtitle": "96.8 → 78.6 kg，20 周记录；最近两周饮食、睡眠和饮水都比较规律",
        "one_liner": "减重 18.2 kg 的长期记录，适合看趋势和习惯变化。",
        "tags": ["减重示例", "长期记录", "admin"],
        "admin_only": True,
        "hooks": [],
        "insights": [],
        "build": _scenario_demo1,
    },
    "glp1": {
        "id": "glp1",
        "title": "GLP-1 用药期",
        "subtitle": "掉秤 1.2kg/周，但蛋白质只有一半、没有力量训练",
        "one_liner": "司美格鲁肽第 8 周，体重掉得快，人却越来越没力气。",
        "tags": ["药物", "肌肉保护", "蛋白质"],
        "hooks": [
            "我在用司美格鲁肽，掉秤很快但没力气、掉头发，是不是哪里不对？",
            "用药期怎么吃才能只掉脂肪不掉肌肉？",
            "我现在的减重速度安全吗？",
        ],
        "insights": [
            "日均摄入 1050kcal，低于处方目标 1500",
            "蛋白质 52g / 目标 100g，仅 52%",
            "每周掉 1.2kg，超过安全的 0.8kg/周",
            "14 天零抗阻训练 —— 肌肉流失风险叠加",
        ],
        "build": _scenario_glp1,
    },
    "cgm": {
        "id": "cgm",
        "title": "CGM 代谢视角",
        "subtitle": "午餐后血糖冲到 9.8，下午两三点容易犯困",
        "one_liner": "戴了 CGM 才发现，问题不在吃多少，在午餐的碳水结构。",
        "tags": ["连续血糖", "餐后反应", "食物顺序"],
        "hooks": [
            "为什么我每天下午两三点特别困？CGM 显示午餐后血糖到 9.8",
            "同样一碗米饭，怎么吃能让餐后峰值低一点？",
            "我的血糖反应算正常吗？",
        ],
        "insights": [
            "午餐餐后 1h 均值 9.6mmol/L，早餐 6.1、晚餐 7.1",
            "午餐主食双份（米饭 200g + 面 1 碗），碳水约占全天 62%",
            "午餐蛋白质仅 19g，缺少前置蛋白和蔬菜",
            "日步数约 4000，餐后无活动",
        ],
        "build": _scenario_cgm,
    },
    "recomp": {
        "id": "recomp",
        "title": "增肌减脂重组",
        "subtitle": "一周练四次，体重没变，但看起来更松了",
        "one_liner": "训练量够了，蛋白质分配和碳水循环却是反的。",
        "tags": ["力量训练", "蛋白质分配", "碳水循环"],
        "hooks": [
            "我一周练四次，体重没变但看起来更松了，是哪里出问题？",
            "蛋白质到底该怎么分配到每一餐？",
            "训练日和休息日的碳水要不要不一样？",
        ],
        "insights": [
            "蛋白质 78g / 目标 140g，且晚餐占 60%",
            "训练日碳水 180g < 休息日 220g，碳水循环反了",
            "14 天里有 8 天睡眠不足 6.5h",
            "力量训练 8 次，容量稳定 —— 训练不是问题",
        ],
        "build": _scenario_recomp,
    },
    "sleep_stress": {
        "id": "sleep_stress",
        "title": "睡眠压力型平台期",
        "subtitle": "吃得很少还是不掉秤：睡得少，周末又吃回来",
        "one_liner": "不是代谢坏了：工作日饿着，周末补回来，平均下来没有缺口。",
        "tags": ["睡眠", "HRV", "情绪性进食"],
        "hooks": [
            "我已经吃得很少了，为什么还是不掉秤？是不是代谢坏了？",
            "工作日控制得很好，周末总是失控，怎么破？",
            "睡眠不足真的会影响减脂吗？",
        ],
        "insights": [
            "平均睡眠 5.5h，夜醒 2-3 次；HRV 均值 31ms 偏低",
            "工作日约 1200kcal，周末约 2600kcal，周均约 1600 ≈ TDEE",
            "体重 6 周波动 ±0.35kg，无趋势 —— 是真平台期",
            "睡得少时更容易饿，周末多吃一点就把缺口抹平了",
        ],
        "build": _scenario_sleep_stress,
    },
}


def list_scenarios() -> list[dict]:
    """Metadata for the picker (no payload). Admin seed scenarios are hidden."""
    return [
        {k: v for k, v in s.items() if k != "build"}
        for s in SCENARIOS.values()
        if not s.get("admin_only")
    ]


def build_scenario(demo_id: str) -> dict:
    if demo_id not in SCENARIOS:
        raise KeyError(f"unknown demo: {demo_id}")
    return SCENARIOS[demo_id]["build"]()


def load_scenario(demo_id: str, user_id: str) -> dict:
    """Replace this tenant's data with the scenario, then return a summary."""
    from backend.core import cache
    from backend.db.data_store import append_events_batch
    from backend.db.storage import get_storage
    from backend.db.storage.defaults import DEFAULT_PROFILE

    data = build_scenario(demo_id)
    storage = get_storage()

    # 1) profile: overwrite the meaningful fields, keep the schema complete
    profile = {**DEFAULT_PROFILE, **data["profile"]}
    profile["conversation_history"] = []
    profile["demo_scenario"] = demo_id
    storage.profiles.merge(user_id, profile)
    cache.delete(cache.profile_key(user_id))

    # 2) wipe previous logs for this tenant so the scenario is self-consistent
    storage.nutrition.clear(user_id)
    storage.sleep.clear(user_id)
    storage.events.replace(user_id, [])
    storage.conversations.clear(user_id)
    cache.delete(cache.events_key(user_id))
    cache.delete(cache.snapshot_key(user_id))

    # 3) write meals / sleep / events
    for meal in data["meals"]:
        storage.nutrition.append(user_id, meal)
    for night in data["sleeps"]:
        storage.sleep.append(user_id, night)
    stored = append_events_batch(user_id, data["events"])

    return {
        "demo_id": demo_id,
        "user_id": user_id,
        "title": SCENARIOS[demo_id]["title"],
        "days": len(data["weights"]),
        "meals": len(data["meals"]),
        "sleeps": len(data["sleeps"]),
        "events": len(stored),
        "weight_start_kg": data["weights"][0][1],
        "weight_latest_kg": data["weights"][-1][1],
        "hooks": SCENARIOS[demo_id]["hooks"],
    }
