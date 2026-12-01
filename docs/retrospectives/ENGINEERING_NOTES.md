# SlimTrack 工程演进与设计复盘

本文记录 SlimTrack 从 1.1 到 1.3.0 的工程化过程，以及当前实现中仍然存在的边界和后续改进方向。文末的验证数字是 2026-12-01 的复核快照；历史版本的结果不回写。

## 一、已完成的工程改进

| 分支 / 主题 | 改进内容 | 验证方式 |
|---|---|---|
| `feature/llm-thinking-control` | 切换 OpenAI 兼容 LLM API；关闭推理模型思维链、降低推理强度；密钥走 `.env` | 实际调用确认 `reasoning_tokens=0` |
| `feature/multi-tenant-auth` | JWT 鉴权、PBKDF2 口令哈希、v2 全程鉴权；`user_id` 从 token 派生 | 多租户隔离测试 |
| `feature/gateway-security` | 应用层限流、安全响应头、审计日志、CORS 白名单、Nginx 入口 | 安全中间件测试 |
| `feature/postgres-backend` | PostgreSQL 存储、JSONB、RLS、迁移与文件后端切换 | PG / RLS 回归 |
| `feature/redis-cache` | L1 + Redis L2、singleflight、分布式限流、JWT 吊销 | 缓存与 Redis 三角色测试 |
| 1.3 HITL / 内容版本化 | 确定性敏感问题反问、`content_versions` 发布/回滚、`/version` | HITL 评测、内容版本套件、`/version` 冒烟 |
| 1.3 后端分层 / 可观测 | `agent / api / core / db / domain` 分层、Langfuse v4 trace、结构化 MCP 日志 | 27 套回归、Langfuse 契约测试、生产页面冒烟 |
| 共享数据层 | `deploy/compose/docker-compose.shared.yml`、共享角色与数据库初始化、回滚文档 | `db_p1` 上的 `/ready` 与迁移回归 |
| 1.3.0 文档与回归复核 | 架构、演进、审计三份文档对齐当前实现；面试页补齐数据流/Agent/工具/MCP 全量清单 | 2026-12-01：本地隔离测试栈 27/27，31.2s；GitHub Actions `4468229` success |

工程约定：功能分支开发、`--no-ff` 合并、密钥零入库、`.env` 与代码分离、测试先行。

## 二、关键设计问题复盘

这些问题的答案已经落在代码和文档里，后续修改相关模块时可直接对照。

### A. 认证与授权

1. **JWT 与 Session 的边界**：无状态 token 适合水平扩展，但登出需要额外机制；本项目用 Redis denylist 保存已吊销 token 的短期指纹。v1 的 `legacy` 回退只存在于隔离测试夹具，生产默认 `V1_AUTH_MODE=jwt`。
2. **口令哈希**：PBKDF2-HMAC-SHA256 + 每用户随机 salt；生产环境应评估 Argon2id 和迭代成本。
3. **水平越权与垂直越权**：当前实现覆盖租户隔离（水平），尚未实现角色权限（垂直）；管理端通过独立 `ADMIN_TOKEN` 限制。
4. **token 内容**：只放身份、租户和有效期等必要字段，不放手机号、健康数据或密钥；JWT 是编码不是加密。

### B. 多租户数据隔离

5. **隔离策略**：独立数据库、独立 schema、共享表 + `tenant_id` 三种方案在成本与隔离强度上依次取舍；当前规模选择共享表 + RLS。
6. **身份来源**：`user_id` 只从 JWT 派生，忽略客户端传入值，避免 IDOR 和批量赋值。
7. **缓存隔离**：Redis key 带租户前缀；用户维度的画像、快照和配额 key 不共享。

### C. 网关与安全

8. **限流算法**：应用层使用滑动窗口（本地 deque + Redis ZSET）；Nginx 只做静态、同源代理和请求体限制，不再承担限流。认证、普通 API 和 LLM 路由使用不同配额。
9. **CORS**：`allow_origins=["*"]` 与 `allow_credentials=True` 不能同时使用；生产环境只允许明确的来源。
10. **安全响应头**：HSTS、CSP、`X-Frame-Options`、`X-Content-Type-Options` 分别覆盖传输、脚本来源、嵌入和嗅探风险。

### D. LLM / Agent 工程

11. **推理成本**：关闭思维链、降低 reasoning effort 可以显著降低首字延迟和 token 消耗；代价是复杂推理质量下降，应按场景配置。
12. **MCP 的定位**：把业务能力暴露为工具、资源和提示词，使外部 Agent 复用同一服务层；工具描述本身也是需要维护的接口契约。
13. **模型失败处理**：当前对空回复、超时和 429 有兜底提示与短期重试；生产环境仍需补熔断、重试队列和更细的租户配额。

