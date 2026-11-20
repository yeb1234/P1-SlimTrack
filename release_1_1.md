# SlimTrack 1.1 发布记录

> **历史口径说明**：本文是 2026-05-04 的历史发布记录，记录的是早期本地开发时代（后端 `8000` 端口、文件/SQLite 存储）的事实，文中端口与布局均保留原样，请勿照此操作。现行拓扑为 web `12301` / API `12401` / PG `12501` / Redis `12601` / 探针 `12701`，详见 [docs/PORTS_AND_TRUST_DOMAIN.md](docs/PORTS_AND_TRUST_DOMAIN.md)。

日期：2026-05-04

## 版本定位

SlimTrack 1.1 是在 1.0 正式演示版基础上的修复与整理版本。重点不是改变前端结构样式，而是把联动逻辑、报告行为、聊天识别、文档和项目目录收敛到可稳定演示的状态。

正式入口：

```text
SlimTrack.html
```

版本号：

```text
前端导出版本：1.1.0
后端 FastAPI 版本：1.1.0
```

## 1.1 核心变化

### 聊天识别修复

- 修复“我掉了两斤肉”被误识别为食物记录的问题。
- 新增饮食记录意图判断：只有明确出现吃、喝、早餐、午餐、晚餐、加餐、摄入、补充等语义时，才写入营养数据。
- 体重变化语义优先进入体重记录逻辑，例如“掉了两斤肉”“瘦了两斤”“增了两斤”。
- 保留正常饮食记录能力，例如“我吃了鸡胸肉100g”“晚饭吃了牛肉和米饭”“喝了1.5L水”。

### 项目清理

- 根目录只保留正式项目文件和必要文档。
- 删除 broken、recovered、fixed、浏览器保存 1.0 等恢复残留。
- `chart.umd.js` 本地依赖已恢复到 `SlimTrack_files/chart.umd.js`。
- 字体引用改为在线 Google Fonts，避免依赖丢失的本地 `css2` 文件。

### 前端工程化拆分

- 从原来的巨大单文件 HTML 中拆出样式到 `SlimTrack_files/app.css`。
- 从原来的巨大单文件 HTML 中拆出业务逻辑到 `SlimTrack_files/app.js`。
- `SlimTrack.html` 现在作为页面结构壳和资源入口，减少后续整文件编辑风险。
- 页面结构和视觉样式保持不变。

### 用户数据接口联动增强

- 前端档案保存会同步更新结构化 `profile / body-state / habits` 接口。
- 体重新增、编辑、删除和聊天触发的体重变化会自动写入结构化事件流。
- 聊天触发的饮食记录和饮水记录会自动写入结构化事件流。
- Demo1 / Demo2 加载和报告生成行为也会沉淀为结构化事件，便于后续 CRM、教练端、RAG 和数据分析复用。

### Backup 整理

- `C:\ProjectYeb\Backup\P1` 已扁平化。
- 重复的资源目录只保留外层一份。
- 内层不同版本 HTML 被提到外层并命名为 `SlimTrack_v0.2_2026-05-04.html`。
- 删除空的内层 `2` 目录。

### 文档修复

- 重写 `README.md` 为 1.1 干净中文版。
- 重写 `docs/README.md` 文档索引。
- 重写 `improvements.md` 下一阶段产品改进报告。
- 重写 `encoding_incident.md`，记录编码事故和安全编辑规范。
- 更新 `docs/chat_log_2026-05-04.md`，补充 1.1 收尾记录。

## 已继承的 1.0 能力

- 初始设置与重置流程联动。
- 推荐占位值和目标体重预测。
- Demo1 成功减脂场景。
- Demo2 停滞低评分场景。
- 7 天报告生成门槛。
- 1 分钟专属报告缓存。
- 专属增强报告和普通规则报告。
- `2斤 = 1kg` 单位换算。
- 体重异常和人体常识判断。
- 饮食、运动、产品建议个性化。
- 用户产品偏好、饮食偏好、注意事项进入健康助手判断上下文。
- SenseNova 后端 LLM 配置。
- 结构化用户数据接口。

## 当前正式目录

```text
backend/
docs/
SlimTrack_files/
SlimTrack_files/app.css
SlimTrack_files/app.js
encoding_incident.md
improvements.md
README.md
release_1_1.md
SlimTrack.html
```

## 验证记录

- 前端内联脚本解析通过。
- 后端 Python 编译通过。
- 根目录文件清理完成。
- Backup 重复资源清理完成。
