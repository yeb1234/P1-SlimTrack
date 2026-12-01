"""MCP 工具的租户 + 日期解析。

设计说明：
- 服务通常只服务一个用户（stdio 传输，每个客户端一个进程），所以
  `SLIMTRACK_USER_ID` 提供会话默认值，工具也可以显式覆盖。
- user_id 要校验，因为它会被拼进后端 URL 路径。
- 业务日期按 UTC+8 计算：容器时钟是 UTC，直接用 `date.today()` 对中国用户
  会报成昨天。
"""

import os
import re
from datetime import date, datetime, timedelta, timezone

USER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
BUSINESS_TZ = timezone(timedelta(hours=8))
DEFAULT_USER_ID = os.getenv("SLIMTRACK_USER_ID", "default")


def resolve_user_id(explicit: str = "") -> str:
    uid = (explicit or DEFAULT_USER_ID).strip()
    if not USER_ID_PATTERN.match(uid):
        raise ValueError(
            "user_id 只能包含字母、数字、下划线、连字符，长度 1-64"
        )
    return uid


def today() -> str:
    return datetime.now(BUSINESS_TZ).date().isoformat()


def resolve_date(value: str = "") -> str:
    if not value:
        return today()
    try:
        return date.fromisoformat(value).isoformat()
    except (ValueError, TypeError):
        raise ValueError("date 必须是 YYYY-MM-DD 格式")


def resolve_days(days: int, default: int = 7, maximum: int = 180) -> int:
    if days is None or days <= 0:
        days = default
    return max(1, min(int(days), maximum))


def days_ago(n: int) -> str:
    return (datetime.now(BUSINESS_TZ).date() - timedelta(days=n)).isoformat()
