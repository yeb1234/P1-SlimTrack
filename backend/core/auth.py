"""Authentication & multi-tenant identity primitives — standard library only.

Design goals (interview-friendly):
- JWT signed with HS256 implemented via hmac + base64 (no third-party dep).
- Passwords hashed with PBKDF2-HMAC-SHA256 + per-user random salt.
- Identity store accessed via the storage abstraction (SQLite locally, PG in prod).
- user_id is generated server-side, never trusted from client. Access tokens
  carry user_id; downstream APIs derive identity from the token.
"""

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Optional

from .config import JWT_SECRET, JWT_TTL_SECONDS, PBKDF2_ROUNDS
from ..db.storage import get_storage


# ---------- JWT (HS256) ----------

def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(payload_b64: str) -> str:
    sig = hmac.new(JWT_SECRET.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return _b64url_encode(sig)


def issue_token(user_id: str, ttl: int = JWT_TTL_SECONDS, scope: Optional[str] = None) -> str:
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    now = int(time.time())
    payload_data = {"sub": user_id, "iat": now, "exp": now + ttl}
    if scope:
        payload_data["scope"] = scope
    payload = _b64url_encode(json.dumps(payload_data, separators=(",", ":")).encode())
    signing_input = f"{header}.{payload}"
    return f"{signing_input}.{_sign(signing_input)}"


def token_remaining_seconds(token: str) -> int:
    """Seconds until expiry — used as the revocation denylist TTL."""
    try:
        payload = json.loads(_b64url_decode(token.split(".")[1]))
        return max(0, int(payload.get("exp", 0) - time.time()))
    except Exception:
        return 0


def verify_token_claims(token: str) -> Optional[dict]:
    """Verify signature + expiry and return the full claim set."""
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        header_b64, payload_b64, sig = parts
        if not hmac.compare_digest(sig, _sign(f"{header_b64}.{payload_b64}")):
            return None
        payload = json.loads(_b64url_decode(payload_b64))
        if payload.get("exp", 0) < int(time.time()):
            return None
        if not payload.get("sub"):
            return None
        return payload
    except Exception:
        return None


def verify_token(token: str) -> Optional[str]:
    claims = verify_token_claims(token)
    return claims.get("sub") if claims else None


# ---------- Password hashing ----------

def hash_password(password: str, salt: Optional[bytes] = None) -> tuple[str, str]:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return _b64url_encode(salt), _b64url_encode(dk)


def verify_password(password: str, salt_b64: str, hash_b64: str) -> bool:
    try:
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), _b64url_decode(salt_b64), PBKDF2_ROUNDS)
        return hmac.compare_digest(_b64url_encode(dk), hash_b64)
    except Exception:
        return False


# ---------- Identity store (delegated) ----------

def create_user(username: str, password: str) -> tuple[str, str]:
    """Return (user_id, token). Raises ValueError if username exists."""
    username = username.strip().lower()
    if not username or not password:
        raise ValueError("username and password are required")
    if len(password) < 6:
        raise ValueError("password must be at least 6 characters")
    salt_b64, hash_b64 = hash_password(password)
    try:
        user_id = get_storage().users.create_user(username, hash_b64, salt_b64)
    except ValueError as exc:
        msg = str(exc).lower()
        if "already exists" in msg or "duplicate" in msg or "unique" in msg:
            raise ValueError("username already exists")
        raise
    return user_id, issue_token(user_id)


def authenticate(username: str, password: str) -> Optional[str]:
    username = username.strip().lower()
    row = get_storage().users.get_credential(username)
    if not row:
        # Constant-time-ish dummy check to reduce timing oracle.
        verify_password(password, _b64url_encode(b"0" * 16), _b64url_encode(b"0" * 32))
        return None
    user_id, salt_b64, hash_b64 = row
    if not verify_password(password, salt_b64, hash_b64):
        return None
    return issue_token(user_id)


def list_users() -> list[dict]:
    return get_storage().users.list_users()
