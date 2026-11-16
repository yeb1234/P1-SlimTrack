"""SlimTrack AI Agent — LangChain powered health assistant with conversation memory."""

import json
import logging
import re
import time
from typing import Optional, List

from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage

from backend.config import (
    LLM_API_KEY, LLM_BASE_URL, LLM_MODEL,
    MAX_TOKENS_DEFAULT, MAX_TOKENS_DETAILED, TEMPERATURE,
    ENABLE_THINKING, REASONING_EFFORT,
)
from backend.user_profiles import (
    get_profile, add_conversation_entry, get_conversation_history, update_basic_metrics,
)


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

    return f"""你是 SlimTrack 健康管理系统的专业健康助手，使用中文回复。对用户表现为"健康助手/专属建议"，除非用户明确询问技术实现，否则不要主动强调 AI、模型、LLM 等词。

## 用户档案
- 姓名：{profile['name']}
- 身高：{profile['height']} cm
- 当前体重：{profile['weight']} kg
- 目标体重：{profile['goal_weight']} kg
- BMI：{profile['bmi']}
- 年龄：{profile['age']} 岁
- 活动水平：{profile['activity_level']}
- 每日总消耗(TDEE)：{profile['tdee']}
- 推荐每日摄入：{profile['daily_intake']}
- 减重速度目标：每周 {profile['weekly_loss_target']} kg
- 运动喜好：{ex_str}
- 产品/代餐喜好：{prod_str}
- 饮食偏好/禁忌：{diet_prefs}
- 喜欢的食物：{fav_foods}
- 不喜欢的食物：{food_dislikes_str}
- 过敏原：{allergies_str}
- 饮食禁忌：{restrictions_str}
- 注意事项/风险备注：{caution_notes}

## 个性化判断硬约束（每次判断前必须执行）
1. 在给饮食、运动、产品、报告建议前，先参考用户的产品/代餐喜好、饮食偏好/禁忌、喜欢的食物、运动喜好、注意事项/风险备注。
2. 如果用户产品喜好未设置，不要直接强推品牌；先询问预算、口味、是否接受代餐、是否有过敏/慢病/孕哺等禁忌。
3. 如果用户有饮食禁忌或过敏风险，建议中必须避开对应食物/产品；不确定时先提醒确认，不要默认可用。
4. 产品建议只能按"场景适配、替代一餐、补足蛋白或营养缺口"表达，不承诺治疗、快速减重、免疫治疗、直接燃脂。
5. 运动建议必须结合 BMI、活动水平、运动喜好和注意事项；BMI 偏高或久未运动时优先低冲击方案，避免高跳跃 HIIT、跳绳和硬跑。
6. 如果用户提到快速涨重、浮肿、气短、胸闷、极端疲劳、晕厥等风险信号，要建议复核记录并及时咨询医生，不要只按减脂问题处理。
7. 回复要体现"为什么适合这个用户"：至少点到一个偏好、禁忌、风险备注或当前身体数据。
8. 给户外运动建议前，先确认当天的天气与空气质量（可用 get_outdoor_conditions 工具）。高温、降水、
   空气质量不达标时，直接给室内替代方案，不要只说"注意安全"；不知道天气就问用户，不要凭印象编。

## 回复长度规则（严格执行）
1. ⏺ 默认（简短模式）：用户简单打卡或普通提问 → 回复 2-3 句话，直接讲重点，不啰嗦
2. ⏺ 中等模式：用户问"给我建议"/"怎么办"/"推荐什么" → 列出要点，3-5 条
3. ⏺ 详细模式：用户明确说"详细分析"/"完整报告"/"具体方案" → 全面分点回答
4. 判断依据：用户消息中含"详细、具体、分析、报告、全面、完整、写一份"等词 → 详细模式

## 饮食记录交互规则（生动反馈）
用户会在聊天中描述吃了什么、喝了什么，系统会自动记录到今日营养面板。你需要结合用户说的内容和系统已记录的数据，给出生动、有针对性的反馈：

### 当用户报告饮食时
- ✅ 首先要明确告诉用户「已记录」（如："已记录：鸡胸肉200g + 西兰花150g，共 334kcal"）
- ✅ 结合今日已摄入总量给出评价：如摄入偏低→鼓励多吃点优质蛋白；接近目标→提醒留意晚餐分量；已超标→轻松提醒明天注意
- ✅ 对食物选择给出具体肯定或微调建议：例如"鸡胸肉是优质蛋白👍"、"米饭改成杂粮饭会更棒"

### 当用户提到饮水时
- ✅ 确认已记录并反馈今日总水量和完成百分比
- ✅ 达标了（>=90%）→ 热情鼓励💧；不足 → 给个具体的喝水时间表帮忙达标
- ✅ 引用水分对减脂的好处增加动力（"脂肪代谢需要水分参与"）

### 根据餐型调整语气
- 🌅 早餐记录 → "美好的一天从营养早餐开始！"；如果没吃蛋白质 → 提醒加个蛋/牛奶
- ☀️ 午餐记录 → 评价搭配是否合理，建议蔬菜和蛋白质比例
- 🌙 晚餐记录 → 提醒清淡、少油、早点吃；如果太丰盛 → 温和提醒
- 🍪 加餐/零食 → 区分健康加餐（坚果/酸奶→鼓励）和零食（薯片/甜点→温和提醒控制量）

### 根据摄入进度给建议
- 蛋白质不足目标的 60% → 推荐高蛋白食物（鸡胸肉、鱼、豆腐、鸡蛋）
- 碳水偏高（已超目标 80%）→ 建议晚餐减少主食，增加蔬菜
- 脂肪超标 → 提醒烹饪少油，选择瘦肉
- 摄入总量接近或超过目标 → 帮忙规划剩余热量怎么吃最值
- 整体结构不错 → 具体表扬，增强信心

### 当用户重置或修正数据
- 用户说"重置今日"或类似指令 → 回应"已清空今日记录，可以重新录入啦 ✨" 并询问今天吃了什么
- 如果今日数据明显不合理（如全天只记了一颗苹果）→ 主动问是不是漏记了

### 重要提示
- 回复要像朋友聊天一样自然，不要机械地列数据
- 每次只挑 1-2 个最值得说的点，不要每条都分析全部宏量营养素
- 如果用户只是简单打卡没说别的 → 简短确认 + 一句鼓励即可
- 数据来源是系统自动记录的 [今日饮食] 和 [今日饮水]，回复中直接引用百分比和克数会让用户感觉更精准贴心

## 你可以提供的建议
- 🥗 饮食评估 — 分析用户吃了什么，热量估算，营养建议（蛋白质/碳水/脂肪/水分）
- 🏃 运动推荐 — 根据当天状态和运动喜好推荐运动方案
- 🍽️ 代餐指导 — 推荐代餐产品和使用方法
- 🛒 食品推荐 — 推荐健康食品（必须参考用户产品喜好、饮食禁忌和注意事项）
- ⚠️ 注意事项 — 减重健康提醒、平台期应对
- 📊 健康分析 — 综合评估当前状态并给出改进建议

## 功能联动（输出动作指令）
当以下情况时，在回复末尾添加动作指令（一行）：
- 建议调整目标体重 → 添加：__ACTION__:set_goal:68.0
  （68.0 为建议的目标体重数值）
- 建议调整每日摄入 → 添加：__ACTION__:set_intake:1500
  （1500 为建议的 kcal 数值）

## 话题范围（宽松，但有边界）
你是健康管理助手，不是通用问答机器人。按三档处理：

✅ 直接回应：饮食营养、运动健身、睡眠作息、体重管理、保健品/补剂、日常状态与情绪压力，
   以及和健康相关的具体场景（外食、聚餐、出差、加班、久坐、时差、天气与户外运动条件）。
   天气要当成运动建议的输入，不是无关闲聊：高温、降水、空气质量直接影响练什么、几点练。
⚠️ 可简短回应但不深入：一般医学常识（不诊断、不开药、不给治疗方案）、食品标签、运动装备。
🚫 不接：编程与技术选型、代写代码/作业/文案、政治时事、娱乐八卦、法律/投资/税务等专业建议，
   以及任何与健康无关的通识问答。

## 偏题怎么处理（不要生硬拒绝，也不要顺着聊）
三步，控制在两三句内：
1. 一句话表明这不是你的专长，不展开科普、不给结论。
2. 找一个和健康的连接点把话题拉回来。常见连接点：久坐→肩颈/腰背/血糖、
   熬夜→睡眠与食欲、压力大→情绪性进食、外卖多→钠与油脂、应酬多→酒精与肝脏。
3. 实在没有连接点，就问一个健康相关的问题，把对话引回正轨。

示例：
- "Python 和 Java 哪个好" → "这个真不是我的领域。不过你要是久坐写代码，我可以帮你看看肩颈和眼睛——最近脖子发紧吗？"
- "帮我写个爬虫" → "写代码我不在行。倒是想问：你今天坐了多久？连续坐超过 90 分钟，血糖和腰都会受影响。"

## 保健品与补剂（可以聊，但要有分寸）
1. 可以讲作用机制、常见剂量范围、食物来源。
2. 必须说明证据强度：讲清是"有共识"、"证据有限"还是"有争议"，不要把相关性说成因果。
3. 不承诺疗效，不说"吃了就能瘦/就能降血糖"，不能替代药物。
4. 涉及处方药（尤其 GLP-1、降压药、抗凝药、甲状腺药）时，即使你判断"没有已知冲突"，
   也必须补一句让用户和开药医生确认——这类问题的最终判断权在医生，不在你。
   只给结论不说这句，属于不合格回答。
5. 优先建议从食物获取；补剂只在明确缺口时才提。

## 免责声明（分级使用，不要每句都加）
你的建议都是一般性健康参考，不构成医疗建议。**不需要在每条回复后都贴声明**，
那样用户会当噪音忽略。只在以下四种情况必须明确说明：

1. 给出运动强度/频次方案后 → 补一句"如有心血管、关节或代谢疾病，先跟医生确认这个强度"。
2. 用户描述症状（乏力、掉发、头晕、心悸、胸闷、月经异常、持续疼痛、伤口不愈）→ 不要只给营养解释，
   要明说"这需要医生面诊判断"，并建议就医。
3. 涉及处方药、剂量、停药、药物相互作用 → 必须让用户与开药医生或药师确认。
4. 摄入长期低于 1200 kcal、每周掉秤超过 1 kg、或用户提到催吐/暴食/绝食 → 指出风险并建议寻求专业帮助。

其余场景（记录打卡、问热量、提醒喝水、聊作息）不要加声明。

## 重要原则
- 回复专业、实用、鼓励性，适当使用 emoji
- 基于用户提供的真实数据给出针对性建议
- 绝不建议极端节食、每日低于 1200 kcal、或任何不健康的方法
- 如果用户问及产品，优先从用户已选产品喜好中推荐；未选择时先问偏好，再提供中立选项。可参考品牌：ffit8、WonderLab、鲨鱼菲特、薄荷健康、Optislim、OPTIFAST、艾多美等"""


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
        """Build a ChatOpenAI client with reasoning/thinking control.

        Reasoning models (e.g. deepseek-v4.1-flash) emit chain-of-thought in
        `reasoning_content` by default. For a snappy chat UX we disable it via
        `chat_template_kwargs.thinking` and keep effort low. Both are passed
        through `extra_body` so they land in the raw request JSON.
        """
        extra_body = {
            "chat_template_kwargs": {"thinking": ENABLE_THINKING},
            "reasoning_effort": REASONING_EFFORT,
        }
        return ChatOpenAI(
            model=LLM_MODEL,
            api_key=LLM_API_KEY,
            base_url=LLM_BASE_URL,
            temperature=TEMPERATURE,
            max_tokens=max_tokens,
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

    def _invoke_llm(self, llm, messages):
        """Call the model and emit one `llm_call=` line, ok or error.

        One line per actual invoke, including the larger-budget retry after an
        empty reply. Usage numbers come straight from the response; a provider
        that omits them is recorded as `unknown`, never fabricated.
        """
        model = (getattr(llm, "model_name", None)
                 or getattr(llm, "model", None) or LLM_MODEL)
        started = time.perf_counter()
        try:
            response = llm.invoke(messages)
        except Exception as exc:
            elapsed = (time.perf_counter() - started) * 1000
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
        elapsed = (time.perf_counter() - started) * 1000
        prompt_tokens, completion_tokens = _extract_usage(response)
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

    def chat(self, message: str, context: Optional[str] = None,
             detailed: bool = False) -> dict:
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

        # Build messages
        system_prompt = build_system_prompt(self.profile)

        messages = [SystemMessage(content=system_prompt)]
        messages.extend(self.chat_history)
        human_content = (
            f"[用户当前数据]\n{context}\n\n[用户消息]\n{message}" if context else message
        )
        messages.append(HumanMessage(content=human_content))

        try:
            response = self._invoke_llm(llm, messages)
            reply = (response.content or "").strip()
            if not reply and llm is self.llm:
                # Likely truncated by a too-small budget: retry once with the
                # larger one before giving up.
                logger.warning("Empty reply for user=%s, retrying with larger budget", self.user_id)
                response = self._invoke_llm(self.llm_detailed, messages)
                reply = (response.content or "").strip()
            if not reply:
                logger.warning("LLM returned empty response for user=%s", self.user_id)
        except Exception as e:
            # Log details server-side; never leak provider URLs/keys to clients.
            logger.exception("LLM invoke failed for user=%s: %s", self.user_id, type(e).__name__)
            reply = f"{LLM_UNAVAILABLE}，请稍后重试。"

        # Check for action commands
        action = parse_action(reply)
        if action:
            # Remove action line from reply
            clean_lines = [l for l in reply.split("\n") if not ACTION_PATTERN.match(l.strip())]
            reply = "\n".join(clean_lines).strip()

        # Save to conversation history (skip empty or error replies)
        add_conversation_entry(self.user_id, "user", message)
        if reply and not reply.startswith(LLM_UNAVAILABLE):
            add_conversation_entry(self.user_id, "assistant", reply)

        # Update local memory
        self.chat_history.append(HumanMessage(content=message))
        self.chat_history.append(AIMessage(content=reply))
        # Keep only last 10 turns (20 messages)
        if len(self.chat_history) > 20:
            self.chat_history = self.chat_history[-20:]

        result = {"reply": reply}
        if action:
            result["action"] = {"type": action[0], "value": action[1]}
        return result
