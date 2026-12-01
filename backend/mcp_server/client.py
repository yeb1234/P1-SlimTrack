"""SlimTrack 后端的 HTTP 客户端。

和以前每次调用新建 `httpx.Client(...)` 的区别：
- 一个连接池客户端（keep-alive），而不是每次工具调用都新建连接；
- 4xx 不重试（重试也是同样失败），5xx 和网络错误会重试；
- 错误转成 BackendError，携带*客户端安全*的消息，工具输出绝不泄漏堆栈或
  供应商内部细节。
"""

import time
from typing import Any, Optional

import httpx

from backend.core.auth import issue_token

DEFAULT_TIMEOUT = 30.0
AI_TIMEOUT = 150.0


class BackendError(RuntimeError):
    def __init__(self, status: int, detail: str, path: str):
        self.status = status
        self.detail = detail
        self.path = path
        super().__init__(detail)


def _extract_detail(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except Exception:
        return (resp.text or "").strip()[:200] or f"HTTP {resp.status_code}"
    detail = body.get("detail") if isinstance(body, dict) else None
    if isinstance(detail, list) and detail:
        first = detail[0]
        if isinstance(first, dict):
            return str(first.get("msg") or first)[:200]
    return str(detail or body)[:200]


class BackendClient:
    def __init__(self, base_url: str, retries: int = 2, user_id: Optional[str] = None):
        self.base_url = base_url.rstrip("/")
        self.retries = retries
        # MCP server 是内部调用方。它为所代表的租户签发短期 JWT；
        # 后端随后按普通 v1 调用方套用同样的 bearer 规则，
        # 而不是信任 query/body 里的 user_id。
        self.user_id = user_id
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=DEFAULT_TIMEOUT,
            trust_env=False,
            headers={"User-Agent": "slimtrack-mcp/2.0"},
        )

    def _request(self, method: str, path: str, *, timeout: Optional[float] = None,
                 **kwargs) -> Any:
        if self.user_id:
            headers = dict(kwargs.pop("headers", {}) or {})
            headers["Authorization"] = "Bearer " + issue_token(
                self.user_id, ttl=300, scope="mcp"
            )
            kwargs["headers"] = headers
        last_error: Optional[Exception] = None
        for attempt in range(self.retries + 1):
            try:
                resp = self._client.request(method, path, timeout=timeout, **kwargs)
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError) as exc:
                last_error = exc
                if attempt == self.retries:
                    break
                time.sleep(0.5 * (attempt + 1))
                continue

            if resp.status_code >= 500:
                last_error = BackendError(resp.status_code, _extract_detail(resp), path)
                if attempt == self.retries:
                    raise last_error
                time.sleep(0.5 * (attempt + 1))
                continue

            if resp.status_code >= 400:
                raise BackendError(resp.status_code, _extract_detail(resp), path)

            return resp.json()

        raise BackendError(0, f"后端不可达: {last_error}", path)

    def get(self, path: str, params: Optional[dict] = None,
            timeout: Optional[float] = None) -> Any:
        return self._request("GET", path, params=params, timeout=timeout)

    def post(self, path: str, json: Optional[dict] = None,
             params: Optional[dict] = None, timeout: Optional[float] = None) -> Any:
        return self._request("POST", path, json=json, params=params, timeout=timeout)

    def put(self, path: str, json: Optional[dict] = None,
            timeout: Optional[float] = None) -> Any:
        return self._request("PUT", path, json=json, timeout=timeout)
