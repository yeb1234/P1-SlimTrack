"""Tenant + date resolution for MCP tools.

Design notes:
- The server is normally dedicated to one user (stdio transport, one process
  per client), so `SLIMTRACK_USER_ID` provides the session default and tools
  may override it explicitly.
- user_id is validated because it is interpolated into backend URL paths.
- Business dates are computed in UTC+8: the container clock is UTC, so using
  `date.today()` directly would report yesterday for users in China.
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
