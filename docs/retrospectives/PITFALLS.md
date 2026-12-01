# SlimTrack 坑点集合

> 分类：坑点与复盘。这里只放**已经踩过、能说清根因**的坑；功能说明看 [README](../README.md)，单次测试数字看 [AUDIT_AND_FIXES](../qa/AUDIT_AND_FIXES.md) 和 [发布记录](../releases/)。
> 一条坑至少要有：现象、根因、修法、防回归、证据链接。只写“注意一下”不算条目。

## 快速索引

| ID | 坑 | 一句话结论 |
|---|---|---|
| [P-01](#p-01-并发写-json-文件丢数据) | 并发写 JSON 文件丢数据 | 文件不是数据库，读-改-写必须换成事务或行级写入 |
| [P-02](#p-02-画像读-改-写覆盖并发字段) | 画像读-改-写覆盖并发字段 | 不要回传整个对象，只提交变更字段 |
| [P-03](#p-03-rls-被-superuser-和-owner-绕过) | RLS 被 superuser / owner 绕过 | 应用角色必须非超管、无 BYPASSRLS，表要 FORCE RLS |
| [P-04](#p-04-llm-返回-200-但内容为空) | LLM 返回 200 但内容为空 | 200 不等于成功；空回复要有大预算重试和显式失败 |
| [P-05](#p-05-用正则猜路径-id-导致指标高基数) | 用正则猜路径 ID | 用框架路由模板，不要解析原始 URL |
| [P-06](#p-06-对话历史读-改-写丢消息) | 对话历史读-改-写丢消息 | 追加型数据用行表，不要反复重写整个 JSONB |
| [P-07](#p-07-前端缓存不分账号) | 前端缓存不分账号 | 缓存 key 必须带 `user_id`，登录/登出要清 |
| [P-08](#p-08-中文-html-整文件重写导致编码损坏) | 中文 HTML 整文件重写 | 只做小范围 patch，改完跑脚本语法校验 |
| [P-09](#p-09-v1v2-身份双源) | v1/v2 身份双源 | 身份只从 token 派生，客户端 `user_id` 不参与授权 |
| [P-10](#p-10-测试栈启动竞态) | 测试栈启动竞态 | `up -d --build` 后先等 `/ready`，再跑测试 |
| [P-11](#p-11-文档数字与行号漂移) | 文档数字与行号漂移 | 引用函数/路径，不绑行号；数字带日期 |

## P-01 并发写 JSON 文件丢数据

- **现象**：12 个并发写营养日志，只存下 5 条，另有 4 个请求直接失败；JSON 被写坏后读取也解析失败。
- **根因**：`read → append → write 整个文件`，没有锁、没有原子替换；并发写者互相覆盖。
- **修法**：迁到 PostgreSQL 的 `nutrition_logs` / `sleep_logs`，按 `(user_id, log_date)` 建唯一约束，写入走事务和 upsert。
- **防回归**：所有追加/更新路径都要有并发测试；12 并发必须 12/12 落库，不能只测单请求。
- **证据**：[AUDIT_AND_FIXES](../qa/AUDIT_AND_FIXES.md) 的 P0-1。

## P-02 画像读-改-写覆盖并发字段

- **现象**：8 个并发请求各改一个画像字段，最终只保住 1 个字段。
- **根因**：`get_profile() → 改 → save_profile(整个对象)`，每个写者都把自己那份陈旧快照写回去，后写覆盖先写。
- **修法**：`save_profile` 只提交变更字段；Postgres 用 `data = data || patch` 一条语句原子合并；`update_basic_metrics` / `update_profile_section` 不再回传完整对象。
- **防回归**：并发改不同字段，8 个字段必须全部保留；禁止在业务层做“读全量-改-写全量”。
- **证据**：[AUDIT_AND_FIXES](../qa/AUDIT_AND_FIXES.md) 的 P0-2。

## P-03 RLS 被 superuser 和 owner 绕过

- **现象**：以为加了 `tenant_id` 和 policy 就隔离了，但用错连接角色时能看到全部租户数据。
- **根因**：PostgreSQL 的 superuser、带 `BYPASSRLS` 的角色、以及未 `FORCE` 的表 owner 都会绕过 RLS；只在应用层拼 `WHERE tenant_id` 不够。
- **修法**：业务表 `ENABLE` + `FORCE ROW LEVEL SECURITY`；应用连接用 `NOSUPERUSER NOBYPASSRLS` 的最小权限角色；DDL 用 owner 连接；`/ready` 直接报告 `rls_enforced`。
- **防回归**：每次部署检查 `/ready` 的 `rls_enforced`；测试里用真实应用角色查别的租户，必须查不到。
- **证据**：[DATABASE_AND_CACHE](../engineering/DATABASE_AND_CACHE.md)、[MULTI_TENANT](../engineering/MULTI_TENANT.md)。

## P-04 LLM 返回 200 但内容为空

- **现象**：点“运动建议”必现 503，日志是 `LLM returned empty response`，但上游 HTTP 是 200。
- **根因**：提示词没有“详细/具体/分析/报告”等关键词，走了 300 token 的短回复预算；推理模型在 300 token 内产出空内容。
- **修法**：`agent.chat(detailed=True)` 显式指定大预算；空回复时换大预算重试一次，仍为空则返回可读失败，不伪装成成功。
- **防回归**：LLM 调用要区分“HTTP 成功”“内容为空”“业务失败”；空回复必须有专门测试。
- **证据**：[AUDIT_AND_FIXES](../qa/AUDIT_AND_FIXES.md) 的 P1-3、P1-8。

## P-05 用正则猜路径 ID 导致指标高基数

- **现象**：`/metrics` 把 `/profile/<id>` 导出成 `{user_id}`，前缀丢了；中文食物名进了 label，每删一个食物多一条时间序列。
- **根因**：从原始 URL 正则猜路径参数，既容易丢前缀，也容易把用户输入带进指标 label。
- **修法**：用框架已经算好的 `scope["route"].path`；子资源用固定白名单，未匹配统一折叠为 `<unmatched>`。
- **防回归**：指标 label 不允许出现用户 ID、食物名等无界值；新增路由时补一条 metrics 断言。
- **证据**：[AUDIT_AND_FIXES](../qa/AUDIT_AND_FIXES.md) 第二轮审计第 1、2 条。

## P-06 对话历史读-改-写丢消息

- **现象**：20 并发写对话历史，只留下 4 条，丢了 80%。
- **根因**：对话历史塞在一个 JSONB 字段里，每轮读出来、追加、再整体写回；并发时互相覆盖。
- **修法**：独立 `conversation_messages` 表，append 是一条 INSERT，裁剪是一条 DELETE；读取按 id 倒序取最近 20 条。
- **防回归**：判断“要不要单独建表”看更新模式：只追加、不局部修改的数据是事件流，应该建行表；会被反复改几个字段的才适合 JSONB。
- **证据**：[AUDIT_AND_FIXES](../qa/AUDIT_AND_FIXES.md) 第二轮审计第 8 条、[DATABASE_AND_CACHE](../engineering/DATABASE_AND_CACHE.md)。

## P-07 前端缓存不分账号

- **现象**：登录后仍看到上一个账号的数据；reload 进初始设置还会把本地缓存覆盖回后端档案。
- **根因**：前端 localStorage 用全局 key，没有带 `user_id`；登录/登出没有清理或迁移。
- **修法**：key 改成 `slimtrack.v2.data.<user_id>`，旧 key 做一次性迁移；登录、登出、切换账号都走同一套清理逻辑。
- **防回归**：至少测“A 登录写数据 → 退出 → B 登录”不串号；不要把用户数据放在无租户前缀的全局 key。
- **证据**：[AUDIT_AND_FIXES](../qa/AUDIT_AND_FIXES.md) 第二轮审计第 4 条。

## P-08 中文 HTML 整文件重写导致编码损坏

- **现象**：清理异常中文后缀文件名后，`SlimTrack.html` 内中文、正则和模板字符串被污染，前端脚本直接语法错误。
- **根因**：用 `Get-Content | Set-Content` 整文件重写一个包含大量中文、内联脚本和历史编码痕迹的 HTML；工具猜测编码，破坏转义。
- **修法**：文件名和内容分开改；内容只用小范围 patch；改前备份；改后用 Node `vm.Script` 逐段校验内联脚本。
- **防回归**：禁止对主 HTML 做整文件文本替换；任何批量操作后必须做脚本解析校验。
- **证据**：[ENCODING_INCIDENT](ENCODING_INCIDENT.md)。

## P-09 v1/v2 身份双源

- **现象**：v1 曾按请求里的 `user_id` 识别租户，v2 走 Bearer；同一用户在两套接口可能看到不同身份，存在 IDOR 风险。
- **根因**：两套路由各自解析身份，客户端参数参与授权；v1 的“演示方便”被带进了账号接口。
- **修法**：v1 账号路由和 v2 共用 `backend/core/identity.py`，身份只从 token 派生；路径 ID 与 token 不一致返回 403；匿名演示换 `scope=demo` 的短期 JWT，只能落 `default` 租户。`V1_AUTH_MODE=legacy` 只留给旧测试夹具，生产默认 `jwt`。
- **防回归**：新增账号路由必须走同一个 identity 依赖；测试覆盖“无 token 401 / 错租户 403 / demo token 不能调 v2 账号面”。
- **证据**：[ENGINEERING_NOTES](ENGINEERING_NOTES.md)、[MULTI_TENANT](../engineering/MULTI_TENANT.md)。

## P-10 测试栈启动竞态

- **现象**：`docker compose up -d --build` 后立刻 `exec python run_tests.py`，guardrail 报“后端未监听 http://127.0.0.1:8001”；但容器日志显示 uvicorn 稍后才启动。
- **根因**：测试容器启动完成不等于应用就绪；`exec` 抢在 uvicorn 监听之前执行。
- **修法**：先等 `/ready` 或健康检查通过，再跑测试；本次等待 5 秒后 27/27 通过，30.5 秒。
- **防回归**：测试入口不要用固定 sleep 硬编码，优先轮询 `/ready`；CI 里也要保留就绪门禁。
- **证据**：[PROJECT_STATUS](../../PROJECT_STATUS.md) 的最近验证。

## P-11 文档数字与行号漂移

- **现象**：面试页和文档里出现“17 套测试 / 18 个工具 / 6 张表 / `chat.py:240` / `app.js:3049`”，重构后全部对不上；`mcp-tools.md` 还出现过 `weigtt`、`tealtty` 这类编码损坏词。
- **根因**：文档把一次性快照写成当前事实，代码引用绑死行号；旧页面没有归档标记，读者无法判断时效。
- **修法**：当前文档只写现行行为；测试数字带日期；代码引用改成函数名 + 路径，不绑行号；旧页面加“旧版归档”横幅；损坏词按真实工具名修复。
- **防回归**：每次发版前跑路径/关键词扫描；新增文档必须进 [文档地图](../README.md)；历史记录保留原文并加口径说明。
- **证据**：[AUDIT_AND_FIXES](../qa/AUDIT_AND_FIXES.md)、[mcp-tools](../engineering/mcp-tools.md)、[PROJECT_STATUS](../../PROJECT_STATUS.md)。

## 新增条目模板

```markdown
## P-XX 标题

- **现象**：可观察到的错误/损失，最好带数字。
- **根因**：代码或流程层面的原因，不写“粗心”。
- **修法**：改了什么，为什么能解决。
- **防回归**：以后用什么测试/检查挡住。
- **证据**：链接到审计、发布记录或事故文档。
```
