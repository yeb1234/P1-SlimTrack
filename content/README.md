# Content：提示词与话术

这里放 SlimTrack 的可版本化内容，和业务代码分开维护：

```text
content/
  prompts/                 # LLM 提示词 / 对话话术
    chat.system.md         # 聊天系统提示词，支持 ${name} 这类占位符
    report.detailed.md     # 详细报告
    report.brief.md        # 简短报告
    exercise.advice.md     # 运动建议快捷请求
    mcp.daily_review.md    # MCP 今日复盘
    mcp.weekly_review.md   # MCP 周复盘
    mcp.meal_coach.md      # MCP 饮食点评
    mcp.plateau_breakthrough.md
  copy/                    # 预留：固定话术/JSON 文案包
```

## 命名与版本

- 文件名就是数据库里的 `content_key`，例如 `chat.system.md` → `prompt/chat.system`。
- 子目录会扁平化成点号：`prompts/report/detailed.md` → `report.detailed`。
- 每一份内容在 PostgreSQL 的 `content_versions` 里是一条不可变记录：
  `kind + content_key + version` 唯一，`status` 为 `draft` / `active` / `archived`。
- 同一个 `kind/key` 最多只有一个 `active`，由部分唯一索引保证。

## 运行时怎么取

- 请求时优先读 PostgreSQL 的 `active` 版本。
- 数据库不可用或还没同步时，回退到同名文件，保证冷启动和测试能跑。
- 进程内缓存默认 30 秒；发布新版本后最多 30 秒生效，可用
  `CONTENT_CACHE_TTL_SECONDS` 调整。

## 日常操作

在项目根目录执行：

```bash
# 把有改动的文件导入为 draft（第一次自动成为 active）
python scripts/contentctl.py sync

# 确认后发布某个版本
python scripts/contentctl.py publish --kind prompt --key chat.system --version 2

# 查看 / 回滚 / 对比
python scripts/contentctl.py list --kind prompt
python scripts/contentctl.py show --kind prompt --key chat.system
python scripts/contentctl.py rollback --kind prompt --key chat.system --to 1
python scripts/contentctl.py diff --kind prompt --key chat.system --from 1 --to 2
```

`sync --activate` 会把本次新版本直接设为 active，适合本地快速迭代；生产环境建议
先 `sync` 生成 draft，审阅后再 `publish`。

## 新增内容

1. 在 `content/prompts/` 新建 Markdown，或 `content/copy/` 新建 JSON。
2. 如果提示词需要变量，用 `string.Template` 的 `${name}` 形式。
3. 运行 `python scripts/contentctl.py sync`。
4. 在代码里用 `get_prompt()` / `render_prompt()` / `get_copy_json()` 读取，不要
   再把提示词硬编码回 Python。
