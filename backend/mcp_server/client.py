"""HTTP client for the SlimTrack backend.

Differences from the old per-call `httpx.Client(...)`:
- one pooled client (keep-alive) instead of a new connection per tool call;
- 4xx is not retried (it will fail identically), 5xx and network errors are;
- errors become BackendError carrying a *client-safe* message, so tool output
  never leaks stack traces or provider internals.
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
        # The MCP server is an internal caller. It mints a short-lived JWT for
        # the tenant it is acting for; the backend then applies the same bearer
        # rules as any other v1 caller instead of trusting a query/body user_id.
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
