"""SlimTrack AI Agent — LangChain powered health assistant with conversation memory."""

import json
import html
import logging
import re
import string
import time
from typing import Optional, List

from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage

from backend.core.config import (
    LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, LLM_REQUEST_TIMEOUT_SECONDS,
    LLM_MAX_RETRIES,
    MAX_TOKENS_DEFAULT, MAX_TOKENS_DETAILED, TEMPERATURE,
    ENABLE_THINKING, REASONING_EFFORT,
)
from backend.db.profiles import (
    get_profile, add_conversation_entry, get_conversation_history, update_basic_metrics,
)
from backend.agent.search import (
    extract_search_query,
    format_search_context,
    public_sources,
    search_bailian,
    should_use_web_search,
)
from backend.agent import hitl, tracing
from backend.domain.content import get_prompt


logger = logging.getLogger("slimtrack.agent")

# Shared so callers can detect "AI unavailable" with one prefix check.
LLM_UNAVAILABLE = "抱歉，AI 服务暂时不可用"
LLM_NOT_CONFIGURED = f"{LLM_UNAVAILABLE}（服务端未配置模型密钥）。"

# Action pattern: __ACTION__:action_name:value
ACTION_PATTERN = re.compile(r"__ACTION__:(\w+):(.+)")


def _extract_usage(response) -> tuple:
    """Pull prompt/completion token counts out of a LangChain AIMessage.

    Returns `("unknown", "unknown")` when the provider did not report usage —
    the field is recorded as unknown rather than guessed.
    """
    usage = getattr(response, "usage_metadata", None) or {}
    prompt = usage.get("input_tokens", usage.get("prompt_tokens"))
    completion = usage.get("output_tokens", usage.get("completion_tokens"))
    if prompt is None or completion is None:
        meta = getattr(response, "response_metadata", None) or {}
        raw = meta.get("usage") or {}
        if prompt is None:
            prompt = raw.get("prompt_tokens", raw.get("input_tokens"))
        if completion is None:
            completion = raw.get("completion_tokens", raw.get("output_tokens"))
    return (prompt if prompt is not None else "unknown",
            completion if completion is not None else "unknown")


def _search_fallback_reply(sources: list[dict]) -> str:
    """Build an honest extractive digest when the model is temporarily busy.

    The search itself succeeded, so returning a few source-backed lines is more
    useful than a bare "AI unavailable". This is explicitly labelled as a
    search digest, not as model-generated analysis.
    """
    lines = ["AI 服务现在有点忙，先把本轮联网搜到的资料整理给你（搜索摘要，不是模型分析）："]
    for index, source in enumerate(sources[:3], 1):
        title = html.escape(str(source.get("title") or source.get("hostname") or "来源"))
        snippet = re.sub(r"<[^>]*>", " ", str(source.get("snippet") or ""))
        snippet = re.sub(r"\s+", " ", snippet).strip()
        snippet = html.escape(snippet[:120], quote=False)
        lines.append(f"{index}. {title}：{snippet}" if snippet else f"{index}. {title}")
    lines.append("来源见下方，可点开核对；稍后重试会给出完整分析。")
    return "\n".join(lines)


