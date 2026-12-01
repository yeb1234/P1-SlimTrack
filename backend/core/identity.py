"""所有 API 版本共享的 Bearer 身份规则。

一个地方决定请求如何变成租户：

* Authorization: Bearer <JWT> 是唯一身份来源。
* token 的签名和有效期在 ``backend.core.auth`` 校验。
* Redis 中的登出吊销名单可以让仍然有效的 token 立即失效。
* 已删除租户的 token 立即失效（租户是否存在会缓存 60 秒）。
* demo token 带 ``scope=demo``，只允许 v1 体验链路；v2 账号管理接口会拒绝。

v1 过去信任 body/query 里的 ``user_id``，现在不再如此：带 token 时以 token 为准；
不带 token 时，路由要么拒绝，要么（仅当测试夹具显式设置 ``V1_AUTH_MODE=legacy``）
回退到旧 key。生产默认 ``jwt``。
"""

from typing import Optional

from fastapi import Header, HTTPException, status

from . import auth
from . import cache as cache_mod
from .cache import bootstrap as cache_bootstrap
from .config import (
    DEMO_LOGIN_ENABLED,
    DEMO_TENANT_ID,
    V1_AUTH_MODE,
)
from ..db.storage import get_storage


# ---------- 提取 token ----------

def _bearer_token(authorization: Optional[str]) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing Bearer token")
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing Bearer token")
    return token


def _claims(authorization: Optional[str], *, allow_demo: bool) -> tuple[str, dict]:
    token = _bearer_token(authorization)
    claims = auth.verify_token_claims(token)
    if not claims:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
    if claims.get("scope") == "demo" and not allow_demo:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Demo token cannot access account APIs")
    return token, claims


def _revoked(token: str) -> bool:
    revocation = cache_bootstrap.STATE.get("revocation")
    if revocation is None:
        return False
    try:
        return bool(revocation.is_revoked(token))
    except Exception:
        # Redis 不可用时优先保证可用性，不强制吊销。
        return False


def _tenant_exists(user_id: str, *, allow_demo: bool) -> bool:
    if allow_demo and DEMO_LOGIN_ENABLED and user_id == DEMO_TENANT_ID:
        # demo 租户是公开数据命名空间，不对应 app_users 行。
        return True
    key = f"tenant:exists:{user_id}"
    cached = cache_mod.get(key)
    if cached is not None:
        return bool(cached)
    exists = get_storage().users.exists(user_id)
    cache_mod.set(key, exists, ttl=60)
    return exists


def _touch_seen(user_id: str) -> None:
    """记录活跃时间；每个租户最多每 5 分钟写一次 UPDATE。"""
    key = f"seen:{user_id}"
    if cache_mod.get(key):
        return
    cache_mod.set(key, 1, ttl=300)
    try:
        get_storage().users.touch(user_id)
    except Exception:
        pass


# v2 使用的公开别名；内部仍然保留带下划线的名字，方便区分内部实现和
# API 层可读名称。
touch_seen = _touch_seen


# ---------- 依赖 ----------

def current_user_id(authorization: Optional[str] = Header(default=None)) -> str:
    """v2 契约：用户级 JWT、租户存在且有效、不允许 demo scope。"""
    token, claims = _claims(authorization, allow_demo=False)
    user_id = claims["sub"]
    if _revoked(token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token revoked")
    if not _tenant_exists(user_id, allow_demo=False):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account no longer exists")
    _touch_seen(user_id)
    return user_id


def token_only(authorization: Optional[str] = Header(default=None)) -> str:
    """软删除后执行彻底清理时使用的“只验签名”依赖。

    这里不检查租户是否存在、也不检查吊销名单：目的就是让刚刚删除的账号
    能完成自己的不可逆清理。它仍然不能操作其他租户。
    """
    _, claims = _claims(authorization, allow_demo=False)
    return claims["sub"]


def v1_token_user(authorization: Optional[str] = Header(default=None)) -> Optional[str]:
    """返回 v1 调用方身份；没有发送 token 时返回 None。

    这里允许无 token 返回 None，只是为了让路由能应用 legacy 测试回退
    （生产默认则返回 401）。无效 token 始终拒绝，不会静默降级成匿名。
    """
    if not authorization:
        return None
    token, claims = _claims(authorization, allow_demo=True)
    user_id = claims["sub"]
    if _revoked(token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token revoked")
    # MCP 是内部、由服务端签名的调用方：它可以读取有数据但没有 app_users 行的
    # 测试夹具/场景租户。外部 JWT 不会带这个 scope。
    if claims.get("scope") != "mcp" and not _tenant_exists(user_id, allow_demo=True):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account no longer exists")
    _touch_seen(user_id)
    return user_id


def v1_optional_user_id(authorization: Optional[str] = Header(default=None)) -> Optional[str]:
    """用于“公开但可个性化”路由（天气）的可选 v1 身份。"""
    if not authorization:
        return None
    return v1_token_user(authorization)


def demo_user_id() -> str:
    """demo scope 的 token 唯一可以访问的租户。"""
    return DEMO_TENANT_ID


# ---------- v1 兼容解析 ----------

def v1_body_user(requested_user_id: Optional[str], token_user_id: Optional[str]) -> str:
    """解析 v1 路由的 body/query 身份。

    带 token 时以 token 为准，客户端传入的 id 会被忽略（与 v2 同一规则）。
    不带 token 时，生产环境直接拒绝；legacy 测试夹具仍然可以访问请求里的 key。
    """
    if token_user_id:
        return token_user_id
    if V1_AUTH_MODE == "legacy":
        return requested_user_id or DEMO_TENANT_ID
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing Bearer token")


def v1_path_user(path_user_id: str, token_user_id: Optional[str]) -> str:
    """解析路径里已经写明租户的 v1 路由身份。

    A 的 token 调 /users/B/... 属于显式跨租户尝试，直接 403，不做静默替换。
    这样测试和客户端能看到真实的越权错误，而不是把 IDOR 尝试伪装成成功读取。
    """
    if token_user_id:
        if path_user_id != token_user_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Token does not own this user_id")
        return token_user_id
    if V1_AUTH_MODE == "legacy":
        return path_user_id
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing Bearer token")
