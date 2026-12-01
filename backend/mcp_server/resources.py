"""Resources — read-only context a client can attach before the conversation.

Rule of thumb: if the data is "background the model should always see", expose
it as a Resource; if it answers a question the model chooses to ask, expose it
as a read tool. Both are backed by the same service layer.
"""

import json

from . import service
from .context import resolve_date, resolve_user_id
from .server import mcp


def _dump(obj) -> str:
    if hasattr(obj, "model_dump"):
        obj = obj.model_dump()
    return json.dumps(obj, ensure_ascii=False, indent=2)


@mcp.resource("slimtrack://health", name="backend_health",
              description="SlimTrack 后端与数据库的就绪状态", mime_type="application/json")
def backend_health() -> str:
    data = service.client().get("/ready")
    return _dump({
        "status": data.get("status"),
        "storage": (data.get("storage") or {}).get("backend"),
        "rls_enforced": (data.get("storage") or {}).get("rls_enforced"),
        "cache_l2": ((data.get("cache") or {}).get("l2") or {}).get("level"),
    })


@mcp.resource("slimtrack://users/{user_id}/profile", name="user_profile",
              description="用户档案：身高体重目标、活动水平、运动/产品偏好、风险备注",
              mime_type="application/json")
def user_profile(user_id: str) -> str:
    uid = resolve_user_id(user_id)
    return _dump(service.profile_brief(uid))


@mcp.resource("slimtrack://users/{user_id}/today", name="today_context",
              description="今日全貌：体重、摄入、饮水、睡眠、目标进度、风险提示",
              mime_type="application/json")
def today_context(user_id: str) -> str:
    uid = resolve_user_id(user_id)
    from .context import today
    return _dump(service.build_daily_context(uid, today()))


@mcp.resource("slimtrack://users/{user_id}/dietary", name="dietary_constraints",
              description="饮食约束：忌口、替代、过敏、禁忌、偏好", mime_type="application/json")
def dietary_constraints(user_id: str) -> str:
    return _dump(service.build_dietary_constraints(resolve_user_id(user_id)))


@mcp.resource("slimtrack://users/{user_id}/weight/{days}", name="weight_trend",
              description="体重趋势（按天去重），含总变化与每周速率", mime_type="application/json")
def weight_trend(user_id: str, days: str) -> str:
    uid = resolve_user_id(user_id)
    try:
        n = int(days)
    except (TypeError, ValueError):
        n = 30
    return _dump(service.build_weight_trend(uid, n))


@mcp.resource("slimtrack://users/{user_id}/nutrition/{date}", name="nutrition_day",
              description="某日饮食明细与汇总", mime_type="application/json")
def nutrition_day(user_id: str, date: str) -> str:
    uid, day = resolve_user_id(user_id), resolve_date(date)
    state = service.nutrition_state(uid, day)
    raw = service.client(uid).get("/nutrition-summary", {"user_id": uid, "date": day})
    return _dump({
        "date": day,
        "summary": state.model_dump(),
        "entries": raw.get("entries", []),
    })


@mcp.resource("slimtrack://users/{user_id}/sleep/{date}", name="sleep_day",
              description="某日睡眠记录", mime_type="application/json")
def sleep_day(user_id: str, date: str) -> str:
    uid, day = resolve_user_id(user_id), resolve_date(date)
    state = service.sleep_state(uid, day)
    raw = service.client(uid).get("/sleep-summary", {"user_id": uid, "date": day})
    return _dump({"summary": state.model_dump(), "entries": raw.get("entries", [])})
