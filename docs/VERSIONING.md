# 版本与发布规则

SlimTrack 的产品版本使用 **SemVer 2.0.0**：`MAJOR.MINOR.PATCH`。版本号回答的是“这一版对使用者和部署者意味着什么”，不是提交次数，也不是功能数量。

## 1. 三个数字怎么变

| 变化 | 版本位 | 适用场景 | 例子 |
|---|---|---|---|
| 不兼容 | `MAJOR` | 删除/重命名已有 API；改变鉴权或数据模型且需要手工迁移；部署契约不兼容；已有客户端必须改代码 | 下线 `/api/v1`、重做租户模型、更换数据库引擎 |
| 向后兼容的新能力 | `MINOR` | 新增用户可见功能、新接口、新 MCP 工具、新增迁移但旧数据可直接用 | HITL、内容版本化、报告模式、设备接入 |
| 兼容修复 | `PATCH` | Bug 修复、安全修补、性能优化、目录重构、文档/测试调整，不改变既有契约 | 修复注册空档案、修复 HITL 药名漏判、后端分层重组 |

判断顺序：

1. 现有调用方是否必须改代码或改部署？是 → `MAJOR`。
2. 是否新增了用户或集成方能感知的能力？是 → `MINOR`。
3. 以上都不是 → `PATCH`。

几个容易混淆的边界：

- **目录重构、拆文件、改内部导入**：`PATCH`，除非同时新增了对外能力。
- **新增一个 `/api/v2` 路由**：`MINOR`；把 `/api/v1` 删掉才是 `MAJOR`。
- **新增 Alembic 迁移**：只要旧数据可自动升级，就是 `MINOR`；需要人工改数据或不可逆，才是 `MAJOR`。
- **换模型或改提示词策略**：如果回答行为明显变化，按 `MINOR` 记录；只修错别字/安全兜底按 `PATCH`。
- **只改 README、截图、测试**：`PATCH`，也可以不单独发版，跟下一个版本一起走。

## 2. 当前版本安排

| 版本 | 状态 | 内容 |
|---|---|---|
| `1.0.0` | 历史 | 初始版本 |
| `1.1.0` | 历史 | 结构化数据接口、MCP、前端整理 |
| `1.2.0` | 历史 | 多租户、PostgreSQL、Redis、网关与安全 |
| `1.3.0` | 当前 | HITL、内容版本化、后端分层、测试/eval 重组、`/version` |
| `1.4.0` | 计划 | 下一个向后兼容的功能集 |
| `2.0.0` | 未来 | 出现必须破坏兼容的变更时 |

`1.2` 之后新增的 HITL、内容版本化和后端分层，按规则应合并为 `1.3.0`，不能继续挂在 `1.2` 下。内部重构本身不单独占一个版本号，跟随最近一次功能版本发布。

## 3. 版本号放在哪里

唯一来源是 `backend/version.py`：

```python
__version__ = "1.3.0"
```

它同时用于：

- `FastAPI(version=...)`，进入 OpenAPI；
- `GET /version`，部署冒烟时直接核对；
- release 脚本和镜像 tag 的输入。

不要在 README、Docker Compose、前端页面里再手写一份版本号。文档可以写“当前版本”，但发布时以 `backend/version.py` 为准。

## 4. API、数据库、内容的版本各自独立

| 维度 | 位置 | 规则 |
|---|---|---|
| 产品版本 | `backend/version.py` | `1.3.0`，本文规则 |
| HTTP API | `/api/v1`、`/api/v2` | 路径版本；产品 `MAJOR` 不自动等于 API 大版本 |
| 数据库结构 | `backend/db/alembic/versions/` | `0001`、`0002`、`0003` 递增，不跟产品版本绑定 |
| 提示词/话术 | `content_versions` 表 | 每个 key 自己的整数版本，可发布/回滚 |
| 镜像 | Docker tag | 发布时打 `1.3.0` 和 `latest`，不要只留 `latest` |

## 5. 发布流程

1. 从 `main` 切 `release/x.y`，或在功能分支上准备发布。
2. 运行 `python scripts/bump_version.py minor`（或 `major` / `patch`），确认 `backend/version.py` 变更。
3. 在 `CHANGELOG.md` 增加对应版本条目；大版本另写 `docs/releases/vX.Y.md`。
4. 跑默认测试、需要时跑 `--llm`，再跑 `backend/eval/run_hitl_eval.py`。
5. 构建镜像并打版本 tag：

   ```bash
   docker build -t p1d-slimtrack-mcp:1.3.0 .
   docker tag p1d-slimtrack-mcp:1.3.0 p1d-slimtrack-mcp:latest
   ```

6. 部署后核对：

   ```bash
   curl -s http://127.0.0.1:12401/version
   curl -s http://127.0.0.1:12401/health
   curl -s http://127.0.0.1:12401/ready
   ```

7. 合并回 `main`，打 annotated tag：`git tag -a v1.3.0 -m "SlimTrack 1.3.0"`。
8. 线上问题从 tag 切 `hotfix/x.y.z`，只做最小修复，发 `PATCH`，再合并回 `main`。

## 6. 预发布与候选版本

需要灰度或演示前验证时，用 SemVer 预发布后缀：

```text
1.4.0-rc.1
1.4.0-rc.2
```

`rc` 不进入正式版本序列；验证通过后把 `backend/version.py` 改成 `1.4.0` 再打 tag。不要把 `-rc` 版本当成 `latest` 长期运行。

## 7. 版本检查清单

- [ ] `backend/version.py` 与 `CHANGELOG.md` 一致
- [ ] `/version` 返回新版本
- [ ] 默认测试通过；涉及 LLM/安全策略时补跑 `--llm` 和 HITL eval
- [ ] 数据库迁移可在旧数据上自动执行
- [ ] 镜像有版本 tag，不只推 `latest`
- [ ] 发布后 `/version`、`/health`、`/ready` 冒烟通过
