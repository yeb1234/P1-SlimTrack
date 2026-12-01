# Backend tests

测试按“被验证的环节”分组，不再在仓库根目录平铺：

```text
backend/tests/
  agent/        对话、HITL、报告、联网搜索、LLM 端到端
  db/           存储抽象、PostgreSQL/RLS、Redis、迁移、对话日志
  api/          鉴权、租户隔离、管理端、安全中间件、端到端 API
  frontend/     前端契约测试（走真实 HTTP，不启动浏览器）
  domain/       食物/运动参考数据、天气、免责声明、演示场景
  core/         日志、Langfuse tracing
  integration/  MCP、并发、性能、容器级联调
  fixtures/     测试夹具与演示数据快照
```

约定：

- `test_*.py`：可重复跑的测试，失败即返回非 0。
- `probe_*.py`：诊断/验收探针，放在 `backend/eval/probes/`，不进入默认 CI。
- 需要真实 LLM 的套件由 `run_tests.py --llm` 控制，不放进默认流水线。
- 测试需要仓库根目录在 `PYTHONPATH`；`run_tests.py` 会自动注入。
