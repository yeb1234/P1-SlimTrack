# Backend layout

后端按职责分层，入口保持 `backend.main:app` 不变：

```text
backend/
  main.py        FastAPI 组装、路由注册、生命周期
  agent/         对话、HITL、报告、联网搜索、tracing；不依赖 HTTP
  api/           HTTP 路由与请求/响应模型
  core/          配置、鉴权、安全、日志、指标、配额、缓存基础设施
  db/            存储抽象、PostgreSQL/RLS、Alembic 迁移、运行时仓储
  domain/        领域规则与参考数据：食物、运动、天气、场景、内容版本
  mcp_server/    MCP 适配器，保持独立进程边界
  tests/         按环节分组的测试
  eval/          离线评测与验收探针
```

依赖方向：`api -> agent/domain -> db -> core`。`agent` 不导入 `api`，`db` 不导入 `agent`；跨层共享能力放 `core`。

常用命令：

```bash
python run_tests.py
python backend/eval/run_hitl_eval.py
uvicorn backend.main:app --port 8001
```