def build_system_prompt(profile: dict) -> str:
    """Dynamically build the system prompt with user context and length control."""

    ex_prefs = profile.get("exercise_preferences", [])
    prod_prefs = profile.get("product_preferences", [])
    diet_prefs = profile.get("dietary_preferences", "") or "无特殊"
    fav_foods = profile.get("favorite_foods", "") or "无"
    caution_notes = profile.get("caution_notes", "") or "无特殊"

    food_dislikes_raw = profile.get("food_dislikes", [])
    # Handle both structured list and plain string
    if isinstance(food_dislikes_raw, str):
        food_dislikes = [{"food": s.strip()} for s in food_dislikes_raw.replace("，", ",").replace("、", ",").split(",") if s.strip()] if food_dislikes_raw.strip() else []
    else:
        food_dislikes = food_dislikes_raw
    food_likes = profile.get("food_likes", [])
    allergies = profile.get("allergies", [])
    restrictions = profile.get("dietary_restrictions", [])

    ex_str = "、".join(ex_prefs) if ex_prefs else "未设置（默认推荐有氧+力量）"
    prod_str = "、".join(prod_prefs) if prod_prefs else "未设置"

    # Build food dislikes string. Entries may be dicts (structured) or plain
    # strings (hand-edited / legacy data) — normalise instead of crashing.
    dislike_parts = []
    for d in food_dislikes:
        if isinstance(d, str):
            d = {"food": d}
        if not isinstance(d, dict):
            continue
        food = (d.get("food") or "").strip()
        if not food:
            continue
        s = food
        if d.get("substitute"):
            s += f"(替代:{d['substitute']})"
        if d.get("reason"):
            s += f"[{d['reason']}]"
        dislike_parts.append(s)
    food_dislikes_str = "、".join(dislike_parts) if dislike_parts else "无"
    allergies_str = "、".join(allergies) if allergies else "无"
    restrictions_str = "、".join(restrictions) if restrictions else "无"

    values = {
        "name": profile["name"],
        "height": profile["height"],
        "weight": profile["weight"],
        "goal_weight": profile["goal_weight"],
        "bmi": profile["bmi"],
        "age": profile["age"],
        "activity_level": profile["activity_level"],
        "tdee": profile["tdee"],
        "daily_intake": profile["daily_intake"],
        "weekly_loss_target": profile["weekly_loss_target"],
        "ex_str": ex_str,
        "prod_str": prod_str,
        "diet_prefs": diet_prefs,
        "fav_foods": fav_foods,
        "food_dislikes_str": food_dislikes_str,
        "allergies_str": allergies_str,
        "restrictions_str": restrictions_str,
        "caution_notes": caution_notes,
    }
    template = get_prompt("chat.system")
    if not template:
        raise RuntimeError("chat.system prompt missing; run scripts/contentctl.py sync")
    return string.Template(template).safe_substitute(values)


def parse_action(text: str):
    """Check if the last line of text is an action command. Returns (action, value) or None."""
    lines = text.strip().split("\n")
    for line in reversed(lines):
        m = ACTION_PATTERN.match(line.strip())
        if m:
            return m.group(1), m.group(2)
    return None


