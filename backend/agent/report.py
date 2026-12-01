"""租户安全、有并发上限的 AI 报告生成。

为什么需要这个模块
------------------
报告不是普通请求：一次 LLM 调用可能几十秒，还花真钱。用户同时狂点
“生成报告”会带来四类故障：

1. **缓存击穿**：每个标签页都没命中同一个 key，一起打供应商。
2. **重复劳动**：同一租户双击，付两次钱。
3. **队头阻塞**：一个租户排了 20 个请求，其他租户全在后面等。
4. **租户串数据**：报告用了错误的 user_id 生成，或两个并发调用共享了
   同一个 Agent 的可变聊天历史。

下面的协调器刻意做得很“无聊”：单进程执行器 + 硬性 worker 上限 + 有界
准入队列 + 每租户一个活跃槽 + 每请求 singleflight future + 按租户和
数据签名索引的共享缓存。对当前单副本部署是正确的。多副本时缓存已经通过
Redis 共享，但 singleflight/有界队列会变成每副本各一份；扩副本之前应改用
Redis 锁或独立的报告 worker。
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from typing import Callable, Optional

from ..core import cache
from . import tracing
from .cache import get_agent
from ..core.config import (
    LLM_MODEL,
    REPORT_CACHE_TTL_SECONDS,
    REPORT_JOB_TTL_SECONDS,
    REPORT_MAX_ATTEMPTS,
    REPORT_MAX_CONCURRENCY,
    REPORT_QUEUE_MAX,
    REPORT_RETRY_BASE_SECONDS,
    REPORT_RETRY_MAX_SECONDS,
    REPORT_SYNC_WAIT_SECONDS,
)
from ..domain.content import get_prompt
from ..core.disclaimer import append_report_disclaimer
from ..core.logging import request_id_var
from ..core.quotas import llm_quota

logger = logging.getLogger("slimtrack.report")


MAX_CONTEXT_CHARS = 12000
MAX_BASE_REPORT_CHARS = 12000


# ── 由 API 层向客户端返回的错误 ───────────────────────────────────────
class ReportError(Exception):
    status_code = 500
    code = "report_error"
    retry_after = 0

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ReportBusy(ReportError):
    status_code = 429
    code = "report_busy"
    retry_after = 3

    def __init__(self, message: str = "当前账号已有一份报告正在生成，请稍后重试"):
        super().__init__(message)


class ReportQueueFull(ReportError):
    status_code = 503
    code = "report_queue_full"
    retry_after = 10

    def __init__(self, message: str = "报告生成队列已满，请稍后重试"):
        super().__init__(message)


class ReportQuotaExceeded(ReportError):
    status_code = 429
    code = "llm_quota_exceeded"
    retry_after = 60

    def __init__(self, used: int, limit: int):
        super().__init__(f"今日 AI 调用已达上限（{limit} 次），明天 00:00 重置")
        self.used = used
        self.limit = limit


class ReportGenerationFailed(ReportError):
    status_code = 503
    code = "report_generation_failed"


class ReportRateLimited(ReportError):
    status_code = 429
    code = "llm_rate_limited"
    retry_after = 30

    def __init__(self, message: str = "AI 服务当前繁忙（上游限流），请稍后重试"):
        super().__init__(message)


class ReportTimeout(ReportError):
    status_code = 504
    code = "llm_timeout"
    retry_after = 30

    def __init__(self, message: str = "AI 服务响应超时，请稍后重试"):
        super().__init__(message)


def _is_rate_limit(exc: Exception) -> bool:
    name = type(exc).__name__.lower()
    text = str(exc).lower()
    return (
        getattr(exc, "status_code", None) == 429
        or "ratelimit" in name
        or "rate limit" in text
        or "tpm rate" in text
        or " 429" in text
    )


def _is_timeout(exc: Exception) -> bool:
    name = type(exc).__name__.lower()
    text = str(exc).lower()
    return "timeout" in name or "timed out" in text or "timeout" in text


def _retry_after_seconds(exc: Exception) -> Optional[float]:
    """供应商给了 Retry-After 就用它，否则返回 None。"""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if not headers:
        return None
    try:
        value = headers.get("retry-after") or headers.get("Retry-After")
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


# 所有报告 worker 共用同一个上游 TPM 窗口。没有共享冷却时，两个 worker
# 可能各自收到 429 后并行 sleep/retry，正是本模块要避免的
# “限流叠加”。这个时间戳是进程内的；多副本部署时应
# 挪到 Redis。
_provider_lock = threading.Lock()
_provider_cooldown_until = 0.0


def _wait_provider_cooldown() -> None:
    while True:
        with _provider_lock:
            remaining = _provider_cooldown_until - time.time()
        if remaining <= 0:
            return
        time.sleep(min(remaining, 1.0))


def _set_provider_cooldown(seconds: float) -> None:
    global _provider_cooldown_until
    with _provider_lock:
        _provider_cooldown_until = max(
            _provider_cooldown_until,
            time.time() + max(0.0, seconds),
        )


# ── 任务状态 ───────────────────────────────────────────────────────────────
@dataclass
class _Job:
    report_id: str
    user_id: str
    signature: str
    job_key: str
    request_id: str = "-"
    status: str = "queued"          # queued | running | done | failed
    created_at: float = field(default_factory=time.time)
    started_at: float = 0.0
    finished_at: float = 0.0
    report: str = ""
    error: str = ""
    error_code: str = ""
    cached: bool = False
    future = None

    def public(self, position: int = 0) -> dict:
        payload = {
            "status": self.status,
            "report_id": self.report_id,
            "position": position,
            "cached": self.cached,
            "elapsed_ms": (
                int(((self.finished_at or time.time()) - self.created_at) * 1000)
                if self.created_at else 0
            ),
        }
        if self.report:
            payload["report"] = self.report
        if self.error:
            payload["error"] = self.error
            payload["error_code"] = self.error_code
        return payload


def _cache_key(user_id: str, signature: str) -> str:
    return f"slimtrack:v1:report:{user_id}:{signature}"


def data_signature(
    user_id: str,
    detailed: bool,
    metrics: Optional[dict],
    user_context: Optional[str],
    base_report: Optional[str],
    server_context: str,
) -> str:
    """对所有会改变答案的输入做稳定哈希。

    服务端上下文也参与计算，所以体重/睡眠/饮食数据一变就会自动产生新签名。
    相同 payload 的双击会得到同一个签名，并入正在执行的任务。
    """
    payload = {
        "user_id": user_id,
        "detailed": bool(detailed),
        "metrics": metrics or {},
        "user_context": (user_context or "")[:MAX_CONTEXT_CHARS],
        "base_report": (base_report or "")[:MAX_BASE_REPORT_CHARS],
        "server_context": server_context[:MAX_CONTEXT_CHARS],
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class ReportCoordinator:
    """有界 worker 池 + 每租户 singleflight + 共享结果缓存。"""

    def __init__(
        self,
        max_workers: int = REPORT_MAX_CONCURRENCY,
        queue_max: int = REPORT_QUEUE_MAX,
        cache_ttl: int = REPORT_CACHE_TTL_SECONDS,
        job_ttl: int = REPORT_JOB_TTL_SECONDS,
    ):
        self.max_workers = max(1, int(max_workers))
        self.queue_max = max(1, int(queue_max))
        self.cache_ttl = int(cache_ttl)
        self.job_ttl = int(job_ttl)

        self._executor = ThreadPoolExecutor(
            max_workers=self.max_workers,
            thread_name_prefix="report",
        )
        # 准入计数包含 running + waiting。没有它，执行器的内部队列
        # 就是无界的，突发流量只会不断堆积待调用供应商的任务，
        # 直到进程内存耗尽。
        self._admission = threading.BoundedSemaphore(self.max_workers + self.queue_max)
        self._lock = threading.Lock()
        self._jobs: dict[str, _Job] = {}
        self._by_signature: dict[str, _Job] = {}
        self._user_active: dict[str, _Job] = {}
        self._stats = {
            "submitted": 0,
            "cache_hits": 0,
            "coalesced": 0,
            "completed": 0,
            "failed": 0,
            "queue_full": 0,
            "busy": 0,
        }

    # ── 公开 API ─────────────────────────────────────────────────────────
    def submit(
        self,
        user_id: str,
        signature: str,
        loader: Callable[[], str],
        wait_seconds: float = REPORT_SYNC_WAIT_SECONDS,
    ) -> dict:
        """执行一份报告，或加入一份完全相同的进行中报告。

        任务在 ``wait_seconds`` 内完成就返回完整结果；否则返回 202 风格的
        排队 payload，里面带 report_id 供客户端轮询。
        """
        key = _cache_key(user_id, signature)
        cached = cache.get(key)
        if isinstance(cached, dict) and cached.get("report"):
            with self._lock:
                self._stats["cache_hits"] += 1
            return {
                "status": "done",
                "report": cached["report"],
                "action": None,
                "cached": True,
                "report_id": cached.get("report_id", ""),
                "elapsed_ms": 0,
            }

        with self._lock:
            self._cleanup_expired()
            job_key = f"{user_id}:{signature}"
            existing = self._by_signature.get(job_key)
            if existing is not None:
                self._stats["coalesced"] += 1
                job = existing
            else:
                active = self._user_active.get(user_id)
                if active is not None and active.signature != signature:
                    self._stats["busy"] += 1
                    raise ReportBusy()
                if not self._admission.acquire(blocking=False):
                    self._stats["queue_full"] += 1
                    raise ReportQueueFull()
                job = _Job(
                    report_id=uuid.uuid4().hex,
                    user_id=user_id,
                    signature=signature,
                    job_key=job_key,
                    request_id=request_id_var.get(),
                )
                self._jobs[job.report_id] = job
                self._by_signature[job_key] = job
                self._user_active[user_id] = job
                self._stats["submitted"] += 1
                job.future = self._executor.submit(self._run, job, loader)

        return self._wait(job, wait_seconds)

    def get(self, report_id: str, user_id: Optional[str] = None) -> Optional[dict]:
        with self._lock:
            job = self._jobs.get(report_id)
            if job is None:
                return None
            if user_id is not None and job.user_id != user_id:
                # 不暴露其他租户任务的存在。
                return None
            position = self._position(job)
            if job.finished_at and time.time() - job.finished_at > self.job_ttl:
                return None
            payload = job.public(position)
            payload["queue"] = self._queue_snapshot()
            return payload

    def wait(self, report_id: str, user_id: Optional[str], timeout: float) -> Optional[dict]:
        job = None
        with self._lock:
            job = self._jobs.get(report_id)
            if job is None or (user_id is not None and job.user_id != user_id):
                return None
        return self._wait(job, timeout)

    def _queue_snapshot(self) -> dict:
        """只返回计数，绝不带租户 id 或报告正文。调用时需持有 _lock。"""
        return {
            "queued": sum(1 for j in self._jobs.values() if j.status == "queued"),
            "running": sum(1 for j in self._jobs.values() if j.status == "running"),
            "capacity": self.max_workers + self.queue_max,
        }

    def stats(self) -> dict:
        with self._lock:
            counters = dict(self._stats)
            queued = sum(1 for j in self._jobs.values() if j.status == "queued")
            running = sum(1 for j in self._jobs.values() if j.status == "running")
            active_tenants = len(self._user_active)
        return {
            "max_workers": self.max_workers,
            "queue_max": self.queue_max,
            "queue_capacity": self.max_workers + self.queue_max,
            "queued": queued,
            "running": running,
            "active_tenants": active_tenants,
            **counters,
        }

    def shutdown(self) -> None:
        self._executor.shutdown(wait=True)

    # ── 内部实现 ─────────────────────────────────────────────────────────
    def _wait(self, job: _Job, timeout: float) -> dict:
        if timeout and timeout > 0 and job.future is not None:
            try:
                job.future.result(timeout=float(timeout))
            except FutureTimeout:
                pass
            except Exception:
                # _run 自己会捕获失败；这里只是执行器层错误的
                # 双保险路径。
                pass

        with self._lock:
            if job.status == "done":
                return {
                    "status": "done",
                    "report": job.report,
                    "action": None,
                    "cached": False,
                    "report_id": job.report_id,
                    "elapsed_ms": int((job.finished_at - job.created_at) * 1000),
                }
            if job.status == "failed":
                if job.error_code == "llm_quota_exceeded":
                    try:
                        used, limit = job.error.split("/", 1)
                        raise ReportQuotaExceeded(used=int(used), limit=int(limit))
                    except ValueError:
                        raise ReportGenerationFailed("AI 调用额度已用尽")
                if job.error_code == "llm_rate_limited":
                    raise ReportRateLimited(job.error or "AI 服务当前繁忙（上游限流），请稍后重试")
                if job.error_code == "llm_timeout":
                    raise ReportTimeout(job.error or "AI 服务响应超时，请稍后重试")
                raise ReportGenerationFailed(job.error or "报告生成失败")
            payload = job.public(self._position(job))
            payload["queue"] = self._queue_snapshot()
            return payload

    def _position(self, job: _Job) -> int:
        if job.status != "queued":
            return 0
        ahead = sum(
            1
            for other in self._jobs.values()
            if other.status == "queued" and other.created_at < job.created_at
        )
        return ahead + 1

    def _run(self, job: _Job, loader: Callable[[], str]) -> None:
        # 执行器运行在 HTTP 请求上下文之外。把原始 request id 重新挂上，
        # 这样 LLM / 失败日志能和发起报告的 POST 日志一起 grep。
        request_token = request_id_var.set(job.request_id or "-")
        job.status = "running"
        job.started_at = time.time()
        queued_ms = (job.started_at - job.created_at) * 1000
        logger.info(
            "report job start user=%s report=%s queued_ms=%.1f",
            job.user_id, job.report_id, queued_ms,
        )
        # 报告在 worker 线程里生成，HTTP 请求的 trace 上下文
        # 这里拿不到。所以这个 span 才是真正的根：它覆盖整次生成，
        # 包括重试；即使客户端已经放弃、稍后才轮询，也会被导出。
        with tracing.trace(
            "report.generate",
            user_id=job.user_id,
            session=tracing.session_id(job.user_id),
            input={
                "report_id": job.report_id,
                "queued_ms": round(queued_ms, 1),
                "signature": job.signature[:16],
            },
            metadata={
                "tenant": job.user_id,
                "route": "ai-health-report",
                "model": LLM_MODEL,
                "request_id": job.request_id or "-",
            },
            tags=["app:slimtrack"],
            route="ai-health-report",
        ) as trace_span:
            try:
                report = loader()
                if not report:
                    raise ReportGenerationFailed("AI 返回空报告")
                job.report = report
                job.status = "done"
                cache.set(
                    _cache_key(job.user_id, job.signature),
                    {
                        "report": report,
                        "report_id": job.report_id,
                        "generated_at": time.time(),
                    },
                    ttl=self.cache_ttl,
                )
                with self._lock:
                    self._stats["completed"] += 1
                logger.info(
                    "report job done user=%s report=%s duration_ms=%.1f",
                    job.user_id, job.report_id, (time.time() - job.started_at) * 1000,
                )
                trace_span.update(output={
                    "status": "done",
                    "chars": len(report),
                    "duration_ms": round((time.time() - job.started_at) * 1000, 1),
                })
            except ReportQuotaExceeded as exc:
                job.status = "failed"
                job.error_code = "llm_quota_exceeded"
                # 编码成 "used/limit"，让 _wait 能重建异常，
                # 而不必跨线程保存异常对象。
                job.error = f"{exc.used}/{exc.limit}"
                with self._lock:
                    self._stats["failed"] += 1
                logger.warning(
                    "report job failed user=%s report=%s code=llm_quota_exceeded",
                    job.user_id, job.report_id,
                )
                trace_span.update(
                    output={"status": "failed", "error_code": job.error_code},
                    level="WARNING", status_message="LLM quota exceeded",
                )
            except ReportError as exc:
                job.status = "failed"
                job.error_code = exc.code
                job.error = exc.message
                with self._lock:
                    self._stats["failed"] += 1
                logger.warning(
                    "report job failed user=%s report=%s code=%s",
                    job.user_id, job.report_id, exc.code,
                )
                trace_span.update(
                    output={"status": "failed", "error_code": job.error_code},
                    level="ERROR", status_message=f"{exc.code}: {exc.message}"[:500],
                )
            except Exception as exc:
                logger.exception("Report job failed user=%s report=%s", job.user_id, job.report_id)
                job.status = "failed"
                job.error_code = "report_generation_failed"
                job.error = str(exc) or "报告生成失败"
                with self._lock:
                    self._stats["failed"] += 1
                trace_span.error(exc)
            finally:
                job.finished_at = time.time()
                self._admission.release()
                with self._lock:
                    if self._user_active.get(job.user_id) is job:
                        self._user_active.pop(job.user_id, None)
                    if self._by_signature.get(job.job_key) is job:
                        self._by_signature.pop(job.job_key, None)
                request_id_var.reset(request_token)

    def _cleanup_expired(self) -> None:
        now = time.time()
        expired = [
            rid for rid, job in self._jobs.items()
            if job.finished_at and now - job.finished_at > self.job_ttl
        ]
        for rid in expired:
            self._jobs.pop(rid, None)


# 每个 API 进程一个协调器。测试可以另建一个，
# 用更小的上限和假的 loader。
coordinator = ReportCoordinator()


def generate_report(
    user_id: str,
    detailed: bool = False,
    metrics: Optional[dict] = None,
    user_context: Optional[str] = None,
    base_report: Optional[str] = None,
    wait_seconds: float = REPORT_SYNC_WAIT_SECONDS,
) -> dict:
    """构建服务端上下文，然后把活交给协调器。"""
    agent = get_agent(user_id)

    # 保留客户端指标写入路径，但要放在生成签名之前，
    # 这样体重变化会产生新报告，而不是命中旧缓存。
    if metrics:
        try:
            agent.sync_metrics(metrics)
            agent.refresh_profile()
        except Exception:
            logger.warning("metrics sync failed for user=%s", user_id, exc_info=True)

    from .report_context import build_report_context

    server_context = build_report_context(user_id, days=14)
    context_block = server_context
    if user_context:
        context_block = (
            f"[客户端补充]\n{user_context[:MAX_CONTEXT_CHARS]}\n\n"
            f"[服务端数据]\n{server_context}"
        )

    task = get_prompt("report.detailed" if detailed else "report.brief")
    if not task:
        raise ReportError("报告提示词未配置，请先同步 content/prompts")
    prompt = f"[用户当前数据]\n{context_block}\n\n[报告任务]\n{task}"
    if base_report:
        prompt = f"{prompt}\n\n[普通报告基底]\n{base_report[:MAX_BASE_REPORT_CHARS]}"

    signature = data_signature(
        user_id, detailed, metrics, user_context, base_report, server_context
    )

    def loader() -> str:
        allowed, used, limit = llm_quota(user_id)
        if not allowed:
            raise ReportQuotaExceeded(used=used, limit=limit)

        for attempt in range(1, max(1, REPORT_MAX_ATTEMPTS) + 1):
            _wait_provider_cooldown()
            try:
                result = agent.generate_report(prompt, raise_on_error=True)
            except Exception as exc:
                if _is_rate_limit(exc):
                    provider_wait = _retry_after_seconds(exc)
                    delay = provider_wait if provider_wait is not None else (
                        REPORT_RETRY_BASE_SECONDS * (2 ** (attempt - 1))
                    )
                    delay = min(max(delay, REPORT_RETRY_BASE_SECONDS), REPORT_RETRY_MAX_SECONDS)
                    delay += random.uniform(0, 1.5)
                    _set_provider_cooldown(delay)
                    if attempt >= max(1, REPORT_MAX_ATTEMPTS):
                        raise ReportRateLimited() from exc
                    logger.warning(
                        "report rate limited user=%s attempt=%s/%s cooldown=%.1fs",
                        user_id, attempt, REPORT_MAX_ATTEMPTS, delay,
                    )
                    # 下一轮循环会等共享冷却；
                    # 这里再睡会双重延迟。
                    continue
                if _is_timeout(exc):
                    raise ReportTimeout() from exc
                raise

            reply = (result.get("reply") or "").strip()
            if not reply or reply.startswith("抱歉，AI 服务暂时不可用"):
                raise ReportGenerationFailed("AI service unavailable or empty response")
            return append_report_disclaimer(reply)

        # 只有所有尝试都被限流时，循环才会走到这里。
        raise ReportRateLimited()

    return coordinator.submit(user_id, signature, loader, wait_seconds=wait_seconds)
