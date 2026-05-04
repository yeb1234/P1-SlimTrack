# SlimTrack 1.1

SlimTrack 是一个健康管理 Web 应用，覆盖体重追踪、饮食记录、运动建议、用户健康数据结构化和报告生成。

## 核心能力

- 档案、体重、BMI、TDEE、热量目标和预测曲线联动。
- 支持聊天更新体重，并正确处理中文单位：`2 斤 = 1 kg`。
- 增加意图判断，避免“掉了两斤肉”这类体重变化被误判成饮食记录。
- 增加人体体重常识校验，阻拦明显不合理的体重输入。
- 初始设置支持默认推荐值、目标体重预测、返回/取消、重置二次确认和完整清空。
- 支持普通报告和增强版专属报告，专属报告缓存窗口为 1 分钟。
- 记录不足 7 天时阻止生成报告，并提示继续记录。
- 综合健康评分参考趋势、BMI、饮水、蛋白、波动和停滞风险。
- 饮食、产品和运动建议会结合用户偏好、注意事项和中国消费者习惯。
- 后端提供用户档案、身体状态、习惯偏好和健康事件结构化接口。

## 本地运行

安装依赖：

```powershell
pip install -r backend/requirements.txt
```

创建环境变量文件：

```powershell
Copy-Item backend/.env.example backend/.env
```

如需启用模型调用，在 `backend/.env` 中填写 `LLM_API_KEY`。

启动后端：

```powershell
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

从根目录启动前端静态服务：

```powershell
python -m http.server 8765
```

打开：

```text
http://127.0.0.1:8765/SlimTrack.html
```

## Docker

运行：

```powershell
docker compose up --build
```

可选模型变量可以从终端环境或 Docker Compose 使用的本地 `.env` 文件提供：

```text
LLM_API_KEY=your_key_here
LLM_BASE_URL=https://token.sensenova.cn/v1
LLM_MODEL=sensenova-6.7-flash-lite
```

后端健康检查：

```text
http://127.0.0.1:8000/health
```

容器负责运行 FastAPI 后端，并直接托管前端：

```text
http://127.0.0.1:8000/SlimTrack.html
```

## 结构化接口

```text
GET  /api/v1/users/{user_id}/snapshot
GET  /api/v1/users/{user_id}/profile
PUT  /api/v1/users/profile
GET  /api/v1/users/{user_id}/body-state
PUT  /api/v1/users/body-state
GET  /api/v1/users/{user_id}/habits
PUT  /api/v1/users/habits
POST /api/v1/users/events
POST /api/v1/users/events/batch
GET  /api/v1/users/{user_id}/events
```

## 发布说明

- [1.1 发布记录](release_1_1.md)
- [后续优化方向](improvements.md)
- [编码事故记录](encoding_incident.md)

运行数据、营养日志、事件文件、本地环境变量和聊天日志不会进入 git。

健康、饮食、运动和产品建议仅用于健康管理参考，不能替代医生、营养师或其他专业人士建议。
