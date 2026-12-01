"""v2 API：多租户、鉴权、租户隔离的端点。

这是面试重点展示面。关键属性：已认证的 user_id 只来自 JWT（通过
`current_user_id` 依赖）。即使客户端在 body 或查询串里传了别的 user_id，
也会被忽略。就是这一个决定挡住了跨租户数据访问。
"""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..core import auth
from ..core import cache as cache_mod
from ..agent.chat import SlimTrackAgent
from ..core.cache import bootstrap as cache_bootstrap
from ..core.identity import (
    current_user_id,
    token_only as _token_only,
    touch_seen as _touch_seen,
)
from ..core.config import (
    DEMO_LOGIN_ENABLED,
    DEMO_TENANT_ID,
    DEMO_TOKEN_TTL_SECONDS,
    REPORT_SYNC_WAIT_SECONDS,
    CHAT_MESSAGE_MAX_CHARS,
)
from ..db.data_store import (
    append_event,
    append_events_batch,
    build_user_data,
    build_user_snapshot,
    read_events,
)
from ..db.profiles import get_profile, save_profile, update_basic_metrics
from ..db.storage.defaults import blank_profile
from ..core.security import audit
from ..db.storage import get_storage

router = APIRouter(prefix="/api/v2", tags=["v2 · multi-tenant"])


# ---------- 请求 / 响应模型 ----------

class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=6, max_length=128)


class LoginIn(BaseModel):
    username: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=CHAT_MESSAGE_MAX_CHARS)
    # 客户端传来的今日饮食/饮水快照。只注入本轮提示词，
    # 绝不写入历史（见 agent.chat）。
    user_context: Optional[str] = None
    # 刻意不设 user_id 字段。身份只从 token 推导。


class ChatOut(BaseModel):
    reply: str
    action: Optional[dict] = None
    sources: list[dict] = Field(default_factory=list)
    user_id: str
    awaiting_reply: bool = False
    hitl_category: Optional[str] = None


class ProfileOut(BaseModel):
    user_id: str
    profile: dict


class MetricsIn(BaseModel):
    data: dict


class EventIn(BaseModel):
    event_type: str
    payload: dict = Field(default_factory=dict)
    event_time: Optional[str] = None
    source: str = "frontend"
    # 刻意不接受 user_id —— 租户只从 token 推导。


class NutritionLogIn(BaseModel):
    date: str = Field(min_length=10, max_length=10)
    meal_type: str = Field(min_length=1, max_length=32)
    foods: list[dict] = Field(default_factory=list)
    water_ml: int = 0
    notes: str = ""


class SleepLogIn(BaseModel):
    date: str = Field(min_length=10, max_length=10)
    sleep_hours: float
    quality: str = ""
    bed_time: str = ""
    wake_time: str = ""
    notes: str = ""


class RestoreIn(BaseModel):
    """浏览器备份 payload。租户身份仍然来自 JWT。

    这里只接收历史序列；档案字段走常规 /profile 路径保存，字段校验只留
    一处。
    """

    weightLog: list[dict] = Field(default_factory=list)
    waterLog: dict[str, int] = Field(default_factory=dict)
    dietLog: dict[str, list[dict]] = Field(default_factory=dict)
    sleepLog: dict[str, dict] = Field(default_factory=dict)


# ---------- Agent 注册表（共享，有界 TTL + LRU） ----------

from ..agent.cache import get_agent as _agent_for, refresh as _refresh_agent, drop as _drop_agent


# ---------- 鉴权端点 ----------

@router.post("/auth/register", response_model=TokenOut)
def register(body: RegisterIn):
    try:
        user_id, token = auth.create_user(body.username, body.password)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    # 新租户从空白档案开始，绝不用 demo 骨架。
    save_profile(user_id, blank_profile())
    audit("register", user_id, username=body.username)
    get_storage().users.record_audit(user_id, "register", {"username": body.username})
    _touch_seen(user_id)
    return TokenOut(access_token=token, user_id=user_id)


@router.post("/auth/login", response_model=TokenOut)
def login(body: LoginIn):
    token = auth.authenticate(body.username, body.password)
    if not token:
        audit("login_failed", username=body.username)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    user_id = auth.verify_token(token)

    # 软删除账号保留数据行（可恢复），但不能
    # 重新登录——authenticate() 只校验密码哈希。
    record = get_storage().users.get_record(user_id)
    tenant_status = (record or {}).get("status", "active")
    if tenant_status != "active":
        audit("login_blocked", user_id, reason=tenant_status)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"账号状态为 {tenant_status}，无法登录",
        )

    # 登录不走 current_user_id，所以在这里记录活跃时间——
    # 否则只做重新登录的用户 last_seen_at 会一直是 None。
    _touch_seen(user_id)
    audit("login_success", user_id, username=body.username)
    return TokenOut(access_token=token, user_id=user_id)


