"""SlimTrack AI Agent：基于 LangChain、带对话记忆的健康助手。"""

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

# 调用方用一个前缀就能判断“AI 不可用”。
LLM_UNAVAILABLE = "抱歉，AI 服务暂时不可用"
LLM_NOT_CONFIGURED = f"{LLM_UNAVAILABLE}（服务端未配置模型密钥）。"

# 动作格式：__ACTION__:action_name:value
ACTION_PATTERN = re.compile(r"__ACTION__:(\w+):(.+)")


def _extract_usage(response) -> tuple:
    """从 LangChain AIMessage 里取 prompt/completion token 数。

    供应商没上报用量时返回 `("unknown", "unknown")`；字段记 unknown，
    不猜数字。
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
    """模型暂时忙时，构建一份诚实的摘录式摘要。

    搜索本身成功了，返回几条有来源的摘录比干巴巴一句“AI 不可用”更有用。
    这里明确标成搜索摘要，不冒充模型分析。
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
    """根据用户上下文和长度控制动态构建 system prompt。"""

    ex_prefs = profile.get("exercise_preferences", [])
    prod_prefs = profile.get("product_preferences", [])
    diet_prefs = profile.get("dietary_preferences", "") or "无特殊"
    fav_foods = profile.get("favorite_foods", "") or "无"
    caution_notes = profile.get("caution_notes", "") or "无特殊"

    food_dislikes_raw = profile.get("food_dislikes", [])
    # 同时兼容结构化列表和纯字符串
    if isinstance(food_dislikes_raw, str):
        food_dislikes = [{"food": s.strip()} for s in food_dislikes_raw.replace("，", ",").replace("、", ",").split(",") if s.strip()] if food_dislikes_raw.strip() else []
    else:
        food_dislikes = food_dislikes_raw
    food_likes = profile.get("food_likes", [])
    allergies = profile.get("allergies", [])
    restrictions = profile.get("dietary_restrictions", [])

    ex_str = "、".join(ex_prefs) if ex_prefs else "未设置（默认推荐有氧+力量）"
    prod_str = "、".join(prod_prefs) if prod_prefs else "未设置"

    # 拼接“不喜欢的食物”字符串。条目可能是 dict（结构化）或纯
    # 字符串（手改/历史数据），统一归一化，不能直接崩。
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
    """检查文本最后一行是不是动作指令。返回 (action, value) 或 None。"""
    lines = text.strip().split("\n")
    for line in reversed(lines):
        m = ACTION_PATTERN.match(line.strip())
        if m:
            return m.group(1), m.group(2)
    return None


