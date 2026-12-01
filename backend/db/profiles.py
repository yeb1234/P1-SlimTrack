"""User Profile Manager — storage-agnostic, cache-backed.

Previously this module read/wrote JSON files directly. It now delegates to
the storage abstraction and invalidates cached profile/snapshot on writes.
All public function signatures are unchanged, so callers need no edits.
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
    # Cache-aside invalidation: drop this tenant's cached profile + snapshot.
    cache.delete(cache.profile_key(user_id))
    cache.delete(cache.snapshot_key(user_id))
    return result


CONVERSATION_KEEP = 60          # ~30 turns


def _migrate_legacy_history(user_id: str) -> None:
    """Move the old JSONB array into the append-only table once.

    Before this, history lived in `profile["conversation_history"]` and every
    message rewrote the whole array. Existing installs still hold data there,
    so move it on first write. append_many is a single transaction: it either
    copies everything or nothing, which makes the "clear afterwards" step safe.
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
    """Append one message. Atomic: no read-modify-write, safe under concurrency."""
    _migrate_legacy_history(user_id)
    return get_storage().conversations.append(
        user_id, role, content, keep=CONVERSATION_KEEP
    )


def get_conversation_history(user_id: str = "default", limit: int = 20) -> list[dict]:
    """Most recent `limit` messages, oldest first."""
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
    """Apply only the provided fields.

    Sending the whole profile back (the previous behaviour) turns a partial
    update into a full overwrite: two concurrent tab edits would each write
    their own stale copy and one would win entirely.
    """
    patch = {k: metrics[k] for k in ALLOWED_METRIC_KEYS if k in metrics}
    if not patch:
        return get_profile(user_id)

    # Derive BMI when only weight/height is supplied — API callers (MCP, scripts)
    # don't compute it, and a stale BMI leaks into every generated report.
    if "bmi" not in patch and ("weight" in patch or "height" in patch):
        height = patch.get("height") or get_profile(user_id).get("height")
        weight = patch.get("weight") or get_profile(user_id).get("weight")
        try:
            if height and weight:
                patch["bmi"] = round(float(weight) / (float(height) / 100) ** 2, 1)
        except (TypeError, ValueError, ZeroDivisionError):
            pass

    return save_profile(user_id, patch)
