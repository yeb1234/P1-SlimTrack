"""Tenant-safe, bounded AI report generation.

Why this module exists
----------------------
A report is not a normal request: one LLM call can take tens of seconds and
cost real money. A burst of concurrent "生成报告" clicks therefore creates
four separate failure modes:

1. **Cache breakdown** — every tab misses the same key and calls the provider.
2. **Duplicate work** — the same tenant double-clicks, paying twice.
3. **Head-of-line blocking** — one tenant queues 20 requests, every other
   tenant waits behind them.
4. **Tenant bleed** — the report is generated against the wrong user_id, or
   one agent's mutable chat history is shared by two concurrent calls.

The coordinator below is intentionally boring: one process-local executor with
a hard worker ceiling, a bounded admission queue, a per-tenant active slot, a
per-request singleflight future, and a shared cache keyed by tenant + data
signature. It is correct for the current single-replica deployment. With
multiple replicas the cache is already shared through Redis, but the
singleflight/bounded queue would be per replica; use a Redis lock or a
dedicated report worker before scaling out.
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

from . import cache
from . import tracing
from .agent_cache import get_agent
from .config import (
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
from .disclaimer import append_report_disclaimer
from .logging_setup import request_id_var
from .quotas import llm_quota

logger = logging.getLogger("slimtrack.report")


# ── Prompts (kept here so the v1 and v2 endpoints share one implementation) ──
REPORT_PROMPT = """请基于下面的真实数据，写一份可以直接给用户看的中文健康评估。

写作要求（按重要性排序）：
1. 开头一句话说清"当前最主要的问题是什么"，不要铺垫，不要寒暄。
2. 每个判断都要带数字。不要写"蛋白质偏低"，要写"蛋白质 62g，目标 122g，只有一半"。
3. 区分"数据显示"与"我的推断"，推断要写明依据。
4. 动作要具体到量、频次、时间点，不要写"注意饮食""适当运动"。
5. 某项数据不足时直接说明，并给出"先记录 N 天"的建议，不要编造。
6. 禁止这些过时或有害建议：少食多餐、只做有氧、断碳水、每天称重、空腹有氧、
   用代餐替代所有正餐、靠出汗降体重。
7. 出现用药、摄入低于 1200kcal、胸闷气短晕厥等情况时，明确建议就医。

结构（严格使用这些二级标题，不要加表格，不要分隔线）：
## 一句话结论
## 数据质量
## 主要发现
## 下一步（3 个动作）
## 需要留意
"""

REPORT_PROMPT_BRIEF = """基于下面的真实数据，用中文写一份简短健康评估（不超过 200 字）。

要求：先一句话结论；再列 2 条带数字的发现；最后 2 条可执行动作（含具体量）。
结构用这些二级标题：
## 一句话结论
## 主要发现
## 下一步（2 个动作）
"""

MAX_CONTEXT_CHARS = 12000
MAX_BASE_REPORT_CHARS = 12000


# ── Errors surfaced by the API layer ───────────────────────────────────────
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
    """Use the provider's Retry-After when present, otherwise None."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if not headers:
        return None
    try:
        value = headers.get("retry-after") or headers.get("Retry-After")
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


# A single upstream TPM window is shared by all report workers. Without a
# shared cooldown, two workers can each receive 429 and sleep/retry in
# parallel, which is the "limit/throttle pile-up" this module is meant to
# prevent. This timestamp is process-local; a multi-replica deployment should
# move it into Redis.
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


# ── Job state ───────────────────────────────────────────────────────────────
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
    """Stable hash of everything that changes the answer.

    The server context is included, so new weight/sleep/food data automatically
    produces a new signature. A double-click with the same payload produces the
    same signature and joins the in-flight job.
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
    """Bounded worker pool + per-tenant singleflight + shared result cache."""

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
        # Admission counts running + waiting jobs. Without it the executor's
        # internal queue is unbounded and a burst would just accumulate
        # provider-bound work until the process runs out of memory.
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

    # ── public API ─────────────────────────────────────────────────────────
    def submit(
        self,
        user_id: str,
        signature: str,
        loader: Callable[[], str],
        wait_seconds: float = REPORT_SYNC_WAIT_SECONDS,
    ) -> dict:
        """Run one report, or join an identical in-flight report.

        Returns a completed result when the job finishes inside
        ``wait_seconds``; otherwise returns a 202-style queued payload with a
        report_id the client can poll.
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
                # Do not reveal existence of another tenant's job.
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
        """Counts only — never tenant ids or report text. Call under _lock."""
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

    # ── internals ─────────────────────────────────────────────────────────
    def _wait(self, job: _Job, timeout: float) -> dict:
        if timeout and timeout > 0 and job.future is not None:
            try:
                job.future.result(timeout=float(timeout))
            except FutureTimeout:
                pass
            except Exception:
                # _run captures failures itself; this is only a belt-and-braces
                # path for an executor-level error.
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
        # The executor runs outside the HTTP request context. Re-attach the
        # originating request id so LLM / failure logs can be grepped together
        # with the POST that queued the report.
        request_token = request_id_var.set(job.request_id or "-")
        job.status = "running"
        job.started_at = time.time()
        queued_ms = (job.started_at - job.created_at) * 1000
        logger.info(
            "report job start user=%s report=%s queued_ms=%.1f",
            job.user_id, job.report_id, queued_ms,
        )
        # The report is generated in a worker thread, so the HTTP request's
        # trace context is not available here. This span is therefore the real
        # root: it lives for the whole generation, including retries, and is
        # exported even when the client has already given up and polled later.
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
                # Encode as "used/limit" so _wait can rebuild the exception without
                # storing exception objects across threads.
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


# One coordinator per API process. Tests can instantiate a separate one with
# smaller bounds and a fake loader.
coordinator = ReportCoordinator()


def generate_report(
    user_id: str,
    detailed: bool = False,
    metrics: Optional[dict] = None,
    user_context: Optional[str] = None,
    base_report: Optional[str] = None,
    wait_seconds: float = REPORT_SYNC_WAIT_SECONDS,
) -> dict:
    """Build the server-side context, then hand the work to the coordinator."""
    agent = get_agent(user_id)

    # Keep the client metrics write path, but do it before the signature so a
    # changed weight produces a new report rather than a stale cache hit.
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

    task = REPORT_PROMPT if detailed else REPORT_PROMPT_BRIEF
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
                    # The next loop iteration waits on the shared cooldown;
                    # sleeping here too would double the delay.
                    continue
                if _is_timeout(exc):
                    raise ReportTimeout() from exc
                raise

            reply = (result.get("reply") or "").strip()
            if not reply or reply.startswith("抱歉，AI 服务暂时不可用"):
                raise ReportGenerationFailed("AI service unavailable or empty response")
            return append_report_disclaimer(reply)

        # The loop only exits here if every attempt was rate-limited.
        raise ReportRateLimited()

    return coordinator.submit(user_id, signature, loader, wait_seconds=wait_seconds)
