"""SlimTrack 后端：带 LangChain AI Agent 的 FastAPI 服务。"""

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
    """在入口拒绝非法日期，避免把垃圾行写进数据库。"""
    try:
        _date.fromisoformat(value)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail=f"{field} must be YYYY-MM-DD")
    return value

# 先初始化缓存分层：限流器复用 Redis 连接，
# 配额才能跨副本保持一致；Redis 挂了就降级为只有 L1。
CACHE_STATE = init_cache()

from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(_app):
    """启动时预热存储，关闭时释放。

    存储是懒加载的：schema DDL、角色初始化和索引创建都在首次访问时才跑。
    这意味着冷启动后的第一个请求要承担这部分成本（/ready 实测 311ms），
    滚动发布时每个新实例都把这个成本甩给最先到的用户。所以放在这里做。

    关闭时关闭 Postgres 连接池和所有 Redis 客户端；否则进程退出时会留下
    未关闭的连接池（日志告警、连接泄漏）。
    """
    # 在任何日志输出之前先配置好 logging。
    from backend.core.logging import setup_logging
    setup_logging()

    # 可观测是尽力而为：没有 key 或 Langfuse 停了，
    # 也绝不能阻止 API 继续提供健康数据。
    tracing.startup()

    try:
        from backend.db.storage import get_storage
        get_storage()
        # content_versions 迁移后的首次启动：把已审核文件播成 v1，
        # 让数据库和仓库保持一致。绝不覆盖已经 active 的提示词。
        from backend.domain.content import bootstrap
        bootstrap()
    except Exception as exc:          # 启动失败也绝不能阻塞进程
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

# 安全响应头 + 限流（顺序：最后添加的最先执行）。
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    RateLimitMiddleware,
    # auth_max 30/分钟：仍远低于撞库所需，但足够高，
    # 测试套件连续注册十几个租户也不会触发
    # （10/分钟会触发）。
    max_requests=RATE_LIMIT_PER_MINUTE, window_seconds=60,
    auth_max=AUTH_RATE_LIMIT_PER_MINUTE,
    remote_limiter=CACHE_STATE.get("limiter"),
)

# CORS：从环境变量读显式白名单。"*" + credentials 是不安全组合，
# 所以 demo 默认只允许 localhost，生产再设置自己的域名。
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOW_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
app.add_middleware(StaticCacheMiddleware)
# 最后注册，让它包住所有响应：4xx/5xx 和被限流的响应
# 也会被统计。
app.add_middleware(metrics.MetricsMiddleware)
# 在 GZip 内层、Metrics 外层：耗时覆盖限流和静态文件，
# 又不把 gzip 成本算进测量。
from backend.core.request_log import RequestLogMiddleware  # noqa: E402
app.add_middleware(RequestLogMiddleware)
# 最外层：出站时压缩。首次加载 app.js + chart.umd.js + HTML 约 550KB，
# gzip 后大约四分之一。生产网关也会压缩，
# 但本地运行和直连应用的客户端靠这里。
from fastapi.middleware.gzip import GZipMiddleware  # noqa: E402
app.add_middleware(GZipMiddleware, minimum_size=1024)

# v2 多租户鉴权 API（面试重点展示面）
from backend.api.v2 import router as v2_router
app.include_router(v2_router)

# v1 现在和 v2 使用同一套签名身份。token 优先于 body 或路径里的
# user_id；生产环境拒绝匿名账号级调用。
from backend.core.identity import (
    v1_body_user, v1_path_user, v1_token_user, v1_optional_user_id,
)
from backend.core import identity as identity_mod

# 面向未来体重秤/手环接入的设备上传契约。身份仍然是
# 用户的 Bearer token；路由绝不信任 body 里的 user_id。
from backend.api.devices import router as device_router
app.include_router(device_router)

# 管理面：没有设置 ADMIN_TOKEN 时禁用
from backend.api.admin import router as admin_router
app.include_router(admin_router)

# Agent 实例：带 TTL + LRU 上限的注册表，与 api_v2 共享
from backend.agent.cache import get_agent
from backend.agent import cache as agent_cache


