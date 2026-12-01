# Health chat eval（历史）

这里是从 `docs/eval/` 迁入的 1.2 健康聊天评估资产，不是当前 1.3 的默认回归。

- `p1_health_chat_eval.py`：第一版评估脚本。
- `p1_health_chat_eval_isolated.py`：每道题独立租户的隔离版，25 个案例。
- `p1_health_chat_cases.json`：评测题与规则。
- `p1_build_summary.py` / `P1D-summary.json`：汇总指标与逐题结果。
- `p1_build_report.py` / `P1D健康聊天评估报告.html`：单文件报告。
- `p1_health_chat_results*.json`：原始结果与基线。

运行前先启动本地栈，默认请求 `http://127.0.0.1:12401`；可用 `P1D_BASE` 覆盖。脚本会注册临时 v2 租户并在结束后清理，报告不写入口令、JWT 或完整数据库 URL。

```bash
python backend/eval/health_chat/p1_health_chat_eval_isolated.py
python backend/eval/health_chat/p1_build_summary.py
python backend/eval/health_chat/p1_build_report.py
```

这套报告记录的是 1.2 时点的结论；当前 HITL 评测和探针在 `backend/eval/` 根目录。
