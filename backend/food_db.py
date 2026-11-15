"""Small reference food table — stops the model from guessing calories.

Why this exists: asked "一碗牛肉面多少卡", an LLM will confidently answer
anything from 400 to 800. That error compounds: every downstream number
(今日摄入、缺口、周报) inherits it. Numbers belong in a table, not in a guess.

Scope: ~40 common Chinese foods and takeaway items, per 100 g, values rounded
from the China Food Composition Table. It is a lookup aid, not a nutritional
database — the response says so, and every result carries a confidence flag.
"""

import re

# (kcal, protein_g, carbs_g, fat_g) per 100 g / 100 ml
FOODS = [
    # 主食
    {"name": "米饭", "aliases": ["白米饭", "大米饭", "白饭"], "per100": (116, 2.6, 25.9, 0.3),
     "portions": [("1 碗", 150), ("1 小碗", 100)]},
    {"name": "白粥", "aliases": ["稀饭", "粥"], "per100": (46, 1.1, 9.9, 0.2),
     "portions": [("1 碗", 300)]},
    {"name": "面条", "aliases": ["挂面", "汤面", "面"], "per100": (110, 4.5, 22.0, 0.5),
     "portions": [("1 碗", 250)]},
    {"name": "牛肉面", "aliases": ["牛肉拉面"], "per100": (90, 5.0, 13.0, 2.0),
     "portions": [("1 碗", 600)]},
    {"name": "米线", "aliases": ["过桥米线", "米粉"], "per100": (110, 2.0, 24.0, 0.5),
     "portions": [("1 碗", 500)]},
    {"name": "馒头", "aliases": ["白馒头"], "per100": (223, 7.0, 47.0, 1.1),
     "portions": [("1 个", 100)]},
    {"name": "包子", "aliases": ["肉包", "肉包子"], "per100": (227, 8.0, 30.0, 8.0),
     "portions": [("1 个", 100)]},
    {"name": "全麦面包", "aliases": ["全麦吐司", "吐司"], "per100": (246, 9.0, 46.0, 3.4),
     "portions": [("1 片", 40)]},
    {"name": "燕麦", "aliases": ["燕麦片", "麦片"], "per100": (377, 15.0, 66.0, 6.7),
     "portions": [("1 份（干）", 40)]},
    {"name": "红薯", "aliases": ["地瓜", "番薯"], "per100": (90, 1.1, 24.7, 0.2),
     "portions": [("1 个", 200)]},
    {"name": "意面", "aliases": ["意大利面", "通心粉"], "per100": (158, 5.8, 31.0, 0.9),
     "portions": [("1 份（熟）", 200)]},
    {"name": "油条", "aliases": [], "per100": (388, 6.9, 51.0, 18.0),
     "portions": [("1 根", 60)]},
    {"name": "苏打饼干", "aliases": ["饼干"], "per100": (408, 8.4, 76.0, 7.7),
     "portions": [("1 包", 60)]},

    # 蛋白质
    {"name": "鸡胸肉", "aliases": ["鸡胸"], "per100": (165, 31.0, 0.0, 3.6),
     "portions": [("1 块", 150)]},
    {"name": "鸡腿", "aliases": ["鸡腿肉"], "per100": (181, 16.0, 0.0, 13.0),
     "portions": [("1 个", 100)]},
    {"name": "鸡蛋", "aliases": ["水煮蛋", "煮鸡蛋", "蛋"], "per100": (144, 13.3, 1.5, 8.8),
     "portions": [("1 个", 50)]},
    {"name": "牛肉", "aliases": ["瘦牛肉"], "per100": (106, 20.0, 1.2, 2.3),
     "portions": [("1 份", 120)]},
    {"name": "牛排", "aliases": [], "per100": (250, 26.0, 0.0, 15.0),
     "portions": [("1 块", 180)]},
    {"name": "五花肉", "aliases": ["红烧肉", "猪肉"], "per100": (518, 9.3, 0.0, 53.0),
     "portions": [("1 份", 150)]},
    {"name": "三文鱼", "aliases": ["鲑鱼"], "per100": (139, 17.2, 0.0, 7.8),
     "portions": [("1 份", 120)]},
    {"name": "虾", "aliases": ["虾仁", "大虾"], "per100": (93, 18.6, 2.8, 0.8),
     "portions": [("1 份", 120)]},
    {"name": "豆腐", "aliases": ["北豆腐", "嫩豆腐"], "per100": (82, 8.1, 3.8, 3.7),
     "portions": [("1 块", 150)]},
    {"name": "蛋白粉", "aliases": ["乳清蛋白", "蛋白粉（1勺）"], "per100": (380, 75.0, 8.0, 5.0),
     "portions": [("1 勺", 30)]},

    # 蔬果
    {"name": "西兰花", "aliases": ["西蓝花"], "per100": (36, 4.1, 4.3, 0.6),
     "portions": [("1 份", 150)]},
    {"name": "菠菜", "aliases": [], "per100": (28, 2.6, 4.5, 0.3),
     "portions": [("1 份", 150)]},
    {"name": "苹果", "aliases": [], "per100": (53, 0.2, 13.5, 0.2),
     "portions": [("1 个", 200)]},
    {"name": "香蕉", "aliases": [], "per100": (93, 1.4, 22.0, 0.2),
     "portions": [("1 根", 120)]},
    {"name": "蔬菜沙拉", "aliases": ["沙拉"], "per100": (30, 1.5, 5.0, 0.5),
     "portions": [("1 份", 300)]},

    # 饮品
    {"name": "牛奶", "aliases": ["纯牛奶"], "per100": (54, 3.0, 3.4, 3.2),
     "portions": [("1 杯", 250)]},
    {"name": "无糖豆浆", "aliases": ["豆浆"], "per100": (31, 3.0, 1.2, 1.6),
     "portions": [("1 杯", 250)]},
    {"name": "无糖酸奶", "aliases": ["酸奶"], "per100": (60, 3.5, 4.7, 3.3),
     "portions": [("1 杯", 150)]},
    {"name": "奶茶", "aliases": ["珍珠奶茶", "全糖奶茶"], "per100": (70, 1.2, 12.0, 2.0),
     "portions": [("1 杯", 500)]},
    {"name": "可乐", "aliases": ["汽水", "含糖饮料"], "per100": (43, 0.0, 10.6, 0.0),
     "portions": [("1 罐", 330)]},
    {"name": "黑咖啡", "aliases": ["美式", "咖啡"], "per100": (2, 0.2, 0.3, 0.0),
     "portions": [("1 杯", 250)]},

    # 外卖 / 零食
    {"name": "炸鸡", "aliases": ["炸鸡腿", "肯德基"], "per100": (279, 22.0, 10.0, 18.0),
     "portions": [("1 份", 200)]},
    {"name": "火锅", "aliases": ["麻辣火锅", "涮锅"], "per100": (150, 8.0, 8.0, 10.0),
     "portions": [("1 顿", 800)]},
    {"name": "薯片", "aliases": [], "per100": (548, 6.6, 53.0, 34.0),
     "portions": [("1 包", 70)]},
    {"name": "混合坚果", "aliases": ["坚果", "每日坚果"], "per100": (600, 20.0, 20.0, 50.0),
     "portions": [("1 小包", 25)]},
    {"name": "蛋糕", "aliases": ["奶油蛋糕", "甜点"], "per100": (347, 5.0, 50.0, 15.0),
     "portions": [("1 块", 100)]},
    {"name": "巧克力", "aliases": [], "per100": (546, 5.0, 60.0, 31.0),
     "portions": [("1 块", 30)]},
    {"name": "紫菜蛋花汤", "aliases": ["紫菜汤", "蛋花汤"], "per100": (30, 2.0, 3.0, 1.5),
     "portions": [("1 碗", 300)]},
]

