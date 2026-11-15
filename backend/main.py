"""SlimTrack Backend — FastAPI server with LangChain AI agent."""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import Optional, List

from backend.config import HOST, PORT, CORS_ALLOW_ORIGINS
from backend.agent import SlimTrackAgent
from backend.user_profiles import get_profile, save_profile, update_basic_metrics
from backend.data_store import (
    append_event,
    build_user_snapshot,
    read_events,
    update_profile_section,
)
from backend.security import RateLimitMiddleware, SecurityHeadersMiddleware
from backend.cache.bootstrap import init_cache

# Bootstrap cache tiers first: the rate limiter shares the Redis connection
# so quotas stay consistent across replicas. Degrades to L1-only if Redis is down.
CACHE_STATE = init_cache()

app = FastAPI(title="SlimTrack AI Backend", version="1.2.0")

# Security headers + rate limiting (order: last added runs first).
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    RateLimitMiddleware,
    max_requests=120, window_seconds=60, auth_max=10,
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

# v2 multi-tenant authenticated API (interview-focused surface)
from backend.api_v2 import router as v2_router
app.include_router(v2_router)

# Agent instances cache (user_id -> agent)
_agents: dict[str, SlimTrackAgent] = {}


def get_agent(user_id: str = "default") -> SlimTrackAgent:
    """Get or create agent for the given user."""
    if user_id not in _agents:
        _agents[user_id] = SlimTrackAgent(user_id)
    return _agents[user_id]


# ─── Request/Response Models ───


class ChatRequest(BaseModel):
    user_id: str = "default"
    message: str
    # Optional metrics sync from frontend
    metrics: Optional[dict] = None
    # User context from frontend (profile data, diet logs, water logs)
    user_context: Optional[str] = None


class ChatResponse(BaseModel):
    reply: str
    action: Optional[dict] = None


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


