"""Prompts — reusable task templates that embed the user's real data.

A prompt is fetched on demand, so calling the backend here is safe: it only
runs when the client actually selects the prompt. If the backend is down we
fall back to a data-free template instead of failing the whole prompt.
"""

from . import service
from ..domain.content import render_prompt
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
    return render_prompt("mcp.daily_review", data=data)


@mcp.prompt(title="本周复盘")
def weekly_review(days: int = 7, user_id: str = "") -> str:
    """按最近 N 天的趋势做周复盘。"""
    uid = resolve_user_id(user_id)

    def build(u: str) -> str:
        weight = service.build_weight_trend(u, days).summary
        nutrition = service.build_nutrition_history(u, days).summary
        sleep = service.build_sleep_pattern(u, days).summary
        return f"[体重] {weight}\n[饮食] {nutrition}\n[睡眠] {sleep}"

    return render_prompt("mcp.weekly_review", days=days, data=_safe(build, uid))


@mcp.prompt(title="饮食点评")
def meal_coach(food_description: str, user_id: str = "") -> str:
    """点评一段饮食描述，自动带上用户的忌口与过敏。"""
    uid = resolve_user_id(user_id)
    dietary = _safe(lambda u: service.build_dietary_constraints(u).summary, uid)
    return render_prompt("mcp.meal_coach", food_description=food_description, dietary=dietary)


@mcp.prompt(title="平台期突破")
def plateau_breakthrough(user_id: str = "") -> str:
    """体重停滞时的分析模板。"""
    uid = resolve_user_id(user_id)

    def build(u: str) -> str:
        weight = service.build_weight_trend(u, 30).summary
        nutrition = service.build_nutrition_history(u, 14).summary
        sleep = service.build_sleep_pattern(u, 14).summary
        return f"[体重] {weight}\n[饮食] {nutrition}\n[睡眠] {sleep}"

    return render_prompt("mcp.plateau_breakthrough", data=_safe(build, uid))
