# Backend eval

`eval/` 放“质量评估”和“诊断探针”，不是单元测试：

- `run_hitl_eval.py`：对敏感问题路由做确定性评测，不调用 LLM。
- `cases/`：人工审核过的评测样例，可按版本迭代。
- `health_chat/`：P1D 健康聊天历史评估脚本、25 个案例、原始结果和 HTML 报告；从原 `docs/eval/` 迁入。
- `probes/`：需要真实服务/网络/LLM 的验收探针，失败不阻塞默认 CI。

和 `backend/tests/` 的区别：

| 目录 | 目的 | 是否进默认 CI |
|---|---|---|
| `backend/tests/` | 断言行为正确，失败即回归 | 是 |
| `backend/eval/` | 衡量质量、跑真实环境诊断 | 按需 |

运行：

```bash
python backend/eval/run_hitl_eval.py
python backend/eval/probes/probe_endpoints.py http://127.0.0.1:12401
```