# ─── 请求/响应模型 ───


class ChatRequest(BaseModel):
    user_id: str = "default"
    message: str = Field(min_length=1, max_length=CHAT_MESSAGE_MAX_CHARS)
    # 前端可选上报的指标同步
    metrics: Optional[dict] = None
    # 前端传来的用户上下文（档案、饮食日志、饮水日志）
    user_context: Optional[str] = Field(default=None, max_length=CHAT_CONTEXT_MAX_CHARS)


class ChatResponse(BaseModel):
    reply: str
    action: Optional[dict] = None
    sources: list[dict] = Field(default_factory=list)
    # 回复是降级提示而不是模型答案时为 True。
    # 仍然返回 200，让 UI 能显示这句话；这个字段让调用方
    # 和监控能区分两者。
    degraded: bool = False
    # HITL：机器人已提出澄清问题，正在等下一轮用户消息。
    # 前端只需要据此调整输入提示。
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


# ─── 路由 ───


@app.get("/health")
def health_check():
    """存活检查：进程还活着。刻意不依赖任何外部组件，保持轻量。"""
    return {"status": "ok", "service": "SlimTrack AI Backend"}


@app.get("/version")
def version_check():
    """产品版本，和 /api/v1、/api/v2 的路由版本无关。"""
    return version_info()


@app.get("/metrics")
def prometheus_metrics():
    """Prometheus 抓取端点（text exposition format 0.0.4）。"""
    from fastapi.responses import PlainTextResponse
    return PlainTextResponse(
        metrics.render(), media_type="text/plain; version=0.0.4; charset=utf-8"
    )


@app.get("/ready")
def readiness():
    """就绪检查：依赖（Postgres / Redis）确实可用。"""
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


# ─── 营养日志 ───
class NutritionEntry(BaseModel):
    user_id: str = "default"
    date: str  # 日期格式 YYYY-MM-DD
    meal_type: str  # breakfast、lunch、dinner、snack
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
    """记录一条饮食/营养日志（Postgres 存储，按行原子写入）。"""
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
    """获取某一天的营养汇总。"""
    user_id = v1_body_user(user_id, token_user)
    if not date:
        date = _date.today().isoformat()
    _require_iso_date(date)
    entries = get_storage().nutrition.list_by_date(user_id, date)
    return {"success": True, "entries": entries, "daily_summary": _nutrition_totals(entries)}


# ─── 睡眠日志 ───
class SleepEntry(BaseModel):
    user_id: str = "default"
    date: str  # 日期格式 YYYY-MM-DD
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
    """记录一条睡眠日志（Postgres 存储）。"""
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
    """获取某一天的睡眠汇总。"""
    user_id = v1_body_user(user_id, token_user)
    if not date:
        date = _date.today().isoformat()
    _require_iso_date(date)
    entries = get_storage().sleep.list_by_date(user_id, date)
    return {"success": True, "entries": entries, "sleep_summary": _sleep_summary(entries)}


# ─── 体重建议 ───
class WeightRecRequest(BaseModel):
    height: float  # cm
    weight: float  # kg
    age: int
    gender: str = "male"
    activity_level: str = "moderate"

