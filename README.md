# AgentDisk

在 Mac 上查清磁盘空间去了哪里。先看哪个目录增长最快，再看它属于哪次 Agent 工作，最后决定哪些文件要保留。

**当前可运行 macOS 液态玻璃风格的交互预览。** 预览使用虚构的磁盘和会话数据。快速扫描、保留标记和清理计划只改变当前窗口里的状态，不会读取真实会话、启动模型或移动文件。

## 体验界面

在项目根目录使用 Node.js 24 构建。完成后可直接打开单文件预览，无需本地服务器。

```sh
npm --prefix UI ci
npm --prefix UI run build
open UI/dist/index.html
```

在 macOS 上可用 Python 3.13 和系统 WebView 打开桌面窗口。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r App/requirements.txt
.venv/bin/python App/preview.py
```

在「空间概览」点击 Codex，选择「视频课程剪辑」并点「保留」。切换到「清理计划」，预览渲染缓存会从候选项中移除。按 ⌘F 可以查找会话。左下角「外观设置」支持跟随系统、浅色、深色和降低透明度。

### 验证和本机打包

UI 交互测试和 Dock 图标生成使用开发机上的 Chrome。打包后的程序只使用系统 WebView。

```sh
npm --prefix UI test
.venv/bin/python Tests/desktop_smoke.py
.venv/bin/python -m pip install -r App/requirements-build.txt
Scripts/build-preview.sh --dmg
open dist/AgentDisk.app
```

省略 `--dmg` 可以跳过磁盘映像。Intel 预览版使用系统 WebView，应用约 24.7 MB，LZMA 压缩后的 DMG 约 10.2 MB。这些数字只涵盖界面预览，尚未计入扫描器、持久化和智能分析模块。

本地构建仅供预览，未做发布公证。当前验证环境为 Intel Mac 和 macOS 15.8.3。桌面端结合系统窗口透光材质与 CSS 模拟玻璃高光、折射边缘和滑动选区，尚未接入 macOS 26 的 `NSGlassEffectView`。

## 产品方向

| 已确定 | 对第一版的影响 |
| --- | --- |
| 1A · macOS 优先 | 先用 Intel Mac 验收。把文件系统、后台调度、废纸篓和文件定位封装为平台接口，预留 Windows 实现。 |
| 3C · 使用本机 CLI | 用户主动选择已安装的 Codex 或 Claude Code。应用不另设 API Key、模型 SDK 或本地模型服务。CLI 不可用时仍能独立扫描。 |
| 5B · macOS 液态玻璃风格 | 玻璃集中在侧栏、工具栏和弹层，容量和文件列表保留高对比度。支持键盘、减少动态效果和小屏幕。 |
| Agent 会话管理中心 | 先支持 Codex 和 Claude Code 的会话占用、关联文件、保护和定位。只在证据充分时确认归属。 |

## 从这里开始

1. [产品需求与验收场景](docs/product.md) · 打开应用后能解决哪些问题，哪些数据默认受保护。
2. [技术架构与数据边界](docs/architecture.md) · Python、pywebview、Vue、SQLite、LangGraph 与本机 CLI 如何协作。
3. [开发顺序与测试计划](docs/plan.md) · 从只读扫描做到可确认、可核对的清理。

第一版聚焦磁盘管理。运行内存是应用自身的性能约束，进程管理、结束 Agent、Token 账单不在第一版范围内。

仓库内的 `Core/Scanner.swift` 是早期技术探索留下的未完成草稿，缺少遍历实现。保留作参考，不作为 Python 版本的构建入口。以上文档不包含本机真实会话名称、路径清单或聊天内容。
