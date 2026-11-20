# 项目演示台

P1 SlimTrack 的本地演示录像与项目索引页。

## 文件

- `项目演示台.html`：交付页，单文件自包含；三段 MP4 与封面已内嵌，直接双击可看。
- `videos/`：独立 MP4 源文件（H.264 / 1280×720 / 静音）。
  - `01-dashboard.mp4`：首页概览
  - `02-sleep.mp4`：睡眠与记录
  - `03-report.mp4`：当日报告缓存恢复
- `posters/`：三段录像的封面。
- `record_demo.py`：用 Playwright 登录后录制三段页面，不录登录密码。
- `build_showcase.py`：把视频和封面嵌入 HTML。
- `validate_showcase.py`：DOM、视频加载、项目切换和移动端验收。

## 重新录制

```powershell
python showcase/record_demo.py
python showcase/build_showcase.py
python showcase/validate_showcase.py
```

演示账号为 `admin / demo1`；录制前确认本地 `12301` 栈和 admin 的 demo1 数据在预期状态。第三段报告为本地兜底缓存，页面明确标注“本地版”，不冒充 LLM 实时输出。

## 扩展项目

编辑 `项目演示台.template.html` 里的 `PROJECTS` 与 `CLIPS`：

1. 未录项目把 `ready` 设为 `false`，页面会显示“待录”，不伪造视频。
2. 新录项目把视频放进 `videos/`，在 `CLIPS` 增加对应项，再运行 `build_showcase.py`。
3. 新增项目后重新跑 `validate_showcase.py`，确认项目和视频数量。
