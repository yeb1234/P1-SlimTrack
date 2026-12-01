"""SlimTrack Backend — FastAPI server with LangChain AI agent."""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from typing import Optional, List

from backend.core.config import (HOST, PORT, CORS_ALLOW_ORIGINS, RATE_LIMIT_PER_MINUTE,
                            AUTH_RATE_LIMIT_PER_MINUTE, REPORT_SYNC_WAIT_SECONDS,
                            CHAT_MESSAGE_MAX_CHARS, CHAT_CONTEXT_MAX_CHARS)
from backend.agent.chat import SlimTrackAgent, LLM_UNAVAILABLE
from backend.db.profiles import get_profile, save_profile, update_basic_metrics
from backend.db.data_store import (
    append_event,
    append_events_batch,
    build_user_snapshot,
    read_events,
    update_profile_section,
)
from backend.core.security import (
    RateLimitMiddleware, SecurityHeadersMiddleware, StaticCacheMiddleware,
)
from backend.core import metrics
from backend.agent import tracing
from backend.core.cache.bootstrap import init_cache
from backend.db.storage import get_storage
from backend.version import APP_NAME, APP_VERSION, version_info
from datetime import date as _date


def _require_iso_date(value: str, field: str = "date") -> str:
    """Reject malformed dates at the edge instead of storing junk rows."""
    try:
        _date.fromisoformat(value)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail=f"{field} must be YYYY-MM-DD")
    return value

# Bootstrap cache tiers first: the rate limiter shares the Redis connection
# so quotas stay consistent across replicas. Degrades to L1-only if Redis is down.
CACHE_STATE = init_cache()

from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(_app):
    """Warm storage on startup, release it on shutdown.

    Storage is lazy: schema DDL, role bootstrap and index creation run on first
    access. That means the first request after a cold start pays for it —
    measured 311ms on /ready — and on a rolling deploy every new instance hands
    that cost to whichever user arrives first. Do it here instead.

    Shutdown closes the Postgres pool and all Redis clients; without it the
    process exits with unclosed pools (log warnings, leaking connections).
    """
    # Configure logging before anything else emits a line.
    from backend.core.logging import setup_logging
    setup_logging()

    # Observability is best-effort: a missing key or a stopped Langfuse must
    # never stop the API from serving health data.
    tracing.startup()

    try:
        from backend.db.storage import get_storage
        get_storage()
        # First boot after the content_versions migration: seed the reviewed
        # files as v1 so the database and repository agree. Never overwrites an
        # already active prompt.
        from backend.domain.content import bootstrap
        bootstrap()
    except Exception as exc:          # never block startup on this
        print(f"[startup] storage warmup failed: {exc}")

    yield
    tracing.shutdown()
    try:
        from backend.core import cache
        cache.detach_l2()
    except Exception:
        pass
    for role in ("limiter", "revocation"):
        client = getattr(CACHE_STATE.get(role), "client", None)
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
    try:
        from backend.db.storage import get_storage
        pool = getattr(get_storage(), "pool", None)
        if pool is not None:
            pool.close()
    except Exception:
        pass


app = FastAPI(title=f"{APP_NAME} AI Backend", version=APP_VERSION, lifespan=lifespan)

# Security headers + rate limiting (order: last added runs first).
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    RateLimitMiddleware,
    # auth_max 30/min: still far below what credential stuffing needs, but high
    # enough that a test suite registering a dozen tenants in a row does not
    # trip it (10/min did).
    max_requests=RATE_LIMIT_PER_MINUTE, window_seconds=60,
    auth_max=AUTH_RATE_LIMIT_PER_MINUTE,
    remote_limiter=CACHE_STATE.get("limiter"),
)

# CORS: explicit allowlist from env. "*" + credentials is an unsafe combo,
# so the demo defaults to localhost origins and production sets its domain.
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOW_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
app.add_middleware(StaticCacheMiddleware)
# Registered last so it wraps everything: 4xx/5xx and rate-limited responses
# are measured too.
app.add_middleware(metrics.MetricsMiddleware)
# Inside GZip, outside Metrics: duration covers rate limiting and static files,
# and the gzip cost stays out of the measurement.
from backend.core.request_log import RequestLogMiddleware  # noqa: E402
app.add_middleware(RequestLogMiddleware)
# Outermost: compress on the way out. app.js + chart.umd.js + the HTML page are
# ~550KB uncompressed on first load; gzip takes that to roughly a quarter.
# In production the gateway also compresses, but local runs and direct-to-app
# clients get it here.
from fastapi.middleware.gzip import GZipMiddleware  # noqa: E402
app.add_middleware(GZipMiddleware, minimum_size=1024)

