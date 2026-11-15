"""Prompts — reusable task templates that embed the user's real data.

A prompt is fetched on demand, so calling the backend here is safe: it only
runs when the client actually selects the prompt. If the backend is down we
fall back to a data-free template instead of failing the whole prompt.
"""

from . import service
from .context import resolve_user_id, today
from .server import mcp


def _safe(builder, uid: str) -> str:
    try:
        return builder(uid)
    except Exception:
        return "（当前无法读取数据，请先向用户询问基本情况）"


@mcp.prompt(title="今日复盘")
def daily_review(user_id: str = "") -> str:
    """按今日真实数据做一次复盘。"""
    uid = resolve_user_id(user_id)
    data = _safe(lambda u: service.build_daily_context(u, today()).summary, uid)
    return (
        f"请作为 SlimTrack 健康助手，基于下面的真实数据做今日复盘。\n\n"
        f"[数据]\n{data}\n\n"
        "要求：\n"
        "1) 先用一句话总结今天的状态；\n"
        "2) 指出 1-2 个做得好的地方；\n"
        "3) 指出 1 个最值得调整的点，并给出今晚就能执行的动作；\n"
        "4) 不要罗列所有数据，不要输出表格，控制在 200 字内。"
    )


@mcp.prompt(title="本周复盘")
def weekly_review(days: int = 7, user_id: str = "") -> str:
    """按最近 N 天的趋势做周复盘。"""
    uid = resolve_user_id(user_id)

    def build(u: str) -> str:
        weight = service.build_weight_trend(u, days).summary
        nutrition = service.build_nutrition_history(u, days).summary
        sleep = service.build_sleep_pattern(u, days).summary
        return f"[体重] {weight}\n[饮食] {nutrition}\n[睡眠] {sleep}"

    return (
        f"请基于最近 {days} 天的真实数据做周复盘。\n\n"
        f"[数据]\n{_safe(build, uid)}\n\n"
        "要求：先给结论（进步/停滞/退步），再给 3 条下周可执行动作，"
        "最后指出一个最可能被忽视的风险。不超过 300 字。"
    )


@mcp.prompt(title="饮食点评")
def meal_coach(food_description: str, user_id: str = "") -> str:
    """点评一段饮食描述，自动带上用户的忌口与过敏。"""
    uid = resolve_user_id(user_id)
    dietary = _safe(lambda u: service.build_dietary_constraints(u).summary, uid)
    return (
        f"用户描述：{food_description}\n"
        f"用户饮食约束：{dietary}\n\n"
        "请：1) 估算热量与三大营养素；2) 判断是否与其忌口/过敏冲突（冲突必须明确提醒）；"
        "3) 给 1-2 条具体替换或补充建议。语气自然，不超过 150 字。"
    )


@mcp.prompt(title="平台期突破")
def plateau_breakthrough(user_id: str = "") -> str:
    """体重停滞时的分析模板。"""
    uid = resolve_user_id(user_id)

    def build(u: str) -> str:
        weight = service.build_weight_trend(u, 30).summary
        nutrition = service.build_nutrition_history(u, 14).summary
        sleep = service.build_sleep_pattern(u, 14).summary
        return f"[体重] {weight}\n[饮食] {nutrition}\n[睡眠] {sleep}"

    return (
        "用户遇到体重平台期。请基于以下数据判断是真平台期还是记录问题，再给方案。\n\n"
        f"[数据]\n{_safe(build, uid)}\n\n"
        "要求：区分「水分波动」「摄入低估」「代谢适应」「睡眠/压力」四种可能，"
        "每种给出一个可验证的判断方法，最后给本周三条调整动作。不超过 350 字。"
    )
