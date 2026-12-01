# 设备接入接口

给电子秤、手环、体脂秤或厂商网关预留的上传契约。现阶段接口已经能写进现有数据链路，不是空壳：

| 设备 | 上传内容 | 落到哪里 |
|---|---|---|
| 电子秤 / 体脂秤 | 体重、体脂率、肌肉量、体水分、骨量、内脏脂肪、BMR | `weight_recorded` 事件；体重同时更新档案，体脂数据随事件保存 |
| 手环 | 入睡/起床、睡眠时长、质量、睡眠阶段、静息心率、HRV、SpO2 | `sleep_measured` 事件 + `sleep_logs`，仪表盘/报告直接可读 |
| 手环 | 心率、静息心率、HRV、SpO2、步数、活动热量、压力、体温 | `vitals_measured` 事件 |

所有接口都在 `/api/v2/devices` 下，FastAPI 启动后可在 `/docs` 查看完整 OpenAPI。

## 认证

当前沿用账号的 Bearer JWT：

```http
Authorization: Bearer <user-access-token>
```

租户身份只从 JWT 的 `sub` 取，**请求体里的 `user_id` 不会生效**。这是为了保持和现有 v2 API 一致的隔离规则。

> 直连 Wi-Fi 秤/手环不应把用户 JWT 烧进固件：JWT 默认 24 小时过期。正式接硬件时，应在手机 App 或厂商网关里完成账号绑定，再用一次配对码换长期、仅能上传的设备 token。本文的数据契约不变，只替换认证依赖。当前接口先保证网关/手机代理可以先跑通。

## 电子秤

### `POST /api/v2/devices/scale`

```json
{
  "device_id": "scale-01",
  "external_id": "2026-11-16T07:30:00+08:00",
  "measured_at": "2026-11-16T07:30:00+08:00",
  "device_model": "BodyScale-X1",
  "firmware_version": "1.2.0",
  "weight_kg": 78.6,
  "body_fat_percent": 22.4,
  "muscle_mass_kg": 58.2,
  "body_water_percent": 55.1,
  "bone_mass_kg": 3.1,
  "visceral_fat_level": 9,
  "bmr_kcal": 1680,
  "bmi": 25.4
}
```

- `weight_kg` 必填，范围 20–400。
- 体脂 0–80%，肌肉量 0–150kg，体水分 0–100%，骨量 0–20kg，内脏脂肪 0–60，BMR 0–5000，BMI 0–100。
- `external_id` 建议由厂商生成；重试时保持不变。
- 缺省 `measured_at` 用服务端时间；体重事件会更新档案当前体重和 BMI。

返回：

```json
{
  "success": true,
  "deduplicated": false,
  "reading": {
    "reading_id": "...",
    "date": "2026-11-16",
    "measured_at": "2026-11-16T07:30:00+08:00",
    "device_id": "scale-01",
    "weight_kg": 78.6,
    "body_fat_percent": 22.4
  }
}
```

同一个 `device_id + external_id` 重复上传时返回 `deduplicated: true`，不会重复写事件或重复更新档案。

### `GET /api/v2/devices/scale/latest`

返回最近一条设备体重/体成分读数，没有返回 `reading: null`。

### `GET /api/v2/devices/scale/history?limit=30`

返回设备读数历史，`limit` 1–365，最新在前。

## 手环睡眠

### `POST /api/v2/devices/band/sleep`

```json
{
  "device_id": "band-01",
  "external_id": "sleep-2026-11-16",
  "measured_at": "2026-11-16T07:10:00+08:00",
  "sleep_date": "2026-11-16",
  "bed_time": "2026-11-15T23:20:00+08:00",
  "wake_time": "2026-11-16T07:10:00+08:00",
  "sleep_hours": 7.8,
  "quality": "good",
  "deep_sleep_minutes": 92,
  "rem_sleep_minutes": 104,
  "light_sleep_minutes": 246,
  "awake_minutes": 18,
  "resting_heart_rate_bpm": 58,
  "hrv_ms": 46.2,
  "spo2_percent": 97.5
}
```

- `sleep_hours` 必填，或同时提供 `bed_time` 与 `wake_time` 让服务端计算（0–24 小时）。
- `bed_time` / `wake_time` 接受 `HH:MM` 或完整 ISO-8601；服务端统一存成 `HH:MM` 给 UI。
- `quality` 支持 `good` / `fair` / `poor`，也接受 `好` / `一般` / `差`；不传时按时长推断。
- 睡眠会写入现有 `sleep_logs`，仪表盘、趋势和报告不需要增加设备分支。

返回：

```json
{
  "success": true,
  "deduplicated": false,
  "sleep": {
    "date": "2026-11-16",
    "sleep_hours": 7.8,
    "quality": "good",
    "bed_time": "23:20",
    "wake_time": "07:10"
  }
}
```

### `GET /api/v2/devices/band/sleep/latest`

返回最近一条设备睡眠事件（包含阶段、HRV、SpO2 原始字段）。

### `GET /api/v2/devices/band/sleep/history?limit=30`

设备睡眠历史，最新在前。

## 手环生命体征

### `POST /api/v2/devices/band/vitals`

```json
{
  "device_id": "band-01",
  "external_id": "vitals-2026-11-16T09:00",
  "measured_at": "2026-11-16T09:00:00+08:00",
  "heart_rate_bpm": 72,
  "resting_heart_rate_bpm": 58,
  "hrv_ms": 46.2,
  "spo2_percent": 97.5,
  "steps": 4200,
  "active_calories_kcal": 180,
  "stress_level": 34,
  "body_temperature_c": 36.5
}
```

至少提供一个生命体征字段。`GET /api/v2/devices/band/vitals/latest` 返回最近一条。

## 幂等与错误

- 幂等键：`device_id + external_id`。没有 `external_id` 时不保证去重，硬件重试应始终带。
- `401`：没有 Bearer token 或 token 失效。
- `422`：字段超范围、时间格式错误、睡眠时长无法计算。
- `429`：租户事件写入配额已满，响应里会带当前 `used/limit`。
- **不支持**在请求体指定 `user_id`；即使传了也不会改变写入租户。

## 数据边界

这一版只做**接入和存储**，没有做设备配对页面、设备列表、厂商回调签名校验。它们属于下一层：

1. 设备配对 token（长期、device scope、可撤销）
2. 设备中心（绑定/解绑、最后在线、固件版本）
3. 厂商 webhook 签名和重放保护
4. UI 里的体脂趋势卡、睡眠阶段图

现有接口已经把这些数据的落点固定下来，后续加 UI 不需要改设备协议。

## 回归探针

临时注册一个 `devprobe*` 租户，写入体脂/体重、睡眠、生命体征，验证幂等、伪造 `user_id`、字段校验和未授权访问，最后注销并清理该租户，不会动 admin / Demo1 / Demo2：

```bash
python backend/eval/probes/probe_device_api.py http://127.0.0.1:12401
```

> 探针打的是 API 宿主端口 `12401`（容器内 `8001`）；前端 UI 入口在 `12301`。端口与信任域口径见 [PORTS_AND_TRUST_DOMAIN.md](PORTS_AND_TRUST_DOMAIN.md)。

