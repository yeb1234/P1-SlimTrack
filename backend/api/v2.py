"""v2 API — multi-tenant, authenticated, tenant-isolated endpoints.

This is the interview-focused surface. Key property: the authenticated
user_id comes ONLY from the JWT (via `current_user_id` dependency). Even if a
client sends a different user_id in the body or query string, it is ignored.
That single decision is what prevents cross-tenant data access.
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
from ..core.config import (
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


# ---------- Auth dependency ----------

def current_user_id(authorization: Optional[str] = Header(default=None)) -> str:
    """Extract and verify Bearer token; return the tenant's user_id."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing Bearer token")
    token = authorization.split(" ", 1)[1].strip()
    user_id = auth.verify_token(token)
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

    # Logout denylist lives in Redis (TTL = remaining token lifetime).
    # If Redis is down we fail open here: availability over strict revocation.
    revocation = cache_bootstrap.STATE.get("revocation")
    if revocation is not None:
        try:
            if revocation.is_revoked(token):
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token revoked")
        except HTTPException:
            raise
        except Exception:
            pass

    # A deleted account's token is still cryptographically valid until it
    # expires — JWT carries no state. Check that the tenant still exists,
    # cached for 60s so this is not a DB hit per request.
    if not _tenant_exists(user_id):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account no longer exists")
    _touch_seen(user_id)
    return user_id


def _touch_seen(user_id: str) -> None:
    """Record activity, throttled to one UPDATE per tenant per 5 minutes.

    Updating on every request would add a write to every read path. A 5-minute
    granularity is enough for "who is actually using this" and costs nothing
    measurable.
    """
    from backend.core import cache as cache_mod

    key = f"seen:{user_id}"
    if cache_mod.get(key):
        return
    cache_mod.set(key, 1, ttl=300)
    try:
        get_storage().users.touch(user_id)
    except Exception:
        pass


def _token_only(authorization: Optional[str] = Header(default=None)) -> str:
    """Verify the signature only — no tenant existence check.

    purge needs this: after a soft delete the tenant is `deleted`, so
    current_user_id would 401 the very call that finishes the job. The token is
    still cryptographically valid, and purge is idempotent and destructive only
    for its own user_id.
    """
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing Bearer token")
    user_id = auth.verify_token(authorization.split(" ", 1)[1].strip())
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
    return user_id


def _tenant_exists(user_id: str) -> bool:
    from backend.core import cache as cache_mod

    key = f"tenant:exists:{user_id}"
    cached = cache_mod.get(key)
    if cached is not None:
        return bool(cached)
    exists = get_storage().users.exists(user_id)
    cache_mod.set(key, exists, ttl=60)
    return exists


# ---------- Request / response models ----------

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
    # Today's diet/water snapshot from the client. Injected into the prompt for
    # this turn only; never stored in history (see agent.chat).
    user_context: Optional[str] = None
    # Deliberately NO user_id field. Identity is derived from the token.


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
    # user_id deliberately not accepted — tenant is derived from token.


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
    """Browser-backup payload. Tenant identity still comes from the JWT.

    Only the history series are accepted here; the profile is saved through the
    regular /profile path so field validation stays in one place.
    """

    weightLog: list[dict] = Field(default_factory=list)
    waterLog: dict[str, int] = Field(default_factory=dict)
    dietLog: dict[str, list[dict]] = Field(default_factory=dict)
    sleepLog: dict[str, dict] = Field(default_factory=dict)


# ---------- Agent registry (shared, bounded TTL+LRU) ----------

from ..agent.cache import get_agent as _agent_for, refresh as _refresh_agent, drop as _drop_agent


# ---------- Auth endpoints ----------

