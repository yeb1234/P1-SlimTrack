# SlimTrack MCP Server 功能列表

> 测试时间: 2026-06-03 | MCP Tools: 18/18 通过 | Backend API: 28 个端点（含前端托管）

---

## Tools（18 个）

| # | 工具名 | 说明 | 参数 |
|---|--------|------|------|
| 1 | `chat` | 与 SlimTrack 健康助手对话 | `message`(必填), `user_id=default` |
| 2 | `generate_health_report` | 生成 AI 健康评估报告 | `user_id`, `detailed=True`, `user_context`, `base_report` |
| 3 | `log_nutrition` | 记录一餐饮食 | `date`(必填), `meal_type`(必填), `foods`(必填), `user_id`, `water_ml=0`, `notes` |
| 4 | `get_nutrition_summary` | 获取某日营养摘要（热量/蛋白质/碳水/脂肪/饮水） | `date`, `user_id` |
| 5 | `get_weight_recommendation` | 计算推荐体重范围（BMI/Hamwi/Devine/Robinson/Miller） | `height`(必填), `weight`(必填), `age`(必填), `gender=male`, `activity_level=moderate` |
| 6 | `get_exercise_advice` | 获取 AI 个性化运动方案建议 | `user_id` |
| 7 | `get_dietary_preferences` | 获取饮食喜好（不喜欢/喜欢/过敏/禁忌） | `user_id` |
| 8 | `set_food_dislike` | 设置不喜欢的食物及替代品 | `food`(必填), `substitute`, `reason`, `user_id` |
| 9 | `set_dietary_preferences` | 批量设置饮食喜好（JSON 数组） | `food_dislikes`, `food_likes`, `allergies`, `dietary_restrictions`, `user_id` |
| 10 | `get_user_profile` | 获取用户档案（身高/体重/目标/偏好等） | `user_id` |
| 11 | `get_user_snapshot` | 获取用户完整快照（档案/身体状态/习惯/事件汇总） | `user_id` |
| 12 | `log_weight` | 记录体重 | `weight`(必填), `date`, `user_id` |
| 13 | `get_weight_history` | 查询体重历史（按时间倒序） | `user_id`, `limit=30` |
| 14 | `log_water` | 记录饮水量（累加到当日） | `water_ml`(必填), `date`, `user_id` |
| 15 | `get_events` | 查询事件流（支持按类型过滤） | `user_id`, `event_type`, `limit=20` |
| 16 | `get_today_overview` | 一站式今日概况（体重+营养+饮水+睡眠） | `user_id` |
| 17 | `log_sleep` | 记录睡眠数据 | `date`(必填), `sleep_hours`(必填), `user_id`, `quality`, `bed_time`, `wake_time`, `notes` |
| 18 | `get_sleep_summary` | 获取某日睡眠摘要 | `date`, `user_id` |

### 工具详细说明

#### 1. `chat`
与 SlimTrack 健康助手对话，支持饮食建议、运动方案、健康问题等。AI 会参考用户档案和历史记录。

#### 2. `generate_health_report`
生成 AI 健康评估报告。`detailed=True` 生成完整报告（7 个板块），`detailed=False` 生成简洁版（4 个板块）。`user_context` 传入当前数据摘要，`base_report` 传入普通报告基底用于增强。

#### 3. `log_nutrition`
记录一餐饮食。`foods` 格式：
```json
[{"name":"鸡胸肉","amount":200,"unit":"g","kcal":330,"protein":40,"carbs":0,"fat":8}]
```
`meal_type`: `breakfast` / `lunch` / `dinner` / `snack`

#### 4. `get_nutrition_summary`
获取某日营养汇总。`date` 格式 `YYYY-MM-DD`，默认今天。

#### 5. `get_weight_recommendation`
基于 5 种公式（BMI-22、Hamwi、Devine、Robinson、Miller）计算标准体重和健康范围，给出可达目标和难度评估。

#### 6. `get_exercise_advice`
基于用户档案（BMI、活动水平、运动喜好、注意事项）生成个性化运动方案。

#### 7. `get_dietary_preferences`
获取结构化饮食喜好，返回不喜欢的食物（含替代品）、喜欢的食物、过敏原、饮食禁忌。

#### 8. `set_food_dislike`
记录单条不喜欢的食物。如已存在则更新替代品和原因。示例：`food="三文鱼"`, `substitute="牛排"`, `reason="不喜欢腥味"`

#### 9. `set_dietary_preferences`
批量更新饮食喜好。参数为 JSON 数组字符串：
- `food_dislikes`: `[{"food":"三文鱼","substitute":"牛排","reason":"不喜欢"}]`
- `food_likes`: `[{"food":"鸡胸肉","reason":"高蛋白"}]`
- `allergies`: `["海鲜","花生"]`
- `dietary_restrictions`: `["不吃辣","乳糖不耐"]`

#### 10. `get_user_profile`
获取用户完整档案信息。

#### 11. `get_user_snapshot`
获取用户快照，包含 profile、body_state、habits、events 汇总。

#### 12. `log_weight`
记录一条体重数据，写入事件流。`weight` 单位 kg。

#### 13. `get_weight_history`
查询体重记录历史，按时间倒序返回。

