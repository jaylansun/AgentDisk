# AgentDisk 技术架构

基础磁盘管理已在 macOS 接入。本文同时记录增强关联、模型建议和后台调度等后续设计。当前运行方式和限制见 [README](../README.md)。先用 Intel Mac 做打包与资源测试，Apple Silicon 独立验证。Windows 暂不列为已支持的平台。

## 进程与职责

| 组件 | 生命周期 | 职责 |
| --- | --- | --- |
| Vue 3 + TypeScript | 打开窗口时 | 本地界面、列表分页、详情检查器、确认页。只加载应用内资源。 |
| Python + pywebview | 应用启动后 | 调用系统 WKWebView，维护扫描范围、策略、SQLite 写入和窄接口。基础功能不启动 FastAPI、模型服务或常驻 HTTP 后端。 |
| 原生菜单栏 | 在应用内开启时 | 主进程用一个可取消的计时器采样整机资源。主窗口隐藏时保留界面状态，不启动额外服务。 |
| 扫描任务 | 同时最多一个 | 后台线程流式遍历，批量更新统计，定期检查暂停或取消，前端仅接收汇总与当前页。若实测拖累界面，再隔离为短时进程。 |
| LangGraph 分析进程 | 点击分析后按需启动 | 读取脱敏摘要、调用用户选定的本机 CLI、校验建议、提交审查。等待人工时保存检查点并退出。 |
| 文件操作模块 | 用户确认后 | 从本地清单找回目标，复核并逐项移入废纸篓，记录回执。模型和渲染页面都没有任意路径删除接口。 |
| 可选系统调度 | 用户开启后 | 定时按需启动无窗口检查任务。没有运行任务时允许主程序完全退出。禁用时注销调度，避免托盘和系统任务重复触发。 |

首版发布物可把分析模块放在同一安装包，走独立进程入口，按需释放内存。安装包体积依然包含依赖。基础包与分析扩展是否拆开发行，由打包结果决定。常规扫描和人工查看不依赖 LangGraph。

## macOS 菜单栏

