<p align="center">
  <img src="UI/artwork/DiskMoriMark.png" width="92" height="92" alt="">
</p>

<h1 align="center">DiskMori</h1>

<p align="center"><strong>面向开发者的 macOS 磁盘空间管理工具</strong></p>

<p align="center">
  <a href="https://github.com/jaylansun/AgentDisk/releases/download/v0.1.1/DiskMori-0.1.1-macOS-arm64.dmg"><strong>下载 Apple Silicon 版</strong></a>
  &nbsp; · &nbsp;
  <a href="https://github.com/jaylansun/AgentDisk/releases/download/v0.1.1/DiskMori-0.1.1-macOS-x86_64.dmg"><strong>下载 Intel 版</strong></a>
  &nbsp; · &nbsp;
  <a href="https://github.com/jaylansun/AgentDisk/releases">所有版本</a>
  &nbsp; · &nbsp;
  <a href="docs/guide.md">使用指南</a>
</p>

DiskMori 帮你查清 Mac 的空间花在了哪里。按目录追踪增长，按项目核对依赖和构建产物，按会话查看 Codex 与 Claude Code 的本地占用。日常扫描和清理在本机完成，无需安装 AI 工具。

![DiskMori 首页展示可清理缓存、最近增长的目录、整盘扫描入口和需要人工核对的项目。截图使用模拟数据。](docs/images/home.png)

## 下载安装

打开苹果菜单 → [关于本机](https://support.apple.com/zh-cn/116943)，按显示的芯片或处理器选择安装包。

| 这台 Mac 使用的芯片 | DiskMori 0.1.1 |
| --- | --- |
| Apple M 系列，包括 Pro、Max 和 Ultra | [Apple Silicon · arm64 · DMG](https://github.com/jaylansun/AgentDisk/releases/download/v0.1.1/DiskMori-0.1.1-macOS-arm64.dmg) |
| Intel 处理器 | [Intel · x86_64 · DMG](https://github.com/jaylansun/AgentDisk/releases/download/v0.1.1/DiskMori-0.1.1-macOS-x86_64.dmg) |

打开 DMG，将 **DiskMori** 拖入 **Applications（应用程序）**，随后从“应用程序”启动。构建与测试使用 macOS 26（Apple Silicon）和 macOS 15（Intel），其他系统版本尚未完整测试。

**从 AgentDisk 0.1.0 升级**　先从菜单栏退出旧版，再打开 DiskMori。已有的扫描汇总、会话别名和任务会保留在原位置。使用 MCP 的用户请[更新客户端的启动路径](docs/guide.md#从旧版升级)。

> [!IMPORTANT]
> 此版本采用本地临时签名，未使用 Developer ID 证书，也未通过 Apple 公证。首次打开时，macOS 可能阻止运行。请先确认下载来源并核对 [SHA-256 校验值](https://github.com/jaylansun/AgentDisk/releases/download/v0.1.1/SHA256SUMS.txt)，再按 [Apple 的安全提示](https://support.apple.com/zh-cn/guide/mac-help/mh40616/mac) 决定是否打开。

<details>
<summary>如何核对下载的文件</summary>

在终端输入 `shasum -a 256` 和一个空格，把下载的 DMG 拖到终端窗口后按回车。将输出的 64 位十六进制摘要与 `SHA256SUMS.txt` 中同名文件的摘要逐字比较。如果不一致，请勿安装。

</details>

## 从哪里开始

| 你想做什么 | 在 DiskMori 中操作 |
| --- | --- |
| 腾出指定容量 | 在**首页**选择目标容量，查看可重建缓存、需要核对的文件和剩余差额。 |
| 找出最近变大的目录 | 第二次扫描后查看**最近变化**，或在**磁盘探索**扫描启动磁盘，按占用逐层查看目录和大文件。 |
| 整理 AI 工作区 | 在**会话中心**按占用查看会话原名、时间和本地预览。在**首页 → 清理建议**逐组核对连续图片和旧任务，保留交付物。 |
| 暂停维护某个项目 | **项目管理**自动发现本机项目。核对可重装的依赖、构建目录及恢复命令，保留源码。 |
| 卸载应用 | **应用管理**直接列出软件大小。按需统计关联数据，预览卸载范围，分别选择要移走的项目。 |
| 持续关注可用空间 | 在 **macOS 菜单栏**切换磁盘、内存或 CPU 指标。关闭主窗口后可继续监测。 |

## 清理与隐私

- **一键清理仅处理符合规则的闲置缓存。** 会话记录、项目依赖和个人文件需要另行选择。执行前会复核文件身份和状态，已变化或无法确认的项目会跳过。
- **移入废纸篓后仍可能占用空间。** DiskMori 不会清空废纸篓。“操作记录”分别显示移入量和磁盘可用空间的实际变化。
- **扫描范围由你控制。** 启动时只检查常用位置。整盘扫描需要手动发起，限于启动磁盘上可访问的目录。会话预览在本机读取片段，可随时关闭。
- **模型分析默认关闭。** 授权后，本机 Codex 或 Claude Code 可以根据分类数量和容量给出建议。CLI 可能联网并消耗额度，模型无权执行清理。

## 开发与贡献

DiskMori 使用 AppKit 和系统 WKWebView 承载 Vue 界面，Python 管理扫描与清理规则，Rust 加速目录计量，SQLite 保存本地索引。桌面包无需额外安装 Python 或 Node.js。

[构建与测试](docs/build.md) · [技术架构](docs/architecture.md) · [MCP 任务登记](docs/refactor.md#用本机-agent-登记任务) · [产品设计](docs/product.md) · [验收计划](docs/plan.md) · [提交问题](https://github.com/jaylansun/AgentDisk/issues)

反馈问题时请注明版本、芯片和 macOS 版本，隐去用户名、路径、会话标题和个人文件内容。
