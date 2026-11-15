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
    def get(self, user_id: str) -> dict:
        ...

    @abstractmethod
    def save(self, user_id: str, data: dict) -> dict:
        ...


class EventRepository(ABC):
    """Append-only health event log for one tenant."""

    @abstractmethod
    def read(self, user_id: str) -> list[dict]:
        ...

    @abstractmethod
    def append(self, user_id: str, event: dict) -> dict:
        ...

    @abstractmethod
    def replace(self, user_id: str, events: list[dict]) -> None:
        ...


class UserRepository(ABC):
    """Identity store. user_id is always generated server-side."""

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

    def health(self) -> dict:
        return {"backend": self.name, "status": "ok"}
