# Changelog

产品版本遵循 [Semantic Versioning 2.0.0](https://semver.org/lang/zh-CN/)；版本规则见 [docs/engineering/VERSIONING.md](docs/engineering/VERSIONING.md)。API 路径版本（`/api/v1`、`/api/v2`）、Alembic 迁移号和内容版本号各自独立。

## 1.3.0 - 2026-12-01

### Added

- 敏感健康问题 HITL：急症/自伤直接安全回复；用药、孕哺、进食障碍、极端节食、慢病、症状和未成年人先反问关键信息，用户补充后再回答。v1 `/chat` 与 v2 `/api/v2/chat` 都返回 `awaiting_reply` 和 `hitl_category`。
- 提示词与话术版本化：`content/` 目录、PostgreSQL `content_versions` 表、内容同步/发布/回滚 CLI。
- `GET /version`：返回产品版本和当前 API 版本，供部署冒烟和发布核对。
- v1 账号接口统一 Bearer JWT：与 v2 共用 `backend/core/identity.py`，客户端 `user_id` 不参与授权；路径 ID 不一致返回 403，无 token 的账号请求返回 401。
- 匿名演示改用 `POST /api/v2/auth/demo` 签发的 `scope=demo` 短期 JWT：只允许 v1 的 `default` 演示租户，v2 账号面拒绝该 token。
- MCP 内部工具调用改为按租户即时签发 300 秒 `scope=mcp` JWT；工具不再依赖无 token 的 legacy 路径，外部客户端也无法伪造该 scope。
- 后端按交付分层：`agent/`、`api/`、`core/`、`db/`、`domain/`；测试按环节归入 `backend/tests/`，离线评测与探针归入 `backend/eval/`。

### Changed

- 运行时数据从源码目录移出并纳入忽略规则；当前命名卷仍挂载到 `backend/nutrition_logs`、`backend/sleep_logs`，`var/` 作为后续统一运行数据目录保留。
- 根目录只保留默认 `docker-compose.yml`；测试、共享和生产 overlay 收进 `deploy/compose/`，并新增 `start_all.bat` 一键启动前后端；演示播种脚本移入 `scripts/`。
- 测试入口、演示数据脚本、README、架构与迁移文档同步到新目录。
- 测试栈保留 `V1_AUTH_MODE=legacy` 兼容旧夹具；`test_v2_auth.py` 显式切到 `jwt` 验证 v1 的生产契约。

### Fixed

- HITL 用药分类补充常见降压药、降糖药、抗凝药和“自己停”等表达，离线评测从 11/12 提升到 12/12。
- 修复演示数据脚本对旧 `test/` 路径和已移除文件存储函数的依赖。
- 修复后端分层后 `content/` 根目录解析错误：全新数据库启动时现在能正确播种全部提示词，平台期等 MCP prompt 不再为空。
- v1 `/chat` 与 v2 `/api/v2/chat` 统一使用 `CHAT_MESSAGE_MAX_CHARS`（默认 2000）和 `CHAT_CONTEXT_MAX_CHARS`（默认 20000）；空消息、超长消息和超长上下文在进入模型前返回 422。
- 对齐 GitHub Actions 与测试栈的运行参数：`SLIMTRACK_API_BASE`、`ADMIN_TOKEN` 和 `SLIMTRACK_BASE_URL` 均指向 CI 的 8001 后端，管理端与 MCP 套件不再因默认端口/未启用令牌误失败。
- `/interview` 页面缺失时返回 404 而不是 500；干净 checkout 的 CI 不再因被忽略的演示页失败。性能套件同时接受 200/404，只禁止 5xx。
- 产品演示页新增可选路由 `/demo.html` 与 `/interview/demo.html`：页面统一放在 `demo/demo.html`，路由按 `demo/demo.html` → 旧 `interview/demo.html` → 根目录 `demo.html` 查找，缺失返回 404；生产 Web/API 入口的演示页链接不再落到 nginx 静态 404。
- 修复 CI 内容版本套件的 `check()` 参数不匹配；HITL pending TTL 从模块内 `os.getenv` 收口到 `backend.core.config`，应用参数统一由配置层读取。
- MCP 日志文件断言只在显式配置 `LOG_FILE` 时执行，避免复用旧 `logs/app.log` 造成假失败。

### Compatibility

- `backend.main:app` 入口不变，`/api/v1` 与 `/api/v2` 路由不变。
- 数据库变更通过 `0003_content_versions` 迁移落地；已有数据不需要手工迁移。
- 产品版本从 1.2 升到 1.3 属于向后兼容的功能升级，不是 API 破坏性变更。

## 1.2.0 - 2026-06-03

多租户、PostgreSQL、Redis、MCP Server、睡眠追踪、网关与安全收口。完整记录见 [docs/releases/v1.2.md](docs/releases/v1.2.md)。