@app.post("/recommend-weight")
def recommend_weight(req: WeightRecRequest):
    """按科学公式计算推荐体重区间。"""
    if not (100 <= req.height <= 250):
        raise HTTPException(status_code=400, detail="height must be 100-250 cm")
    if not (20 <= req.weight <= 300):
        raise HTTPException(status_code=400, detail="weight must be 20-300 kg")
    if not (10 <= req.age <= 120):
        raise HTTPException(status_code=400, detail="age must be 10-120")
    h = req.height / 100  # 单位：米
    
    # 1. 标准 BMI 理想体重（BMI 22）
    ideal_bmi_22 = 22 * h * h
    
    # 2. Hamwi 公式
    if req.gender == "male":
        hamwi = 48 + 1.1 * (req.height - 152.4)
    else:
        hamwi = 45.5 + 0.9 * (req.height - 152.4)
    
    # 3. Devine 公式
    if req.gender == "male":
        devine = 50 + 0.9 * (req.height - 152.4)
    else:
        devine = 45.5 + 0.9 * (req.height - 152.4)
    
    # 4. Robinson 公式
    if req.gender == "male":
        robinson = 52 + 0.75 * (req.height - 152.4)
    else:
        robinson = 49 + 0.667 * (req.height - 152.4)
    
    # 5. Miller 公式
    if req.gender == "male":
        miller = 56.2 + 0.56 * (req.height - 152.4)
    else:
        miller = 53.1 + 0.535 * (req.height - 152.4)
    
    # 标准体重（各公式平均值）
    standard_weight = round((ideal_bmi_22 + hamwi + devine + robinson + miller) / 5, 1)
    
    # 健康 BMI 区间（18.5 - 24.9）
    min_healthy = round(18.5 * h * h, 1)
    max_healthy = round(24.9 * h * h, 1)
    
    # 对超重人群：先给一个更容易达到的目标（在当前体重基础上减 10%）
    current_bmi = req.weight / (h * h)
    threshold = 24.0 * h * h  # 健康 BMI 上限
    
    achievable_target = None
    achievable_desc = ""
    if current_bmi > 28:
        # BMI > 28：建议先减 10-15% 作为第一阶段目标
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
    
    # 难度评估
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
    """共享 AI 预算：不能让一个租户疯狂调 /chat 把额度吃光。"""
    from backend.core.quotas import LLM_CALLS_PER_DAY, llm_quota

    allowed, _used, limit = llm_quota(user_id)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"今日 AI 调用已达上限（{limit} 次），明天 00:00 重置；日常记录不受影响",
        )


# ─── AI 健康报告 ───
class ReportRequest(BaseModel):
    user_id: str = "default"
    detailed: bool = False
    metrics: Optional[dict] = None
    user_context: Optional[str] = None
    base_report: Optional[str] = None

