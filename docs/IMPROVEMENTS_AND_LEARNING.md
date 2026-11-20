# SlimTrack 改进记录 & 学习问题沉淀

本文记录本次从 P1(1.1) → P1D(1.2) 二次工程化的改进点，并提炼出适合深入学习的工程问题——这些问题既能指导自学，也是面试高频考点。

---

## 一、本次完成的改进（按 PR）

| PR 分支 | 改进内容 | 测试 |
|---|---|---|
| `feature/llm-thinking-control` | 切换 Intern LLM API；关闭推理模型思维链、低思考；key 走 .env | 实际调用验证 reasoning_tokens=0 |
| `feature/multi-tenant-auth` | JWT 鉴权 + PBKDF2 + SQLite 用户库；v2 全程鉴权 API；user_id 从 token 派生 | 4 项隔离测试全通过 |
| `feature/gateway-security` | 双层限流、安全响应头、审计日志、CORS 白名单、Nginx 网关、云部署方案文档（未来方案，尚未执行） | 3 项安全测试通过 |
| `feature/interview-showcase` | 可交互面试展示页（现场演示隔离 + 7 道 Q&A） | 容器内 API 端到端验证 |

工程规范：每个功能独立分支、`--no-ff` 合并保留 PR 图、密钥零入库、.env 分离、测试先行。

---

## 二、适合深入学习的问题（自学 + 面试双用）

### A. 认证与授权

1. **JWT vs Session：各自适用什么场景？无状态 token 如何做登出吊销？**
   - 深挖：refresh token 轮换、jti 黑名单、Redis 会话。
2. **PBKDF2 / bcrypt / argon2 的区别？为什么慢哈希能防拖库？迭代次数怎么定？**
   - 深挖：GPU/ASIC 破解成本、salt 长度、自适应哈希。
3. **水平越权 vs 垂直越权？RBAC 怎么设计？**
   - 深挖：本项目只做了租户隔离（水平），未做角色权限（垂直）——生产要补。
4. **token 里该放什么？为什么不放敏感信息？**
   - 深挖：JWT 只是 Base64 编码，非加密；sub/exp/iat 语义。

### B. 多租户数据隔离

5. **三种隔离策略对比：独立数据库 / schema 隔离 / 行级过滤（tenant_id）。**
   - 深挖：成本、隔离强度、运维复杂度权衡。
6. **为什么"从 token 派生身份"是关键？客户端传 user_id 有什么风险？**
   - 深挖：IDOR（不安全直接对象引用）、mass assignment。
7. **多租户下缓存如何隔离？Redis key 怎么设计防串号？**

### C. 网关与安全

8. **限流算法：固定窗口 / 滑动窗口 / 漏桶 / 令牌桶，各自优劣？**
   - 本项目应用层用滑动窗口（deque），Nginx 用漏桶（limit_req）。
9. **为什么 `allow_origins=["*"]` + `allow_credentials=True` 危险？**
   - 深挖：CORS 预检、凭证跨域的正确配置。
10. **HSTS / CSP / X-Frame-Options 各自防什么？TLS 终止放在 CLB 还是 Nginx？**

### D. LLM/Agent 工程

11. **推理模型的思维链为什么影響延遲和成本？如何控制？**
    - 本项目：`chat_template_kwargs.thinking=false` + `reasoning_effort=low`。
12. **MCP 是什么？为什么把应用能力暴露成工具？Function Calling vs MCP？**
    - 深挖：MCP 的 client/server 模型、工具描述的撰写。
13. **LLM 返回空/超时/限流时如何降级？重试与幂等怎么设计？**
    - 本项目目前只做了空回复跳过入库——生产要补重试队列。

### E. 部署与扩展性

14. **单机 SQLite + 文件，如何演进到多副本无状态服务？**
    - 状态外移：云数据库 / COS / Redis。
15. **Docker named volume 的作用？为什么不能直接写容器内路径？**
16. **健康检查（liveness/readiness）怎么设计？CLB 探活与 K8s 探针区别？**

### F. 测试

17. **为什么用 TestClient 做端到端测试而不是手动 curl？如何测"隔离"这种跨请求场景？**
18. **限流、安全头这类中间件怎么写断言测试？**

---

## 三、当前实现的已知局限（面试要主动讲）

诚实指出局限比假装完美更加分：

1. **v1 路由无鉴权**：为兼容原 demo 前端而保留，生产环境应废弃或同样加鉴权。
2. **LLM 降级仍是兜底而非治理**：上游 429/超时会返回提示语并标 `degraded`，没有重试队列、没有熔断器、没有按租户的配额隔离。演示前要预热；真实多租户场景需要补令牌桶 + 熔断。
3. **日志是单机的**：文件轮转（10MB×3）+ `docker logs` 够单机排障，没有集中聚合。多副本要外接 Loki/CLS，否则排障要逐台 grep。
4. **CI 没有在真实 runner 上跑过**：`.github/workflows/ci.yml` 写好了，但仓库没有 remote，目前只在本地容器里验证过同一套命令。
5. **容量数字来自单机压测**：1668 QPS 是单进程、本机 PG/Redis 的结果，不代表云上多副本的真实吞吐。
6. **演示账号是手工预置的**：`demo_a` / `demo_b` 靠脚本和 API 建，不在迁移里。换环境部署要重跑一次预置流程（见 docs/INTERVIEW_DEMO_SCRIPT.md）。

已实现、不要再当局限讲的三项（避免面试时自己贬自己）：

- 令牌吊销：Redis denylist，登出即失效，`/ready` 里能看到 `token_revocation: true`。
- 分布式限流：Redis 计数，多副本共享同一阈值。
- 审计持久化：`tenant_audit` 表，带 request_id 可回溯到请求日志。

---

## 四、下一步建议（按求职价值排序）

1. **LLM 治理**：超时重试（指数退避）+ 熔断 + 按租户的 token 配额，把"模型会胡说"之外的"模型会挂"也覆盖掉。
2. **日志集中化**：上云后接 Loki（Grafana 一套比 ELK 轻），把 `request_id` 串起 HTTP → MCP → LLM 三段。
3. **补 RAG 知识库**：把健康指南/产品说明做成检索增强，回答更稳（也是简历上 AI Agent 能力的加分项）。
4. **补 CI/CD**：加 remote 后在 GitHub Actions 跑测试 → 构建镜像 → 推 TCR，体现工程闭环。

---

**怎么用这份文档**：面试前挑 A/B/D 三组各 2 题，能脱稿讲清"问题 → 本项目怎么做 → 生产更好怎么做"三段式，就足够应对追问。
