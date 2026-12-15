# AgentDisk

在 Mac 上查清磁盘空间去了哪里。先看哪个目录增长最快，再看它属于哪次 Agent 工作，最后决定哪些文件要保留。

**Mac 菜单栏显示本机实时用量，主窗口使用示例数据。** 快速扫描、保留标记和清理计划只改变当前窗口里的状态，不会读取真实会话、启动模型或移动文件。

## 体验界面

在项目根目录使用 Node.js 24 构建界面。浏览器可直接打开单文件预览，查看布局和弹层折射。体验系统窗口材质请运行下方的 Mac 应用。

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

### 菜单栏实时用量

打开 Mac 应用后，屏幕顶部默认用圆环和百分比显示整机内存占用率，每 2 秒刷新。点按图表可同时查看三项用量和最近更新时间。浏览器预览没有系统菜单栏。

| 菜单栏图形 | 含义 |
| --- | --- |
| 圆环 | 已用内存占物理内存的比例。旁边可显示百分比或已用容量。 |
| 柱形图 | CPU 最近 8 次采样，最右一列是最新值。展开面板最多显示 16 次采样。 |
| 硬盘图标 | 「仅显示图表」下，十格从左向右表示可用空间，每格占总量的 10%，中间的间隔标出一半。实心格越多，剩余空间越大。最后一格可部分填充，斜线表示读数不可用。 |

在「显示内容」中可以切换指标，或并排显示内存和 CPU。勾选「仅显示图表」可隐藏数字，悬停或展开菜单仍能查看读数。刷新间隔可选 1、2、5 秒。

- 点红色关闭键或按 ⌘W 可隐藏窗口并继续监测。从菜单栏选择「打开 AgentDisk」可回到原页面。选择「退出 AgentDisk」或在应用前台按 ⌘Q 可彻底退出。
- 「外观设置」里可以关掉「关闭窗口后继续运行」。关闭「在菜单栏显示实时用量」会立即停止采样，两种情况下关闭主窗口都会退出应用。
- 内存按应用、联动和压缩内存估算，占比按物理内存计算。CPU 需要两次采样，首次启动和唤醒时暂时显示「—」。磁盘取启动磁盘数据卷的可用空间。悬停提示和展开面板显示可用容量、总容量和可用比例，剩余不足 1 GiB 时用 MiB 显示。

应用只在本机保存显示偏好，CPU 趋势仅保存在内存中，停用监测、切换刷新间隔或唤醒时重置。菜单栏监测不会触发目录扫描，也不会添加登录项。

### 窗口材质

侧栏和搜索、扫描按钮均使用原生 AppKit 控件。「外观设置」会显示本机实际启用的材质。可以把窗口拖到不同背景上观察侧栏，再在概览页按 ⌘F 观察弹层边缘的圆环。

| 环境 | 实际绘制方式 |
| --- | --- |
| macOS 26 及以上，系统提供玻璃 API | 使用 [NSGlassEffectView](https://developer.apple.com/documentation/appkit/nsglasseffectview) 承载控件，临近的工具按钮共用玻璃容器。 |
| macOS 15 | 侧栏通过 [NSVisualEffectView 的 behindWindow 模式](https://developer.apple.com/documentation/appkit/nsvisualeffectview/blendingmode-swift.enum/behindwindow) 显示窗口后方的内容。工具按钮使用窗口内毛玻璃。 |
| 开启降低透明度或系统增强对比度 | 显示实色控件并停用弹层折射。 |

搜索和外观弹层用位移贴图折射当前页面、模糊中心。贴图只包含几何信息，关闭弹层就卸载滤镜。应用没有内置壁纸，不截取桌面，也不请求录屏权限。

### 验证和本机打包

UI 交互测试和 Dock 图标生成使用开发机上的 Chrome。打包后的程序只使用系统 WebView。

```sh
npm --prefix UI test
.venv/bin/python -m unittest discover -s Tests
.venv/bin/python Tests/desktop_smoke.py
.venv/bin/python -m pip install -r App/requirements-build.txt
Scripts/build-preview.sh --dmg
open dist/AgentDisk.app
```

省略 `--dmg` 可以跳过磁盘映像。Intel 预览版使用系统 WebView，应用约 25.3 MB，LZMA 压缩后的 DMG 约 10.4 MB。这些数字只涵盖界面预览，尚未计入扫描器、持久化和智能分析模块。

本地构建仅供预览，未做发布公证。已在 Intel Mac 和 macOS 15.8.3 验证原生控件、系统毛玻璃和弹层像素位移。macOS 26 的原生 Liquid Glass 分支仍待对应系统实机验收。

## 产品方向

| 已确定 | 对第一版的影响 |
| --- | --- |
| 1A · macOS 优先 | 先用 Intel Mac 验收。把文件系统、后台调度、废纸篓和文件定位封装为平台接口，预留 Windows 实现。 |
| 3C · 使用本机 CLI | 用户主动选择已安装的 Codex 或 Claude Code。应用不另设 API Key、模型 SDK 或本地模型服务。CLI 不可用时仍能独立扫描。 |
| 5B · macOS 窗口材质 | 支持时为侧栏和工具按钮使用系统 Liquid Glass，保留不透明的容量和文件列表。支持键盘、减少动态效果和窄窗口。 |
| Agent 会话管理中心 | 先支持 Codex 和 Claude Code 的会话占用、关联文件、保护和定位。只在证据充分时确认归属。 |

## 从这里开始

1. [产品需求与验收场景](docs/product.md) · 打开应用后能解决哪些问题，哪些数据默认受保护。
2. [技术架构与数据边界](docs/architecture.md) · Python、pywebview、Vue、SQLite、LangGraph 与本机 CLI 如何协作。
3. [开发顺序与测试计划](docs/plan.md) · 从只读扫描做到可确认、可核对的清理。

第一版聚焦磁盘管理。菜单栏提供整机资源读数，进程管理、结束 Agent、Token 账单不在第一版范围内。

仓库内的 `Core/Scanner.swift` 是早期技术探索留下的未完成草稿，缺少遍历实现。保留作参考，不作为 Python 版本的构建入口。以上文档不包含本机真实会话名称、路径清单或聊天内容。
