# 项目状态：唯一活跃版本

> **最新版本路径：`C:\FinalProjectYeb\P1FSlimTrack`**
> 所有新的开发、修复、测试、文档与发布都在这里进行；每次交付必须显式声明本路径。

| 项 | 值 |
|---|---|
| 项目 | SlimTrack / P1FSlimTrack |
| 产品版本 | `1.3.0`（工作树含 v1 JWT 统一 + MCP 内部 JWT） |
| Git 分支 | `refactor/backend-layout` |
| 基线提交 | `d8f06db`（目录收紧完成）；后续 `b72f188`（ignore 规则） |
| 状态 | **ACTIVE**：唯一开发与交付目录 |
| 当前在办 | 文档按用途分目录：`docs/engineering/` / `docs/qa/` / `docs/releases/` / `docs/retrospectives/`；原 `docs/release/` 已并入 `docs/releases/2026-11-16/`；功能基线为 v1 JWT 统一 + MCP 内部 JWT |
| 演示页 | `demo/demo.html`（构建脚本 `demo/_src/build_demo.py`；服务入口 `/demo.html`） |
| 目录布局 | 源码在 `backend/`、`SlimTrack_files/`、`content/`；部署在 `deploy/`（含 `deploy/nginx/`）；本地材料在 `archive/`、`demo/`、`interview/`；根目录只留入口与配置 |
| 最近验证 | 2026-12-01：测试栈 27/27，30.5s；生产 `/demo.html`、`/demo/demo.html`、`/interview`、`/version`、`/ready` 均 200；`docs/` 路径与损坏词扫描通过；面试页重建后浏览器复核通过（0 pageerror）；文档地图覆盖全部 Markdown，分目录后相对链接与坑点锚点检查通过 |

## 版本与路径规则

- 产品版本号以 `backend/version.py` 为准，当前为 `1.3.0`。
- 本目录是唯一活跃版本；`C:\ProjectYeb\P1D` 已冻结为旧工作副本。
- 以后每次说明版本、交付文件或变更结果时，先写明：
  `最新版本路径：C:\FinalProjectYeb\P1FSlimTrack`
- 在该目录提交前，先确认 `.env`、`interview/`、`demo/` 等本地资产是否属于未跟踪文件，不要把本机密钥或演示产物误提交。