### E. 部署与扩展性

14. **从单机到多副本**：先把会话、缓存、文件和身份状态外移，再考虑副本数；无状态服务是水平扩展的前提。
15. **Docker volume**：命名卷用于持久化数据库和运行数据；容器可写层不适合保存需要跨重启的状态。
16. **健康检查**：`/health` 表示进程可用，`/ready` 表示依赖和权限就绪；负载均衡和编排系统应分别使用。

### F. 测试

17. **端到端测试**：使用 TestClient / 隔离测试栈覆盖跨请求的鉴权、配额和隔离场景，比手工 curl 更可重复。
18. **中间件断言**：限流、安全头、审计日志都应有独立测试，避免“配置写了但没生效”。

## 三、当前实现的已知局限

1. **v1 已统一 Bearer 身份**：账号级 v1 路由与 v2 共用 `backend/core/identity.py`；客户端 `user_id` 不参与授权，路径 ID 不一致返回 403。匿名演示走 `scope=demo` 的短期 JWT，只能访问 `default` 租户。`V1_AUTH_MODE=legacy` 仅保留给旧测试夹具，生产默认 `jwt`。
2. **LLM 治理仍是基础版**：已有 90s 超时、429/空回复短期重试、每租户默认 300 次/天的调用配额；报告任务另有 2 并发 + 32 队列。聊天没有全局并发闸门，也没有完整熔断和异步重试队列。
3. **日志仍是单机文件**：10MB × 3 轮转 + `docker logs` 足够单机排障；多副本需要 Loki / CLS 等集中采集。
4. **CI 已真实跑过，但容量仍以本地为主**：2026-12-01 本地隔离测试栈 27/27 通过，31.2s；GitHub Actions `4468229`（`refactor/backend-layout`）运行成功，`test` job 约 1.4 分钟。CI 只覆盖默认非 LLM 套件；真实 LLM 与云上容量仍需单独验证。
5. **容量数字来自单机压测**：本机 PG / Redis 的结果不代表云上多副本吞吐，容量规划应重新测。
6. **演示账号是脚本预置**：不在迁移里；换环境部署需要重跑 `scripts/fixtures/demo_users.json` 对应的种子流程。
7. **聊天不是自主 Agent**：没有 planner、多步工具编排、自我反思或子 Agent；报告任务状态保留在进程内，服务重启会丢未完成任务，6h 结果缓存只能减少重复生成。
8. **配额不是严格全局计数**：进程锁 + L1/Redis 缓存的读-改-写方案，在多副本下会有少量漂移；当前定位是防滥用上限，不是计费口径。
9. **测试入口未覆盖全部单测文件**：`test_report_coordinator.py` / `test_report_retry.py` 有直接运行入口，`test_web_search.py` 仍是 pytest 风格、需要包装；三者均未挂入 `run_tests.py`，当前 27 套不包含这些文件；下一轮并入后应重新记录套数与耗时。

已经实现、不应再列为缺口的能力：

- 令牌吊销：Redis denylist，登出后 token 失效。
- 分布式限流：Redis 计数，多副本共享阈值。
- 审计持久化：`tenant_audit` 表，带 `request_id`，可回溯到请求日志。
- 共享数据层：P1 可以接入同机的 `shared-postgres` / `shared-redis`，原自带数据层保留可回滚。
- MCP 工具面：28 个工具、7 个资源（1 个静态 + 6 个 URI 模板）、4 个 Prompt；stdio 入口按租户签发 300s `scope=mcp` JWT 后回调 HTTP API。
- HITL、内容版本化、Langfuse v4 trace 均已有独立回归套件。

## 四、后续优先级

1. **LLM 治理**：补熔断、异步重试队列和按租户调用/成本预算；把报告任务状态外置到 PG/Redis，支持重启恢复。
2. **日志集中化**：把 `request_id` 串起 HTTP → MCP → LLM 三段，接入 Loki 或云日志。
3. **检索增强**：把健康指南、产品说明和常见问题做成可检索知识库，提升回答稳定性。
4. **CI/CD**：先把 3 个未挂载单测并入默认入口，再在 GitHub Actions 跑测试、构建镜像并推送镜像仓库，形成发布闭环。
5. **容量与安全回归**：在目标部署环境复测吞吐、内存、限流和 RLS。

相关文档：

- [架构说明](../engineering/ARCHITECTURE.md)
- [数据库与缓存](../engineering/DATABASE_AND_CACHE.md)
- [1.2 审计 + 1.3 复核](../qa/AUDIT_AND_FIXES.md)
- [1.3.0 发布记录](../releases/v1.3.md)
- [路线图](../engineering/ROADMAP.md)
- [共享数据层切换](../engineering/SHARED_DB_CUTOVER.md)
