# SlimTrack 文档索引

## 面试与交付

| 文档 | 用途 |
|---|---|
| [面试演示脚本](INTERVIEW_DEMO_SCRIPT.md) | 3 分钟 / 10 分钟两版逐句讲稿、前置检查、翻车预案 |
| [简历与自我介绍描述](RESUME_PROJECT_BLURB.md) | 一句话 / 一段话 / 三条亮点 / 关键词，中英双版 |
| [全链路审计报告](AUDIT_AND_FIXES.md) | 12 个真实问题、证据、修复与前后对比 |

## 技术专题

| 文档 | 内容 |
|---|---|
| [MCP Server v2 设计](mcp-tools.md) | 业务问题→数据映射、28 工具 / 6 资源 / 4 Prompt、与旧版对比 |
| [设备接入接口](DEVICE_API.md) | 电子秤体脂/体重、手环睡眠/生命体征上传契约、幂等与认证边界 |
| [数据库与缓存改造](DB_AND_CACHE_LEARNING.md) | 选型决策、8 个真实踩坑、20 个面试深挖问题、已知局限 |
| [未来云版本方案（尚未执行）](DEPLOY_TENCENT_CLOUD.md) | 未来上云的拓扑、网络与成本设想；当前未对云端做任何变更 |

## 根目录文档

- [Project README（英文）](../README.md)
- [项目说明（中文）](../README_CN.md)
- [1.2 发布记录](../release_1_2.md)
- [后续改进方向](../improvements.md)
- [编码事故记录](../encoding_incident.md)

## 历史记录

- [聊天日志 2026-05-04](chat_log_2026-05-04.md)
- [MCP 配置与测试记录 2026-06-03](2026-06-03-mcp-codex-claude-setup.md)

## 当前状态

web 容器 `slimtrack-web`（nginx）发布前端静态页并同源转发；API 容器 `slimtrack-mcp`（容器内 8001）负责鉴权与业务；PostgreSQL / Redis 在容器内 data 内网（demo 宿主端口已发布，分别靠强口令与 `requirepass` 保护），监控探针 `slimtrack-monitor` 只读。v2 路由全程鉴权并启用数据库行级安全；MCP 服务以独立 stdio 进程对外暴露 28 个业务化工具。

端口与信任域口径见 [PORTS_AND_TRUST_DOMAIN.md](PORTS_AND_TRUST_DOMAIN.md)。

```bash
docker compose up -d --build                          # 起 web + API + PG + Redis + 探针
docker exec slimtrack-mcp python run_tests.py         # 23 套非 LLM 用例，约 27 秒
docker exec slimtrack-mcp python run_tests.py --llm   # 追加 3 套真实 LLM 用例
```

依赖装在应用镜像里。宿主机没有 venv 时直接 `python run_tests.py` 会因缺
`psycopg` / `redis` 在环境检查阶段退出，不是产品问题。