@router.post("/auth/demo", response_model=TokenOut)
def demo_login():
    """为公开演示签发短期、demo 范围的 token。

    这不是登录绕过：token 只能访问配置好的 demo 租户，带 ``scope=demo``
    （v2 账号路由会拒绝），并且和其他 /auth 端点一样受限流。生产可用
    ``DEMO_LOGIN_ENABLED=false`` 关掉，强制真实账号。
    """
    if not DEMO_LOGIN_ENABLED:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="演示登录未启用")
    token = auth.issue_token(DEMO_TENANT_ID, ttl=DEMO_TOKEN_TTL_SECONDS, scope="demo")
    audit("demo_login", DEMO_TENANT_ID)
    return TokenOut(access_token=token, user_id=DEMO_TENANT_ID)


@router.post("/auth/logout")
def logout(authorization: Optional[str] = Header(default=None)):
    """无状态 JWT + 黑名单：token 在 exp 之前都会被拒绝。"""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing Bearer token")
    token = authorization.split(" ", 1)[1].strip()
    user_id = auth.verify_token(token)
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
    revocation = cache_bootstrap.STATE.get("revocation")
    if revocation is None:
        return {"success": False, "revoked": False, "reason": "revocation store unavailable (L1-only mode)"}
    ttl = auth.token_remaining_seconds(token)
    revocation.revoke(token, ttl)
    audit("logout", user_id, ttl=ttl)
    return {"success": True, "revoked": True, "denylist_ttl_seconds": ttl}


@router.get("/me")
def me(user_id: str = Depends(current_user_id)):
    return {"user_id": user_id, "username": next(
        (u["username"] for u in auth.list_users() if u["user_id"] == user_id), None
    )}


# ---------- 租户隔离的业务端点 ----------

@router.post("/chat", response_model=ChatOut)
def chat(body: ChatIn, user_id: str = Depends(current_user_id)):
    from backend.core.quotas import LLM_CALLS_PER_DAY, llm_quota

    allowed, _used, limit = llm_quota(user_id)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"今日 AI 调用已达上限（{limit} 次），明天 00:00 重置；记录类接口不受影响",
        )
    result = _agent_for(user_id).chat(body.message, context=body.user_context)
    return ChatOut(
        reply=result.get("reply", ""),
        action=result.get("action"),
        sources=result.get("sources", []),
        user_id=user_id,
        awaiting_reply=bool(result.get("awaiting_reply")),
        hitl_category=result.get("hitl_category"),
    )


@router.delete("/me")
def delete_account(user_id: str = Depends(current_user_id)):
    """软删除调用方账号。

    刻意分两阶段。这一步把租户标成 `deleted`，立即阻止登录并让已签发 token
    失效，但所有数据行都保留——误删可由运维恢复，审计记录也仍指向真实数据。
    不可逆的部分是 POST /me/purge。

    user_id 来自 token，所以只会影响调用方自己。
    """
    from backend.core import cache as cache_mod
    from backend.db.storage import get_storage

    storage = get_storage()
    record = storage.users.get_record(user_id)
    if not record:
        raise HTTPException(status_code=404, detail="账号不存在")
    if record.get("status") == "deleted":
        return {"deleted": True, "user_id": user_id, "already_deleted": True}

    event_count = storage.events.count(user_id)
    storage.users.set_status(user_id, "deleted")
    storage.users.record_audit(user_id, "account_deleted", {"events": event_count})

    cache_mod.invalidate_user(user_id)
    # 记住这次删除，让已签发的 token 立即失效，
    # 而不是等到过期。
    cache_mod.set(f"tenant:exists:{user_id}", False, ttl=3600)
    _drop_agent(user_id)
    return {
        "deleted": True,
        "soft": True,
        "user_id": user_id,
        "events_retained": event_count,
        "next": "数据仍保留；如需不可恢复地清除，调用 POST /api/v2/me/purge",
    }


@router.post("/me/purge")
def purge_account(user_id: str = Depends(_token_only)):
    """不可逆地清除调用方数据。只有软删除之后才允许。

    要求先软删除，是防误触：走到这一步时账号已经不可用，再丢的只是恢复
    能力。
    """
    from backend.core import cache as cache_mod
    from backend.db.storage import get_storage

    storage = get_storage()
    record = storage.users.get_record(user_id)
    if not record:
        raise HTTPException(status_code=404, detail="账号不存在")
    if record.get("status") != "deleted":
        raise HTTPException(
            status_code=400,
            detail="请先调用 DELETE /api/v2/me 注销，再执行物理清理",
        )

    removed = storage.events.count(user_id)
    storage.events.replace(user_id, [])
    storage.nutrition.clear(user_id)
    storage.sleep.clear(user_id)
    storage.conversations.clear(user_id)
    storage.profiles.delete(user_id)
    storage.users.purge(user_id)

    cache_mod.invalidate_user(user_id)
    cache_mod.set(f"tenant:exists:{user_id}", False, ttl=3600)
    _drop_agent(user_id)
    return {"purged": True, "user_id": user_id, "events_removed": removed}