@app.post("/ai-health-report")
def ai_health_report(req: ReportRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """生成 AI 增强健康报告。"""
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
    """轮询 v1 报告任务；只有所属租户能读取。"""
    from backend.agent.report import coordinator

    user_id = v1_body_user(None, token_user)
    job = coordinator.get(report_id, user_id=user_id)
    if job is None:
        raise HTTPException(status_code=404, detail="报告任务不存在或已过期")
    return job



# ─── 运动建议 ───
class ExerciseRequest(BaseModel):
    user_id: str = "default"

@app.post("/exercise-advice")
def exercise_advice(req: ExerciseRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """获取 AI 运动建议。"""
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
    """用 AI Agent 处理一条聊天消息。"""
    user_id = v1_body_user(req.user_id, token_user)
    require_llm_quota(user_id)
    agent = get_agent(user_id)

    # sync_metrics 已经刷新了内存里的档案，不需要再读一次 DB。
    if req.metrics:
        agent.sync_metrics(req.metrics)

    # 上下文只进本轮提示词，不写入历史。
    result = agent.chat(req.message, context=req.user_context, trace_route="chat")
    reply = result["reply"]
    return ChatResponse(reply=reply, action=result.get("action"),
                        sources=result.get("sources", []),
                        degraded=reply.startswith(LLM_UNAVAILABLE),
                        awaiting_reply=bool(result.get("awaiting_reply")),
                        hitl_category=result.get("hitl_category"))


@app.get("/profile/{user_id}", response_model=ProfileResponse)
def get_user_profile(user_id: str, token_user: Optional[str] = Depends(v1_token_user)):
    """获取用户档案。"""
    user_id = v1_path_user(user_id, token_user)
    profile = get_profile(user_id)
    return ProfileResponse(success=True, profile=profile)


@app.post("/profile", response_model=ProfileResponse)
def save_user_profile(req: ProfileRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """保存用户档案（偏好、习惯等）。"""
    user_id = v1_body_user(req.user_id, token_user)
    profile = save_profile(user_id, req.data)
    # 刷新 Agent 缓存
    agent_cache.refresh(user_id)
    return ProfileResponse(success=True, profile=profile)


@app.post("/sync-metrics", response_model=ProfileResponse)
def sync_metrics(req: ProfileRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """同步前端上报的基础指标（体重、目标、BMI 等）。"""
    user_id = v1_body_user(req.user_id, token_user)
    profile = update_basic_metrics(user_id, req.data)
    agent_cache.refresh(user_id)
    return ProfileResponse(success=True, profile=profile)


# ─── 结构化产品数据 API ───
@app.get("/api/v1/users/{user_id}/snapshot")
def get_user_snapshot(user_id: str, token_user: Optional[str] = Depends(v1_token_user)):
    """返回可复用的用户档案、身体状态、习惯和事件摘要。"""
    user_id = v1_path_user(user_id, token_user)
    return {"success": True, "snapshot": build_user_snapshot(user_id)}


@app.get("/api/v1/users/{user_id}/profile")
def get_user_profile_section(user_id: str, token_user: Optional[str] = Depends(v1_token_user)):
    """返回基础用户信息，供下游产品复用。"""
    user_id = v1_path_user(user_id, token_user)
    snapshot = build_user_snapshot(user_id)
    return {"success": True, "user_id": user_id, "profile": snapshot["profile"]}


@app.put("/api/v1/users/profile")
def update_user_profile_section(req: DataSectionRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """更新基础用户信息，例如姓名、性别、年龄、身高。"""
    user_id = v1_body_user(req.user_id, token_user)
    profile = update_profile_section(user_id, "profile", req.data)
    agent_cache.refresh(user_id)
    return {"success": True, "profile": profile}


@app.get("/api/v1/users/{user_id}/body-state")
def get_user_body_state(user_id: str, token_user: Optional[str] = Depends(v1_token_user)):
    """返回当前身体指标和目标状态。"""
    user_id = v1_path_user(user_id, token_user)
    snapshot = build_user_snapshot(user_id)
    return {"success": True, "user_id": user_id, "body_state": snapshot["body_state"]}


@app.put("/api/v1/users/body-state")
def update_user_body_state(req: DataSectionRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """更新当前身体指标和目标状态。"""
    user_id = v1_body_user(req.user_id, token_user)
    profile = update_profile_section(user_id, "body_state", req.data)
    agent_cache.refresh(user_id)
    return {"success": True, "profile": profile}


@app.get("/api/v1/users/{user_id}/habits")
def get_user_habits(user_id: str, token_user: Optional[str] = Depends(v1_token_user)):
    """返回偏好、习惯和可复用的个性化数据。"""
    user_id = v1_path_user(user_id, token_user)
    snapshot = build_user_snapshot(user_id)
    return {"success": True, "user_id": user_id, "habits": snapshot["habits"]}


@app.put("/api/v1/users/habits")
def update_user_habits(req: DataSectionRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """更新偏好、习惯和可复用的个性化数据。"""
    user_id = v1_body_user(req.user_id, token_user)
    profile = update_profile_section(user_id, "habits", req.data)
    agent_cache.refresh(user_id)
    return {"success": True, "profile": profile}


# ─── 饮食偏好 ───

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
    """获取结构化饮食偏好（不吃、喜欢、过敏、限制）。"""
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
    """更新结构化饮食偏好。"""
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
    """添加一条不喜欢的食物/替代项。"""
    user_id = v1_body_user(user_id, token_user)
    profile = get_profile(user_id)
    dislikes = profile.get("food_dislikes", [])
    # 兼容历史数据里存成纯字符串的条目。
    dislikes = [{"food": d} if isinstance(d, str) else d for d in dislikes if d]
    # 去重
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
    """按食物名删除一条不喜欢的食物。"""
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
    """追加一条结构化用户事件，供下游产品复用。"""
    user_id = v1_body_user(req.user_id, token_user)
    event = append_event(user_id, req.dict())
    agent_cache.refresh(user_id)
    return {"success": True, "event": event}


@app.post("/api/v1/users/events/batch")
def create_user_events_batch(req: UserEventsBatchRequest, token_user: Optional[str] = Depends(v1_token_user)):
    """批量追加结构化用户事件。"""
    user_id = v1_body_user(req.user_id, token_user)
    stored = append_events_batch(user_id, req.events)
    agent_cache.refresh(user_id)
    return {"success": True, "count": len(stored), "events": stored}


@app.get("/api/v1/users/{user_id}/events")
def list_user_events(user_id: str, event_type: str = "", limit: int = 100,
                     token_user: Optional[str] = Depends(v1_token_user)):
    """列出结构化用户事件，可按类型过滤。"""
    user_id = v1_path_user(user_id, token_user)
    events = read_events(user_id)
    if event_type:
        events = [event for event in events if event.get("event_type") == event_type]
    events = events[-max(1, min(limit, 500)):]
    return {"success": True, "user_id": user_id, "events": events}


# ─── 天气（户外运动适宜度）───

@app.get("/api/v1/weather")
def current_weather(city: str = "", date: str = "", user_id: str = "",
                    token_user: Optional[str] = Depends(v1_optional_user_id)):
    """返回天气状况，以及户外训练的好/谨慎/避免结论。

    不传城市时回退到用户档案。没有配置 WEATHER_API_KEY 时，响应标记为
    `source: "simulated"`。传入的 user_id 只有和签名 token 一致才生效；
    匿名调用仍然可以显式指定城市。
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


# ─── 演示场景 ───

class DemoLoadRequest(BaseModel):
    user_id: str = "default"
    confirm: bool = False


@app.get("/api/v1/demos")
def list_demo_scenarios():
    """列出内置场景（只返回元数据，可安全调用）。"""
    from backend.domain.scenarios import list_scenarios
    return {"success": True, "demos": list_scenarios()}


@app.post("/api/v1/demos/{demo_id}/load")
def load_demo_scenario(demo_id: str, req: DemoLoadRequest,
                       token_user: Optional[str] = Depends(v1_token_user)):
    """用场景数据替换当前租户的数据。

    破坏性操作：会清空目标租户的饮食、睡眠、事件和对话。必须传
    `confirm=true`，避免误触发。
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


# ─── 静态文件服务（前端）───

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# GET + HEAD：uptime 探针和 CDN 经常用 HEAD 探测，
# 只写 @app.get 会返回 405。
@app.api_route("/", methods=["GET", "HEAD"])
def serve_index():
    """提供 SlimTrack 主前端页面。"""
    return FileResponse(os.path.join(PROJECT_ROOT, "SlimTrack.html"), media_type="text/html")

@app.api_route("/interview", methods=["GET", "HEAD"])
def serve_interview_showcase():
    """构建里带了面试展示页时提供它。

    这个页面是评审材料，故意被 gitignore，所以干净 checkout / CI runner 里
    没有它。这种情况下返回 404，而不是让 ``FileResponse`` 抛 500；本地和
    demo 构建带了页面就继续正常提供。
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
    """构建里带了可选产品演示页时提供它。

    这个页面是被 gitignore 的评审材料，干净 checkout 可能没有。没有时返回
    404，而不是让 ``FileResponse`` 抛 500。
    """
    candidates = (
        os.path.join(PROJECT_ROOT, "demo", "demo.html"),
        # 目录调整前本地副本的向后兼容回退。
        os.path.join(PROJECT_ROOT, "interview", "demo.html"),
        os.path.join(PROJECT_ROOT, "demo.html"),
    )
    for path in candidates:
        if os.path.exists(path):
            return FileResponse(path, media_type="text/html")
    raise HTTPException(status_code=404, detail="演示页未随当前发布包提供")


@app.get("/favicon.ico")
def favicon():
    """压掉浏览器对 favicon 的 404。"""
    from fastapi.responses import Response
    return Response(status_code=204)

# 提供 SlimTrack_files/ 目录（CSS、JS 等）
app.mount("/SlimTrack_files", StaticFiles(directory=os.path.join(PROJECT_ROOT, "SlimTrack_files")), name="static")


# ─── 入口 ───


if __name__ == "__main__":
    import uvicorn
    print(f"SlimTrack AI Backend starting on http://{HOST}:{PORT}")
    print(f"Frontend available at http://{HOST}:{PORT}/")
    uvicorn.run(app, host=HOST, port=PORT)
