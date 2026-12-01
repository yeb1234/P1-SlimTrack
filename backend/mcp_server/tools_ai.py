"""AI tools.

The old design required the *client* to assemble `user_context` and pass it in.
Now each tool gathers the relevant slices itself, so a bare "给我一份报告"
produces a grounded report instead of a generic one.
"""

from mcp.types import ToolAnnotations

from . import service
from .client import AI_TIMEOUT
from .context import resolve_days, resolve_user_id, today
from .schemas import AIResult
from .server import mcp

# Calls an external model and writes conversation history -> not read-only,
# not idempotent (asking twice produces two exchanges), but not destructive.
AI = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True
)


def _context_block(uid: str, days: int = 7) -> str:
    ctx = service.build_daily_context(uid, today())
    trend = service.build_weight_trend(uid, days)
    nutrition = service.build_nutrition_history(uid, min(days, 14))
    sleep = service.build_sleep_pattern(uid, min(days, 14))
    dietary = service.build_dietary_constraints(uid)
    parts = [
        f"[今日] {ctx.summary}",
        f"[体重趋势] {trend.summary}",
        f"[饮食] {nutrition.summary}",
        f"[睡眠] {sleep.summary}",
        f"[饮食约束] {dietary.summary}",
    ]
    if ctx.alerts:
        parts.append("[风险提示] " + "；".join(ctx.alerts))
    return "\n".join(parts)


@mcp.tool(title="生成健康报告", annotations=AI, structured_output=True)
def generate_health_report(detailed: bool = True, days: int = 7,
                           base_report: str = "", user_id: str = "") -> AIResult:
    """生成有数据支撑的健康评估报告（状态、趋势、饮食、运动、风险、下一步）。

    会自动读取今日数据、体重趋势、饮食与睡眠，无需调用方准备上下文。
    耗时较长（10-60 秒），失败会抛错而不是返回空报告。

    Args:
        detailed: True=完整报告，False=精简版
        days: 趋势回看天数，默认 7
        base_report: 已有报告基底，提供则做增强而非重写
        user_id: 租户 ID
    """
    uid = resolve_user_id(user_id)
    payload = {
        "user_id": uid,
        "detailed": bool(detailed),
        "user_context": _context_block(uid, resolve_days(days, 7, 30)),
    }
    if base_report:
        payload["base_report"] = base_report

    data = service.client(uid).post("/ai-health-report", payload, timeout=AI_TIMEOUT)
    report = (data.get("report") or "").strip()
    if not data.get("success") or not report:
        raise RuntimeError("报告生成失败：模型返回为空，请稍后重试")

    # The API already appends this; the helper is idempotent, so an older API
    # version or a client-side caller still gets the footer.
    from backend.core.disclaimer import append_report_disclaimer
    report = append_report_disclaimer(report)

    return AIResult(
        ok=True, kind="health_report", user_id=uid, content=report,
        summary=f"已生成{'详细' if detailed else '精简'}健康报告，共 {len(report)} 字",
    )


@mcp.tool(title="生成运动方案", annotations=AI, structured_output=True)
def get_exercise_plan(user_id: str = "") -> AIResult:
    """生成个性化运动方案（结合 BMI、活动水平、运动偏好、睡眠与风险备注）。

    耗时较长（10-60 秒）。

    Args:
        user_id: 租户 ID
    """
    uid = resolve_user_id(user_id)
    data = service.client(uid).post("/exercise-advice", {"user_id": uid}, timeout=AI_TIMEOUT)
    plan = (data.get("advice") or "").strip()
    if not plan:
        raise RuntimeError("运动方案生成失败：模型返回为空，请稍后重试")
    return AIResult(
        ok=True, kind="exercise_plan", user_id=uid, content=plan,
        summary=f"已生成运动方案，共 {len(plan)} 字",
    )


@mcp.tool(title="健康助手对话", annotations=AI, structured_output=True)
def ask_assistant(message: str, user_id: str = "") -> AIResult:
    """把开放问题交给健康助手（会自动附带今日数据与约束）。

    何时用：解释概念、需要多轮建议、用户问得比较开放。
    何时不用：能用只读工具直接回答的事实问题（更省时更准）。

    Args:
        message: 用户问题
        user_id: 租户 ID
    """
    uid = resolve_user_id(user_id)
    if not message.strip():
        raise ValueError("message 不能为空")

    data = service.client(uid).post("/chat", {
        "user_id": uid,
        "message": message,
        "user_context": _context_block(uid, 7),
    }, timeout=AI_TIMEOUT)
    reply = (data.get("reply") or "").strip()
    if not reply:
        raise RuntimeError("助手暂时没有回复，请稍后重试")
    return AIResult(ok=True, kind="chat", user_id=uid, content=reply,
                    summary=reply[:80] + ("…" if len(reply) > 80 else ""))
