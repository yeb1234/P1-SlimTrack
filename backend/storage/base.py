"""Storage abstraction layer.

Business code depends on these interfaces, never on a concrete database or
file format. That gives us three benefits:
1. Swappable backends (JSON files for the demo, PostgreSQL for production).
2. A single place to apply caching and tenant scoping.
3. A clean story to tell in an interview (dependency inversion + repository).
"""

from abc import ABC, abstractmethod
from typing import Optional


class ProfileRepository(ABC):
    """Health profile + conversation history for one tenant."""

    @abstractmethod
    def delete(self, user_id: str) -> None:
        """Remove the tenant's profile (account deletion)."""

    @abstractmethod
    def get(self, user_id: str) -> dict:
        ...

    @abstractmethod
    def merge(self, user_id: str, patch: dict) -> dict:
        """Atomically merge `patch` into the stored profile and return the result.

        Must NOT read-modify-write in application code: concurrent partial
        updates would overwrite each other (measured: 8 concurrent field
        updates kept only 1 field before this rule was enforced).
        """

    def save(self, user_id: str, data: dict) -> dict:
        """Backwards-compatible alias of merge()."""
        return self.merge(user_id, data)


class NutritionRepository(ABC):
    """Meal / water entries, one row per log."""

    @abstractmethod
    def append(self, user_id: str, entry: dict) -> dict:
        ...

    @abstractmethod
    def list_by_date(self, user_id: str, date: str) -> list[dict]:
        ...

    @abstractmethod
    def clear(self, user_id: str) -> None:
        ...


class SleepRepository(ABC):
    """Sleep entries, one row per log."""

    @abstractmethod
    def append(self, user_id: str, entry: dict) -> dict:
        ...

    @abstractmethod
    def list_by_date(self, user_id: str, date: str) -> list[dict]:
        ...

    @abstractmethod
    def clear(self, user_id: str) -> None:
        ...


class EventRepository(ABC):
    """Append-only health event log for one tenant."""

    @abstractmethod
    def read(self, user_id: str) -> list[dict]:
        ...

    @abstractmethod
    def count(self, user_id: str) -> int:
        """Row count without loading rows — used for per-tenant write caps."""

    @abstractmethod
    def append(self, user_id: str, event: dict) -> dict:
        ...

    @abstractmethod
    def append_many(self, user_id: str, events: list[dict]) -> list[dict]:
        """Insert a batch in one round trip (used by /events/batch)."""

    @abstractmethod
    def replace(self, user_id: str, events: list[dict]) -> None:
        ...


class ConversationRepository(ABC):
    """Append-only chat log.

    Kept separate from the profile on purpose: chat is an event stream, and
    storing it as a JSONB array inside the profile meant every message rewrote
    the whole array (read-modify-write), losing concurrent appends and costing
    four round trips per turn.
    """

    @abstractmethod
    def append(self, user_id: str, role: str, content: str, keep: int = 60) -> dict:
        ...

    @abstractmethod
    def append_many(self, user_id: str, messages: list[dict], keep: int = 60) -> None:
        ...

    @abstractmethod
    def list_recent(self, user_id: str, limit: int = 20) -> list[dict]:
        ...

    @abstractmethod
    def clear(self, user_id: str) -> None:
        ...


class UserRepository(ABC):
    """Identity store. user_id is always generated server-side."""

    @abstractmethod
    def touch(self, user_id: str) -> None:
        """Update last_seen_at. Callers throttle to ~1 per 5 min per tenant."""

    @abstractmethod
    def list_tenants(self, limit: int = 50, offset: int = 0,
                     status: Optional[str] = None) -> list[dict]:
        """Admin listing, newest first."""

    @abstractmethod
    def update_tenant(self, user_id: str, fields: dict) -> None:
        """Whitelisted admin update (status / quotas)."""

    @abstractmethod
    def recent_audit(self, user_id: str, limit: int = 20) -> list[dict]:
        """Newest-first audit entries for one tenant."""

    @abstractmethod
    def get_record(self, user_id: str) -> Optional[dict]:
        """Tenant row: status, quotas, timestamps. None when unknown."""

    @abstractmethod
    def set_status(self, user_id: str, status: str) -> None:
        """active / suspended / deleted. Soft delete keeps data recoverable."""

    @abstractmethod
    def purge(self, user_id: str) -> None:
        """Hard delete the credential row (irreversible)."""

    @abstractmethod
    def record_audit(self, user_id: str, action: str, detail: dict) -> None:
        """Append a tenant-level audit entry."""

    @abstractmethod
    def exists(self, user_id: str) -> bool:
        """Cheap tenant check — used to invalidate tokens after deletion."""

    @abstractmethod
    def delete_user(self, user_id: str) -> None:
        """Remove the credential row (account deletion)."""

    @abstractmethod
    def create_user(self, username: str, password_hash: str, salt: str) -> str:
        ...

    @abstractmethod
    def get_credential(self, username: str) -> Optional[tuple[str, str, str]]:
        """Return (user_id, salt, password_hash) or None."""

    @abstractmethod
    def list_users(self) -> list[dict]:
        ...


class StorageBackend(ABC):
    """A complete persistence backend."""

    name: str = "base"

    @property
    @abstractmethod
    def profiles(self) -> ProfileRepository:
        ...

    @property
    @abstractmethod
    def events(self) -> EventRepository:
        ...

    @property
    @abstractmethod
    def users(self) -> UserRepository:
        ...

    @property
    @abstractmethod
    def conversations(self) -> ConversationRepository:
        ...

    @property
    @abstractmethod
    def nutrition(self) -> NutritionRepository:
        ...

    @property
    @abstractmethod
    def sleep(self) -> SleepRepository:
        ...

    def health(self) -> dict:
        return {"backend": self.name, "status": "ok"}
