"""Shared bearer-identity rules for every API version.

One place decides how a request becomes a tenant:

* Authorization: Bearer <JWT> is the only identity source.
* The token signature and expiry are verified in ``backend.core.auth``.
* A logout denylist in Redis can revoke a still-valid token.
* A deleted tenant's token stops working immediately (60s cached existence).
* Demo tokens carry ``scope=demo`` and are accepted only by the v1 walkthrough;
  the account-management v2 surface rejects them.

v1 used to trust a body/query ``user_id``. That is gone: with a token, the
token wins; without one, the route either rejects the call or (only when the
test fixture explicitly opts into ``V1_AUTH_MODE=legacy``) falls back to the
old key. Production defaults to ``jwt``.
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


# ---------- Token extraction ----------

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
        # Availability over strict revocation while Redis is down.
        return False


def _tenant_exists(user_id: str, *, allow_demo: bool) -> bool:
    if allow_demo and DEMO_LOGIN_ENABLED and user_id == DEMO_TENANT_ID:
        # The demo tenant is a public data namespace, not an app_users row.
        return True
    key = f"tenant:exists:{user_id}"
    cached = cache_mod.get(key)
    if cached is not None:
        return bool(cached)
    exists = get_storage().users.exists(user_id)
    cache_mod.set(key, exists, ttl=60)
    return exists


def _touch_seen(user_id: str) -> None:
    """Record activity, throttled to one UPDATE per tenant per 5 minutes."""
    key = f"seen:{user_id}"
    if cache_mod.get(key):
        return
    cache_mod.set(key, 1, ttl=300)
    try:
        get_storage().users.touch(user_id)
    except Exception:
        pass


# Public alias used by v2; the underscore name keeps the internal helper
# obvious while the API-level name stays readable.
touch_seen = _touch_seen


# ---------- Dependencies ----------

def current_user_id(authorization: Optional[str] = Header(default=None)) -> str:
    """v2 contract: a user-scoped JWT, existing active tenant, no demo scope."""
    token, claims = _claims(authorization, allow_demo=False)
    user_id = claims["sub"]
    if _revoked(token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token revoked")
    if not _tenant_exists(user_id, allow_demo=False):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account no longer exists")
    _touch_seen(user_id)
    return user_id


def token_only(authorization: Optional[str] = Header(default=None)) -> str:
    """Signature-only dependency for purge after a soft delete.

    No tenant-existence or revocation check: the point is to let a just-deleted
    account finish its own irreversible cleanup. It still cannot address another
    tenant.
    """
    _, claims = _claims(authorization, allow_demo=False)
    return claims["sub"]


def v1_token_user(authorization: Optional[str] = Header(default=None)) -> Optional[str]:
    """Return the v1 caller identity, or None when no token was sent.

    No token is allowed here only so the route can apply the legacy test
    fallback (or return 401 in the production default). An invalid token is
    always rejected, never silently downgraded to anonymous.
    """
    if not authorization:
        return None
    token, claims = _claims(authorization, allow_demo=True)
    user_id = claims["sub"]
    if _revoked(token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token revoked")
    # MCP is an internal, server-signed caller: it may read fixture/scenario
    # tenants that have data but no app_users row. External JWTs never carry
    # this scope.
    if claims.get("scope") != "mcp" and not _tenant_exists(user_id, allow_demo=True):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account no longer exists")
    _touch_seen(user_id)
    return user_id


def v1_optional_user_id(authorization: Optional[str] = Header(default=None)) -> Optional[str]:
    """Optional v1 identity for public-but-personalizable routes (weather)."""
    if not authorization:
        return None
    return v1_token_user(authorization)


def demo_user_id() -> str:
    """The only tenant a demo-scoped token can address."""
    return DEMO_TENANT_ID


# ---------- v1 compatibility resolution ----------

def v1_body_user(requested_user_id: Optional[str], token_user_id: Optional[str]) -> str:
    """Resolve a body/query identity for a v1 route.

    With a token, the token wins and a client-supplied id is ignored (the same
    rule as v2). Without a token, production rejects; the legacy fixture may
    still address the requested key.
    """
    if token_user_id:
        return token_user_id
    if V1_AUTH_MODE == "legacy":
        return requested_user_id or DEMO_TENANT_ID
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing Bearer token")


def v1_path_user(path_user_id: str, token_user_id: Optional[str]) -> str:
    """Resolve identity for routes whose path already names a tenant.

    A token for A calling /users/B/... is an explicit cross-tenant attempt and
    gets 403, not a silent substitution. This keeps the error visible to tests
    and clients instead of masking an IDOR attempt as a successful read.
    """
    if token_user_id:
        if path_user_id != token_user_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Token does not own this user_id")
        return token_user_id
    if V1_AUTH_MODE == "legacy":
        return path_user_id
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing Bearer token")
