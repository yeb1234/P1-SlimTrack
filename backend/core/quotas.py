"""按租户的配额。

多租户不只是“A 能不能看到 B 的数据”，还包括“一个租户能不能把其他人饿死”。
有两类资源被所有租户共享，需要上限：

1. **事件日志。** 客户端死循环重试能把一个租户的表无限撑大。索引暂时还能
   保住查询速度，但增长没有上限，成本由这张表上的每次查询共同承担。
2. **LLM 预算。** 聊天和报告调用共用一个供应商账号。一个客户端狂刷 /chat
   就会花掉整个部署的预算，再撞上供应商限流，所有人的回复都变差。

两个上限都刻意远高于正常使用：这是防滥用天花板，不是产品套餐。一个人每天
记三餐加一次体重，十年大约写 1.5 万条事件；2 万留了余量。

计数器是非原子的读-改-写。按本应用的目标并发（一个人、几个标签页），每分钟
漂移几个计数，对防滥用上限毫无影响。要做原子得写 Lua 脚本或在 Redis 客户端
用 INCRBY，这里没有实际收益。
"""

from datetime import datetime, timedelta, timezone
import threading

from backend.core import cache

BUSINESS_TZ = timezone(timedelta(hours=8))

MAX_EVENTS_PER_USER = 20000
LLM_CALLS_PER_DAY = 300

# 配额计数是读-改-写。报告突发并发时两个请求可能读到同一个值
# 都放行；加锁让进程内的检查+自增变成原子操作。（Redis 是 L2 缓存，
# 但当前部署只有一个 API 进程；这里的唯一写入者就是关键。）
_quota_lock = threading.Lock()


class QuotaExceeded(Exception):
    """租户超过存储上限时，由写入路径抛出。"""

    def __init__(self, used: int, limit: int):
        self.used = used
        self.limit = limit
        super().__init__(f"event quota exceeded: {used}/{limit}")


def _today() -> str:
    return datetime.now(BUSINESS_TZ).date().isoformat()


def limits_for(user_id: str) -> tuple[int, int]:
    """按租户的上限：(event_quota, llm_daily_quota)。

    从 app_users 读取，单个租户不用发版就能调高或封顶——NULL 表示“用全局默认”。
    缓存 5 分钟，因为每次写入和每次 AI 调用都会读它。
    """
    key = f"quota:limits:{user_id}"
    cached = cache.get(key)
    if cached:
        return int(cached[0]), int(cached[1])

    from backend.db.storage import get_storage

    try:
        record = get_storage().users.get_record(user_id) or {}
    except Exception:
        record = {}
    event_limit = int(record.get("event_quota") or MAX_EVENTS_PER_USER)
    llm_limit = int(record.get("llm_daily_quota") or LLM_CALLS_PER_DAY)
    cache.set(key, (event_limit, llm_limit), ttl=300)
    return event_limit, llm_limit


def _audit(user_id: str, action: str, detail: dict) -> None:
    """审计绝不能弄坏触发它的请求。"""
    try:
        from backend.db.storage import get_storage

        get_storage().users.record_audit(user_id, action, detail)
    except Exception:
        pass


def event_count(user_id: str, refresh: bool = False) -> int:
    """单个租户的缓存行数（60 秒 TTL）。"""
    from backend.db.storage import get_storage

    key = f"quota:events:{user_id}"
    if not refresh:
        cached = cache.get(key)
        if cached is not None:
            return int(cached)
    used = get_storage().events.count(user_id)
    cache.set(key, used, ttl=60)
    return used


def note_event_written(user_id: str) -> None:
    """递增缓存计数而不是失效它（避免每次写入都 count 一次）。"""
    key = f"quota:events:{user_id}"
    cached = cache.get(key)
    if cached is not None:
        cache.set(key, int(cached) + 1, ttl=60)


def ensure_event_quota(user_id: str) -> None:
    """写入前抛 QuotaExceeded，而不是写完之后。"""
    limit, _llm = limits_for(user_id)
    used = event_count(user_id)
    if used >= limit:
        _audit(user_id, "event_quota_exceeded", {"used": used, "limit": limit})
        raise QuotaExceeded(used, limit)


def llm_quota(user_id: str, limit: int = 0) -> tuple[bool, int, int]:
    """从今日预算里消耗一次 LLM 调用。返回 (allowed, used, limit)。

    `limit` 默认取 app_users 里该租户自己的上限。
    """
    if not limit:
        _event_limit, limit = limits_for(user_id)
    key = f"quota:llm:{user_id}:{_today()}"
    with _quota_lock:
        used = int(cache.get(key) or 0)
        if used >= limit:
            _audit(user_id, "llm_quota_exceeded", {"used": used, "limit": limit})
            return False, used, limit
        cache.set(key, used + 1, ttl=86400)
    return True, used + 1, limit
