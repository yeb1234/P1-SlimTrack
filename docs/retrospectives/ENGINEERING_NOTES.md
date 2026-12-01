# SlimTrack 工程演进与设计复盘

本文记录 SlimTrack 从 1.1 到 1.3 的工程化过程，以及当前实现中仍然存在的边界和后续改进方向。

## 一、已完成的工程改进

| 分支 / 主题 | 改进内容 | 验证方式 |
|---|---|---|
| `feature/llm-thinking-control` | 切换 OpenAI 兼容 LLM API；关闭推理模型思维链、降低推理强度；密钥走 `.env` | 实际调用确认 `reasoning_tokens=0` |
| `feature/multi-tenant-auth` | JWT 鉴权、PBKDF2 口令哈希、v2 全程鉴权；`user_id` 从 token 派生 | 多租户隔离测试 |
| `feature/gateway-security` | 双层限流、安全响应头、审计日志、CORS 白名单、Nginx 网关 | 安全中间件测试 |
| `feature/postgres-backend` | PostgreSQL 存储、JSONB、RLS、迁移与文件后端切换 | PG / RLS 回归 |
| `feature/redis-cache` | L1 + Redis L2、singleflight、分布式限流、JWT 吊销 | 缓存与 Redis 三角色测试 |
| 1.3 HITL / 内容版本化 | 确定性敏感问题反问、`content_versions` 发布/回滚、`/version` | HITL 评测、内容版本套件、`/version` 冒烟 |
| 1.3 后端分层 / 可观测 | `agent / api / core / db / domain` 分层、Langfuse v4 trace、结构化 MCP 日志 | 27 套回归、Langfuse 契约测试、生产页面冒烟 |
| 共享数据层 | `deploy/compose/docker-compose.shared.yml`、共享角色与数据库初始化、回滚文档 | `db_p1` 上的 `/ready` 与迁移回归 |

工程约定：功能分支开发、`--no-ff` 合并、密钥零入库、`.env` 与代码分离、测试先行。

## 二、关键设计问题复盘

这些问题的答案已经落在代码和文档里，后续修改相关模块时可直接对照。

### A. 认证与授权

1. **JWT 与 Session 的边界**：无状态 token 适合水平扩展，但登出需要额外机制；本项目用 Redis denylist 保存已吊销 token 的短期指纹。
2. **口令哈希**：PBKDF2-HMAC-SHA256 + 每用户随机 salt；生产环境应评估 Argon2id 和迭代成本。
3. **水平越权与垂直越权**：当前实现覆盖租户隔离（水平），尚未实现角色权限（垂直）；管理端通过独立 `ADMIN_TOKEN` 限制。
4. **token 内容**：只放身份、租户和有效期等必要字段，不放手机号、健康数据或密钥；JWT 是编码不是加密。

### B. 多租户数据隔离

5. **隔离策略**：独立数据库、独立 schema、共享表 + `tenant_id` 三种方案在成本与隔离强度上依次取舍；当前规模选择共享表 + RLS。
6. **身份来源**：`user_id` 只从 JWT 派生，忽略客户端传入值，避免 IDOR 和批量赋值。
7. **缓存隔离**：Redis key 带租户前缀；用户维度的画像、快照和配额 key 不共享。

### C. 网关与安全

8. **限流算法**：应用层使用滑动窗口，Nginx 使用漏桶；认证、普通 API 和 LLM 路由使用不同配额。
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
2. **LLM 治理仍是基础版**：已有超时、短期重试、并发闸门和 token 预算，但没有完整熔断和异步重试队列。
3. **日志仍是单机文件**：10MB × 3 轮转 + `docker logs` 足够单机排障；多副本需要 Loki / CLS 等集中采集。
4. **CI 仍需真实 runner 持续验证**：工作流已配置，并在 2026-12-01 对齐了 8001 API、MCP 内部地址和管理端令牌；GitHub Actions 已在 `9600fc9` 实跑 27/27 通过，覆盖干净 checkout 无 `interview/` 的 404 分支。MCP 内部调用现在按租户签发 300s `scope=mcp` JWT，不再依赖 legacy 夹具。后续每次发布仍应以 GitHub Actions 结果作为门禁复核。
5. **容量数字来自单机压测**：本机 PG / Redis 的结果不代表云上多副本吞吐，容量规划应重新测。
6. **演示账号是脚本预置**：不在迁移里；换环境部署需要重跑 `scripts/fixtures/demo_users.json` 对应的种子流程。

已经实现、不应再列为缺口的能力：

- 令牌吊销：Redis denylist，登出后 token 失效。
- 分布式限流：Redis 计数，多副本共享阈值。
- 审计持久化：`tenant_audit` 表，带 `request_id`，可回溯到请求日志。
- 共享数据层：P1 可以接入同机的 `shared-postgres` / `shared-redis`，原自带数据层保留可回滚。

## 四、后续优先级

1. **LLM 治理**：补熔断、异步重试队列和更细的按租户预算。
2. **日志集中化**：把 `request_id` 串起 HTTP → MCP → LLM 三段，接入 Loki 或云日志。
3. **检索增强**：把健康指南、产品说明和常见问题做成可检索知识库，提升回答稳定性。
4. **CI/CD**：在 GitHub Actions 跑测试、构建镜像并推送镜像仓库，形成发布闭环。
5. **容量与安全回归**：在目标部署环境复测吞吐、内存、限流和 RLS。

相关文档：

- [架构说明](../engineering/ARCHITECTURE.md)
- [数据库与缓存](../engineering/DATABASE_AND_CACHE.md)
- [路线图](../engineering/ROADMAP.md)
- [共享数据层切换](../engineering/SHARED_DB_CUTOVER.md)
