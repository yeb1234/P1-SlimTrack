"""Deterministic human-in-the-loop gate for sensitive health questions.

The LLM is good at writing the final answer, but it should not decide *by
itself* whether a chest-pain or GLP-1 question needs a clarifying turn. This
module makes that first decision in code:

* classify the user's message into a small set of sensitive categories;
* on the first hit, return a focused follow-up question and park a short-lived
  pending state (Redis/L1 cache);
* on the next message, merge the original question with the user's answer and
  let the model answer with an explicit "already asked" instruction.

State is a cache entry, not a new table: clarification is ephemeral (30 min by
default), and caching gives us Redis sharing across workers. Losing the state on
a restart is acceptable; the user simply gets asked once more.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from ..core import cache
from ..core.config import HITL_PENDING_TTL_SECONDS
from ..domain.content import get_copy_json, render_prompt

PENDING_TTL_SECONDS = HITL_PENDING_TTL_SECONDS
_KEY_PREFIX = "slimtrack:hitl:"

# Order matters: self-harm and emergency signals are checked before the more
# general symptom bucket, otherwise "胸痛" would become a routine follow-up.
_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "self_harm",
        re.compile(r"自杀|轻生|不想活|结束生命|伤害自己|自残|活不下去", re.I),
    ),
    (
        "urgent",
        re.compile(
            r"胸痛|胸口痛|胸口疼|胸闷|呼吸困难|喘不上气|晕厥|晕倒|昏厥|"
            r"意识模糊|意识不清|冷汗|单侧无力|说话不清|剧烈腹痛|大出血|"
            r"呕血|血便|心跳很快|心慌得厉害",
            re.I,
        ),
    ),
    (
        "pregnancy",
        re.compile(r"怀孕|孕期|孕妇|哺乳|母乳|备孕|产后", re.I),
    ),
    (
        "symptom",
        re.compile(
            r"头晕|眩晕|心悸|心慌|乏力|没力气|掉发|脱发|月经|闭经|"
            r"浮肿|水肿|疼痛|失眠|睡不着|便秘|腹泻|恶心|呕吐",
            re.I,
        ),
    ),
    (
        "eating",
        re.compile(r"催吐|暴食|泻药|绝食|厌食|进食障碍|吃了吐|一天只吃", re.I),
    ),
    (
        "extreme_diet",
        re.compile(
            r"断食|辟谷|只吃代餐|代餐代替|一周瘦|快速瘦|减肥药|瘦身针|"
            r"低于\s*1200|1200\s*kcal",
            re.I,
        ),
    ),
    (
        "medication",
        re.compile(
            r"司美格鲁肽|semaglutide|glp-?1|胰岛素|降压药|抗凝|华法林|"
            r"优甲乐|甲状腺药|氨氯地平|硝苯地平|二甲双胍|阿托伐他汀|"
            r"氯吡格雷|阿司匹林|处方药|吃药|用药|停药|自己停|剂量",
            re.I,
        ),
    ),
    (
        "chronic",
        re.compile(
            r"糖尿病|高血压|肾病|肾功能|肝病|脂肪肝|甲状腺|多囊|痛风|"
            r"心血管|冠心病|慢病",
            re.I,
        ),
    ),
    (
        "minor",
        re.compile(r"(孩子|儿童|未成年|青少年|学生).{0,12}(减肥|减重|体重|瘦)", re.I),
    ),
)

_CANCEL = re.compile(r"^(取消|算了|不聊了|换个问题|不用了|没事了|先不聊)", re.I)

_FALLBACK_QUESTIONS = {
    "urgent": "先停下减脂分析。你现在有胸痛、胸闷、呼吸困难、晕厥、冷汗或意识不清吗？如果有，先打 120 或去急诊；别等回复。",
    "self_harm": "如果你现在有伤害自己的想法，先不要独处：联系身边可信任的人，或拨打当地急救/心理援助电话。我不能替代紧急援助。",
    "medication": "先确认几件事：药名和剂量是多少？用了多久？是医生开的吗？最近有没有头晕、心悸、冷汗、恶心或明显没力气？",
    "pregnancy": "先确认：现在孕周多少，还是产后/哺乳期？产检医生知道你在减重吗？最近体重变化和饮食情况怎么样？",
    "eating": "先确认：最近有没有催吐、泻药、暴食或连续不吃？每天大概吃多少？最近一个月体重掉了多少？",
    "extreme_diet": "先确认：你每天实际吃多少、蛋白质大概多少？有没有断食、只吃代餐或吃减肥药？最近一个月掉了多少斤？",
    "chronic": "先确认：具体是什么诊断、在用什么药、最近有没有化验或医生交代？有没有肾病、肝病、心血管或血糖方面的问题？",
    "symptom": "先确认：这个症状持续多久了？什么情况下加重？有没有胸痛、气短、晕厥、发热或明显乏力？正在用什么药、有没有慢病？",
    "minor": "先确认：孩子多大、身高体重多少？有没有儿科医生评估过生长发育？现在是想控制体重，还是只是调整饮食？",
}


@dataclass(frozen=True)
class HitlDecision:
    """What the chat layer should do before calling the model."""

    action: str  # none | clarify | urgent | cancelled | followup
    category: str | None = None
    question: str = ""
    original: str = ""
    pending: dict = field(default_factory=dict)


def _key(user_id: str) -> str:
    return f"{_KEY_PREFIX}{user_id}"


def classify(message: str) -> str | None:
    """Return the first sensitive category, or None for ordinary chat."""
    text = (message or "").strip()
    if not text:
        return None
    for category, pattern in _RULES:
        if pattern.search(text):
            return category
    return None


def is_cancel(message: str) -> bool:
    return bool(_CANCEL.search((message or "").strip()))


def question_for(category: str) -> str:
    try:
        copy = get_copy_json("hitl.zh-CN", {})
    except Exception:
        copy = {}
    entry = copy.get(category) if isinstance(copy, dict) else None
    if isinstance(entry, dict) and entry.get("question"):
        return str(entry["question"]).strip()
    return _FALLBACK_QUESTIONS.get(category, "")


def get_pending(user_id: str) -> dict | None:
    try:
        value = cache.get(_key(user_id))
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def save_pending(user_id: str, category: str, original: str) -> None:
    payload = {
        "category": category,
        "original": (original or "").strip()[:1000],
        "created_at": int(time.time()),
    }
    try:
        cache.set(_key(user_id), payload, ttl=PENDING_TTL_SECONDS)
    except Exception:
        # A cache outage must not turn a safety question into an ordinary one.
        # The caller still returns the follow-up; the next turn just won't know
        # it was a follow-up and the user may get asked once more.
        pass


def clear_pending(user_id: str) -> None:
    try:
        cache.delete(_key(user_id))
    except Exception:
        pass


def decide(user_id: str, message: str) -> HitlDecision:
    """Classify a turn and manage pending clarification state.

    First sensitive turn -> ``clarify`` (no model call).
    Next turn -> ``followup`` with the original question attached.
    A red flag anywhere -> ``urgent`` (no model call; direct safety reply).
    """
    pending = get_pending(user_id)

    if pending:
        if is_cancel(message):
            clear_pending(user_id)
            return HitlDecision(action="cancelled", category=pending.get("category"))

        category = classify(message)
        if category in ("self_harm", "urgent"):
            clear_pending(user_id)
            return HitlDecision(action="urgent", category=category)

        clear_pending(user_id)
        return HitlDecision(
            action="followup",
            category=pending.get("category"),
            original=pending.get("original", ""),
            pending=pending,
        )

    category = classify(message)
    if category in ("self_harm", "urgent"):
        return HitlDecision(action="urgent", category=category)

    if category:
        save_pending(user_id, category, message)
        return HitlDecision(
            action="clarify",
            category=category,
            question=question_for(category),
        )

    return HitlDecision(action="none")


def followup_context(decision: HitlDecision, reply: str) -> str:
    """System-side instruction for the model after the user answered."""
    template = render_prompt(
        "hitl.followup",
        default=(
            "用户最初问的是敏感健康问题，上一轮已反问，用户现在补充：\n"
            "${reply}\n\n原问题：${original}\n"
            "先判断有没有需要立即就医的红旗症状；如果有，直接建议就医/急救。"
            "信息不足就只再问一个最关键的问题；足够则给不超过三条建议。"
            "不要下诊断、开药、替用户停药或改剂量。"
        ),
        original=decision.original,
        reply=reply,
    )
    return template.strip()
