# 项目状态：唯一活跃版本

> **最新版本路径：`C:\FinalProjectYeb\P1FSlimTrack`**
> 所有新的开发、修复、测试、文档与发布都在这里进行；每次交付必须显式声明本路径。

| 项 | 值 |
|---|---|
| 项目 | SlimTrack / P1FSlimTrack |
| 产品版本 | `1.3.0`（工作树含 v1 JWT 统一改动） |
| Git 分支 | `refactor/backend-layout` |
| 基线提交 | `6773b95` |
| 状态 | **ACTIVE**：唯一开发与交付目录 |
| 当前在办 | v1 账号级接口已统一 Bearer JWT；demo 租户改用 demo-scoped JWT；生产已按本目录重建 |
| 最近验证 | 2026-12-01：测试栈 27/27，通过 v1 匿名 401、跨租户 403、body/query 覆盖被忽略；生产 `/interview`、`/demo.html`、`/version`、`/ready` 均 200 |

## 版本与路径规则

- 产品版本号以 `backend/version.py` 为准，当前为 `1.3.0`。
- 本目录是唯一活跃版本；`C:\ProjectYeb\P1D` 已冻结为旧工作副本。
- 以后每次说明版本、交付文件或变更结果时，先写明：
  `最新版本路径：C:\FinalProjectYeb\P1FSlimTrack`
- 在该目录提交前，先确认 `.env`、`interview/` 等本地资产是否属于未跟踪文件，不要把本机密钥或演示产物误提交。