`App/statusbar.py` 使用 [NSStatusBar](https://developer.apple.com/documentation/appkit/nsstatusbar) 和原生菜单。`NSTimer` 在主循环的通用模式运行，菜单展开时仍能更新，允许系统合并相邻唤醒。采样值只用于原生界面，WebView 只收发菜单栏可见性和关闭窗口行为两个布尔值。显示内容、仅显示图表、刷新间隔和这两个开关保存在独立的本机偏好域。

`App/gauges.py` 通过 [NSImage 的矢量绘制回调](https://developer.apple.com/documentation/appkit/nsimage/init(size:flipped:drawinghandler:)) 绘制模板图像，由菜单栏决定前景色。百分比预留固定宽度，显示内容未变时复用原图。菜单展开后，原生 `NSView` 绘制内存环、CPU 柱形图和磁盘可用空间条。CPU 序列只在内存中保存最近 16 个采样位置，顶部取最后 8 个。关闭监测、切换间隔或系统唤醒时清空序列，缺失值保留空位。

`App/metrics.py` 通过 Mach 计数器读取页数和 CPU 时钟。内存按匿名页扣除可清除页，再加联动页和压缩器实际占用页估算。乘以系统页大小得到字节数，统计口径参考 [Apple 的内存分类](https://support.apple.com/zh-cn/guide/activity-monitor/actmntr1004/mac)。CPU 取相邻两份时钟增量中的非空闲比例，唤醒后重新建立基线。磁盘只查询数据卷容量，不遍历目录。

关闭窗口时只在启用后台运行且菜单项可见时隐藏应用。退出命令及系统注销仍经过原有应用委托。停用或退出时使计时器失效、移除菜单项并释放 Mach 端口。

## macOS 窗口

`App/chrome.py` 把 WebView 限定在正文区域，使用 AppKit 按钮承载导航、搜索与扫描。窗口侧栏独立于网页。原生控件向 Vue 发送固定动作，页面通过 WebKit 消息回传当前页、来源类别、候选数量、扫描与弹层状态、外观和透明度偏好。消息不包含文件路径、会话文本或用户输入。

`UI/scripts/icon.mjs` 从 `UI/artwork/AppIcon.png` 生成 Finder 和 Dock 使用的十种尺寸。侧栏、菜单面板和网页预览单独使用 `UI/artwork/AgentDisk.png`，网页只内嵌 64 像素的小图。`App/artwork.py` 分别缓存两套图标和系统符号，为不同宽度的符号分配固定的绘制区域，使同组标题左侧对齐。

`App/materials.py` 先检查系统辅助功能和用户偏好，再检查运行系统及公开 API。支持时将真实控件交给 `NSGlassEffectView.contentView`，相邻的两个工具按钮放在 `NSGlassEffectContainerView` 内。旧系统只让侧栏的 `NSVisualEffectView` 透光，文字和按钮保持完整不透明度。参见 [Apple 的 AppKit 玻璃接入示例](https://developer.apple.com/videos/play/wwdc2025/310/)。

`UI/src/SheetLens.vue` 只在搜索或外观弹层打开时生成圆角边缘的折射方向和模糊范围。SVG 滤镜先模糊页面采样，再做位移。搜索结果改变尺寸时同步替换滤镜，等新贴图解码后再显示透明表面，避免旧文字穿出。降低透明度或增强对比度时停用。桌面测试在内存里检查测试页面的边缘位移，以及明暗模式下搜索列表缩放前后的条纹对比度，不捕获桌面。

## 已接入的本机数据通道

`App/bridge.py` 使用独立的 `agentDiskData` 通道。桌面页面只加载内嵌资源，桥接检查主框架、页面地址和每次启动生成的随机凭据。原生目录选择器传入自选路径。前端可以回传当前快照的不透明 ID、筛选条件、别名和选择，不接受路径或命令作为操作目标。单个工作线程管理扫描、查询和 SQLite 事务。列表每页 50 条，活动每页 30 条。

`App/entries.py` 在 macOS 按 [getattrlistbulk](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/man/man2/getattrlistbulk.2) 批量读取目录项，接口不可用时使用 `os.scandir`。目录以不跟随链接的描述符逐层打开，限制为同一卷、最多 100 万个目录项、96 层及 10 分钟。中断保留上次报告，达到限额的部分结果不用于增长比较。

`App/catalog.py` 用临时 SQLite 索引保存目录和会话成员，结束时关闭。只在 `App/journal.py` 的本地数据库保存来源汇总、范围摘要、别名、保留标记和操作回执。完成的扫描才会替换当前结果。扫描期间未读取文件内容，文件定位会重新检查文件标识。

`App/library.py` 生成两分钟内有效的单次核对清单。原生确认后先写入待核对回执，再由 `App/cleanup.py` 核实父目录链、类型、所有者、文件标识、时间、大小、链接数和打开情况。通过 [FileManager 的废纸篓接口](https://developer.apple.com/documentation/foundation/filemanager/trashitem(at:resultingitemurl:)) 逐项处理，返回位置需与原文件标识相符。无法确认的结果保留为待核对，不自动重试。

## 后续本地接口设计

由 Python 分配不可猜测的本次扫描、范围和条目标识，页面只回传标识与选择。所有接口按当前授权范围重验。关闭外部页面导航，外链交给系统浏览器。

| 调用 | 输入 | 结果 |
| --- | --- | --- |
| `scan.start` / `scan.cancel` | 模式与授权范围 ID / 任务 ID | 进度、部分失败原因、快照 ID |
| `sessions.list` / `sessions.detail` | 快照、来源、排序、游标 / 会话 ID | 分页汇总、来源证据、共享与未知项 |
| `sessions.protect` / `items.reveal` | 本地 ID 与保护开关 / 本地项 ID | 保留状态或平台定位结果 |
| `plans.preview` | 快照、用户选中的范围和目标 | 本地候选、目标差额、外发摘要预览及摘要指纹 |
| `plans.analyze` | 用户确认的摘要指纹和 CLI 类型 | 经校验的建议或本地降级原因 |
| `plans.review` / `plans.verify` | 计划 ID、版本、选中项、一次性确认 / 回执 ID | 拒绝、逐项移动回执或复核结果 |

桥接层不接受来自界面的 shell 命令、任意绝对路径、Python 代码或模型生成的操作脚本。原生目录选择器负责授予新范围。

## 目录适配与计量

1. 使用 provider 描述发现根、记录布局版本、归属证据、保护原因。通过平台接口获取卷信息、原生文件标识、云文件状态和本机废纸篓能力。用户自定义根与默认根合并，避免重入。
2. Codex 先发现 `~/.codex`、`~/Documents/Codex`、`~/.cache/codex-runtimes` 及明确属于 Codex 的应用支持目录。单列当前记录、归档、生成资源、工作树、运行时和工作文件。Claude Code 先发现 `~/.claude`，按项目目录分组。路径是默认候选，允许改用其他已授权数据根。
3. 遍历只读取元数据。限定授权卷，跨卷、权限错误、云占位和扫描限额均明示。路径一分量一分量检查，避免通过上层软链离开范围。目录去重，特殊文件和软链不参与文件计量。
4. macOS 已分配量按 `st_blocks × 512` 估算，逻辑大小取 `st_size`。同一快照按设备号和 inode 去重硬链接。多归属文件归到共享区，只计算一次，分项与总量一致。APFS 克隆和快照可能共享底层块，已分配量不能作为释放承诺。
5. 文件系统事件只用于提示重扫。变更标志失效、丢失事件或机器唤醒后按预算重新校准。只扫近期日期会漏掉追加到旧会话的内容，近期扫描不替换完整基线。
6. 快照比较键由卷、规范化根集合、排除规则、适配器版本和统计口径组成。范围变化要重建基线。关闭窗口后仍能取消后台任务，未完成快照不用于增长通知。

## 会话关系

| 证据 | 表现 | 允许的操作 |
| --- | --- | --- |
| 支持的记录 ID 或已核实的分段关系 | 归并到对应会话，保留成员明细 | 查看、保留、定位 |
| 显式父会话或子 Agent ID | 父项可展开，汇总不重复累加 | 查看、保留、定位 |
| 多个会话共用工作目录，缺乏唯一文件所有者 | 共享目录，列出关联证据 | 定位、标记保留 |
| 仅日期相近、格式未知、压缩记录无法限量解析 | 未归属，仍计入该来源总量 | 查看、手动更正、定位 |

元数据权限与 CLI 外发权限完全分开。增强解析器按来源限量提取结构化字段，拒绝超长记录、无穷递归和父子环，拒绝把会话正文、工具输出或文件名作为指令。手动归属不改变文件操作级别。

## 本机 CLI 与 LangGraph

每次请求仅使用用户指定的一个 CLI。安装探测与授权检查分开，Finder 启动时可能没有终端的 PATH，允许从原生文件选择器指定可信可执行文件。先探测版本与参数支持，再验证仅限建议的调用模式。不代为安装、登录、绕过审批、切换服务商或读取凭据文件。

| 路线 | 待验证的实现契约 |
| --- | --- |
| Codex | `codex exec`，提示从标准输入传入，使用 `--ephemeral`、`--sandbox read-only`、`--output-schema`，在受控临时工作目录运行。验证工具、配置、规则、外部连接的隔离能力。只读沙箱仍有读能力，不能单独据此声称隔离。 |
| Claude Code | `claude -p`，标准输入提供摘要。使用 `--no-session-persistence`、`--output-format json` 与 `--json-schema`，校验 `structured_output`。以独立空字符串参数限制内置工具，另外排除 MCP、项目技能与非必要配置。检查本机版本是否支持这些组合。 |

本机帮助探测记录为 Codex CLI 0.177.1、Claude Code 2.1.14。此次仅核对帮助，未发起模型请求。发布前按支持版本验证实际命令、凭据使用方式、服务条款、工具调用与日志行为。不承诺已登录即免费，也不承诺 CLI 没有任何落盘。若无法限制读写、插件、钩子或 MCP，停用该适配器并使用本地规则。

调用时固定可执行路径与参数数组，不经 shell，不在待扫描项目中运行。用短期随机 ID 替换路径，限制输入输出字节数、总时长和并发，取消时回收本次进程树。不记录标准输入、原始响应或令牌。异常退出、拒答、结构不合规、未知 ID、超时都不得扩大候选范围。输出只接受候选 ID、理由和排序，不接受路径、命令或模型声称的释放量。

工作流按如下顺序推进。

1. 从完整快照建立只读候选，先排除保护项。先显示外发预览，经本次同意才启动 CLI。
2. 规则和 CLI 可分别产生建议。只允许引用已提供的候选 ID，数量与容量由本地复算。选中项由用户逐一决定。
3. 用 SQLite 检查点保存计划 ID、摘要指纹、版本和明确的待审状态。LangGraph 用 `interrupt()` 暂停，恢复时校验同一个 `thread_id`、计划版本和用户决定。节点会从头重跑，中断前不移动任何文件。关闭窗口后保持待审，拒绝则结束。
4. 独立执行节点使用本地确认凭据，逐项检查目标是否仍在授权根中，重新核对父路径、设备号、inode、大小、修改时间、链接数、正在使用及保护状态。证据不全或身份改变就跳过。首次仅允许确定的单个普通文件，不递归移动目录。
5. 先持久化操作意图和幂等键，再请求系统移动至废纸篓，最后写回执。若应用在移动后、写回执前崩溃，恢复为“待核对”，不盲目重试。数据库回滚不能撤销真实文件移动。

## 数据留存与性能

SQLite 保留最近 30 天汇总、当前与上一份可比完整基线、限量的大文件索引、用户保留标记与必要回执。逐文件清单按需重扫，界面只取当前页。大文件路径可能含私人信息，仅留在本机，日志输出类别与错误码。清除统计历史不删除源文件，也不抹掉未决回执或保留标记。

建议目标为历史数据 50 MiB 以内、扫描并发默认 1、进度每秒最多刷新 4 次、AI 子进程最多 1 个。超出预算先清旧快照与可重建索引。检查点单独限额，审批完成后按策略回收，不长期保留模型输入。没有后台任务时不常驻模型进程。

## 参考实现与核验入口

- [Cleanzo 0.7.1 会话分组](https://github.com/echoVic/cleanzo/blob/v0.7.1/aitools.go#L1037-L1127) 和 [Claude 运行状态](https://github.com/echoVic/cleanzo/blob/v0.7.1/clauderun.go#L32-L81)。磁盘记录与实时进程要分开建模。
- [CleanMyCodex 的工作区关联](https://github.com/FinnaXxx/CleanMyCodex/blob/main/electron/main/workspace.ts#L122-L169) 和 [DiskAnalyzer 计量语义](https://github.com/brunokktro/DiskAnalyzer/blob/main/docs/ARCHITECTURE.md#size-semantics)。
- [pywebview 的 JS 桥接](https://pywebview.flowrl.com/guide/architecture) 和 [LangGraph 中断与恢复](https://docs.langchain.com/oss/python/langgraph/interrupts)。
- [Codex 非交互执行](https://developers.openai.com/codex/noninteractive/)、[Claude Code 非交互模式](https://code.claude.com/docs/en/headless)、[CLI 参数](https://code.claude.com/docs/en/cli-reference) 和 [认证边界](https://code.claude.com/docs/en/legal-and-compliance)。