@router.get("/profile", response_model=ProfileOut)
def get_profile_me(user_id: str = Depends(current_user_id)):
    return ProfileOut(user_id=user_id, profile=get_profile(user_id))


@router.put("/profile", response_model=ProfileOut)
def update_profile_me(body: MetricsIn, user_id: str = Depends(current_user_id)):
    profile = update_basic_metrics(user_id, body.data)
    _refresh_agent(user_id)
    return ProfileOut(user_id=user_id, profile=profile)


@router.get("/snapshot")
def get_snapshot_me(user_id: str = Depends(current_user_id)):
    return {
        "user_id": user_id,
        "snapshot": build_user_snapshot(user_id),
        "data": build_user_data(user_id),
    }


@router.post("/nutrition-log")
def create_nutrition_me(body: NutritionLogIn, user_id: str = Depends(current_user_id)):
    entry = get_storage().nutrition.append(user_id, body.model_dump())
    return {"success": True, "entry": entry, "user_id": user_id}


@router.post("/sleep-log")
def create_sleep_me(body: SleepLogIn, user_id: str = Depends(current_user_id)):
    if body.sleep_hours <= 0 or body.sleep_hours > 24:
        raise HTTPException(status_code=400, detail="sleep_hours must be 0-24")
    entry = get_storage().sleep.append(user_id, body.model_dump())
    return {"success": True, "entry": entry, "user_id": user_id}


@router.post("/events")
def create_event_me(body: EventIn, user_id: str = Depends(current_user_id)):
    event = {
        "event_type": body.event_type,
        "payload": body.payload,
        "event_time": body.event_time,
        "source": body.source,
    }
    event["user_id"] = user_id  # 强制租户归属；忽略客户端传来的 id
    return {"success": True, "event": append_event(user_id, event)}


@router.post("/demos/{demo_id}/load")
def load_demo_me(demo_id: str, user_id: str = Depends(current_user_id)):
    from ..domain.scenarios import load_scenario

    try:
        return load_scenario(demo_id, user_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"未知场景：{demo_id}")


@router.get("/events")
def list_events_me(user_id: str = Depends(current_user_id)):
    return {"user_id": user_id, "events": read_events(user_id)}


# ---------- 数据重置 / 浏览器备份恢复 ----------

def _clean_day(value) -> Optional[str]:
    try:
        return datetime.fromisoformat(str(value)[:10]).date().isoformat()
    except (TypeError, ValueError):
        return None


@router.post("/me/reset")
def reset_me(user_id: str = Depends(current_user_id)):
    """清空当前租户的健康数据，但保留登录凭证。

    浏览器调用前会让用户确认两次。刻意删掉档案行：重载 `/snapshot` 时不能
    把旧数据又恢复回来，悄悄撤销这次重置。
    """
    storage = get_storage()
    storage.profiles.merge(user_id, blank_profile())
    storage.nutrition.clear(user_id)
    storage.sleep.clear(user_id)
    storage.events.replace(user_id, [])
    storage.conversations.clear(user_id)
    cache_mod.invalidate_user(user_id)
    return {"success": True, "user_id": user_id}


