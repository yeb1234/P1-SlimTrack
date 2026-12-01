"""存储工厂。

Postgres 是唯一后端。文件/SQLite 实现已移除：它只是 Postgres 就位前用来
给 demo 做引导的；保留它意味着每个方法都要写两遍（算上抽象层是三遍），
为一条没人跑的代码路径永久付这个成本。

现在残留的 STORAGE_BACKEND=file 会直接报错，而不是悄悄回退——一个以为自己在
写文件、实际在写 Postgres 的部署，比启动失败更糟。
"""

from backend.core.config import STORAGE_BACKEND

_backend = None


def get_storage():
    global _backend
    if _backend is None:
        if STORAGE_BACKEND != "postgres":
            raise RuntimeError(
                f"STORAGE_BACKEND={STORAGE_BACKEND!r} 不再支持：file 后端已移除。"
                "请设置 STORAGE_BACKEND=postgres（或删除该环境变量）。"
            )
        from .sqlmodel_store import SqlModelStorage
        _backend = SqlModelStorage()
    return _backend


def reset_storage() -> None:
    """测试用：强制重新选择后端。"""
    global _backend
    _backend = None
