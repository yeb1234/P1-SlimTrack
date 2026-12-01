"""租户运维的管理端接口。

没配置 `ADMIN_TOKEN` 时刻意关闭：未配置的部署绝不能暴露能改配额或清空租户
的路由。

用一把共享 token，而不是每个管理员一个账号。对只有少量租户的部署来说是
相称的；审计表记录改了什么、改到谁，但不记录是哪个具体的人，因为只有一份
凭证。这一点在 MULTI_TENANT.md 里作为已知限制写明。
"""

import secrets
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel

from ..core.config import ADMIN_TOKEN
from ..db.storage import get_storage

router = APIRouter(prefix="/api/v2/admin", tags=["v2 · admin"])

ALLOWED_STATUS = ("active", "suspended", "deleted")


def require_admin(x_admin_token: str = Header(default="")) -> None:
    if not ADMIN_TOKEN:
        raise HTTPException(status_code=503, detail="管理接口未启用：未配置 ADMIN_TOKEN")
    # compare_digest：常量时间比较，token 不能靠时序猜出来。
    if not secrets.compare_digest(x_admin_token, ADMIN_TOKEN):
        raise HTTPException(status_code=401, detail="管理员令牌无效")


class TenantPatch(BaseModel):
    status: Optional[str] = None
    event_quota: Optional[int] = None
    llm_daily_quota: Optional[int] = None


@router.get("/tenants")
def list_tenants(status: str = "", limit: int = Query(50, ge=1, le=200),
                 offset: int = Query(0, ge=0), _: None = Depends(require_admin)):
    """租户列表，最新在前。`status` 过滤 active / suspended / deleted。"""
    rows = get_storage().users.list_tenants(limit, offset, status or None)
    return {"count": len(rows), "limit": limit, "offset": offset, "tenants": rows}


@router.get("/tenants/{user_id}")
def tenant_detail(user_id: str, _: None = Depends(require_admin)):
    storage = get_storage()
    record = storage.users.get_record(user_id)
    if not record:
        raise HTTPException(status_code=404, detail="租户不存在")
    return {
        "tenant": record,
        "events": storage.events.count(user_id),
        "audit": storage.users.recent_audit(user_id, 20),
    }


@router.patch("/tenants/{user_id}")
def patch_tenant(user_id: str, body: TenantPatch, _: None = Depends(require_admin)):
    """修改状态或每租户配额。

    配额变更必须立即生效，所以这里直接删掉缓存上限，而不是等 5 分钟 TTL。
    """
    from ..core import cache as cache_mod

    storage = get_storage()
    record = storage.users.get_record(user_id)
    if not record:
        raise HTTPException(status_code=404, detail="租户不存在")

    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if not fields:
        raise HTTPException(status_code=400, detail="没有需要更新的字段")
    if "status" in fields and fields["status"] not in ALLOWED_STATUS:
        raise HTTPException(status_code=400, detail=f"status 只能是 {' / '.join(ALLOWED_STATUS)}")

    storage.users.update_tenant(user_id, fields)
    storage.users.record_audit(user_id, "admin_update", fields)

    cache_mod.delete(f"quota:limits:{user_id}")
    if "status" in fields:
        cache_mod.set(f"tenant:exists:{user_id}", fields["status"] == "active", ttl=60)
    return {"updated": True, "user_id": user_id, "fields": fields}


@router.post("/tenants/{user_id}/restore")
def restore_tenant(user_id: str, _: None = Depends(require_admin)):
    """把软删除或暂停的租户恢复为 active。"""
    from ..core import cache as cache_mod

    storage = get_storage()
    if not storage.users.get_record(user_id):
        raise HTTPException(status_code=404, detail="租户不存在")

    storage.users.set_status(user_id, "active")
    storage.users.record_audit(user_id, "admin_restore", {})
    cache_mod.set(f"tenant:exists:{user_id}", True, ttl=60)
    return {"restored": True, "user_id": user_id}


@router.post("/tenants/{user_id}/purge")
def purge_tenant(user_id: str, _: None = Depends(require_admin)):
    """硬删除。不可逆；管理员不需要先软删除的前置条件。"""
    from ..core import cache as cache_mod
    from ..agent.cache import drop

    storage = get_storage()
    if not storage.users.get_record(user_id):
        raise HTTPException(status_code=404, detail="租户不存在")

    removed = storage.events.count(user_id)
    storage.events.replace(user_id, [])
    storage.nutrition.clear(user_id)
    storage.sleep.clear(user_id)
    storage.conversations.clear(user_id)
    storage.profiles.delete(user_id)
    storage.users.purge(user_id)

    cache_mod.invalidate_user(user_id)
    cache_mod.set(f"tenant:exists:{user_id}", False, ttl=3600)
    drop(user_id)
    return {"purged": True, "user_id": user_id, "events_removed": removed}
