# 2026-06-03 MCP 配置与测试记录

> **现行口径说明**：本文记录的是 2026-06-03 当时的单端口合体布局（旧 `11111` 时代）。现行拓扑已改为 web `12301` / API `12401` / PG `12501` / Redis `12601` / 探针 `12701`，见 [PORTS_AND_TRUST_DOMAIN.md](PORTS_AND_TRUST_DOMAIN.md)。下文连接地址已按现行端口改写；当时实测的工具数、配置过程等历史事实保留原样。

## 目标

将 SlimTrack MCP 服务同时暴露给 Codex Desktop 和 Claude Desktop，并完成项目当前状态的基础测试。

## MCP 服务入口

当前 MCP 入口脚本：

```text
C:\ProjectYeb\P1D\slimtrack_mcp.py
```

该脚本会加载：

```text
C:\ProjectYeb\P1D\backend\mcp_server.py
```

后端依赖地址：

```text
http://127.0.0.1:12401
```

`backend/mcp_server.py` 已改为从环境变量读取后端地址：

```text
SLIMTRACK_API_BASE=http://127.0.0.1:12401
```

如未设置环境变量，默认使用 `http://127.0.0.1:12401`。

## Codex Desktop 配置

已更新 Codex 全局配置：

```text
C:\Users\yeb12\.codex\config.toml
```

新增 MCP 服务：

```toml
[mcp_servers.slimtrack]
args = ['C:\ProjectYeb\P1D\slimtrack_mcp.py']
command = "python"
startup_timeout_sec = 30

[mcp_servers.slimtrack.env]
SLIMTRACK_API_BASE = "http://127.0.0.1:12401"
```

项目级配置也已更新：

```text
C:\ProjectYeb\P1D\.mcp.json
```

后续为了避免环境差异，项目级配置已同步为绝对 Python 路径。

## Claude Desktop 配置

发现当前机器的 Claude Desktop 实际配置目录是：

```text
C:\Users\yeb12\AppData\Local\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Roaming\Claude
```

已更新真实配置文件：

```text
C:\Users\yeb12\AppData\Local\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Roaming\Claude\claude_desktop_config.json
```

最终使用绝对 Python 路径，避免 Claude 进程找不到 `python`：

```json
{
  "command": "C:\\Users\\yeb12\\AppData\\Local\\Programs\\Python\\Python311\\python.exe",
  "args": [
    "C:\\ProjectYeb\\P1D\\slimtrack_mcp.py"
  ],
  "env": {
    "SLIMTRACK_API_BASE": "http://127.0.0.1:12401"
  },
  "startup_timeout_sec": 60
}
```

另外也创建过普通 Roaming 路径下的 Claude 配置：

```text
C:\Users\yeb12\AppData\Roaming\Claude\claude_desktop_config.json
```

但本机实际生效的是 Microsoft Store/打包版路径。

## MCP 暴露内容

实测 MCP 可枚举 11 个工具：

```text
chat
generate_health_report
log_nutrition
get_nutrition_summary
get_weight_recommendation
get_exercise_advice
get_dietary_preferences
set_food_dislike
set_dietary_preferences
get_user_profile
get_user_snapshot
```

实测 MCP 可枚举 1 个资源：

```text
slimtrack://health
```

## 测试结果

已完成以下检查：

- Python 编译检查通过：`backend` 和 `slimtrack_mcp.py` 无语法错误。
- 后端健康检查通过：`GET http://127.0.0.1:12401/health`。
- Codex 配置 JSON/TOML 解析通过。
- Claude Desktop 真实配置 JSON 解析通过。
- 使用 Claude 配置中的命令启动 MCP 成功。
- MCP 工具枚举成功，返回 11 个工具。
- 前端页面由 web 容器（nginx）发布：`http://127.0.0.1:12301/`（API 在 `12401`）。
- 前端页面可进入主界面，浏览器控制台无明显错误。

前端测试截图：

```text
C:\ProjectYeb\P1D\docs\qa\slimtrack-home-2026-06-03.png
```

## Claude 聊天窗口测试方式

在 Claude Desktop 聊天窗口中可直接发送：

```text
请调用 SlimTrack 的 get_user_profile，查看 default 用户档案。
```

也可以测试推荐体重工具：

```text
请调用 SlimTrack 的 get_weight_recommendation，输入身高176、体重78.6、年龄34、男、moderate。
```

或测试营养摘要：

```text
请调用 SlimTrack 的 get_nutrition_summary，查 default 用户今天的营养摘要。
```

Claude 已确认连接成功，并能在聊天窗口中调用 SlimTrack MCP。

## 注意事项

- MCP 工具依赖 SlimTrack 后端运行在 `127.0.0.1:12401`（API 直连端口）。
- 如果重启电脑后 Claude 能看到 MCP 但工具调用失败，先启动后端：

```powershell
python -m uvicorn backend.main:app --host 127.0.0.1 --port 12401
```

- 如果 Claude 显示 `Could not attach to MCP server slimtrack`，优先检查真实配置文件里的 `command` 是否为绝对 Python 路径。
- `backend/config.py` 目前仍包含硬编码 LLM API Key，后续建议迁移到环境变量，避免密钥泄露。

