# 简历 / 自我介绍的项目描述

> 所有数字都来自本仓库可复现的测试，不是估算。
> 用法：简历放「一段话版 + 3 条亮点」；自我介绍用「30 秒口播版」；面试深聊用 STAR。

---

## 中文版

### 一句话（简历项目标题下）

> 面向个人的健康管理产品 + 可被 Agent 调用的 MCP 服务，重点解决多租户隔离、数据一致性与 AI 输出可靠性。

### 一段话版（简历正文，约 120 字）

> 独立设计并实现 SlimTrack——一个健康管理产品与 AI Agent 服务。后端 FastAPI + PostgreSQL + Redis，
> 采用存储抽象层支持后端切换，用 JWT 派生身份 + 数据库行级安全（RLS）实现多租户隔离，
> 两级缓存（进程内 + Redis）配合 singleflight 防止缓存击穿；通过 MCP 协议向 Claude/Codex 暴露
> 28 个业务化工具、6 个资源模板与 4 个提示模板。压测中发现并修复两处并发丢数据问题，
> 并发写入成功率从 5/12 提升到 12/12。

### 三条亮点（简历 bullet，每条一行）

- **多租户隔离**：身份只从 JWT 派生（不接收客户端传入的 user_id），并在数据库层启用 RLS 做第二道防线；
  排查出「超级用户绕过 RLS」问题，改用非超管最小权限角色 + `FORCE ROW LEVEL SECURITY` 真正生效。
- **数据一致性**：并发压测发现营养日志 12 并发只落库 5 条、画像 8 并发只保住 1 个字段；
  通过迁移到 PostgreSQL 与 JSONB 原子合并（`data || patch`）修复，复测 12/12、8/8 全部成功。
- **Agent 工程化**：把 18 个 CRUD 式 MCP 工具重构为 17 个「一工具答一业务问题」的工具（后续扩到 28 个），
  补上 outputSchema、工具注解（只读/幂等/开放世界）、幂等去重与结构化输出；
  另加 6 个资源模板与 4 个数据感知提示模板。

### 技术栈关键词（放简历技能栏）

`Python` `FastAPI` `PostgreSQL` `Redis` `Docker Compose` `JWT` `RLS` `MCP (Model Context Protocol)`
`LangChain` `Pydantic` `Nginx` `部署方案设计` `pytest`

### 30 秒口播版（自我介绍用）

> "我做了个健康管理产品，同时把它做成了一个能被 Claude 调用的 Agent 服务。
> 技术上我重点解决三个问题：数据会不会丢、用户会不会越权、模型会不会胡说。
> 比如并发压测时我发现 12 个并发写只存下 5 条，后来迁到 Postgres 并改成原子合并才解决。
> 我 35 岁转行，之前在英国读电信工程、在澳洲工作过，英语是工作语言。
> 我的优势不是算法，是能把 AI 能力做成客户敢上线的东西。"

---

## English version

### One-liner

> A personal health-tracking product that also ships as an MCP service for AI agents —
> focused on multi-tenant isolation, data integrity, and reliable LLM output.

### Paragraph (resume body)

> Designed and built SlimTrack, a health-tracking product and AI agent service, solo.
> Backend is FastAPI + PostgreSQL + Redis, with a storage abstraction layer that allows
> swapping persistence backends without touching business code. Tenant isolation is enforced
> twice: identity is derived only from a signed JWT (never from client-supplied `user_id`),
> and PostgreSQL Row-Level Security acts as a second line of defence. A two-tier cache
> (in-process + Redis) with singleflight prevents cache breakdown. The service exposes
> 17 business-oriented MCP tools, 6 resource templates and 4 prompts to Claude/Codex.
> Load testing surfaced two data-loss bugs under concurrency; write success went from
> 5/12 to 12/12 after moving logs to PostgreSQL and switching to atomic JSONB merges.

### Three bullets

- **Multi-tenant isolation**: identity derived from JWT only; PostgreSQL RLS as a second layer.
  Diagnosed that superusers and table owners bypass RLS by default — fixed with a dedicated
  least-privilege role plus `FORCE ROW LEVEL SECURITY`.
- **Data integrity**: concurrency probes showed 5/12 nutrition writes persisted and only 1 of 8
  concurrent profile field updates survived. Fixed by migrating to PostgreSQL and replacing
  read-modify-write with atomic `data || patch` merges; re-tested at 12/12 and 8/8.
- **Agent engineering**: refactored 18 CRUD-style MCP tools into 17 tools that each answer one
  business question (since grown to 28), adding output schemas, tool annotations (read-only / idempotent / open-world),
  idempotent writes, and structured output. Added 6 resource templates and 4 data-aware prompts.

### Keywords

`Python` `FastAPI` `PostgreSQL` `Redis` `Docker Compose` `JWT` `Row-Level Security` `MCP`
`LangChain` `Pydantic` `Nginx` `Deployment design` `pytest`

### 30-second spoken intro

> "I built a health-tracking product that also runs as an MCP service for AI agents.
> I focused on three failure modes: data getting lost, users seeing each other's data,
> and the model making things up. For example, load testing showed only 5 of 12 concurrent
> writes persisted — that took a move to PostgreSQL and atomic merges to fix.
> I'm 35 and switched into this from telecom engineering; I studied in Australia and worked there,
> so English is my working language. My strength isn't algorithms — it's making AI features
> something a customer can actually ship."

---

## 使用提醒

- **不要背数字**，只记住三个：`5/12 → 12/12`、`28 个工具`、`两道隔离`.
  数字说错比不说更糟，被追问细节时能打开文档对应即可。
- 简历里不要写"精通"、"熟练掌握"，写"独立设计并实现"、"排查出"、"重构为"。
- 如果岗位偏 FDE（客户交付），把「未来上云成本测算 ¥60–100/月起（尚未执行）」和「教客户怎么用 MCP」写进面试话术；
  如果岗位偏后端，把 RLS 和并发那两条放前面。
- 英文版投澳洲岗时，把 "solo" 保留——海外团队很看重 ownership。
