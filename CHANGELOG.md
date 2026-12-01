# Changelog

产品版本遵循 [Semantic Versioning 2.0.0](https://semver.org/lang/zh-CN/)；版本规则见 [docs/VERSIONING.md](docs/VERSIONING.md)。API 路径版本（`/api/v1`、`/api/v2`）、Alembic 迁移号和内容版本号各自独立。

## 1.3.0 - 2026-12-01

### Added

- 敏感健康问题 HITL：急症/自伤直接安全回复；用药、孕哺、进食障碍、极端节食、慢病、症状和未成年人先反问关键信息，用户补充后再回答。v1 `/chat` 与 v2 `/api/v2/chat` 都返回 `awaiting_reply` 和 `hitl_category`。
- 提示词与话术版本化：`content/` 目录、PostgreSQL `content_versions` 表、内容同步/发布/回滚 CLI。
- `GET /version`：返回产品版本和当前 API 版本，供部署冒烟和发布核对。
- 后端按交付分层：`agent/`、`api/`、`core/`、`db/`、`domain/`；测试按环节归入 `backend/tests/`，离线评测与探针归入 `backend/eval/`。

### Changed

- 运行时数据从 `backend/` 移到仓库根目录 `var/`，源码目录只保留代码和配置模板。
- 根目录只保留默认 `docker-compose.yml`；测试、共享和生产 overlay 收进 `deploy/compose/`，并新增 `start_all.bat` 一键启动前后端；演示播种脚本移入 `scripts/`。
- 测试入口、演示数据脚本、README、架构与迁移文档同步到新目录。

### Fixed

- HITL 用药分类补充常见降压药、降糖药、抗凝药和“自己停”等表达，离线评测从 11/12 提升到 12/12。
- 修复演示数据脚本对旧 `test/` 路径和已移除文件存储函数的依赖。

### Compatibility

- `backend.main:app` 入口不变，`/api/v1` 与 `/api/v2` 路由不变。
- 数据库变更通过 `0003_content_versions` 迁移落地；已有数据不需要手工迁移。
- 产品版本从 1.2 升到 1.3 属于向后兼容的功能升级，不是 API 破坏性变更。

## 1.2.0 - 2026-06-03

多租户、PostgreSQL、Redis、MCP Server、睡眠追踪、网关与安全收口。完整记录见 [docs/releases/v1.2.md](docs/releases/v1.2.md)。
