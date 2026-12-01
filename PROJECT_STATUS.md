# 项目状态：唯一活跃版本

> **最新版本路径：`C:\FinalProjectYeb\P1FSlimTrack`**
> 所有新的开发、修复、测试、文档与发布都在这里进行；每次交付必须显式声明本路径。

| 项 | 值 |
|---|---|
| 项目 | SlimTrack / P1FSlimTrack |
| 产品版本 | `1.3.0`（工作树含 v1 JWT 统一 + MCP 内部 JWT） |
| Git 分支 | `refactor/backend-layout` |
| 基线提交 | `4468229`（1.3.0 当前提交，中文化常用链路注释）；前置 `26f5052`（文档目录拆分） |
| 状态 | **ACTIVE**：唯一开发与交付目录 |
| 当前在办 | 三份工程文档按 1.3.0 当前实现校准：配额改为每日调用次数、报告队列与聊天并发边界、MCP 28/7/4 清单、共享底座端口；`AUDIT_AND_FIXES` 保留 1.2 正文并追加 1.3 复核。复核发现 `test_report_coordinator.py` / `test_report_retry.py` / `test_web_search.py` 未挂入 `run_tests.py`，待并入默认入口（`test_web_search` 需先包装） |
| 演示页 | `demo/demo.html`（构建脚本 `demo/_src/build_demo.py`；服务入口 `/demo.html`） |
| 目录布局 | 源码在 `backend/`、`SlimTrack_files/`、`content/`；部署在 `deploy/`（含 `deploy/nginx/`）；本地材料在 `archive/`、`demo/`、`interview/`；根目录只留入口与配置 |
| 最近验证 | 2026-12-01：隔离测试栈默认回归 27/27，30.8s；`--llm` 27 套通过、3 套因上游 `quota exceeded` 失败（前端登录流程 / 话题边界 / 真实 LLM 全功能），待配额恢复后重跑；HITL 离线评估 12/12；测试栈 `/version`=`1.3.0`、`/ready` 显示 `rls_enforced=true`；GitHub Actions `4468229` `test` job success（约 1.4 分钟）；生产 `/demo.html`、`/demo/demo.html`、`/interview`、`/version`、`/ready` 均 200；面试页重建后浏览器复核通过（0 pageerror） |

## 版本与路径规则

- 产品版本号以 `backend/version.py` 为准，当前为 `1.3.0`。
- 本目录是唯一活跃版本；`C:\ProjectYeb\P1D` 已冻结为旧工作副本。
- 以后每次说明版本、交付文件或变更结果时，先写明：
  `最新版本路径：C:\FinalProjectYeb\P1FSlimTrack`
- 在该目录提交前，先确认 `.env`、`interview/`、`demo/` 等本地资产是否属于未跟踪文件，不要把本机密钥或演示产物误提交。
