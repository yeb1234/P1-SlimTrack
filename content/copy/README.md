# Copy：固定话术 / 文案包

这个目录给不经过 LLM 的固定话术留位置，例如前端空态、错误提示、演示说明。
存放格式为 JSON，文件名即 `content_key`，例如 `site.zh-CN.json` → `copy/site.zh-CN`。

当前版本还没有把静态页面文案迁进来；页面文案仍在 `SlimTrack.html` 和
`SlimTrack_files/app.js`。如果后续要接，建议按页面或业务域拆成多个 JSON，
通过 `get_copy_json()` 读取，不要把整站几百条文案塞进一个文件。
