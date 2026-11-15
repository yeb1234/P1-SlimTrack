"""v2 API — multi-tenant, authenticated, tenant-isolated endpoints.

This is the interview-focused surface. Key property: the authenticated
user_id comes ONLY from the JWT (via `current_user_id` dependency). Even if a
client sends a different user_id in the body or query string, it is ignored.
That single decision is what prevents cross-tenant data access.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

from . import auth
from .agent import SlimTrackAgent
from .data_store import build_user_snapshot, append_event, read_events
from .user_profiles import get_profile, save_profile, update_basic_metrics
from .security import audit

router = APIRouter(prefix="/api/v2", tags=["v2 · multi-tenant"])


# ---------- Auth dependency ----------

def current_user_id(authorization: Optional[str] = Header(default=None)) -> str:
    """Extract and verify Bearer token; return the tenant's user_id."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing Bearer token")
    token = authorization.split(" ", 1)[1].strip()
    user_id = auth.verify_token(token)
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
    return user_id


# ---------- Request / response models ----------

class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=6, max_length=128)


class LoginIn(BaseModel):
    username: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    # Deliberately NO user_id field. Identity is derived from the token.


class ChatOut(BaseModel):
    reply: str
    action: Optional[dict] = None
    user_id: str


class ProfileOut(BaseModel):
    user_id: str
    profile: dict


class MetricsIn(BaseModel):
    data: dict


class EventIn(BaseModel):
    event_type: str
    payload: dict = Field(default_factory=dict)
    # user_id deliberately not accepted — tenant is derived from token.


# ---------- Agent cache (per tenant) ----------

_agents: dict[str, SlimTrackAgent] = {}


def _agent_for(user_id: str) -> SlimTrackAgent:
    if user_id not in _agents:
        _agents[user_id] = SlimTrackAgent(user_id)
    return _agents[user_id]


# ---------- Auth endpoints ----------

@router.post("/auth/register", response_model=TokenOut)
def register(body: RegisterIn):
    try:
        user_id, token = auth.create_user(body.username, body.password)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    # New tenant starts from a clean profile copy.
    save_profile(user_id, get_profile("default"))
    audit("register", user_id, username=body.username)
    return TokenOut(access_token=token, user_id=user_id)


@router.post("/auth/login", response_model=TokenOut)
def login(body: LoginIn):
    token = auth.authenticate(body.username, body.password)
    if not token:
        audit("login_failed", username=body.username)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    user_id = auth.verify_token(token)
    audit("login_success", user_id, username=body.username)
    return TokenOut(access_token=token, user_id=user_id)


@router.get("/me")
def me(user_id: str = Depends(current_user_id)):
    return {"user_id": user_id, "username": next(
        (u["username"] for u in auth.list_users() if u["user_id"] == user_id), None
    )}


# ---------- Tenant-isolated business endpoints ----------

@router.post("/chat", response_model=ChatOut)
def chat(body: ChatIn, user_id: str = Depends(current_user_id)):
    result = _agent_for(user_id).chat(body.message)
    return ChatOut(reply=result.get("reply", ""), action=result.get("action"), user_id=user_id)


@router.get("/profile", response_model=ProfileOut)
def get_profile_me(user_id: str = Depends(current_user_id)):
    return ProfileOut(user_id=user_id, profile=get_profile(user_id))


@router.put("/profile", response_model=ProfileOut)
def update_profile_me(body: MetricsIn, user_id: str = Depends(current_user_id)):
    profile = update_basic_metrics(user_id, body.data)
    if user_id in _agents:
        _agents[user_id].refresh_profile()
    return ProfileOut(user_id=user_id, profile=profile)


@router.get("/snapshot")
def get_snapshot_me(user_id: str = Depends(current_user_id)):
    return {"user_id": user_id, "snapshot": build_user_snapshot(user_id)}


@router.post("/events")
def create_event_me(body: EventIn, user_id: str = Depends(current_user_id)):
    event = {"event_type": body.event_type, "payload": body.payload}
    event["user_id"] = user_id  # force tenant ownership; ignore any client-supplied id
    return {"success": True, "event": append_event(user_id, event)}


@router.get("/events")
def list_events_me(user_id: str = Depends(current_user_id)):
    return {"user_id": user_id, "events": read_events(user_id)}