class SlimTrackAgent:
    """LangChain-powered AI agent with memory and length control."""

    def _build_llm(self, max_tokens: int) -> ChatOpenAI:
        """Build a ChatOpenAI client for DeepSeek official Flash.

        `deepseek-flash` enables thinking by default, which would consume
        reasoning tokens before the visible answer. We explicitly disable it
        with the official `thinking.type=disabled` switch and set
        `reasoning_effort=none` as a second guard. No model fallback exists:
        every request stays on `LLM_MODEL` (deepseek-flash).
        """
        extra_body = {
            "thinking": {"type": "enabled" if ENABLE_THINKING else "disabled"},
            "reasoning_effort": REASONING_EFFORT,
        }
        return ChatOpenAI(
            model=LLM_MODEL,
            api_key=LLM_API_KEY,
            base_url=LLM_BASE_URL,
            temperature=TEMPERATURE,
            max_tokens=max_tokens,
            timeout=LLM_REQUEST_TIMEOUT_SECONDS,
            max_retries=LLM_MAX_RETRIES,
            extra_body=extra_body,
        )

    def __init__(self, user_id: str = "default"):
        self.user_id = user_id
        self.profile = get_profile(user_id)
        # Without a key the OpenAI client raises at construction time, which used
        # to turn every chat endpoint into a 500. Degrade to a configuration
        # error instead, so the rest of the product keeps working.
        self.available = bool(LLM_API_KEY)
        if self.available:
            self.llm = self._build_llm(MAX_TOKENS_DEFAULT)
            self.llm_detailed = self._build_llm(MAX_TOKENS_DETAILED)
        else:
            self.llm = None
            self.llm_detailed = None
            logger.warning("LLM_API_KEY is not set; AI endpoints will return a config error")
        # Simple message-based memory
        self.chat_history: List = []
        # Restore history from profile
        self._restore_history()

    def _restore_history(self):
        """Load the last few turns from the append-only conversation table."""
        try:
            history = get_conversation_history(self.user_id, limit=20)
        except Exception:
            logger.warning("conversation history unavailable for %s", self.user_id)
            history = self.profile.get("conversation_history", [])[-20:]

        for entry in history:
            role = entry.get("role", "user")
            content = entry.get("content", "")
            if role == "user":
                self.chat_history.append(HumanMessage(content=content))
            elif role == "assistant":
                self.chat_history.append(AIMessage(content=content))

    def refresh_profile(self):
        """Reload profile from disk (after frontend updates)."""
        self.profile = get_profile(self.user_id)

    def sync_metrics(self, metrics: dict):
        """Sync latest metrics from frontend (weight, goal, etc.)"""
        self.profile = update_basic_metrics(self.user_id, metrics)

    def _decide_max_tokens(self, message: str) -> int:
        """Auto-detect if user wants detailed reply."""
        detailed_keywords = ["详细", "具体", "分析", "报告", "全面", "完整", "写一份",
                             "详细分析", "具体方案", "全面评估", "写个报告"]
        for kw in detailed_keywords:
            if kw in message:
                return MAX_TOKENS_DETAILED
        return MAX_TOKENS_DEFAULT

    def _invoke_llm(self, llm, messages, trace_name: str = "llm.chat"):
        """Call the model and emit one `llm_call=` line, ok or error.

        One line per actual invoke, including the larger-budget retry after an
        empty reply. Usage numbers come straight from the response; a provider
        that omits them is recorded as `unknown`, never fabricated.

        The Langfuse generation wraps the actual provider call only, so its
        latency and token usage are the model's, not the surrounding agent's.
        """
        model = (getattr(llm, "model_name", None)
                 or getattr(llm, "model", None) or LLM_MODEL)
        started = time.perf_counter()
        parameters = {
            "temperature": TEMPERATURE,
            "max_tokens": getattr(llm, "max_tokens", None),
            "thinking": ENABLE_THINKING,
            "reasoning_effort": REASONING_EFFORT,
        }
        parameters = {k: v for k, v in parameters.items() if v is not None}
        with tracing.generation(
            trace_name,
            model=model,
            input=tracing.message_snapshot(messages),
            model_parameters=parameters,
            metadata={"tenant": self.user_id},
        ) as generation:
            try:
                response = llm.invoke(messages)
            except Exception as exc:
                elapsed = (time.perf_counter() - started) * 1000
                generation.error(exc)
                logger.error(
                    "llm_call= status=error model=%s user_id=%s duration_ms=%.1f "
                    "prompt_tokens=unknown completion_tokens=unknown error=%s",
                    model, self.user_id, elapsed, type(exc).__name__,
                    extra={"model": model, "user_id": self.user_id,
                           "duration_ms": round(elapsed, 1), "status": "error",
                           "prompt_tokens": "unknown", "completion_tokens": "unknown",
                           "error": type(exc).__name__},
                )
                raise
            prompt_tokens, completion_tokens = _extract_usage(response)
            content = response.content or ""
            empty = not str(content).strip()
            generation.update(
                output=content,
                usage_details=tracing.usage_details(prompt_tokens, completion_tokens),
                level="WARNING" if empty else None,
                status_message=(
                    "provider returned empty content (token budget exhausted?)"
                    if empty else None
                ),
            )
        elapsed = (time.perf_counter() - started) * 1000
        logger.info(
            "llm_call= status=ok model=%s user_id=%s duration_ms=%.1f "
            "prompt_tokens=%s completion_tokens=%s",
            model, self.user_id, elapsed, prompt_tokens, completion_tokens,
            extra={"model": model, "user_id": self.user_id,
                   "duration_ms": round(elapsed, 1), "status": "ok",
                   "prompt_tokens": prompt_tokens,
                   "completion_tokens": completion_tokens},
        )
        return response

    def _invoke_llm_with_short_retry(self, llm, messages, trace_name: str = "llm.chat"):
        """One short backoff for a provider 429, then let the outer catch handle it.

        The chat model is a free/shared endpoint in this demo; a 429 is often a
        channel burst rather than a hard quota. Waiting a couple of seconds is
        friendlier than immediately showing "AI unavailable", and the caller's
        30/45-second AbortController still bounds the total wait.
        """
        try:
            return self._invoke_llm(llm, messages, trace_name=trace_name)
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            text = str(exc).lower()
            if status != 429 and "rate_limit" not in text and "429" not in text:
                raise
            logger.warning(
                "llm_call status=retry_after_429 user_id=%s error=%s",
                self.user_id, type(exc).__name__,
            )
            time.sleep(2.0)
            return self._invoke_llm(llm, messages, trace_name=trace_name)

    def _remember(self, message: str, reply: str) -> None:
        """Persist one user/assistant turn in DB and the in-process window."""
        add_conversation_entry(self.user_id, "user", message)
        if reply and not reply.startswith(LLM_UNAVAILABLE):
            add_conversation_entry(self.user_id, "assistant", reply)
        self.chat_history.append(HumanMessage(content=message))
        self.chat_history.append(AIMessage(content=reply))
        if len(self.chat_history) > 20:
            self.chat_history = self.chat_history[-20:]

    def _direct_reply(self, message: str, reply: str, *,
                      category: Optional[str] = None,
                      awaiting_reply: bool = False) -> dict:
        """Return a deterministic safety/clarification reply without an LLM call."""
        self._remember(message, reply)
        return {
            "reply": reply,
            "sources": [],
            "awaiting_reply": awaiting_reply,
            "hitl_category": category,
        }

    def chat(self, message: str, context: Optional[str] = None,
             detailed: bool = False, trace_route: str = "chat") -> dict:
        """Trace one chat turn, with a deterministic HITL gate before the LLM.

        Sensitive questions get one focused follow-up before the model is
        allowed to answer. This is intentionally in the shared `chat()` path so
        both `/chat` and `/api/v2/chat` behave the same way.
        """
        wants_search = bool(message) and should_use_web_search(message)
        with tracing.trace(
            "chat.turn",
            user_id=self.user_id,
            session=tracing.session_id(self.user_id),
            input={
                "message": tracing.truncate_text(message, 500),
                "detailed": bool(detailed),
                "has_context": bool(context),
            },
            metadata={
                "tenant": self.user_id,
                "route": trace_route,
                "model": LLM_MODEL,
                "web_search": wants_search,
            },
            tags=["app:slimtrack"],
            route=trace_route,
        ) as span:
            decision = hitl.decide(self.user_id, message)

            if decision.action == "clarify":
                reply = decision.question
                span.update(
                    output={"reply": tracing.truncate_text(reply, 2000),
                            "hitl": "clarify", "category": decision.category},
                    metadata={"hitl_category": decision.category,
                              "awaiting_reply": True},
                )
                return self._direct_reply(message, reply,
                                          category=decision.category,
                                          awaiting_reply=True)

            if decision.action == "urgent":
                reply = hitl.question_for(decision.category or "urgent")
                span.update(
                    output={"reply": tracing.truncate_text(reply, 2000),
                            "hitl": "urgent", "category": decision.category},
                    metadata={"hitl_category": decision.category,
                              "awaiting_reply": False},
                    level="WARNING",
                )
                return self._direct_reply(message, reply,
                                          category=decision.category)

            if decision.action == "cancelled":
                reply = "好，先不展开。想聊记录、饮食或运动，随时说。"
                span.update(
                    output={"reply": reply, "hitl": "cancelled"},
                    metadata={"hitl_category": decision.category,
                              "awaiting_reply": False},
                )
                return self._direct_reply(message, reply,
                                          category=decision.category)

            effective_message = message
            hitl_context = None
            if decision.action == "followup":
                hitl_context = hitl.followup_context(decision, message)
                effective_message = (
                    f"{decision.original}\n\n[用户补充]\n{message}"
                )
                span.update(metadata={"hitl_category": decision.category,
                                      "hitl_stage": "followup"})

            result = self._chat(effective_message, context=context,
                                detailed=detailed, hitl_context=hitl_context)
            result["awaiting_reply"] = False
            result["hitl_category"] = decision.category if decision.action == "followup" else None
            reply = str(result.get("reply") or "")
            degraded = reply.startswith(LLM_UNAVAILABLE)
            span.update(
                output={
                    "reply": tracing.truncate_text(reply, 2000),
                    "degraded": degraded,
                    "sources": len(result.get("sources") or []),
                    "action": bool(result.get("action")),
                    "hitl_stage": "followup" if decision.action == "followup" else "none",
                },
                level="WARNING" if degraded else None,
                status_message="LLM unavailable; fallback reply returned" if degraded else None,
            )
            return result

    def _chat(self, message: str, context: Optional[str] = None,
              detailed: bool = False, hitl_context: Optional[str] = None) -> dict:
        """Process a user message and return AI reply + optional action.

        `context` (today's diet/water snapshot) is injected into the prompt for
        THIS turn only and deliberately kept out of the stored history —
        otherwise every historical turn would carry a stale data dump and the
        context window would balloon.

        `detailed=True` forces the larger token budget. Keyword detection is
        not enough: a request like "生成一份运动方案" contains "方案" but not
        the exact keywords, so it was capped at 300 tokens and the reasoning
        model returned an EMPTY string (observed as a 503 on /exercise-advice).
        """
        if not self.available:
            return {"reply": LLM_NOT_CONFIGURED}

        max_tokens = MAX_TOKENS_DETAILED if detailed else self._decide_max_tokens(message)
        llm = self.llm_detailed if max_tokens > MAX_TOKENS_DEFAULT else self.llm

        # Retrieval is gated before the model call: ordinary food/weight/sleep
        # check-ins stay fast; questions about current external facts get a
        # bounded MCP search. A failed search must never break the reply.
        search_sources: list[dict] = []
        search_context = ""
        if should_use_web_search(message):
            query = extract_search_query(message)
            with tracing.span(
                "tool.web_search",
                input={"query": query},
                metadata={"provider": "bailian", "phase": "retrieval"},
            ) as tool_span:
                search_sources = search_bailian(query)
                tool_span.update(output={
                    "count": len(search_sources),
                    "sources": [str(s.get("title") or s.get("hostname") or "")[:120]
                                for s in search_sources[:5]],
                })
            search_context = format_search_context(search_sources)

        # Build messages
        system_prompt = build_system_prompt(self.profile)
        if hitl_context:
            system_prompt += "\n\n[HITL 补充信息]\n" + hitl_context
        if search_context:
            system_prompt += "\n\n" + search_context

        messages = [SystemMessage(content=system_prompt)]
        messages.extend(self.chat_history)
        human_content = (
            f"[用户当前数据]\n{context}\n\n[用户消息]\n{message}" if context else message
        )
        messages.append(HumanMessage(content=human_content))

        try:
            response = self._invoke_llm_with_short_retry(llm, messages)
            reply = (response.content or "").strip()
            if not reply and llm is self.llm:
                # Likely truncated by a too-small budget: retry once with the
                # larger one before giving up.
                logger.warning("Empty reply for user=%s, retrying with larger budget", self.user_id)
                response = self._invoke_llm_with_short_retry(self.llm_detailed, messages)
                reply = (response.content or "").strip()
            if not reply:
                logger.warning("LLM returned empty response for user=%s", self.user_id)
        except Exception as e:
            # Log details server-side; never leak provider URLs/keys to clients.
            logger.exception("LLM invoke failed for user=%s: %s", self.user_id, type(e).__name__)
            if search_sources:
                reply = _search_fallback_reply(search_sources)
            else:
                reply = f"{LLM_UNAVAILABLE}，请稍后重试。"

        # Check for action commands
        action = parse_action(reply)
        if action:
            # Remove action line from reply
            clean_lines = [l for l in reply.split("\n") if not ACTION_PATTERN.match(l.strip())]
            reply = "\n".join(clean_lines).strip()

        # Save to conversation history (skip empty or error replies)
        self._remember(message, reply)

        result = {
            "reply": reply,
            "sources": (
                public_sources(search_sources)
                if reply and not reply.startswith(LLM_UNAVAILABLE)
                else []
            ),
        }
        if action:
            result["action"] = {"type": action[0], "value": action[1]}
        return result

    def generate_report(self, prompt: str, raise_on_error: bool = False) -> dict:
        """Generate a one-off report without touching chat memory.

        The report prompt already contains the full server-side data context.
        Reusing `chat()` here polluted the user's chat history with a giant
        report prompt every time the report page was opened, and two
        concurrent reports for the same agent could interleave history
        writes. This path is deliberately stateless.

        With ``raise_on_error`` the caller (report coordinator) can distinguish
        a provider 429 from an empty answer and retry with backoff. Chat keeps
        the friendly fallback string behavior.
        """
        if not self.available:
            if raise_on_error:
                raise RuntimeError("LLM is not configured")
            return {"reply": LLM_NOT_CONFIGURED}
        messages = [
            SystemMessage(content=build_system_prompt(self.profile)),
            HumanMessage(content=prompt),
        ]
        try:
            response = self._invoke_llm(
                self.llm_detailed, messages, trace_name="llm.report"
            )
            reply = (response.content or "").strip()
        except Exception as exc:
            logger.exception(
                "Report LLM invoke failed for user=%s: %s",
                self.user_id, type(exc).__name__,
            )
            if raise_on_error:
                raise
            return {"reply": f"{LLM_UNAVAILABLE}，请稍后重试。"}
        return {"reply": reply}
