# SlimTrack 1.2 发布记录

> **历史口径说明**：本文是 2026-06-03 的历史发布记录，记录的是旧单端口合体时代（后端容器内 `8001`、宿主 `11111` 同时托管页面与 API）的事实，文中端口与"后端直接托管前端"的表述均为当时原貌，请勿照此操作。现行拓扑为 web `12301` / API `12401` / PG `12501` / Redis `12601` / 探针 `12701`，详见 [docs/PORTS_AND_TRUST_DOMAIN.md](docs/PORTS_AND_TRUST_DOMAIN.md)。

日期：2026-06-03

## 版本定位

SlimTrack 1.2 在 1.1 基础上新增睡眠追踪、MCP Server 集成、前后端一体化部署、输入校验和多项 Bug 修复。

## 核心变化

### 睡眠追踪系统

- 新增 `POST /sleep-log` 和 `GET /sleep-summary` 后端 API，存储到 `backend/sleep_logs/{user_id}.json`。
- MCP 新增 `log_sleep` 和 `get_sleep_summary` 两个工具，`get_today_overview` 包含睡眠数据。
- 前端新增独立**睡眠页面**（导航栏第 4 个 tab），包含：
  - 入睡/起床时间选择器，自动计算时长
  - 睡眠时长拖动条（3-12h）
  - 睡眠质量三档选择（差/一般/好）
  - 睡眠阶段示意柱状图（清醒/REM/浅睡/深睡）
  - 近 7 天趋势折线图（含 8h 推荐目标线）
  - 睡眠记录历史列表
- 仪表盘新增独立睡眠卡片（第 5 个指标卡）。
- 聊天支持识别"睡了7小时"、"昨晚睡眠8个钟"等自然语言，自动记录并同步后端。
- AI 上下文（`buildUserContext`）新增 `【今日睡眠】` 段。
- Demo 场景包含 4 天睡眠历史数据。

### MCP Server 集成（18 个工具）

- 新增 `backend/mcp_server.py`，通过 MCP 协议向 Claude Desktop、Codex Desktop 暴露 18 个工具。
- 工具清单：chat、generate_health_report、log_nutrition、get_nutrition_summary、get_weight_recommendation、get_exercise_advice、get_dietary_preferences、set_food_dislike、set_dietary_preferences、get_user_profile、get_user_snapshot、log_weight、get_weight_history、log_water、get_events、get_today_overview、log_sleep、get_sleep_summary。
- 新增 `slimtrack_mcp.py` 作为 MCP 独立启动入口。

### 前后端一体化

- 后端 `backend/main.py` 新增静态文件托管，前端页面直接从 `http://127.0.0.1:8001/` 访问。
- 前端 `SlimTrack_files/app.js` 中 7 处 `http://localhost:8001` 硬编码 URL 全部改为相对路径。
- 新增 `favicon.ico` 路由。

### 前端饮食数据同步

- 前端记录饮食/饮水时同步调用 `/nutrition-log` 写入后端，MCP 和前端数据一致。
- Demo 加载时饮食/饮水/睡眠数据自动重映射到今天，不再显示 0。

### 饮食喜好

- 档案页面新增"不喜欢的食物"输入框。
- 保存档案时自动同步到后端结构化饮食喜好 API。
- 后端 agent 兼容 `food_dislikes` 为字符串或列表两种格式。

### 一键启动脚本

- 新增 `start_backend.bat`：双击即可启动后端服务。
- 新增 `start_mcp.bat`：双击即可启动 MCP 服务端。

### 输入校验

- `POST /nutrition-log`：foods 列表不能为空（除非 water_ml > 0）。
- `POST /recommend-weight`：身高限制 100-250cm，体重 20-300kg，年龄 10-120 岁。
- `POST /sleep-log`：sleep_hours 限制 0-24。

### Bug 修复

- 修复 LLM 返回空字符串时仍被写入 `conversation_history` 的问题。
- 清理了已有的 2 条空回复历史记录。

## 后端 API 端点（26 个）

```text
GET  /                                    前端页面
GET  /favicon.ico                         图标（204）
GET  /health                              健康检查
POST /chat                                AI 对话
POST /ai-health-report                    AI 健康报告
POST /exercise-advice                     运动建议
POST /recommend-weight                    体重推荐
POST /nutrition-log                       记录饮食
GET  /nutrition-summary                   营养摘要
POST /sleep-log                           记录睡眠
GET  /sleep-summary                       睡眠摘要
GET  /profile/{user_id}                   获取档案
POST /profile                             保存档案
POST /sync-metrics                        同步指标
GET  /api/v1/users/{user_id}/snapshot     用户快照
GET  /api/v1/users/{user_id}/profile      档案(RESTful)
PUT  /api/v1/users/profile                更新档案
GET  /api/v1/users/{user_id}/body-state   身体状态
PUT  /api/v1/users/body-state             更新身体状态
GET  /api/v1/users/{user_id}/habits       习惯偏好
PUT  /api/v1/users/habits                 更新习惯偏好
GET  /api/v1/users/{user_id}/dietary-preferences  饮食喜好
PUT  /api/v1/users/dietary-preferences    更新饮食喜好
POST /api/v1/users/food-dislike           添加食物不喜欢
DELETE /api/v1/users/food-dislike/{food}  删除食物不喜欢
POST /api/v1/users/events                 创建事件
POST /api/v1/users/events/batch           批量创建事件
GET  /api/v1/users/{user_id}/events       列出事件
```

## 已继承的能力

- 1.1 全部前端能力（体重追踪、饮食记录、Demo 场景、报告系统、聊天识别）。
- 1.1 全部后端能力（AI 对话、健康报告、运动建议、结构化数据接口）。
- 1.1 前端工程化拆分（HTML + app.css + app.js）。

## 文件变更

```text
新增:
  backend/mcp_server.py           MCP 服务端（18 个工具）
  backend/sleep_logs/             睡眠数据存储目录
  slimtrack_mcp.py                MCP 独立启动入口
  start_backend.bat               后端启动脚本
  start_mcp.bat                   MCP 启动脚本
  release_1_2.md                  本文件

修改:
  backend/main.py                 静态托管、favicon、输入校验、睡眠API
  backend/agent.py                空回复不再写入历史、food_dislikes兼容
  backend/user_profiles.py        food_dislikes加入allowed_keys
  SlimTrack.html                  睡眠页面、睡眠卡片、不喜欢的食物输入框
  SlimTrack_files/app.js          URL相对路径、睡眠系统、饮食同步、Demo修复
  README.md                       更新至 1.2
  README_CN.md                    更新至 1.2
  docs/README.md                  文档索引更新
  docs/mcp-tools.md               工具数18、端点数26
```
