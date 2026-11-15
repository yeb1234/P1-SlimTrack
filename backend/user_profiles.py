"""User Profile Manager — storage-agnostic, cache-backed.

Previously this module read/wrote JSON files directly. It now delegates to
the storage abstraction and invalidates cached profile/snapshot on writes.
All public function signatures are unchanged, so callers need no edits.
"""

from backend import cache
from backend.storage import get_storage
from backend.storage.defaults import DEFAULT_PROFILE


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


def add_conversation_entry(user_id: str, role: str, content: str):
    profile = get_profile(user_id)
    history = profile.get("conversation_history", [])
    from datetime import datetime
    history.append({"role": role, "content": content, "time": datetime.now().isoformat()})
    max_hist = profile.get("max_history", 30)
    if len(history) > max_hist:
        history = history[-max_hist:]
    profile["conversation_history"] = history
    save_profile(user_id, {"conversation_history": history})


ALLOWED_METRIC_KEYS = (
    "name", "gender", "height", "weight", "goal_weight", "age",
    "activity_level", "tdee", "daily_intake",
    "weekly_loss_target", "bmi",
    "exercise_preferences", "product_preferences",
    "dietary_preferences", "favorite_foods", "food_dislikes", "caution_notes",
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
