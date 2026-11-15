# Encoding Incident: 中文文件名与整文件重写风险

日期：2026-05-04

## 事故摘要

在清理 `chart.umd.js.下载` 这类异常中文后缀文件名时，曾使用 PowerShell 文本替换方式重写 `SlimTrack.html`。由于该 HTML 文件包含大量中文内容、中文正则、浏览器保存页面遗留痕迹和内联脚本，整文件重写触发了编码/转义损坏。

结果是：文件名后缀问题虽然被修复，但主 HTML 内部部分中文字符串、正则表达式和模板字符串被污染，出现脚本语法错误。

## 直接诱因

危险操作类型：

```powershell
(Get-Content 'SlimTrack.html') -replace '旧内容','新内容' | Set-Content 'SlimTrack.html' -Encoding utf8
```

这类命令会读取并重写整个文件。对包含中文正则、大量内联脚本、历史编码痕迹的 HTML 来说风险很高。

## 具体影响

- `chart.umd.js.下载` 被改名为 `chart.umd.js`。
- HTML fallback 引用被更新。
- 但主文件 `SlimTrack.html` 出现编码损坏。
- 部分字符串尾部引号丢失。
- 部分正则表达式被污染。
- 前端脚本解析失败。

## 禁止事项

以后不要对 `SlimTrack.html` 使用以下方式做整文件文本替换：

```powershell
Get-Content ... | Set-Content ...
```

也不要用会自动猜测编码的工具重写整个 HTML。

尤其不要在包含这些内容的文件上整文件替换：

- 中文字符串
- 中文文件名
- 中文正则表达式
- 浏览器保存页面产生的历史注释
- 大段内联 `<script>`
- 已经出现过乱码痕迹的文件

## 安全做法

### 1. 改文件名

只改文件系统名称，不碰 HTML 内容：

```powershell
Rename-Item -LiteralPath 'SlimTrack_files\chart.umd.js.下载' -NewName 'chart.umd.js'
```

### 2. 改 HTML 引用

优先使用 `apply_patch` 精确改一行，不做整文件重写。

示例：

```html
<script>if(typeof Chart==='undefined')document.write('<script src="./SlimTrack_files/chart.umd.js"><\/script>')</script>
```

### 3. 修改前先备份

任何涉及主 HTML 的批量操作前，先复制：

```powershell
Copy-Item -LiteralPath 'SlimTrack.html' -Destination 'SlimTrack.before-edit.html'
```

### 4. 修改后立刻校验

```powershell
@'
const fs = require('fs');
const vm = require('vm');
const html = fs.readFileSync('SlimTrack.html', 'utf8');
const matches = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
for (let i = 0; i < matches.length; i++) {
  try { new vm.Script(matches[i][1]); console.log(`script_${i}: ok`); }
  catch (err) { console.error(`script_${i}: ${err.stack}`); process.exitCode = 1; }
}
'@ | node -
```

## 推荐恢复方案

如果主 HTML 已经损坏，不建议继续在损坏文件上补丁式修复。

推荐流程：

1. 从外部备份、浏览器保存版本或历史文件恢复可运行基底。
2. 恢复为正式入口：

```text
SlimTrack.html
SlimTrack_files/
```

3. 重新合并已经确认过的改动，例如：

- Demo1 / Demo2
- 7 天报告门槛
- 1 分钟报告缓存
- 设置页推荐占位
- 体重单位换算和异常拦截
- 体重图表 1 位小数格式化
- 综合健康评分修复
- SenseNova 后端配置
- 文档链接更新

## 经验结论

中文文件名本身不是问题，危险点是“在已有编码风险的巨大 HTML 文件上做整文件重写”。

以后所有 HTML 内容修改都用小范围 patch；文件名修改和内容引用修改分开做；改完立即脚本校验。
