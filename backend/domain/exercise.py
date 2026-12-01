"""Exercise energy expenditure via MET values.

kcal = MET × weight(kg) × hours. MET values follow the Compendium of Physical
Activities. Same rationale as food_db: a model asked "跑 5 公里消耗多少" will
give a range wide enough to be useless, and the number feeds straight into the
energy balance the report cites.
"""

EXERCISES = {
    "跑步": {"met": 9.8, "label": "跑步（约 10 km/h）",
             "aliases": ["跑", "慢跑", "长跑", "夜跑", "晨跑", "跑步机"]},
    "快走": {"met": 4.3, "label": "快走（约 5.5 km/h）",
             "aliases": ["走", "散步", "走路", "健走"]},
    "骑行": {"met": 8.0, "label": "骑行（约 20 km/h）",
             "aliases": ["单车", "自行车", "动感单车", "骑车"]},
    "游泳": {"met": 8.3, "label": "游泳（自由泳，中等强度）",
             "aliases": ["自由泳", "蛙泳", "游"]},
    "力量训练": {"met": 5.0, "label": "力量训练（中等强度）",
                 "aliases": ["撸铁", "举铁", "抗阻", "深蹲", "硬拉", "卧推", "健身房"]},
    "HIIT": {"met": 10.0, "label": "HIIT / 循环训练",
             "aliases": ["高强度间歇", "间歇训练", "tabata"]},
    "跳绳": {"met": 12.3, "label": "跳绳（中等速度）", "aliases": []},
    "爬楼": {"met": 8.8, "label": "爬楼梯", "aliases": ["爬楼梯", "上楼"]},
    "椭圆机": {"met": 5.0, "label": "椭圆机", "aliases": []},
    "瑜伽": {"met": 2.5, "label": "瑜伽 / 拉伸", "aliases": ["拉伸", "普拉提"]},
    "羽毛球": {"met": 5.5, "label": "羽毛球", "aliases": []},
    "篮球": {"met": 6.5, "label": "篮球", "aliases": []},
    "乒乓球": {"met": 4.0, "label": "乒乓球", "aliases": []},
    "家务": {"met": 3.3, "label": "家务 / 打扫", "aliases": ["打扫", "拖地"]},
}

DEFAULT_MET = 5.0


def match_kind(kind: str) -> tuple[str, float, str]:
    """Return (canonical name, MET, label). Falls back to a moderate default."""
    q = (kind or "").strip().lower()
    for name, meta in EXERCISES.items():
        if q == name.lower():
            return name, meta["met"], meta["label"]
    for name, meta in EXERCISES.items():
        for alias in meta.get("aliases", []):
            if alias in q or q in alias:
                return name, meta["met"], meta["label"]
    return (kind or "其他运动"), DEFAULT_MET, f"{kind or '其他运动'}（按中等强度估算）"


def estimate(kind: str, minutes: int, weight_kg: float) -> dict:
    name, met, label = match_kind(kind)
    minutes = max(1, min(int(minutes or 0), 300))
    weight = weight_kg if weight_kg and weight_kg > 0 else 65.0
    kcal = round(met * weight * (minutes / 60))
    return {
        "kind": name,
        "label": label,
        "met": met,
        "minutes": minutes,
        "weight_kg": round(weight, 1),
        "kcal": kcal,
        "assumed_weight": not (weight_kg and weight_kg > 0),
    }