# v2 multi-tenant authenticated API (interview-focused surface)
from backend.api.v2 import router as v2_router
app.include_router(v2_router)

# v1 now uses the same signed identity as v2. The token wins over any body or
# path user_id; production rejects an anonymous account-scoped call.
from backend.core.identity import (
    v1_body_user, v1_path_user, v1_token_user, v1_optional_user_id,
)
from backend.core import identity as identity_mod

# Device ingestion contract for future scale/band integrations. Identity is
# still the user's Bearer token; the router never trusts a body user_id.
from backend.api.devices import router as device_router
app.include_router(device_router)

# Admin surface: disabled unless ADMIN_TOKEN is set
from backend.api.admin import router as admin_router
app.include_router(admin_router)

# Agent instances: bounded TTL+LRU registry shared with api_v2
from backend.agent.cache import get_agent
from backend.agent import cache as agent_cache


# ─── Request/Response Models ───


class ChatRequest(BaseModel):
    user_id: str = "default"
    message: str = Field(min_length=1, max_length=CHAT_MESSAGE_MAX_CHARS)
    # Optional metrics sync from frontend
    metrics: Optional[dict] = None
    # User context from frontend (profile data, diet logs, water logs)
    user_context: Optional[str] = Field(default=None, max_length=CHAT_CONTEXT_MAX_CHARS)


class ChatResponse(BaseModel):
    reply: str
    action: Optional[dict] = None
    sources: list[dict] = Field(default_factory=list)
    # True when the reply is a degraded notice rather than a model answer.
    # Still a 200 so the UI shows the sentence; this field is what lets
    # callers and monitoring tell the two apart.
    degraded: bool = False
    # HITL: the bot asked a clarifying question and is waiting for the next
    # user message. The frontend only needs this to adjust the input hint.
    awaiting_reply: bool = False
    hitl_category: Optional[str] = None


class ProfileRequest(BaseModel):
    user_id: str = "default"
    data: dict


class ProfileResponse(BaseModel):
    success: bool
    profile: dict


class DataSectionRequest(BaseModel):
    user_id: str = "default"
    data: dict


class UserEventRequest(BaseModel):
    user_id: str = "default"
    event_type: str
    event_time: Optional[str] = None
    source: str = "api"
    payload: dict = {}
    confidence: Optional[float] = None
    warnings: List[str] = []


class UserEventsBatchRequest(BaseModel):
    user_id: str = "default"
    events: List[dict]


# ─── Routes ───


@app.get("/health")
def health_check():
    """Liveness: process is up. Deliberately dependency-free and cheap."""
    return {"status": "ok", "service": "SlimTrack AI Backend"}


@app.get("/version")
def version_check():
    """Product version, independent from /api/v1 and /api/v2 route versions."""
    return version_info()


@app.get("/metrics")
def prometheus_metrics():
    """Prometheus scrape endpoint (text exposition format 0.0.4)."""
    from fastapi.responses import PlainTextResponse
    return PlainTextResponse(
        metrics.render(), media_type="text/plain; version=0.0.4; charset=utf-8"
    )


@app.get("/ready")
def readiness():
    """Readiness: dependencies (Postgres / Redis) are actually usable."""
    from fastapi.responses import JSONResponse
    from backend.core.cache import stats as cache_stats
    from backend.core.cache import bootstrap as cache_bootstrap
    from backend.db.storage import get_storage

    storage = get_storage().health()
    ready = storage.get("status") == "ok"
    body = {
        "status": "ready" if ready else "degraded",
        "storage": storage,
        "cache": cache_stats(),
        "redis_roles": cache_bootstrap.snapshot(),
        "tracing": tracing.status(),
    }
    if not ready:
        return JSONResponse(status_code=503, content=body)
    return body


# ─── NUTRITION LOG ───
class NutritionEntry(BaseModel):
    user_id: str = "default"
    date: str  # YYYY-MM-DD
    meal_type: str  # breakfast, lunch, dinner, snack
    foods: list = []  # [{name, amount, unit, kcal, protein, carbs, fat}]
    water_ml: int = 0
    notes: str = ""

