# Frontend-facing tests

这里放“前端会怎么调后端”的契约测试：直接走真实 HTTP，不启动浏览器，不依赖 `SlimTrack_files/` 的内部函数。

- `test_frontend_auth_flow.py`：模拟浏览器注册、登录、写档案、发消息、退出和 token 失效，验证 v1/v2 身份边界。
- 需要真实 LLM 的聊天步骤由 `run_tests.py --llm` 控制。
- 真正的浏览器/Playwright 交互测试如果后续补上，也放这个目录，不要混进 `api/`。

运行：

```bash
$env:SLIMTRACK_BASE_URL = "http://127.0.0.1:12491"
python backend/tests/frontend/test_frontend_auth_flow.py
python run_tests.py --llm --only 前端登录流程
```
