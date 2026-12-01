"""存储抽象层。

业务代码只依赖这些接口，绝不依赖具体数据库或文件格式。带来三个好处：
1. 后端可替换（demo 用 JSON 文件，生产用 PostgreSQL）。
2. 缓存和租户作用域只有一个统一落点。
3. 面试时有清晰的故事可讲（依赖倒置 + Repository 模式）。
"""

from abc import ABC, abstractmethod
from typing import Optional, TypedDict


class TenantRecord(TypedDict, total=False):
    """UserRepository.get_record 返回的 app_users 行结构。

    以前是裸 dict，record["deleted_att"] 这种拼写错误只会在运行时才炸。
    total=False 是因为后续迁移新增的列在旧行上可能不存在。
    """

    user_id: str
    username: str
    status: str          # active / suspended / deleted
    deleted_at: Optional[str]
    last_seen_at: Optional[str]
    event_quota: Optional[int]     # None = global default
    llm_daily_quota: Optional[int]  # None = global default
    created_at: int


class TenantSummary(TypedDict, total=False):
    """list_tenants（管理端列表）返回的行结构。"""

    user_id: str
    username: str
    status: str
    created_at: int
    last_seen_at: Optional[str]
    event_quota: Optional[int]
    llm_daily_quota: Optional[int]


class AuditEntry(TypedDict, total=False):
    """recent_audit 返回的行结构。"""

    action: str
    detail: dict
    at: str


class ProfileRepository(ABC):
    """单个租户的健康档案 + 对话历史。"""

    @abstractmethod
    def delete(self, user_id: str) -> None:
        """删除租户档案（账号删除）。"""

    @abstractmethod
    def get(self, user_id: str) -> dict:
        ...

    @abstractmethod
    def merge(self, user_id: str, patch: dict) -> dict:
        """把 `patch` 原子合并进已存档案并返回结果。

        应用代码里绝不能读-改-写：并发局部更新会互相覆盖（实测：这条规则
        落地前，8 个并发字段更新最后只保住 1 个字段）。
        """

    def save(self, user_id: str, data: dict) -> dict:
        """merge() 的向后兼容别名。"""
        return self.merge(user_id, data)


class NutritionRepository(ABC):
    """饮食 / 饮水记录，每条日志一行。"""

    @abstractmethod
    def append(self, user_id: str, entry: dict) -> dict:
        ...

    @abstractmethod
    def list_by_date(self, user_id: str, date: str) -> list[dict]:
        ...

    @abstractmethod
    def list_range(self, user_id: str, start_date: str, end_date: str) -> list[dict]:
        """闭区间日期范围内的全部记录，从旧到新。"""
        ...

    @abstractmethod
    def clear(self, user_id: str) -> None:
        ...


class SleepRepository(ABC):
    """睡眠记录，每条日志一行。"""

    @abstractmethod
    def append(self, user_id: str, entry: dict) -> dict:
        ...

    @abstractmethod
    def list_by_date(self, user_id: str, date: str) -> list[dict]:
        ...

    @abstractmethod
    def list_range(self, user_id: str, start_date: str, end_date: str) -> list[dict]:
        """闭区间日期范围内的全部记录，从旧到新。"""
        ...

    @abstractmethod
    def clear(self, user_id: str) -> None:
        ...


class EventRepository(ABC):
    """单个租户的只追加健康事件日志。"""

    @abstractmethod
    def read(self, user_id: str) -> list[dict]:
        ...

    @abstractmethod
    def count(self, user_id: str) -> int:
        """不加载行、只取行数——用于每租户写入上限。"""

    @abstractmethod
    def append(self, user_id: str, event: dict) -> dict:
        ...

    @abstractmethod
    def append_many(self, user_id: str, events: list[dict]) -> list[dict]:
        """一次往返批量插入（供 /events/batch 使用）。"""

    @abstractmethod
    def replace(self, user_id: str, events: list[dict]) -> None:
        ...


class ConversationRepository(ABC):
    """只追加的聊天日志。

    刻意和档案分开：聊天是事件流。如果把它存成档案里的 JSONB 数组，每条消息
    都要重写整个数组（读-改-写），并发追加会丢失，每轮还要四次往返。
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
    """身份存储。user_id 始终由服务端生成。"""

    @abstractmethod
    def touch(self, user_id: str) -> None:
        """更新 last_seen_at。调用方按每租户约 5 分钟 1 次节流。"""

    @abstractmethod
    def list_tenants(self, limit: int = 50, offset: int = 0,
                     status: Optional[str] = None) -> list[TenantSummary]:
        """管理端列表，最新在前。"""

    @abstractmethod
    def update_tenant(self, user_id: str, fields: dict) -> None:
        """管理员白名单更新（状态 / 配额）。"""

    @abstractmethod
    def recent_audit(self, user_id: str, limit: int = 20) -> list[AuditEntry]:
        """单个租户的审计记录，最新在前。"""

    @abstractmethod
    def get_record(self, user_id: str) -> Optional[TenantRecord]:
        """租户行：状态、配额、时间戳。未知时返回 None。"""

    @abstractmethod
    def set_status(self, user_id: str, status: str) -> None:
        """active / suspended / deleted。软删除保留数据，可恢复。"""

    @abstractmethod
    def purge(self, user_id: str) -> None:
        """硬删除凭证行（不可逆）。"""

    @abstractmethod
    def record_audit(self, user_id: str, action: str, detail: dict) -> None:
        """追加一条租户级审计记录。"""

    @abstractmethod
    def exists(self, user_id: str) -> bool:
        """轻量租户存在性检查——用于删除后立即让 token 失效。"""

    @abstractmethod
    def delete_user(self, user_id: str) -> None:
        """删除凭证行（账号删除）。"""

    @abstractmethod
    def create_user(self, username: str, password_hash: str, salt: str) -> str:
        ...

    @abstractmethod
    def get_credential(self, username: str) -> Optional[tuple[str, str, str]]:
        """返回 (user_id, salt, password_hash)，取不到返回 None。"""

    @abstractmethod
    def list_users(self) -> list[dict]:
        ...


class StorageBackend(ABC):
    """完整的持久化后端。"""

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
