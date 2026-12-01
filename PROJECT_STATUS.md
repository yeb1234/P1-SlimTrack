# 项目状态：唯一活跃版本

> **最新版本路径：`C:\FinalProjectYeb\P1FSlimTrack`**
> 所有新的开发、修复、测试、文档与发布都在这里进行；每次交付必须显式声明本路径。

| 项 | 值 |
|---|---|
| 项目 | SlimTrack / P1FSlimTrack |
| 产品版本 | `1.3.0`（工作树含 v1 JWT 统一 + MCP 内部 JWT） |
| Git 分支 | `refactor/backend-layout` |
| 基线提交 | `d3a0daa`（目录收紧第一轮）；当前工作树含 `nginx/` 并入 `deploy/nginx/` |
| 状态 | **ACTIVE**：唯一开发与交付目录 |
| 当前在办 | 根目录压缩：归档旧备份/设计产物、演示页集中到 `demo/`、Nginx 配置并入 `deploy/nginx/`；功能基线为 v1 JWT 统一 + MCP 内部 JWT |
| 演示页 | `demo/demo.html`（构建脚本 `demo/_src/build_demo.py`；服务入口 `/demo.html` 不变） |
| 目录布局 | 源码在 `backend/`、`SlimTrack_files/`、`content/`；部署在 `deploy/`（含 `deploy/nginx/`）；本地材料在 `archive/`、`demo/`、`interview/`；根目录只留入口与配置 |
| 最近验证 | 2026-12-01：测试栈 27/27；严格 JWT 下 MCP 读写工具全通过；GitHub Actions [46575218859](https://github.com/yeb1234/P1-SlimTrack/actions/runs/46575218859) 成功；生产 `/demo.html`、`/demo/demo.html`、`/interview/demo.html`、`/interview`、`/version`、`/ready` 均 200；目录收紧后 demo、面试页重建，主/测试/生产 compose 校验通过；Nginx 重挂后 `/`、`/demo.html`、`/interview`、`/version`、`/ready` 均 200 |

## 版本与路径规则

- 产品版本号以 `backend/version.py` 为准，当前为 `1.3.0`。
- 本目录是唯一活跃版本；`C:\ProjectYeb\P1D` 已冻结为旧工作副本。
- 以后每次说明版本、交付文件或变更结果时，先写明：
  `最新版本路径：C:\FinalProjectYeb\P1FSlimTrack`
- 在该目录提交前，先确认 `.env`、`interview/`、`demo/` 等本地资产是否属于未跟踪文件，不要把本机密钥或演示产物误提交。