@app.get("/ready")
def readiness():
    """Readiness: dependencies (Postgres / Redis) are actually usable."""
    from fastapi.responses import JSONResponse
    from backend.cache import stats as cache_stats
    from backend.cache import bootstrap as cache_bootstrap
    from backend.storage import get_storage

    storage = get_storage().health()
    ready = storage.get("status") == "ok"
    body = {
        "status": "ready" if ready else "degraded",
        "storage": storage,
        "cache": cache_stats(),
        "redis_roles": cache_bootstrap.snapshot(),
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

@app.post("/nutrition-log")
def log_nutrition(entry: NutritionEntry):
    """Log a meal/nutrition entry."""
    if not entry.foods and entry.water_ml <= 0:
        raise HTTPException(status_code=400, detail="foods list cannot be empty unless water_ml is set")
    import os, json
    nutrition_dir = os.path.join(os.path.dirname(__file__), "nutrition_logs")
    os.makedirs(nutrition_dir, exist_ok=True)
    filepath = os.path.join(nutrition_dir, f"{entry.user_id}.json")
    
    logs = []
    if os.path.exists(filepath):
        with open(filepath, "r", encoding="utf-8") as f:
            logs = json.load(f)
    
    logs.append({
        "date": entry.date,
        "meal_type": entry.meal_type,
        "foods": entry.foods,
        "water_ml": entry.water_ml,
        "notes": entry.notes,
        "time": __import__("datetime").datetime.now().isoformat()
    })
    
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(logs, f, ensure_ascii=False, indent=2)
    
    # Calculate daily totals
    today_entries = [l for l in logs if l["date"] == entry.date]
    total_kcal = sum(sum(f.get("kcal", 0) for f in e["foods"]) for e in today_entries)
    total_water = sum(e.get("water_ml", 0) for e in today_entries)
    total_protein = sum(sum(f.get("protein", 0) for f in e["foods"]) for e in today_entries)
    total_carbs = sum(sum(f.get("carbs", 0) for f in e["foods"]) for e in today_entries)
    total_fat = sum(sum(f.get("fat", 0) for f in e["foods"]) for e in today_entries)
    
    return {
        "success": True,
        "daily_summary": {
            "kcal": total_kcal,
            "protein": total_protein,
            "carbs": total_carbs,
            "fat": total_fat,
            "water_ml": total_water
        }
    }

@app.get("/nutrition-summary")
def get_nutrition_summary(user_id: str = "default", date: str = ""):
    """Get nutrition summary for a specific date."""
    import os, json
    from datetime import date as dt_date
    if not date:
        date = dt_date.today().isoformat()
    
    nutrition_dir = os.path.join(os.path.dirname(__file__), "nutrition_logs")
    filepath = os.path.join(nutrition_dir, f"{user_id}.json")
    
    if not os.path.exists(filepath):
        return {"success": True, "entries": [], "daily_summary": {"kcal": 0, "protein": 0, "carbs": 0, "fat": 0, "water_ml": 0}}
    
    with open(filepath, "r", encoding="utf-8") as f:
        logs = json.load(f)
    
    today_entries = [l for l in logs if l["date"] == date]
    total_kcal = sum(sum(f.get("kcal", 0) for f in e["foods"]) for e in today_entries)
    total_water = sum(e.get("water_ml", 0) for e in today_entries)
    total_protein = sum(sum(f.get("protein", 0) for f in e["foods"]) for e in today_entries)
    total_carbs = sum(sum(f.get("carbs", 0) for f in e["foods"]) for e in today_entries)
    total_fat = sum(sum(f.get("fat", 0) for f in e["foods"]) for e in today_entries)
    
    return {
        "success": True,
        "entries": today_entries,
        "daily_summary": {
            "kcal": total_kcal,
            "protein": total_protein,
            "carbs": total_carbs,
            "fat": total_fat,
            "water_ml": total_water
        }
    }


# ─── SLEEP LOG ───
class SleepEntry(BaseModel):
    user_id: str = "default"
    date: str  # YYYY-MM-DD
    sleep_hours: float
    quality: str = ""  # good / fair / poor
    bed_time: str = ""  # HH:MM
    wake_time: str = ""  # HH:MM
    notes: str = ""

@app.post("/sleep-log")
def log_sleep(entry: SleepEntry):
    """Log a sleep entry."""
    if entry.sleep_hours <= 0 or entry.sleep_hours > 24:
        raise HTTPException(status_code=400, detail="sleep_hours must be 0-24")
    import os, json
    sleep_dir = os.path.join(os.path.dirname(__file__), "sleep_logs")
    os.makedirs(sleep_dir, exist_ok=True)
    filepath = os.path.join(sleep_dir, f"{entry.user_id}.json")

    logs = []
    if os.path.exists(filepath):
        with open(filepath, "r", encoding="utf-8") as f:
            logs = json.load(f)

    logs.append({
        "date": entry.date,
        "sleep_hours": entry.sleep_hours,
        "quality": entry.quality,
        "bed_time": entry.bed_time,
        "wake_time": entry.wake_time,
        "notes": entry.notes,
        "time": __import__("datetime").datetime.now().isoformat()
    })

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(logs, f, ensure_ascii=False, indent=2)

    # Calculate daily summary (latest entry for the date)
    today_entries = [l for l in logs if l["date"] == entry.date]
    latest = today_entries[-1] if today_entries else {}

    return {
        "success": True,
        "sleep_summary": {
            "sleep_hours": latest.get("sleep_hours", 0),
            "quality": latest.get("quality", ""),
            "bed_time": latest.get("bed_time", ""),
            "wake_time": latest.get("wake_time", ""),
            "entries_today": len(today_entries)
        }
    }

@app.get("/sleep-summary")
def get_sleep_summary(user_id: str = "default", date: str = ""):
    """Get sleep summary for a specific date."""
    import os, json
    from datetime import date as dt_date
    if not date:
        date = dt_date.today().isoformat()

    sleep_dir = os.path.join(os.path.dirname(__file__), "sleep_logs")
    filepath = os.path.join(sleep_dir, f"{user_id}.json")

    if not os.path.exists(filepath):
        return {"success": True, "entries": [], "sleep_summary": {"sleep_hours": 0, "quality": "", "bed_time": "", "wake_time": ""}}

    with open(filepath, "r", encoding="utf-8") as f:
        logs = json.load(f)

    today_entries = [l for l in logs if l["date"] == date]
    latest = today_entries[-1] if today_entries else {}

    return {
        "success": True,
        "entries": today_entries,
        "sleep_summary": {
            "sleep_hours": latest.get("sleep_hours", 0),
            "quality": latest.get("quality", ""),
            "bed_time": latest.get("bed_time", ""),
            "wake_time": latest.get("wake_time", ""),
            "entries_today": len(today_entries)
        }
    }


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


# ─── AI HEALTH REPORT ───
class ReportRequest(BaseModel):
    user_id: str = "default"
    detailed: bool = False
    metrics: Optional[dict] = None
    user_context: Optional[str] = None
    base_report: Optional[str] = None

@app.post("/ai-health-report")
def ai_health_report(req: ReportRequest):
    """Generate AI-enhanced health report."""
    agent = get_agent(req.user_id)

    if req.metrics:
        agent.sync_metrics(req.metrics)
        agent.refresh_profile()

    prompt = (
        "请基于下面的用户当前数据，生成一份完整的健康评估报告。"
        "请用 Markdown 输出，严格使用这些二级标题：## 当前状态总结、## 体重趋势判断、## 饮食与饮水、"
        "## 运动与恢复、## 产品与工具建议、## 风险提醒、## 下阶段 3 个动作。"
        "每个板块控制在 2-4 条短句或短列表，方便前端填充为普通报告的增强版。"
        "不要输出 Markdown 表格，不要使用复杂分隔线；只用短句或短列表。"
        "要求中文、专业、鼓励、具体，避免极端节食建议。"
        "必须结合用户的产品/代餐喜好、饮食偏好/禁忌、喜欢的食物、运动喜好和注意事项/风险备注，"
        "产品建议只按场景适配和营养补充表达，不承诺治疗、快速减重或直接燃脂。"
        "如果提供了普通报告基底，必须以其中事实为锚点，做扩写、补充和重组，但不要照抄成另一份普通报告。"
    ) if req.detailed else (
        "请基于下面的用户当前数据，用 Markdown 生成一份简洁健康评估报告，包含 ## 当前状态总结、## 饮食与饮水、## 运动与恢复、## 下阶段 3 个动作。"
        "必须参考用户偏好、禁忌和注意事项。"
    )

    if req.user_context:
        prompt = f"[用户当前数据]\n{req.user_context}\n\n[报告任务]\n{prompt}"
    if req.base_report:
        prompt = f"{prompt}\n\n[普通报告基底]\n{req.base_report}"

    result = agent.chat(prompt)
    reply = result["reply"]
    if not reply or reply.startswith("抱歉，AI 服务暂时不可用"):
        raise HTTPException(status_code=503, detail="AI service unavailable or empty response")
    return {"success": True, "report": reply, "action": result.get("action")}


# ─── EXERCISE ADVICE ───
class ExerciseRequest(BaseModel):
    user_id: str = "default"

@app.post("/exercise-advice")
def exercise_advice(req: ExerciseRequest):
    """Get AI-powered exercise recommendations."""
    if req.user_id not in _agents:
        _agents[req.user_id] = SlimTrackAgent(req.user_id)
    agent = _agents[req.user_id]
    
    prompt = "请根据我的身体数据和运动喜好，生成一份专业的运动方案建议。包括：本周运动计划、推荐运动类型、强度建议、卡路里消耗预估和注意事项。同时考虑我的活动水平和减重速度目标。"
    
    result = agent.chat(prompt)
    return {"success": True, "advice": result["reply"]}


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    """Process a chat message with the AI agent."""
    agent = get_agent(req.user_id)

    # Sync metrics if provided
    if req.metrics:
        agent.sync_metrics(req.metrics)

    # If agent profile is stale (user changed data via frontend), refresh
    if req.metrics and "weight" in req.metrics:
        agent.refresh_profile()

    # Enhance message with user_context if provided (e.g. today's diet/water logs)
    message = req.message
    if req.user_context:
        message = f"[用户当前数据]\n{req.user_context}\n\n[用户消息]\n{req.message}"

    result = agent.chat(message)
    return ChatResponse(reply=result["reply"], action=result.get("action"))


@app.get("/profile/{user_id}", response_model=ProfileResponse)
def get_user_profile(user_id: str):
    """Get user profile data."""
    profile = get_profile(user_id)
    return ProfileResponse(success=True, profile=profile)


@app.post("/profile", response_model=ProfileResponse)
def save_user_profile(req: ProfileRequest):
    """Save user profile data (preferences, habits, etc.)."""
    profile = save_profile(req.user_id, req.data)
    # Refresh agent cache
    if req.user_id in _agents:
        _agents[req.user_id].refresh_profile()
    return ProfileResponse(success=True, profile=profile)


@app.post("/sync-metrics", response_model=ProfileResponse)
def sync_metrics(req: ProfileRequest):
    """Sync basic metrics from frontend (weight, goal, bmi, etc.)."""
    profile = update_basic_metrics(req.user_id, req.data)
    if req.user_id in _agents:
        _agents[req.user_id].refresh_profile()
    return ProfileResponse(success=True, profile=profile)


# ─── STRUCTURED PRODUCT DATA API ───
@app.get("/api/v1/users/{user_id}/snapshot")
def get_user_snapshot(user_id: str):
    """Return reusable user profile, body state, habits, and event summary."""
    return {"success": True, "snapshot": build_user_snapshot(user_id)}


@app.get("/api/v1/users/{user_id}/profile")
def get_user_profile_section(user_id: str):
    """Return basic user information for downstream products."""
    snapshot = build_user_snapshot(user_id)
    return {"success": True, "user_id": user_id, "profile": snapshot["profile"]}


@app.put("/api/v1/users/profile")
def update_user_profile_section(req: DataSectionRequest):
    """Update basic user information, e.g. name, gender, age, height."""
    profile = update_profile_section(req.user_id, "profile", req.data)
    if req.user_id in _agents:
        _agents[req.user_id].refresh_profile()
    return {"success": True, "profile": profile}


@app.get("/api/v1/users/{user_id}/body-state")
def get_user_body_state(user_id: str):
    """Return current body metrics and target state."""
    snapshot = build_user_snapshot(user_id)
    return {"success": True, "user_id": user_id, "body_state": snapshot["body_state"]}


@app.put("/api/v1/users/body-state")
def update_user_body_state(req: DataSectionRequest):
    """Update current body metrics and target state."""
    profile = update_profile_section(req.user_id, "body_state", req.data)
    if req.user_id in _agents:
        _agents[req.user_id].refresh_profile()
    return {"success": True, "profile": profile}


@app.get("/api/v1/users/{user_id}/habits")
def get_user_habits(user_id: str):
    """Return preferences, habits, and reusable personalization data."""
    snapshot = build_user_snapshot(user_id)
    return {"success": True, "user_id": user_id, "habits": snapshot["habits"]}


@app.put("/api/v1/users/habits")
def update_user_habits(req: DataSectionRequest):
    """Update preferences, habits, and reusable personalization data."""
    profile = update_profile_section(req.user_id, "habits", req.data)
    if req.user_id in _agents:
        _agents[req.user_id].refresh_profile()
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
def get_dietary_preferences(user_id: str):
    """Get structured dietary preferences (dislikes, likes, allergies, restrictions)."""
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
def update_dietary_preferences(req: DietaryPrefRequest):
    """Update structured dietary preferences."""
    update_data = {}
    if req.food_dislikes is not None:
        update_data["food_dislikes"] = [d.dict() for d in req.food_dislikes]
    if req.food_likes is not None:
        update_data["food_likes"] = [d.dict() for d in req.food_likes]
    if req.allergies is not None:
        update_data["allergies"] = req.allergies
    if req.dietary_restrictions is not None:
        update_data["dietary_restrictions"] = req.dietary_restrictions

    profile = save_profile(req.user_id, update_data)
    if req.user_id in _agents:
        _agents[req.user_id].refresh_profile()
    return {"success": True, "profile": profile}

@app.post("/api/v1/users/food-dislike")
def add_food_dislike(req: FoodItem, user_id: str = "default"):
    """Add a single food dislike/substitution."""
    profile = get_profile(user_id)
    dislikes = profile.get("food_dislikes", [])
    # Avoid duplicates
    for d in dislikes:
        if d["food"] == req.food:
            d["substitute"] = req.substitute
            d["reason"] = req.reason
            save_profile(user_id, {"food_dislikes": dislikes})
            if user_id in _agents:
                _agents[user_id].refresh_profile()
            return {"success": True, "food_dislikes": dislikes}
    dislikes.append(req.dict())
    save_profile(user_id, {"food_dislikes": dislikes})
    if user_id in _agents:
        _agents[user_id].refresh_profile()
    return {"success": True, "food_dislikes": dislikes}

@app.delete("/api/v1/users/food-dislike/{food}")
def remove_food_dislike(food: str, user_id: str = "default"):
    """Remove a food dislike by food name."""
    profile = get_profile(user_id)
    dislikes = [d for d in profile.get("food_dislikes", []) if d["food"] != food]
    save_profile(user_id, {"food_dislikes": dislikes})
    if user_id in _agents:
        _agents[user_id].refresh_profile()
    return {"success": True, "food_dislikes": dislikes}

@app.post("/api/v1/users/events")
def create_user_event(req: UserEventRequest):
    """Append a structured user event for downstream product reuse."""
    event = append_event(req.user_id, req.dict())
    if req.user_id in _agents:
        _agents[req.user_id].refresh_profile()
    return {"success": True, "event": event}


@app.post("/api/v1/users/events/batch")
def create_user_events_batch(req: UserEventsBatchRequest):
    """Append structured user events in bulk."""
    stored = []
    for raw_event in req.events:
        event_data = {**raw_event, "user_id": req.user_id}
        stored.append(append_event(req.user_id, event_data))
    if req.user_id in _agents:
        _agents[req.user_id].refresh_profile()
    return {"success": True, "events": stored}


@app.get("/api/v1/users/{user_id}/events")
def list_user_events(user_id: str, event_type: str = "", limit: int = 100):
    """List structured user events, optionally filtered by type."""
    events = read_events(user_id)
    if event_type:
        events = [event for event in events if event.get("event_type") == event_type]
    events = events[-max(1, min(limit, 500)):]
    return {"success": True, "user_id": user_id, "events": events}


# ─── Static File Serving (Frontend) ───

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

@app.get("/")
def serve_index():
    """Serve the main SlimTrack frontend page."""
    return FileResponse(os.path.join(PROJECT_ROOT, "SlimTrack.html"), media_type="text/html")

@app.get("/interview")
def serve_interview_showcase():
    """Serve the interview showcase page."""
    return FileResponse(os.path.join(PROJECT_ROOT, "interview_showcase.html"), media_type="text/html")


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