@router.post("/auth/register", response_model=TokenOut)
def register(body: RegisterIn):
    try:
        user_id, token = auth.create_user(body.username, body.password)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    # New tenant starts from a blank profile — never the demo skeleton.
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

    # A soft-deleted account keeps its rows (recoverable) but must not be able
    # to log back in — authenticate() only checks the password hash.
    record = get_storage().users.get_record(user_id)
    tenant_status = (record or {}).get("status", "active")
    if tenant_status != "active":
        audit("login_blocked", user_id, reason=tenant_status)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"账号状态为 {tenant_status}，无法登录",
        )

    # Login does not go through current_user_id, so record activity here —
    # otherwise a user who only ever re-authenticates shows last_seen_at=None.
    _touch_seen(user_id)
    audit("login_success", user_id, username=body.username)
    return TokenOut(access_token=token, user_id=user_id)


@router.post("/auth/logout")
def logout(authorization: Optional[str] = Header(default=None)):
    """Stateless JWT + denylist: the token is rejected until its exp passes."""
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


# ---------- Tenant-isolated business endpoints ----------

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
    """Soft-delete the caller's account.

    Two-stage on purpose. This call flips the tenant to `deleted`, which blocks
    login and invalidates issued tokens immediately, but leaves every row in
    place — a mistaken deletion is recoverable by an operator, and the audit
    trail still points at real data. The irreversible part is POST /me/purge.

    user_id comes from the token, so this can only ever affect the caller.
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
    # Remember the deletion so already-issued tokens stop working immediately
    # rather than at expiry.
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
    """Irreversibly erase the caller's data. Only valid after a soft delete.

    Requiring the soft delete first is a guard against an accidental call:
    by the time this runs, the account is already unusable, so the only thing
    lost is the ability to recover.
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
    event["user_id"] = user_id  # force tenant ownership; ignore any client-supplied id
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


# ---------- Data reset / browser-backup restore ----------

def _clean_day(value) -> Optional[str]:
    try:
        return datetime.fromisoformat(str(value)[:10]).date().isoformat()
    except (TypeError, ValueError):
        return None


@router.post("/me/reset")
def reset_me(user_id: str = Depends(current_user_id)):
    """Clear this tenant's health data while keeping the login credential.

    The browser asks for two confirmations before calling this. Deleting the
    profile row is deliberate: reloading `/snapshot` must not restore the old
    data and silently undo the reset.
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
    """Replace this tenant's history series with a validated browser backup.

    Profile fields are restored by the normal /profile call; this endpoint only
    owns weight/diet/water/sleep, which are otherwise easy to leave local-only.
    """
    if len(body.weightLog) > 1000 or len(body.dietLog) > 400 or len(body.sleepLog) > 400:
        raise HTTPException(status_code=413, detail="备份数据量超出限制")

    storage = get_storage()

    # Weight history is event-sourced; replace the weight events so reloads
    # cannot merge the old and imported series.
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


# ---------- AI report jobs (tenant-isolated, bounded concurrency) ----------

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
    """Start (or join) a report for the authenticated tenant.

    A completed report returns 200. If the global worker pool is busy, returns
    202 with `report_id`; poll GET /ai-health-report/{report_id}. The tenant id
    is never read from the body.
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
    """Global concurrency/cache counters for this process (interview observability)."""
    from ..agent.report import coordinator

    return {"user_id": user_id, "concurrency": coordinator.stats()}


@router.get("/ai-health-report/{report_id}")
def get_report_me(report_id: str, user_id: str = Depends(current_user_id)):
    from ..agent.report import coordinator

    job = coordinator.get(report_id, user_id=user_id)
    if job is None:
        raise HTTPException(status_code=404, detail="报告任务不存在或已过期")
    return job


# ---------- Observability (interview demo: show the cache is actually working) ----------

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
    """Preload this tenant's hot keys — first request after a deploy is fast."""
    before = cache_mod.stats()
    get_profile(user_id)
    build_user_snapshot(user_id)
    read_events(user_id)
    return {"success": True, "warmed_keys": 3, "before": before, "after": cache_mod.stats()}
