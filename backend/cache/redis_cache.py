"""Redis plays three distinct roles here — not just "a cache".

1. L2 cache: survives process restarts and is shared by every replica.
2. Distributed rate limiter: a per-process counter is wrong at 2+ replicas
   (each replica would allow the full quota), so the window lives in Redis.
3. Token revocation list: logout is impossible with stateless JWT unless you
   keep a denylist; TTL = remaining token lifetime, so it self-cleans.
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
    """Sliding-window limiter backed by a sorted set.

    ZSET score = request timestamp; trim everything older than the window,
    then count. Pipeline runs as a transaction, so concurrent replicas see a
    consistent count and cannot over-admit.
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
    """JWT denylist with TTL — logout without server-side sessions."""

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