def _nutrition_totals(entries: list[dict]) -> dict:
    def food_sum(key):
        return sum(
            sum(float(f.get(key) or 0) for f in e.get("foods") or [])
            for e in entries
        )
    return {
        "kcal": round(food_sum("kcal")),
        "protein": round(food_sum("protein"), 1),
        "carbs": round(food_sum("carbs"), 1),
        "fat": round(food_sum("fat"), 1),
        "water_ml": sum(int(e.get("water_ml") or 0) for e in entries),
    }


@app.post("/nutrition-log")
def log_nutrition(entry: NutritionEntry, token_user: Optional[str] = Depends(v1_token_user)):
    """Log a meal/nutrition entry (Postgres-backed, atomic per row)."""
    user_id = v1_body_user(entry.user_id, token_user)
    if not entry.foods and entry.water_ml <= 0:
        raise HTTPException(status_code=400, detail="foods list cannot be empty unless water_ml is set")
    _require_iso_date(entry.date)
    if entry.water_ml < 0:
        raise HTTPException(status_code=400, detail="water_ml must be >= 0")

    get_storage().nutrition.append(user_id, {
        "date": entry.date,
        "meal_type": entry.meal_type,
        "foods": entry.foods,
        "water_ml": entry.water_ml,
        "notes": entry.notes,
    })
    entries = get_storage().nutrition.list_by_date(user_id, entry.date)
    return {"success": True, "daily_summary": _nutrition_totals(entries)}

@app.get("/nutrition-summary")
def get_nutrition_summary(user_id: str = "default", date: str = "",
                          token_user: Optional[str] = Depends(v1_token_user)):
    """Get nutrition summary for a specific date."""
    user_id = v1_body_user(user_id, token_user)
    if not date:
        date = _date.today().isoformat()
    _require_iso_date(date)
    entries = get_storage().nutrition.list_by_date(user_id, date)
    return {"success": True, "entries": entries, "daily_summary": _nutrition_totals(entries)}


# ─── SLEEP LOG ───
class SleepEntry(BaseModel):
    user_id: str = "default"
    date: str  # YYYY-MM-DD
    sleep_hours: float
    quality: str = ""  # good / fair / poor
    bed_time: str = ""  # HH:MM
    wake_time: str = ""  # HH:MM
    notes: str = ""

def _sleep_summary(entries: list[dict]) -> dict:
    latest = entries[-1] if entries else {}
    return {
        "sleep_hours": latest.get("sleep_hours", 0),
        "quality": latest.get("quality", ""),
        "bed_time": latest.get("bed_time", ""),
        "wake_time": latest.get("wake_time", ""),
        "entries_today": len(entries),
    }


@app.post("/sleep-log")
def log_sleep(entry: SleepEntry, token_user: Optional[str] = Depends(v1_token_user)):
    """Log a sleep entry (Postgres-backed)."""
    user_id = v1_body_user(entry.user_id, token_user)
    if entry.sleep_hours <= 0 or entry.sleep_hours > 24:
        raise HTTPException(status_code=400, detail="sleep_hours must be 0-24")
    _require_iso_date(entry.date)

    get_storage().sleep.append(user_id, {
        "date": entry.date,
        "sleep_hours": entry.sleep_hours,
        "quality": entry.quality,
        "bed_time": entry.bed_time,
        "wake_time": entry.wake_time,
        "notes": entry.notes,
    })
    entries = get_storage().sleep.list_by_date(user_id, entry.date)
    return {"success": True, "sleep_summary": _sleep_summary(entries)}

@app.get("/sleep-summary")
def get_sleep_summary(user_id: str = "default", date: str = "",
                      token_user: Optional[str] = Depends(v1_token_user)):
    """Get sleep summary for a specific date."""
    user_id = v1_body_user(user_id, token_user)
    if not date:
        date = _date.today().isoformat()
    _require_iso_date(date)
    entries = get_storage().sleep.list_by_date(user_id, date)
    return {"success": True, "entries": entries, "sleep_summary": _sleep_summary(entries)}


# ─── WEIGHT RECOMMENDATION ───
class WeightRecRequest(BaseModel):
    height: float  # cm
    weight: float  # kg
    age: int
    gender: str = "male"
    activity_level: str = "moderate"

