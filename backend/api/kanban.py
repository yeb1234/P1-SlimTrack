"""单用户看板状态同步 API。

为什么单独开一条接口、而不是复用 Web 登录态：

- 看板通常部署在独立 origin（纯静态页面），浏览器的 localStorage token
  在另一个 origin 里读不到，跨 origin 传 token 反而更脆；
- 单人使用，不承担多用户隔离，全表只有 `id = 1` 一行；
- 用一把静态 key（`KANBAN_KEY`）只保护这一个路由，其他业务接口不受影响，
  未配置 key 时接口返回 503。

并发策略是 last-write-wins + rev 乐观锁：PUT 必须带 `base_rev`，和服务端
`rev` 对不上就返回 409 和最新状态，前端据此切换。这样"另一台设备开着旧
页面又保存一次"不会静默覆盖掉新数据。

表由 admin 连接建（DDL），运行期用 app 角色读写。建表是懒执行的，不在
import 阶段连库，避免影响启动。
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

import psycopg
from fastapi import APIRouter, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlmodel import Session

from ..core.config import APP_DB_ROLE, DATABASE_ADMIN_URL, KANBAN_KEY
from ..db.storage import get_storage

router = APIRouter(prefix="/api/kanban", tags=["kanban"])
log = logging.getLogger(__name__)

TABLE = "kanban_state"
_table_ready = False


def _ensure_table() -> bool:
    """建表 + 授权，幂等。失败返回 False，让接口给 503 而不是 500。"""
    global _table_ready
    if _table_ready:
        return True
    stmt = f"""
    CREATE TABLE IF NOT EXISTS {TABLE} (
        id          integer PRIMARY KEY,
        state       jsonb   NOT NULL,
        rev         integer NOT NULL DEFAULT 1,
        updated_at  timestamptz NOT NULL DEFAULT now()
    );
    GRANT SELECT, INSERT, UPDATE ON {TABLE} TO {APP_DB_ROLE};
    """
    try:
        with psycopg.connect(DATABASE_ADMIN_URL, autocommit=True) as conn:
            conn.execute(stmt)
        _table_ready = True
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("kanban_state 建表/授权失败：%s", exc)
        return False


def _guard(key: Optional[str]) -> Optional[JSONResponse]:
    """静态 key 校验 + 表就绪检查；不通过时返回错误响应。"""
    if not KANBAN_KEY:
        return JSONResponse(
            status_code=503,
            content={"error": "KANBAN_KEY 未配置，看板同步接口已禁用"},
        )
    if not key or key != KANBAN_KEY:
        return JSONResponse(status_code=401, content={"error": "X-Kanban-Key 无效"})
    if not _ensure_table():
        return JSONResponse(status_code=503, content={"error": "kanban_state 表不可用"})
    return None


class KanbanStateIn(BaseModel):
    state: Any
    base_rev: int = 0


def _row(session: Session):
    return session.execute(
        text(f"SELECT state, rev, updated_at FROM {TABLE} WHERE id = 1")
    ).first()


@router.get("/state")
def get_state(x_kanban_key: Optional[str] = Header(default=None)):
    denied = _guard(x_kanban_key)
    if denied:
        return denied
    with Session(get_storage().engine) as s:
        row = _row(s)
    if not row:
        return {"state": None, "rev": 0, "updated_at": None}
    return {"state": row[0], "rev": row[1], "updated_at": row[2].isoformat()}


@router.put("/state")
def put_state(body: KanbanStateIn, x_kanban_key: Optional[str] = Header(default=None)):
    denied = _guard(x_kanban_key)
    if denied:
        return denied

    payload = json.dumps(body.state, ensure_ascii=False)
    with Session(get_storage().engine) as s:
        with s.begin():
            row = _row(s)
            if row is None:
                if body.base_rev not in (0,):
                    return JSONResponse(
                        status_code=409,
                        content={
                            "conflict": True,
                            "state": None,
                            "rev": 0,
                            "updated_at": None,
                        },
                    )
                s.execute(
                    text(
                        f"INSERT INTO {TABLE} (id, state, rev, updated_at) "
                        "VALUES (1, CAST(:st AS jsonb), 1, now())"
                    ),
                    {"st": payload},
                )
            else:
                if body.base_rev != row[1]:
                    return JSONResponse(
                        status_code=409,
                        content={
                            "conflict": True,
                            "state": row[0],
                            "rev": row[1],
                            "updated_at": row[2].isoformat(),
                        },
                    )
                s.execute(
                    text(
                        f"UPDATE {TABLE} SET state = CAST(:st AS jsonb), "
                        "rev = rev + 1, updated_at = now() WHERE id = 1"
                    ),
                    {"st": payload},
                )
        fresh = _row(s)

    return {"rev": fresh[1], "updated_at": fresh[2].isoformat()}
