# SlimTrack MCP Server v2 · 设计说明

> 这一版重写了 MCP 的信息架构。旧版是「一个数据库操作 = 一个工具」的 CRUD 堆砌，
> 新版按「Agent 要回答什么业务问题」来组织，并用上 MCP 规范里的资源、注解、
> 结构化输出与 Prompt。

## 1. 为什么重写

旧版 18 个工具的三个硬伤：

| 问题 | 具体表现 | 后果 |
|---|---|---|
| 工具是 CRUD 映射 | `log_weight` / `log_water` / `log_sleep` / `get_nutrition_summary`… | Agent 要回答"我今天怎么样"，得串行调 4-5 个工具再自己拼 |
| 返回是人类可读字符串 | `"姓名: 陈明\n体重: 78.6kg..."` | 模型无法可靠解析字段做计算，只能"读个大概" |
| 没有元信息 | 无 `readOnlyHint`、无 `outputSchema`、无资源 | 客户端不敢并行调用，也无法校验输出 |

新版的设计约束：**一个工具对应一个问题，而不是一张表**；返回同时给机器和人都能用的形态。

## 2. 业务问题 → 需要的数据

设计工具前先把"业务"拆清楚。这是本次重构的核心依据：

| 业务问题 | 需要读取的数据 | 对应能力 |
|---|---|---|
| 我今天状态怎么样？ | 档案 + 今日营养 + 今日睡眠 + 最新体重 + 目标 | `get_daily_context` / `slimtrack://.../today` |
| 我最近瘦了吗？ | 体重事件序列（按天去重）+ 目标 + 时间跨度 | `get_weight_trend` |
| 我这周吃得怎么样？ | 逐日营养汇总（热量/三大营养素/饮水） | `get_nutrition_history` |
| 我最近睡得好吗？ | 逐晚睡眠时长与质量 | `get_sleep_pattern` |
| 我能吃什么、不能吃什么？ | 忌口 + 替代 + 过敏 + 禁忌 + 偏好 | `get_dietary_constraints` |
| 我该练什么？ | 档案 + 运动偏好 + BMI + 睡眠 + 风险备注 | `get_exercise_plan`（AI） |
| 给我一份报告 | 以上全部聚合 | `generate_health_report`（AI） |
| 我的目标合理吗？ | 身高体重年龄性别活动量（纯计算） | `get_weight_recommendation` |
| 记录：体重/饮食/水/睡眠 | — | `log_weight` / `log_meal` / `log_water` / `log_sleep` |
| 调目标 | 档案 | `update_goals` |
| 改忌口 | 饮食偏好 | `update_dietary_constraints` |

关键点：**服务端先聚合，再把结论交给模型**。
例如 `get_daily_context` 直接返回 `alerts`（摄入不足、饮水不足、睡眠 <6h、掉秤过快、BMI 偏低、风险备注），
这些是规则算出来的，不消耗 token，也不会被模型"忘记"。

## 3. 信息架构

```
Resources（背景上下文，客户端可挂载）
├── slimtrack://health                          服务与数据库就绪状态
├── slimtrack://users/{uid}/profile             档案
├── slimtrack://users/{uid}/today               今日全貌
├── slimtrack://users/{uid}/dietary             饮食约束
├── slimtrack://users/{uid}/weight/{days}       体重趋势
├── slimtrack://users/{uid}/nutrition/{date}    某日饮食明细
└── slimtrack://users/{uid}/sleep/{date}        某日睡眠

Tools · 只读 · 基础（readOnlyHint=true，可并行）
├── get_daily_context        今日/某日全貌
├── get_weight_trend         体重趋势与速率
├── get_nutrition_history    逐日营养
├── get_sleep_pattern        逐晚睡眠
├── get_dietary_constraints  忌口/过敏/禁忌
├── get_profile              档案
├── get_recent_events        原始事件流（排查用）
└── get_weight_recommendation 体重区间（纯计算）

Tools · 只读 · 现代信号（回答 2026 年用户真正会问的问题）
├── get_glucose_context      血糖读数与餐后峰值
├── get_protein_distribution 蛋白质总量与按餐分配
├── get_training_load        训练次数/时长/容量
├── get_recovery_status      睡眠 + HRV + 静息心率
├── get_medication_context   用药记录（GLP-1 等）
├── compare_periods          两段窗口逐项对比
└── diagnose_plateau         平台期多因子归因（规则先算，模型只解释）

Tools · 只读 · 参考数据与计算（readOnlyHint=true，可并行）
├── lookup_food               食物营养查询
├── estimate_exercise_calories 运动消耗估算
├── get_outdoor_conditions    户外天气与适宜度
└── project_goal              目标达成投影（纯计算）

Tools · 写入（destructive=false）
├── log_weight               幂等：同日同值不重复写
├── log_meal                 追加型
├── log_water                追加型
├── log_sleep                幂等：同日同时长不重复写
├── update_dietary_constraints 合并式更新
└── update_goals             合并式更新

Tools · AI（openWorldHint=true，10-60s）
├── generate_health_report   自动取上下文后生成
├── get_exercise_plan        自动取上下文后生成
└── ask_assistant            自动附带今日数据

Prompts（带真实数据的任务模板）
├── daily_review             今日复盘
├── weekly_review            周复盘
├── meal_coach               饮食点评（自动带忌口）
└── plateau_breakthrough     平台期分析
```