class SlimTrackAgent:
    """基于 LangChain、带记忆和长度控制的 AI Agent。"""

    def _build_llm(self, max_tokens: int) -> ChatOpenAI:
        """为 DeepSeek 官方 Flash 构建 ChatOpenAI 客户端。

        `deepseek-flash` 默认会开思考，在可见答案之前先消耗推理 token。
        这里用官方的 `thinking.type=disabled` 显式关闭，再设置
        `reasoning_effort=none` 作为第二道保险。没有模型降级：所有请求
        都固定走 `LLM_MODEL`（deepseek-flash）。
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
        # 没有 key 时 OpenAI 客户端会在构造阶段抛异常，过去会把所有聊天
        # 端点变成 500。这里降级成配置错误，让产品其他部分继续可用。
        self.available = bool(LLM_API_KEY)
        if self.available:
            self.llm = self._build_llm(MAX_TOKENS_DEFAULT)
            self.llm_detailed = self._build_llm(MAX_TOKENS_DETAILED)
        else:
            self.llm = None
            self.llm_detailed = None
            logger.warning("LLM_API_KEY is not set; AI endpoints will return a config error")
        # 简单的消息式记忆
        self.chat_history: List = []
        # 从档案恢复历史
        self._restore_history()

    def _restore_history(self):
        """从只追加的对话表里加载最近几轮。"""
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
        """从存储重新加载档案（前端更新后调用）。"""
        self.profile = get_profile(self.user_id)

    def sync_metrics(self, metrics: dict):
        """同步前端最新的指标（体重、目标等）。"""
        self.profile = update_basic_metrics(self.user_id, metrics)

    def _decide_max_tokens(self, message: str) -> int:
        """自动判断用户是否想要详细回复。"""
        detailed_keywords = ["详细", "具体", "分析", "报告", "全面", "完整", "写一份",
                             "详细分析", "具体方案", "全面评估", "写个报告"]
        for kw in detailed_keywords:
            if kw in message:
                return MAX_TOKENS_DETAILED
        return MAX_TOKENS_DEFAULT

    def _invoke_llm(self, llm, messages, trace_name: str = "llm.chat"):
        """调用模型并输出一行 `llm_call=`，成功或失败都记。

        每次真实调用一行，包括空回复后用更大预算的重试。用量数字直接取自
        响应；供应商没给就记 `unknown`，绝不编。

        Langfuse generation 只包住真正的供应商调用，所以它的延迟和 token
        用量是模型的，不是外层 Agent 的。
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
        """供应商 429 时短暂退避一次，再交给外层 catch 处理。

        demo 里的聊天模型是免费/共享端点，429 往往是通道突发而不是硬配额。
        等两秒比立刻显示“AI 不可用”更友好，调用方的 30/45 秒
        AbortController 仍然限制总等待时间。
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
        """把一轮用户/助手消息写入数据库和进程内窗口。"""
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
        """不调 LLM，返回确定性的安全/澄清回复。"""
        self._remember(message, reply)
        return {
            "reply": reply,
            "sources": [],
            "awaiting_reply": awaiting_reply,
            "hitl_category": category,
        }

    def chat(self, message: str, context: Optional[str] = None,
             detailed: bool = False, trace_route: str = "chat") -> dict:
        """追踪一轮聊天，并在 LLM 之前加一道确定性 HITL 闸门。

        敏感问题先追问一次，之后才允许模型回答。刻意放在共享的 `chat()`
        路径里，保证 `/chat` 和 `/api/v2/chat` 行为一致。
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
        """处理一条用户消息，返回 AI 回复和可选动作。

        `context`（今天的饮食/饮水快照）只注入本轮提示词，刻意不写入历史；
        否则每一轮历史都会带一份过期数据，上下文窗口会越滚越大。

        `detailed=True` 强制使用更大的 token 预算。只靠关键词不够：
        “生成一份运动方案”包含“方案”，但不含精确关键词，于是被卡在
        300 token，推理模型返回空字符串（在 /exercise-advice 上表现为 503）。
        """
        if not self.available:
            return {"reply": LLM_NOT_CONFIGURED}

        max_tokens = MAX_TOKENS_DETAILED if detailed else self._decide_max_tokens(message)
        llm = self.llm_detailed if max_tokens > MAX_TOKENS_DEFAULT else self.llm

        # 调模型前先做检索门控：普通饮食/体重/睡眠打卡保持快速；
        # 涉及当前外部事实的问题才走有上限的 MCP 搜索。
        # 搜索失败绝不能破坏回复。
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

        # 组装消息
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
                # 很可能被过小的 token 预算截断：用更大的预算重试一次，
                # 还不行再放弃。
                logger.warning("Empty reply for user=%s, retrying with larger budget", self.user_id)
                response = self._invoke_llm_with_short_retry(self.llm_detailed, messages)
                reply = (response.content or "").strip()
            if not reply:
                logger.warning("LLM returned empty response for user=%s", self.user_id)
        except Exception as e:
            # 详细错误只记服务端日志；绝不把供应商 URL/key 泄露给客户端。
            logger.exception("LLM invoke failed for user=%s: %s", self.user_id, type(e).__name__)
            if search_sources:
                reply = _search_fallback_reply(search_sources)
            else:
                reply = f"{LLM_UNAVAILABLE}，请稍后重试。"

        # 检查动作指令
        action = parse_action(reply)
        if action:
            # 从回复里删掉动作行
            clean_lines = [l for l in reply.split("\n") if not ACTION_PATTERN.match(l.strip())]
            reply = "\n".join(clean_lines).strip()

        # 写入对话历史（空回复或错误回复不写）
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
        """生成一次性报告，不碰聊天记忆。

        报告提示词已经包含完整的服务端数据上下文。这里复用 `chat()` 会在
        每次打开报告页时把一大段报告提示词塞进用户聊天历史；同一个 Agent
        的两份并发报告还可能交错写历史。所以这条路径刻意做成无状态。

        传 ``raise_on_error`` 时，调用方（报告协调器）可以区分供应商 429
        和空答案，并带退避重试。聊天路径仍保留友好的兜底文案。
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
