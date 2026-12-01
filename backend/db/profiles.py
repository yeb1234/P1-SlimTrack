"""用户档案管理器——与存储解耦，带缓存。

这个模块以前直接读写 JSON 文件。现在委托给 storage 抽象，并在写入时让缓存
档案/快照失效。所有公开函数签名不变，调用方无需修改。
"""

import logging

from backend.core import cache
from backend.db.storage import get_storage
from backend.db.storage.defaults import DEFAULT_PROFILE

logger = logging.getLogger("slimtrack.profile")


def get_profile(user_id: str = "default") -> dict:
    return cache.get_or_set(
        cache.profile_key(user_id),
        lambda: get_storage().profiles.get(user_id),
    )


def save_profile(user_id: str, data: dict):
    result = get_storage().profiles.save(user_id, data)
    # Cache-aside 失效：删掉该租户的缓存档案 + 快照。
    cache.delete(cache.profile_key(user_id))
    cache.delete(cache.snapshot_key(user_id))
    return result


CONVERSATION_KEEP = 60          # 约 30 轮


def _migrate_legacy_history(user_id: str) -> None:
    """把旧的 JSONB 数组一次性搬到只追加表。

    以前历史存在 `profile["conversation_history"]`，每条消息都要重写整个数组。
    已有部署的数据还在那里，所以首次写入时迁移。append_many 是单事务：要么
    全拷贝，要么全不拷，因此后续“清空旧字段”是安全的。
    """
    legacy = get_profile(user_id).get("conversation_history") or []
    if not legacy:
        return
    try:
        get_storage().conversations.append_many(user_id, legacy, keep=CONVERSATION_KEEP)
    except Exception:
        logger.warning("conversation migration failed for %s; will retry", user_id)
        return
    get_storage().profiles.merge(user_id, {"conversation_history": []})
    cache.delete(cache.profile_key(user_id))
    logger.info("migrated %d legacy conversation entries for %s", len(legacy), user_id)


def add_conversation_entry(user_id: str, role: str, content: str):
    """追加一条消息。原子操作：不做读-改-写，并发安全。"""
    _migrate_legacy_history(user_id)
    return get_storage().conversations.append(
        user_id, role, content, keep=CONVERSATION_KEEP
    )


def get_conversation_history(user_id: str = "default", limit: int = 20) -> list[dict]:
    """最近 `limit` 条消息，从旧到新。"""
    return get_storage().conversations.list_recent(user_id, limit=limit)


ALLOWED_METRIC_KEYS = (
    "name", "gender", "height", "weight", "goal_weight", "age",
    "activity_level", "tdee", "daily_intake",
    "weekly_loss_target", "bmi",
    "exercise_preferences", "product_preferences",
    "dietary_preferences", "favorite_foods", "food_dislikes", "caution_notes",
    "demo_scenario",
)


def update_basic_metrics(user_id: str, metrics: dict):
    """只更新传入的字段。

    把整个档案回传（以前的行为）会把局部更新变成整体覆盖：两个标签页并发编辑
    各写一份过期副本，最终只有一个能完整获胜。
    """
    patch = {k: metrics[k] for k in ALLOWED_METRIC_KEYS if k in metrics}
    if not patch:
        return get_profile(user_id)

    # 只传体重/身高时推导 BMI——API 调用方（MCP、脚本）
    # 不会自己算，过期 BMI 会泄漏进每份生成的报告。
    if "bmi" not in patch and ("weight" in patch or "height" in patch):
        height = patch.get("height") or get_profile(user_id).get("height")
        weight = patch.get("weight") or get_profile(user_id).get("weight")
        try:
            if height and weight:
                patch["bmi"] = round(float(weight) / (float(height) / 100) ** 2, 1)
        except (TypeError, ValueError, ZeroDivisionError):
            pass

    return save_profile(user_id, patch)
