# 敏感问题 HITL 反问

聊天链路在调用 LLM 之前先过一个确定性的 HITL（human-in-the-loop）闸门：敏感健康问题不在第一轮直接给建议，而是先问一组最小必要信息，等用户回答后再让模型继续。这样就不依赖模型“记得”提示词里的安全规则。

## 当前框架

`backend/agent/chat.py` 用的是 **LangChain**：`langchain_openai.ChatOpenAI` + `langchain_core.messages`。项目里没有 LangGraph 的图/状态机编排，也没有 LangGraph 依赖。HITL 是应用层的一个轻量状态机，不需要为了这个功能迁移到 LangGraph。

## 流程

```text
用户消息
  │
  ├─ 命中急症/自伤 ──> 直接给安全回复（不调模型，不等待）
  │
  ├─ 首次命中敏感类别 ──> 返回固定反问 + 写入 pending（Redis/L1，30 分钟）
  │
  ├─ 已有 pending，用户回复 ──> 合并原问题 + 补充，带 HITL 指令调用模型
  │
  └─ 普通消息 ──> 原链路
```

敏感类别和反问文案在 `content/copy/hitl.zh-CN.json`，反问后的模型指令在 `content/prompts/hitl.followup.md`。两者都走现有的 `content_versions` 版本管理，可在不改代码的情况下发布/回滚。

当前覆盖：

- 急症信号：胸痛、胸闷、呼吸困难、晕厥、意识改变、大出血等（直接安全回复）
- 自伤风险：直接安全回复，不建议继续减脂
- 用药：司美格鲁肽/GLP-1、胰岛素、降压药、抗凝药、剂量、停药等
- 孕哺、进食行为、极端节食、慢病、一般症状、未成年人减重

普通饮食/体重/运动记录不会触发，避免把日常聊天都变成问卷。

## 接口字段

v1 `POST /chat` 和 v2 `POST /api/v2/chat` 的响应都新增：

```json
{
  "awaiting_reply": true,
  "hitl_category": "medication"
}
```

- `awaiting_reply=true`：这一轮是反问，等用户下一条消息。
- `hitl_category`：命中的类别，便于前端提示和日志排查。
- 用户回复“取消/算了/换个问题”会清掉 pending，回到普通聊天。
- pending 默认 30 分钟过期，可用 `HITL_PENDING_TTL_SECONDS` 调整。

## 状态存储

pending 存在现有的缓存抽象里（key：`slimtrack:hitl:<user_id>`），L1 + Redis L2。这样多 worker 共享同一份待确认状态；重启丢状态只会让用户被再问一次，不会把敏感问题直接放过去。

## 验证

```bash
# 测试栈
docker compose --project-directory . -f deploy/compose/docker-compose.test.yml exec test-app python backend/tests/agent/test_hitl.py

# 全量非 LLM
docker compose --project-directory . -f deploy/compose/docker-compose.test.yml exec test-app python run_tests.py
```
