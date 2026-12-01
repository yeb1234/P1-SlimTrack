"""Redis 在这里有三个不同角色——不只是“缓存”。

1. L2 缓存：进程重启后仍在，且所有副本共享。
2. 分布式限流器：2 个以上副本时，进程内计数是错的（每个副本都会放行完整
   配额），所以窗口放在 Redis 里。
3. Token 吊销列表：无状态 JWT 想支持登出，必须维护黑名单；TTL = token
   剩余寿命，因此会自动清理。
"""

import hashlib
import json
import time
import uuid

import redis


def _client(url: str) -> "redis.Redis":
    return redis.from_url(
        url,
        decode_responses=True,
        socket_timeout=1.0,
        socket_connect_timeout=1.0,
        health_check_interval=30,
    )


class RedisCache:
    name = "L2-redis"

    def __init__(self, url: str, ttl: int = 120):
        self.ttl = ttl
        self.client = _client(url)
        self.client.ping()

    def get(self, key: str):
        raw = self.client.get(key)
        return json.loads(raw) if raw is not None else None

    def set(self, key: str, value, ttl: int = None) -> None:
        self.client.set(
            key,
            json.dumps(value, ensure_ascii=False, default=str),
            ex=ttl or self.ttl,
        )

    def delete(self, key: str) -> None:
        self.client.delete(key)

    def delete_prefix(self, prefix: str) -> int:
        count = 0
        for key in self.client.scan_iter(match=prefix + "*", count=200):
            self.client.delete(key)
            count += 1
        return count

    def stats(self) -> dict:
        try:
            info = self.client.info("memory")
            return {
                "level": self.name,
                "keys": self.client.dbsize(),
                "used_memory_human": info.get("used_memory_human"),
            }
        except Exception as exc:
            return {"level": self.name, "error": str(exc)}


class RedisRateLimiter:
    """基于有序集合的滑动窗口限流器。

    ZSET score = 请求时间戳；先删掉窗口外的旧记录，再计数。Pipeline 以事务
    方式执行，并发副本看到一致的计数，不会超额放行。
    """

    def __init__(self, url: str, prefix: str = "slimtrack:rl:"):
        self.prefix = prefix
        self.client = _client(url)
        self.client.ping()

    def allow(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        full_key = self.prefix + key
        now = time.time()
        member = f"{now:.6f}:{uuid.uuid4().hex[:6]}"
        pipe = self.client.pipeline(transaction=True)
        pipe.zremrangebyscore(full_key, 0, now - window_seconds)
        pipe.zadd(full_key, {member: now})
        pipe.zcard(full_key)
        pipe.expire(full_key, window_seconds)
        results = pipe.execute()
        count = results[2]
        return count <= limit, count


class TokenRevocation:
    """带 TTL 的 JWT 黑名单——不用服务端 session 也能登出。"""

    def __init__(self, url: str):
        self.client = _client(url)
        self.client.ping()

    @staticmethod
    def _key(token: str) -> str:
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]
        return f"slimtrack:revoked:{digest}"

    def revoke(self, token: str, ttl_seconds: int) -> None:
        self.client.set(self._key(token), "1", ex=max(1, int(ttl_seconds)))

    def is_revoked(self, token: str) -> bool:
        return bool(self.client.exists(self._key(token)))