#### 14. `log_water`
记录饮水量，累加到当日总量。

#### 15. `get_events`
查询用户事件流，支持按 `event_type` 过滤（weight_recorded/nutrition_logged/water_logged/report_generated/demo_loaded/sleep_logged 等）。

#### 16. `get_today_overview`
一站式获取今日概况：体重、营养摄入、饮水、睡眠、目标对比。

#### 17. `log_sleep`
记录睡眠数据。`sleep_hours` 为时长（小时），`quality` 可选 good/fair/poor，`bed_time`/`wake_time` 格式 HH:MM。

#### 18. `get_sleep_summary`
获取某日睡眠摘要，返回时长、质量、入睡/起床时间。

---

## Prompts（2 个）

| 名称 | 说明 | 参数 |
|------|------|------|
| `diet_analysis_prompt` | 饮食分析 — 估算热量+搭配评价+改进建议 | `food_description`(必填) |
| `weekly_plan_prompt` | 周计划 — 本周饮食+运动+饮水+小目标 | 无 |

---

## Resources（1 个）

| URI | 说明 |
|-----|------|
| `slimtrack://health` | 后端健康状态检查 |

---

## Backend API 端点（26 个）

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/health` | 健康检查 |
| GET | `/profile/{user_id}` | 获取用户档案 |
| POST | `/profile` | 保存用户档案 |
| POST | `/sync-metrics` | 同步基础指标 |
| POST | `/chat` | AI 对话 |
| POST | `/ai-health-report` | AI 健康报告 |
| POST | `/exercise-advice` | 运动建议 |
| POST | `/recommend-weight` | 体重推荐 |
| POST | `/nutrition-log` | 记录饮食 |
| GET | `/nutrition-summary` | 营养摘要 |
| GET | `/api/v1/users/{user_id}/dietary-preferences` | 获取饮食喜好 |
| PUT | `/api/v1/users/dietary-preferences` | 更新饮食喜好 |
| POST | `/api/v1/users/food-dislike` | 添加食物不喜欢 |
| DELETE | `/api/v1/users/food-dislike/{food}` | 删除食物不喜欢 |
| GET | `/api/v1/users/{user_id}/snapshot` | 用户快照 |
| GET | `/api/v1/users/{user_id}/profile` | 用户档案(RESTful) |
| PUT | `/api/v1/users/profile` | 更新档案(RESTful) |
| GET | `/api/v1/users/{user_id}/body-state` | 身体状态 |
| PUT | `/api/v1/users/body-state` | 更新身体状态 |
| GET | `/api/v1/users/{user_id}/habits` | 习惯偏好 |
| PUT | `/api/v1/users/habits` | 更新习惯偏好 |
| POST | `/api/v1/users/events` | 创建事件 |
| POST | `/api/v1/users/events/batch` | 批量创建事件 |
| GET | `/api/v1/users/{user_id}/events` | 列出事件 |
| POST | `/sleep-log` | 记录睡眠 |
| GET | `/sleep-summary` | 睡眠摘要 |

---

## Codex Desktop 配置

已在本机 `C:\Users\yeb12\.codex\config.toml` 注册：

```toml
[mcp_servers.slimtrack]
args = ['C:\ProjectYeb\P1D\slimtrack_mcp.py']
command = "python"
startup_timeout_sec = 30

[mcp_servers.slimtrack.env]
SLIMTRACK_API_BASE = "http://127.0.0.1:8001"
```

项目根目录也提供 `.mcp.json`，支持按项目加载：

```json
{
  "mcpServers": {
    "slimtrack": {
      "command": "python",
      "args": ["C:\\ProjectYeb\\P1D\\slimtrack_mcp.py"],
      "env": {
        "SLIMTRACK_API_BASE": "http://127.0.0.1:8001"
      }
    }
  }
}
```

> 注意：MCP 工具依赖 SlimTrack 后端运行在 `http://127.0.0.1:8001`。

## Claude Desktop 配置

```json
{
  "mcpServers": {
    "slimtrack": {
      "command": "python",
      "args": ["C:\\ProjectYeb\\P1D\\slimtrack_mcp.py"],
      "env": {
        "SLIMTRACK_API_BASE": "http://127.0.0.1:8001"
      }
    }
  }
}
```

配置文件位置:
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`
- Mac: `~/Library/Application Support/Claude/claude_desktop_config.json`

---

## 饮食喜好数据示例

```json
{
  "food_dislikes": [
    {"food": "三文鱼", "substitute": "牛排", "reason": "不喜欢腥味"},
    {"food": "香菜", "substitute": "葱花", "reason": "味道受不了"},
    {"food": "苦瓜", "substitute": "西兰花", "reason": "太苦了"}
  ],
  "food_likes": [
    {"food": "鸡胸肉", "reason": "高蛋白低脂"}
  ],
  "allergies": ["花生"],
  "dietary_restrictions": ["不吃辣"]
}
```

---

## 技术栈

- **Backend**: FastAPI 0.136+ / LangChain 1.3.4 / langchain-openai 1.2.2
- **LLM**: DeepSeek V4 Flash (via Sensenova API)
- **MCP**: mcp 1.27+ / FastMCP (stdio transport)
- **端口**: 后端 + 前端 8001（后端直接托管前端页面）