@app.post("/recommend-weight")
def recommend_weight(req: WeightRecRequest):
    """Calculate recommended weight range based on scientific formulas."""
    if not (100 <= req.height <= 250):
        raise HTTPException(status_code=400, detail="height must be 100-250 cm")
    if not (20 <= req.weight <= 300):
        raise HTTPException(status_code=400, detail="weight must be 20-300 kg")
    if not (10 <= req.age <= 120):
        raise HTTPException(status_code=400, detail="age must be 10-120")
    h = req.height / 100  # meters
    
    # 1. Standard BMI-based ideal weight (BMI 22)
    ideal_bmi_22 = 22 * h * h
    
    # 2. Hamwi formula
    if req.gender == "male":
        hamwi = 48 + 1.1 * (req.height - 152.4)
    else:
        hamwi = 45.5 + 0.9 * (req.height - 152.4)
    
    # 3. Devine formula
    if req.gender == "male":
        devine = 50 + 0.9 * (req.height - 152.4)
    else:
        devine = 45.5 + 0.9 * (req.height - 152.4)
    
    # 4. Robinson formula
    if req.gender == "male":
        robinson = 52 + 0.75 * (req.height - 152.4)
    else:
        robinson = 49 + 0.667 * (req.height - 152.4)
    
    # 5. Miller formula
    if req.gender == "male":
        miller = 56.2 + 0.56 * (req.height - 152.4)
    else:
        miller = 53.1 + 0.535 * (req.height - 152.4)
    
    # Standard weight (average of formulas)
    standard_weight = round((ideal_bmi_22 + hamwi + devine + robinson + miller) / 5, 1)
    
    # Healthy BMI range (18.5 - 24.9)
    min_healthy = round(18.5 * h * h, 1)
    max_healthy = round(24.9 * h * h, 1)
    
    # For overweight individuals: a more easily achievable target (10% reduction from current)
    current_bmi = req.weight / (h * h)
    threshold = 24.0 * h * h  # Upper healthy BMI
    
    achievable_target = None
    achievable_desc = ""
    if current_bmi > 28:
        # For BMI > 28: recommend 10-15% reduction as first milestone
        achievable_target = round(req.weight * 0.90, 1)
        achievable_desc = f"当前BMI {round(current_bmi,1)}（肥胖），建议先减重10%至{achievable_target}kg作为首个里程碑，再逐步降至{standard_weight}kg"
    elif current_bmi > 25:
        achievable_target = round(req.weight * 0.93, 1)
        achievable_desc = f"当前BMI {round(current_bmi,1)}（超重），建议先减重7%至{achievable_target}kg，最终目标{standard_weight}kg"
    elif current_bmi >= 18.5:
        if req.weight > standard_weight + 3:
            achievable_target = round(standard_weight + (req.weight - standard_weight) * 0.3, 1)
            achievable_desc = f"当前体重接近标准，建议平稳减至{standard_weight}kg左右"
        elif req.weight < standard_weight - 3:
            achievable_desc = f"当前体重低于标准，建议维持或适量增重"
        else:
            achievable_desc = f"当前体重在标准范围内，保持即可"
    
    # Difficulty assessment
    if achievable_target:
        loss_needed = req.weight - achievable_target
        if loss_needed > 20:
            difficulty = "挑战性"
            difficulty_level = 5
        elif loss_needed > 10:
            difficulty = "中等偏难"
            difficulty_level = 4
        elif loss_needed > 5:
            difficulty = "中等"
            difficulty_level = 3
        elif loss_needed > 2:
            difficulty = "较容易"
            difficulty_level = 2
        else:
            difficulty = "轻松"
            difficulty_level = 1
    else:
        difficulty = "维持"
        difficulty_level = 0
    
    return {
        "success": True,
        "standard_weight": standard_weight,
        "healthy_range": [min_healthy, max_healthy],
        "current_bmi": round(current_bmi, 1),
        "achievable_target": achievable_target,
        "achievable_desc": achievable_desc,
        "difficulty": difficulty,
        "difficulty_level": difficulty_level,
        "formula_details": {
            "bmi_22": round(ideal_bmi_22, 1),
            "hamwi": round(hamwi, 1),
            "devine": round(devine, 1),
            "robinson": round(robinson, 1),
            "miller": round(miller, 1)
        }
    }


