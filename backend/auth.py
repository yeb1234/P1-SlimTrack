"""Authentication & multi-tenant identity primitives — standard library only.

Design goals (interview-friendly):
- JWT signed with HS256 implemented via hmac + base64 (no third-party dep).
- Passwords hashed with PBKDF2-HMAC-SHA256 + per-user random salt.
- SQLite user store; user_id is generated server-side, never trusted from client.
- Access token carries user_id; downstream APIs derive identity from the token,
  NOT from request params — this is the core of tenant isolation.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from typing import Optional

from .config import JWT_SECRET, JWT_TTL_SECONDS, PBKDF2_ROUNDS

DB_DIR = os.path.join(os.path.dirname(__file__), "auth_db")
os.makedirs(DB_DIR, exist_ok=True)
DB_PATH = os.path.join(DB_DIR, "users.sqlite3")


# ---------- JWT (HS256) ----------

def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(payload_b64: str) -> str:
    sig = hmac.new(JWT_SECRET.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return _b64url_encode(sig)


def issue_token(user_id: str, ttl: int = JWT_TTL_SECONDS) -> str:
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    now = int(time.time())
    payload = _b64url_encode(json.dumps(
        {"sub": user_id, "iat": now, "exp": now + ttl}, separators=(",", ":")
    ).encode())
    signing_input = f"{header}.{payload}"
    return f"{signing_input}.{_sign(signing_input)}"


def verify_token(token: str) -> Optional[str]:
    """Return user_id if token is valid and unexpired, else None."""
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
        return payload.get("sub")
    except Exception:
        return None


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


# ---------- SQLite user store ----------

def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            salt TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            created_at INTEGER NOT NULL
        )
    """)
    return conn


def create_user(username: str, password: str) -> tuple[str, str]:
    """Return (user_id, token). Raises ValueError if username exists."""
    username = username.strip().lower()
    if not username or not password:
        raise ValueError("username and password are required")
    if len(password) < 6:
        raise ValueError("password must be at least 6 characters")
    salt_b64, hash_b64 = hash_password(password)
    user_id = "u_" + secrets.token_hex(8)
    try:
        with _connect() as conn:
            conn.execute(
                "INSERT INTO users (user_id, username, salt, password_hash, created_at) VALUES (?,?,?,?,?)",
                (user_id, username, salt_b64, hash_b64, int(time.time())),
            )
    except sqlite3.IntegrityError:
        raise ValueError("username already exists")
    return user_id, issue_token(user_id)


def authenticate(username: str, password: str) -> Optional[str]:
    """Return token on success, None on failure (uniform failure to avoid user enumeration)."""
    username = username.strip().lower()
    with _connect() as conn:
        row = conn.execute(
            "SELECT user_id, salt, password_hash FROM users WHERE username=?", (username,)
        ).fetchone()
    if not row:
        # Constant-time-ish dummy check to reduce timing oracle.
        verify_password(password, _b64url_encode(b"0" * 16), _b64url_encode(b"0" * 32))
        return None
    user_id, salt_b64, hash_b64 = row
    if not verify_password(password, salt_b64, hash_b64):
        return None
    return issue_token(user_id)


def list_users() -> list[dict]:
    with _connect() as conn:
        rows = conn.execute("SELECT user_id, username, created_at FROM users ORDER BY created_at").fetchall()
    return [{"user_id": r[0], "username": r[1], "created_at": r[2]} for r in rows]