# 去掉数量词与单位，让"一碗牛肉面"能命中"牛肉面"
_NOISE = re.compile(r"^[一两二三四五六七八九十几0-9半]+\s*[碗杯个份块根片勺斤顿包袋瓶罐串只条克gGkK大中小]+")
_TRAILING = re.compile(r"(\d+(\.\d+)?\s*(克|g|ml|毫升|kcal|千卡))", re.I)


def normalize(query: str) -> str:
    q = (query or "").strip().lower()
    q = _TRAILING.sub("", q)
    q = _NOISE.sub("", q)
    return q.strip("的 了 ")


def _entry(food: dict, matched: str) -> dict:
    kcal, protein, carbs, fat = food["per100"]
    portions = [
        {"label": label, "grams": grams,
         "kcal": round(kcal * grams / 100),
         "protein_g": round(protein * grams / 100, 1)}
        for label, grams in food.get("portions", [])
    ]
    return {
        "name": food["name"],
        "matched": matched,
        "per_100g": {"kcal": kcal, "protein_g": protein,
                     "carbs_g": carbs, "fat_g": fat},
        "portions": portions,
    }


def lookup(query: str, limit: int = 3) -> list[dict]:
    """Exact match first, then substring; returns up to `limit` candidates."""
    q = normalize(query)
    if not q:
        return []

    exact, partial = [], []
    for food in FOODS:
        names = [food["name"]] + list(food.get("aliases", []))
        for name in names:
            key = name.lower()
            if q == key:
                exact.append(_entry(food, name))
                break
            if (q in key or key in q) and len(key) >= 2:
                partial.append(_entry(food, name))
                break
    return (exact + partial)[:limit]


def equivalents(kcal: float, exclude: str = "") -> list[str]:
    """Express a calorie number in foods people can picture."""
    picks = [("米饭", 116), ("鸡胸肉", 165), ("香蕉", 93), ("鸡蛋", 144)]
    out = []
    for name, per100 in picks:
        if name == exclude:
            continue
        grams = round(kcal / per100 * 100 / 10) * 10
        if name == "鸡蛋":
            out.append(f"约 {max(1, round(grams / 50))} 个鸡蛋")
        else:
            out.append(f"约 {grams}g {name}")
    return out[:3]