def require_llm_quota(user_id: str) -> None:
    """Shared AI budget: one tenant looping on /chat must not spend it all."""
    from backend.core.quotas import LLM_CALLS_PER_DAY, llm_quota

    allowed, _used, limit = llm_quota(user_id)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"今日 AI 调用已达上限（{limit} 次），明天 00:00 重置；日常记录不受影响",
        )


# ─── AI HEALTH REPORT ───
class ReportRequest(BaseModel):
    user_id: str = "default"
    detailed: bool = False
    metrics: Optional[dict] = None
    user_context: Optional[str] = None
    base_report: Optional[str] = None

@app.post("/ai-health-report")
def ai_health_report(req: ReportRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """Generate AI-enhanced health report."""
    from backend.agent.report import ReportError, generate_report

    user_id = v1_body_user(req.user_id, token_user)
    try:
        result = generate_report(
            user_id,
            detailed=req.detailed,
            metrics=req.metrics,
            user_context=req.user_context,
            base_report=req.base_report,
            wait_seconds=REPORT_SYNC_WAIT_SECONDS,
        )
    except ReportError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.message,
            headers=(
                {"Retry-After": str(exc.retry_after)}
                if exc.retry_after else None
            ),
        )

    if result.get("status") in ("queued", "running"):
        return JSONResponse(status_code=202, content=result)

    return {
        "success": True,
        "report": result["report"],
        "action": result.get("action"),
        "cached": bool(result.get("cached")),
        "report_id": result.get("report_id"),
    }


@app.get("/ai-health-report/{report_id}")
def ai_health_report_status(report_id: str, token_user: Optional[str] = Depends(v1_token_user)):
    """Poll a v1 report job; only the owning tenant may read it."""
    from backend.agent.report import coordinator

    user_id = v1_body_user(None, token_user)
    job = coordinator.get(report_id, user_id=user_id)
    if job is None:
        raise HTTPException(status_code=404, detail="报告任务不存在或已过期")
    return job



# ─── EXERCISE ADVICE ───
class ExerciseRequest(BaseModel):
    user_id: str = "default"