## 4. 相对旧版的关键改进

**4.1 结构化输出**
所有工具返回 Pydantic 模型 → 自动生成 `outputSchema` + `structuredContent`，
同时保留 `summary` 字段给人类读。模型需要计算时用字段，不需要解析文本。

**4.2 工具注解**
- `readOnlyHint`：19 个只读工具，客户端可并行调用、免确认
- `idempotentHint`：`log_weight` / `log_sleep` 同参数重复调用不会产生重复数据
- `openWorldHint`：3 个 AI 工具会调用外部模型、耗时长，客户端应给进度提示

**4.3 幂等去重**
LLM 重试是很常见的（网络抖动、超时重发）。旧版会插两条体重记录，
新版先查当天：同值返回 `duplicate=true`，不同值才追加。

**4.4 会话级租户**
`SLIMTRACK_USER_ID` 提供默认用户，工具可显式覆盖；`user_id` 做白名单校验
（`^[A-Za-z0-9_-]{1,64}$`），因为它会被拼进后端 URL。

**4.5 统一错误语义**
4xx 不重试、5xx 与网络错误重试 2 次；错误信息只暴露"用户可理解的原因"，
不带堆栈、不带上游地址。工具失败抛异常（MCP 标记 `isError`），
而不是返回一段"生成失败"的字符串让模型误以为是正常结果。

**4.6 时区**
业务日期按 UTC+8 计算。容器时钟是 UTC，直接用 `date.today()` 在晚上 8 点后
会算成"昨天"。

**4.7 AI 工具自带上下文**
旧版 `generate_health_report` 要求调用方传 `user_context`，实际使用中
Agent 往往不传 → 报告变成泛泛而谈。新版自己聚合今日数据 + 体重趋势 + 饮食 + 睡眠 + 约束。

## 4.8 为什么要有 diagnose_plateau

"我不掉秤了"是最常见也最容易被糊弄的问题。如果直接交给模型，回答通常是
"你可能是到了平台期，再坚持一下"——这句话没有任何信息量。

所以服务端先用规则做归因，按证据排序：

| 检查项 | 触发条件 | 权重 |
|---|---|---|
| 热量缺口不存在 | 日均摄入 ≥ TDEE × 0.92 | 0.45 |
| 睡眠不足 | 平均睡眠 < 6.5h | 0.30 |
| 蛋白质不足 | 摄入 < 目标 × 0.8 | 0.13 |
| 缺少抗阻训练 | 窗口内 0 次力量训练 | 0.12 |
| 减重过快 | 折合每周 ≤ −1.0kg | 短路返回 |

模型拿到的是 `[{factor, weight, evidence}]`，只负责解释和排优先级，不能自己发明原因。
这比"让模型看一堆数字自己想"稳定得多——同样的数据，每次结论一致。

**注意**：周速率必须用**实际记录跨度**算，不能用请求的窗口天数。14 天数据套进
30 天窗口会把 −1.35kg/周算成 −0.58，直接漏掉"掉太快"这个分支（真实踩过）。

## 5. 典型调用链

```text
用户：我今天状态怎么样，晚上该怎么吃？
  → get_daily_context()                     # 或读 slimtrack://users/{uid}/today
  → get_dietary_constraints()               # 避开忌口
  → ask_assistant("晚上该怎么吃")            # 可选：让模型结合上下文给建议

用户：记录一下今天 70.8 公斤
  → log_weight(weight=70.8)                 # 幂等，返回 duplicate/recorded
```

## 6. 客户端配置

Claude Desktop / Codex（stdio）：

```toml
[mcp_servers.slimtrack]
command = "python"
args = ["C:/FinalProjectYeb/P1FSlimTrack/slimtrack_mcp.py"]

[mcp_servers.slimtrack.env]
SLIMTRACK_API_BASE = "http://127.0.0.1:12401"
SLIMTRACK_USER_ID = "default"
```

或直接用模块入口：

```bash
python -m backend.mcp_server
```

## 7. 验证

```bash
python backend/tests/integration/test_mcp_tools.py          # 39 项：注册/读取/写入/幂等/校验/资源/Prompt
python backend/tests/integration/test_mcp_tools.py --llm    # + 3 个 AI 工具
python backend/tests/integration/test_mcp_stdio.py          # 真实 stdio 握手 + tools/call + resources/read
```

## 8. 已知限制

| 项 | 说明 |
|---|---|
| 聚合在 MCP 侧完成 | `get_nutrition_history(30)` 会打 30 次后端；天数上限因此限制在 30，量大时应加后端 range 接口 |
| 对话类工具非幂等 | 同一句话问两次会产生两条对话历史（语义上就该如此） |
| 未做 MCP 采样/进度通知 | 长任务（报告生成）目前靠客户端超时，未上报 `progress` |
| 资源无订阅 | `resources/subscribe` 未实现，数据更新靠客户端重新读取 |
