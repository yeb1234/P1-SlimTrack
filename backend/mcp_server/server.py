"""FastMCP instance shared by every tool module."""

import logging

from mcp.server.fastmcp import FastMCP

logger = logging.getLogger("slimtrack.mcp")

INSTRUCTIONS = """SlimTrack 健康管理服务。它保存一个用户的身体数据、饮食、饮水、睡眠与目标，并能生成健康报告和运动方案。

调用约定：
1. 给建议前先取上下文。涉及"我该怎么办/今天怎么样/最近有进步吗"时，先调 get_daily_context 或相应 trend 工具，不要凭猜测回答。
2. 只读工具可放心并行调用（都带 readOnlyHint）。写入工具会改数据，调用前先确认用户真的表达了记录意图。
3. 记录类工具是幂等的：同一天重复记录相同体重/睡眠不会产生重复数据，返回 duplicate=true。
4. 日期一律 YYYY-MM-DD；不传则默认今天（按 UTC+8）。体重单位 kg，饮水 ml，睡眠小时。
5. 工具返回既有人类可读的 summary 字段，也有结构化字段。需要计算时请用结构化字段，不要解析 summary 文本。
6. 涉及诊断、用药、极端节食的请求要拒绝并建议就医；本服务只做生活方式建议。
7. **免责声明**：返回给终端用户的健康/运动建议必须附一句"仅供参考，不构成医疗建议"；
   给出运动强度方案后要补"有基础疾病或正在用药请先咨询医生"。生成报告的返回值里
   已由服务端追加固定声明，不要重复添加，也不要删掉。日常记录类回答不需要每句都声明。

典型链路：
- "今天状态如何" → get_daily_context
- "我最近瘦了吗" → get_weight_trend
- "这周吃得怎么样" → get_nutrition_history
- "我该练什么" → get_exercise_plan（会自动读取档案与睡眠）
- "记录一下我 70.2 公斤" → log_weight
"""

mcp = FastMCP(
    "SlimTrack Health Assistant",
    instructions=INSTRUCTIONS,
    # P1 端口规则：111<服务位>1。stdio 是默认传输，此端口只在 HTTP/SSE 模式下
    # 使用，归到控制面槽位（11161，与监控预留同位，不碰 80/443）。
    port=11161,
)