@app.post("/exercise-advice")
def exercise_advice(req: ExerciseRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """Get AI-powered exercise recommendations."""
    user_id = v1_body_user(req.user_id, token_user)
    require_llm_quota(user_id)
    agent = get_agent(user_id)
    
    from backend.domain.content import get_prompt

    prompt = get_prompt("exercise.advice")
    if not prompt:
        raise HTTPException(status_code=503, detail="运动提示词未配置")

    result = agent.chat(prompt, detailed=True, trace_route="exercise-advice")
    reply = (result.get("reply") or "").strip()
    if not reply or reply.startswith("抱歉，AI 服务暂时不可用"):
        raise HTTPException(status_code=503, detail="AI service unavailable")
    return {"success": True, "advice": reply}


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """Process a chat message with the AI agent."""
    user_id = v1_body_user(req.user_id, token_user)
    require_llm_quota(user_id)
    agent = get_agent(user_id)

    # sync_metrics already refreshes the in-memory profile — no extra DB read.
    if req.metrics:
        agent.sync_metrics(req.metrics)

    # Context goes to the prompt for this turn only (not into stored history).
    result = agent.chat(req.message, context=req.user_context, trace_route="chat")
    reply = result["reply"]
    return ChatResponse(reply=reply, action=result.get("action"),
                        sources=result.get("sources", []),
                        degraded=reply.startswith(LLM_UNAVAILABLE),
                        awaiting_reply=bool(result.get("awaiting_reply")),
                        hitl_category=result.get("hitl_category"))


@app.get("/profile/{user_id}", response_model=ProfileResponse)
def get_user_profile(user_id: str, token_user: Optional[str] = Depends(v1_token_user)):
    """Get user profile data."""
    user_id = v1_path_user(user_id, token_user)
    profile = get_profile(user_id)
    return ProfileResponse(success=True, profile=profile)


@app.post("/profile", response_model=ProfileResponse)
def save_user_profile(req: ProfileRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """Save user profile data (preferences, habits, etc.)."""
    user_id = v1_body_user(req.user_id, token_user)
    profile = save_profile(user_id, req.data)
    # Refresh agent cache
    agent_cache.refresh(user_id)
    return ProfileResponse(success=True, profile=profile)


@app.post("/sync-metrics", response_model=ProfileResponse)
def sync_metrics(req: ProfileRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """Sync basic metrics from frontend (weight, goal, bmi, etc.)."""
    user_id = v1_body_user(req.user_id, token_user)
    profile = update_basic_metrics(user_id, req.data)
    agent_cache.refresh(user_id)
    return ProfileResponse(success=True, profile=profile)


# ─── STRUCTURED PRODUCT DATA API ───
@app.get("/api/v1/users/{user_id}/snapshot")
def get_user_snapshot(user_id: str, token_user: Optional[str] = Depends(v1_token_user)):
    """Return reusable user profile, body state, habits, and event summary."""
    user_id = v1_path_user(user_id, token_user)
    return {"success": True, "snapshot": build_user_snapshot(user_id)}


@app.get("/api/v1/users/{user_id}/profile")
def get_user_profile_section(user_id: str, token_user: Optional[str] = Depends(v1_token_user)):
    """Return basic user information for downstream products."""
    user_id = v1_path_user(user_id, token_user)
    snapshot = build_user_snapshot(user_id)
    return {"success": True, "user_id": user_id, "profile": snapshot["profile"]}


@app.put("/api/v1/users/profile")
def update_user_profile_section(req: DataSectionRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """Update basic user information, e.g. name, gender, age, height."""
    user_id = v1_body_user(req.user_id, token_user)
    profile = update_profile_section(user_id, "profile", req.data)
    agent_cache.refresh(user_id)
    return {"success": True, "profile": profile}


@app.get("/api/v1/users/{user_id}/body-state")
def get_user_body_state(user_id: str, token_user: Optional[str] = Depends(v1_token_user)):
    """Return current body metrics and target state."""
    user_id = v1_path_user(user_id, token_user)
    snapshot = build_user_snapshot(user_id)
    return {"success": True, "user_id": user_id, "body_state": snapshot["body_state"]}


@app.put("/api/v1/users/body-state")
def update_user_body_state(req: DataSectionRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """Update current body metrics and target state."""
    user_id = v1_body_user(req.user_id, token_user)
    profile = update_profile_section(user_id, "body_state", req.data)
    agent_cache.refresh(user_id)
    return {"success": True, "profile": profile}


@app.get("/api/v1/users/{user_id}/habits")
def get_user_habits(user_id: str, token_user: Optional[str] = Depends(v1_token_user)):
    """Return preferences, habits, and reusable personalization data."""
    user_id = v1_path_user(user_id, token_user)
    snapshot = build_user_snapshot(user_id)
    return {"success": True, "user_id": user_id, "habits": snapshot["habits"]}


@app.put("/api/v1/users/habits")
def update_user_habits(req: DataSectionRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """Update preferences, habits, and reusable personalization data."""
    user_id = v1_body_user(req.user_id, token_user)
    profile = update_profile_section(user_id, "habits", req.data)
    agent_cache.refresh(user_id)
    return {"success": True, "profile": profile}


# ─── DIETARY PREFERENCES ───

class FoodItem(BaseModel):
    food: str
    substitute: str = ""
    reason: str = ""

class DietaryPrefRequest(BaseModel):
    user_id: str = "default"
    food_dislikes: Optional[List[FoodItem]] = None
    food_likes: Optional[List[FoodItem]] = None
    allergies: Optional[List[str]] = None
    dietary_restrictions: Optional[List[str]] = None

@app.get("/api/v1/users/{user_id}/dietary-preferences")
def get_dietary_preferences(user_id: str, token_user: Optional[str] = Depends(v1_token_user)):
    """Get structured dietary preferences (dislikes, likes, allergies, restrictions)."""
    user_id = v1_path_user(user_id, token_user)
    profile = get_profile(user_id)
    return {
        "success": True,
        "user_id": user_id,
        "food_dislikes": profile.get("food_dislikes", []),
        "food_likes": profile.get("food_likes", []),
        "allergies": profile.get("allergies", []),
        "dietary_restrictions": profile.get("dietary_restrictions", []),
        "dietary_preferences": profile.get("dietary_preferences", ""),
        "favorite_foods": profile.get("favorite_foods", ""),
    }

@app.put("/api/v1/users/dietary-preferences")
def update_dietary_preferences(req: DietaryPrefRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """Update structured dietary preferences."""
    user_id = v1_body_user(req.user_id, token_user)
    update_data = {}
    if req.food_dislikes is not None:
        update_data["food_dislikes"] = [d.dict() for d in req.food_dislikes]
    if req.food_likes is not None:
        update_data["food_likes"] = [d.dict() for d in req.food_likes]
    if req.allergies is not None:
        update_data["allergies"] = req.allergies
    if req.dietary_restrictions is not None:
        update_data["dietary_restrictions"] = req.dietary_restrictions

    profile = save_profile(user_id, update_data)
    agent_cache.refresh(user_id)
    return {"success": True, "profile": profile}

@app.post("/api/v1/users/food-dislike")
def add_food_dislike(req: FoodItem, user_id: str = "default",
                     token_user: Optional[str] = Depends(v1_token_user)):
    """Add a single food dislike/substitution."""
    user_id = v1_body_user(user_id, token_user)
    profile = get_profile(user_id)
    dislikes = profile.get("food_dislikes", [])
    # Tolerate legacy entries stored as plain strings.
    dislikes = [{"food": d} if isinstance(d, str) else d for d in dislikes if d]
    # Avoid duplicates
    for d in dislikes:
        if d.get("food") == req.food:
            d["substitute"] = req.substitute
            d["reason"] = req.reason
            save_profile(user_id, {"food_dislikes": dislikes})
            agent_cache.refresh(user_id)
            return {"success": True, "food_dislikes": dislikes}
    dislikes.append(req.dict())
    save_profile(user_id, {"food_dislikes": dislikes})
    agent_cache.refresh(user_id)
    return {"success": True, "food_dislikes": dislikes}

@app.delete("/api/v1/users/food-dislike/{food}")
def remove_food_dislike(food: str, user_id: str = "default",
                        token_user: Optional[str] = Depends(v1_token_user)):
    """Remove a food dislike by food name."""
    user_id = v1_body_user(user_id, token_user)
    profile = get_profile(user_id)
    dislikes = [
        d for d in profile.get("food_dislikes", [])
        if (d.get("food") if isinstance(d, dict) else str(d)) != food
    ]
    save_profile(user_id, {"food_dislikes": dislikes})
    agent_cache.refresh(user_id)
    return {"success": True, "food_dislikes": dislikes}

@app.post("/api/v1/users/events")
def create_user_event(req: UserEventRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """Append a structured user event for downstream product reuse."""
    user_id = v1_body_user(req.user_id, token_user)
    event = append_event(user_id, req.dict())
    agent_cache.refresh(user_id)
    return {"success": True, "event": event}


@app.post("/api/v1/users/events/batch")
def create_user_events_batch(req: UserEventsBatchRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """Append structured user events in bulk."""
    user_id = v1_body_user(req.user_id, token_user)
    stored = append_events_batch(user_id, req.events)
    agent_cache.refresh(user_id)
    return {"success": True, "count": len(stored), "events": stored}


@app.get("/api/v1/users/{user_id}/events")
def list_user_events(user_id: str, event_type: str = "", limit: int = 100,
                     token_user: Optional[str] = Depends(v1_token_user)):
    """List structured user events, optionally filtered by type."""
    user_id = v1_path_user(user_id, token_user)
    events = read_events(user_id)
    if event_type:
        events = [event for event in events if event.get("event_type") == event_type]
    events = events[-max(1, min(limit, 500)):]
    return {"success": True, "user_id": user_id, "events": events}


# ─── WEATHER (outdoor training suitability) ───

@app.get("/api/v1/weather")
def current_weather(city: str = "", date: str = "", user_id: str = "",
                    token_user: Optional[str] = Depends(v1_optional_user_id)):
    """Conditions plus a good/caution/avoid verdict for outdoor training.

    City falls back to the user's profile when not supplied. When no
    WEATHER_API_KEY is configured the response is marked `source: "simulated"`.
    A supplied user_id is only honoured when it matches the signed token; an
    anonymous caller can still ask for an explicit city.
    """
    from backend.domain.weather import get_outdoor_conditions

    target = city.strip()
    if user_id:
        if not token_user and identity_mod.V1_AUTH_MODE != "legacy":
            raise HTTPException(status_code=401, detail="Missing Bearer token")
        if token_user and user_id != token_user:
            raise HTTPException(status_code=403, detail="Token does not own this user_id")
    if token_user:
        user_id = token_user
    if not target and user_id:
        target = (get_profile(user_id).get("city") or "").strip()
    return get_outdoor_conditions(target, date)


# ─── DEMO SCENARIOS ───

class DemoLoadRequest(BaseModel):
    user_id: str = "default"
    confirm: bool = False


@app.get("/api/v1/demos")
def list_demo_scenarios():
    """List built-in scenarios (metadata only, safe to call)."""
    from backend.domain.scenarios import list_scenarios
    return {"success": True, "demos": list_scenarios()}


@app.post("/api/v1/demos/{demo_id}/load")
def load_demo_scenario(demo_id: str, req: DemoLoadRequest,
                       token_user: Optional[str] = Depends(v1_token_user)):
    """Replace this tenant's data with a scenario.

    Destructive: wipes meals, sleep, events and conversation for the resolved
    tenant. `confirm=true` is required so it cannot happen by accident.
    """
    user_id = v1_body_user(req.user_id, token_user)
    if not req.confirm:
        raise HTTPException(
            status_code=400,
            detail="需要 confirm=true：此操作会清空该用户现有饮食/睡眠/事件/对话数据",
        )
    from backend.domain.scenarios import load_scenario
    try:
        result = load_scenario(demo_id, user_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"未知场景：{demo_id}")
    agent_cache.refresh(user_id)
    return {"success": True, **result}


# ─── Static File Serving (Frontend) ───

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# GET + HEAD: uptime checks and CDNs routinely probe with HEAD, and a bare
# @app.get returns 405 for it.
@app.api_route("/", methods=["GET", "HEAD"])
def serve_index():
    """Serve the main SlimTrack frontend page."""
    return FileResponse(os.path.join(PROJECT_ROOT, "SlimTrack.html"), media_type="text/html")

@app.api_route("/interview", methods=["GET", "HEAD"])
def serve_interview_showcase():
    """Serve the interview showcase page when it is shipped with this build.

    The page is review material and is intentionally git-ignored, so a fresh
    checkout / CI runner does not contain it. Return 404 in that case instead of
    letting ``FileResponse`` raise a 500; local and demo builds that do carry
    the page keep serving it.
    """
    candidates = (
        os.path.join(PROJECT_ROOT, "interview", "index.html"),
        os.path.join(PROJECT_ROOT, "interview", "interview_showcase.html"),
        os.path.join(PROJECT_ROOT, "interview_showcase.html"),
    )
    for path in candidates:
        if os.path.exists(path):
            return FileResponse(path, media_type="text/html")
    raise HTTPException(status_code=404, detail="面试页未随当前发布包提供")


@app.api_route("/demo.html", methods=["GET", "HEAD"])
@app.api_route("/demo/demo.html", methods=["GET", "HEAD"])
@app.api_route("/interview/demo.html", methods=["GET", "HEAD"])
def serve_demo_page():
    """Serve the optional product-demo page when it ships with this build.

    The page is git-ignored review material, so a clean checkout may not have
    it. Return 404 rather than letting ``FileResponse`` raise a 500.
    """
    candidates = (
        os.path.join(PROJECT_ROOT, "demo", "demo.html"),
        # Backward-compatible fallback for a local copy made before the move.
        os.path.join(PROJECT_ROOT, "interview", "demo.html"),
        os.path.join(PROJECT_ROOT, "demo.html"),
    )
    for path in candidates:
        if os.path.exists(path):
            return FileResponse(path, media_type="text/html")
    raise HTTPException(status_code=404, detail="演示页未随当前发布包提供")


@app.get("/favicon.ico")
def favicon():
    """Suppress browser favicon 404."""
    from fastapi.responses import Response
    return Response(status_code=204)

# Serve SlimTrack_files/ directory (CSS, JS, etc.)
app.mount("/SlimTrack_files", StaticFiles(directory=os.path.join(PROJECT_ROOT, "SlimTrack_files")), name="static")


# ─── Entry Point ───


if __name__ == "__main__":
    import uvicorn
    print(f"SlimTrack AI Backend starting on http://{HOST}:{PORT}")
    print(f"Frontend available at http://{HOST}:{PORT}/")
    uvicorn.run(app, host=HOST, port=PORT)