@router.post("/me/restore")
def restore_me(body: RestoreIn, user_id: str = Depends(current_user_id)):
    """用校验过的浏览器备份替换当前租户的历史序列。

    档案字段由常规 /profile 调用恢复；这个端点只负责体重/饮食/饮水/睡眠，
    否则这些数据很容易只留在本地。
    """
    if len(body.weightLog) > 1000 or len(body.dietLog) > 400 or len(body.sleepLog) > 400:
        raise HTTPException(status_code=413, detail="备份数据量超出限制")

    storage = get_storage()

    # 体重历史是事件溯源；替换体重事件，避免重载后
    # 新旧序列被合并。
    weights: dict[str, float] = {}
    for row in body.weightLog:
        day = _clean_day(row.get("date"))
        if not day:
            continue
        try:
            value = float(row.get("w") if row.get("w") is not None else row.get("value_kg"))
        except (TypeError, ValueError):
            continue
        if 20 <= value <= 400:
            weights[day] = value

    storage.events.replace(user_id, [])
    if weights:
        events = [
            {
                "event_type": "weight_recorded",
                "event_time": f"{day}T08:00:00+08:00",
                "source": "backup_restore",
                "payload": {"value_kg": value, "date": day},
            }
            for day, value in sorted(weights.items())
        ]
        append_events_batch(user_id, events)

    storage.nutrition.clear(user_id)
    for day, meals in body.dietLog.items():
        clean = _clean_day(day)
        if not clean or not isinstance(meals, list):
            continue
        for meal in meals[:10]:
            if not isinstance(meal, dict):
                continue
            meal_type = str(meal.get("mealType") or meal.get("meal_type") or "").strip()
            foods = meal.get("foods") if isinstance(meal.get("foods"), list) else []
            if not meal_type or not foods:
                continue
            water_ml = 0
            try:
                water_ml = max(0, min(10000, int(meal.get("water_ml") or 0)))
            except (TypeError, ValueError):
                water_ml = 0
            storage.nutrition.append(user_id, {
                "date": clean,
                "meal_type": meal_type[:32],
                "foods": foods,
                "water_ml": water_ml,
                "notes": "",
            })

    for day, ml in body.waterLog.items():
        clean = _clean_day(day)
        if not clean:
            continue
        try:
            water_ml = max(0, min(10000, int(ml)))
        except (TypeError, ValueError):
            continue
        storage.nutrition.append(user_id, {
            "date": clean,
            "meal_type": "water",
            "foods": [],
            "water_ml": water_ml,
            "notes": "",
        })

    storage.sleep.clear(user_id)
    for day, row in body.sleepLog.items():
        clean = _clean_day(day)
        if not clean or not isinstance(row, dict):
            continue
        try:
            hours = float(row.get("hours") or row.get("sleep_hours") or 0)
        except (TypeError, ValueError):
            continue
        if not (0 < hours <= 24):
            continue
        storage.sleep.append(user_id, {
            "date": clean,
            "sleep_hours": hours,
            "quality": str(row.get("quality") or ""),
            "bed_time": str(row.get("bed_time") or ""),
            "wake_time": str(row.get("wake_time") or ""),
            "notes": "",
        })

    cache_mod.invalidate_user(user_id)
    return {
        "success": True,
        "user_id": user_id,
        "weights": len(weights),
        "diet_days": len(body.dietLog),
        "water_days": len(body.waterLog),
        "sleep_days": len(body.sleepLog),
    }


# ---------- AI 报告任务（租户隔离，有界并发） ----------

class ReportIn(BaseModel):
    detailed: bool = False
    metrics: Optional[dict] = None
    user_context: Optional[str] = None
    base_report: Optional[str] = None
    idempotency_key: Optional[str] = None


def _report_error(exc) -> HTTPException:
    return HTTPException(
        status_code=getattr(exc, "status_code", 500),
        detail=getattr(exc, "message", str(exc)),
        headers=(
            {"Retry-After": str(exc.retry_after)}
            if getattr(exc, "retry_after", 0) else None
        ),
    )


@router.post("/ai-health-report")
def create_report_me(body: ReportIn, user_id: str = Depends(current_user_id)):
    """为已认证租户启动（或加入）一份报告。

    报告完成返回 200。全局 worker 池忙时返回 202 和 `report_id`，再轮询
    GET /ai-health-report/{report_id}。租户 id 绝不从 body 读取。
    """
    from ..agent.report import ReportError, generate_report

    try:
        result = generate_report(
            user_id,
            detailed=body.detailed,
            metrics=body.metrics,
            user_context=body.user_context,
            base_report=body.base_report,
            wait_seconds=REPORT_SYNC_WAIT_SECONDS,
        )
    except ReportError as exc:
        raise _report_error(exc)

    if result.get("status") in ("queued", "running"):
        return JSONResponse(status_code=202, content=result)
    return result


@router.get("/ai-health-report/stats")
def report_stats_me(user_id: str = Depends(current_user_id)):
    """当前进程的全局并发/缓存计数（面试可观测性）。"""
    from ..agent.report import coordinator

    return {"user_id": user_id, "concurrency": coordinator.stats()}


@router.get("/ai-health-report/{report_id}")
def get_report_me(report_id: str, user_id: str = Depends(current_user_id)):
    from ..agent.report import coordinator

    job = coordinator.get(report_id, user_id=user_id)
    if job is None:
        raise HTTPException(status_code=404, detail="报告任务不存在或已过期")
    return job


# ---------- 可观测性（面试演示：证明缓存真的在工作） ----------

@router.get("/cache/stats")
def cache_stats(user_id: str = Depends(current_user_id)):
    return {
        "user_id": user_id,
        "cache": cache_mod.stats(),
        "redis": cache_bootstrap.snapshot(),
        "storage": get_storage().health(),
    }


@router.post("/cache/warmup")
def cache_warmup(user_id: str = Depends(current_user_id)):
    """预热当前租户的热点 key——部署后的第一个请求更快。"""
    before = cache_mod.stats()
    get_profile(user_id)
    build_user_snapshot(user_id)
    read_events(user_id)
    return {"success": True, "warmed_keys": 3, "before": before, "after": cache_mod.stats()}
