# AgentDisk 技术架构

macOS 版已接入磁盘管理、旧任务检查、应用卸载和扫描后自动分析。本文也记录增强关联与后台调度等后续设计。当前运行方式和限制见 [README](../README.md)。先用 Intel Mac 做打包与资源测试，Apple Silicon 独立验证。Windows 暂不列为已支持的平台。

## 进程与职责

| 组件 | 生命周期 | 职责 |
| --- | --- | --- |
| Vue 3 + TypeScript | 打开窗口时 | 本地界面、列表分页、详情检查器、确认页。只加载应用内资源。 |
| Python + pywebview | 应用启动后 | 调用系统 WKWebView，维护扫描范围、策略、SQLite 写入和窄接口。基础功能不启动 FastAPI、模型服务或常驻 HTTP 后端。 |
| 原生菜单栏 | 在应用内开启时 | 主进程用一个可取消的计时器采样整机资源。主窗口隐藏时保留界面状态，不启动额外服务。 |
| 扫描任务 | 同时最多一个 | 后台线程流式遍历，批量更新统计，定期检查暂停或取消，前端仅接收汇总与当前页。若实测拖累界面，再隔离为短时进程。 |
| 清理建议 | 获得授权且存在候选项时 | 单独的工作线程启动用户选择的本机 CLI 或 ACP 适配器。请求结束、取消或超时就回收子进程。 |
| 文件操作模块 | 点击原生一键清理，或确认手动操作后 | 从本地清单找回目标，复核并逐项移入废纸篓，记录回执。模型和渲染页面都没有任意路径删除接口。 |
| 可选系统调度（规划） | 用户开启后 | 定时按需启动无窗口检查任务。没有运行任务时允许主程序完全退出。禁用时注销调度，避免托盘和系统任务重复触发。 |

基础安装包用 Python 标准库实现 CLI 和 ACP 调用。应用不内置 Node.js、Agent CLI、适配器或 LangGraph。常规扫描、清理和卸载不依赖外部模型。

## macOS 菜单栏

`App/statusbar.py` 使用 [NSStatusBar](https://developer.apple.com/documentation/appkit/nsstatusbar) 和原生菜单。`NSTimer` 在主循环的通用模式运行，菜单展开时仍能更新，允许系统合并相邻唤醒。采样值只用于原生界面，WebView 只收发菜单栏可见性和关闭窗口行为两个布尔值。显示内容、仅显示图表、刷新间隔和这两个开关保存在独立的本机偏好域。

`App/gauges.py` 通过 [NSImage 的矢量绘制回调](https://developer.apple.com/documentation/appkit/nsimage/init(size:flipped:drawinghandler:)) 绘制模板图像，由菜单栏决定前景色。百分比预留固定宽度，显示内容未变时复用原图。菜单展开后，原生 `NSView` 绘制内存环、CPU 柱形图和磁盘可用空间条。CPU 序列只在内存中保存最近 16 个采样位置，顶部取最后 8 个。关闭监测、切换间隔或系统唤醒时清空序列，缺失值保留空位。

`App/metrics.py` 通过 Mach 计数器读取页数和 CPU 时钟。内存按匿名页扣除可清除页，再加联动页和压缩器实际占用页估算。乘以系统页大小得到字节数，统计口径参考 [Apple 的内存分类](https://support.apple.com/zh-cn/guide/activity-monitor/actmntr1004/mac)。CPU 取相邻两份时钟增量中的非空闲比例，唤醒后重新建立基线。磁盘只查询数据卷容量，不遍历目录。

关闭窗口时只在启用后台运行且菜单项可见时隐藏应用。退出命令及系统注销仍经过原有应用委托。停用或退出时使计时器失效、移除菜单项并释放 Mach 端口。

## macOS 窗口

`App/chrome.py` 把 WebView 限定在正文区域，使用 AppKit 按钮承载导航、搜索、扫描和一键清理。窗口侧栏独立于网页。原生控件向 Vue 发送固定动作，页面通过 WebKit 消息回传当前页、安全文件数、可用的清单凭据、扫描与弹层状态、外观和透明度偏好。消息不包含文件路径、会话文本或用户输入。

`UI/scripts/icon.mjs` 从 `UI/artwork/AppIcon.png` 生成 Finder 和 Dock 使用的十种尺寸。侧栏、菜单面板和网页预览单独使用 `UI/artwork/AgentDisk.png`，网页只内嵌 64 像素的小图。`App/artwork.py` 分别缓存两套图标和系统符号，为不同宽度的符号分配固定的绘制区域，使同组标题左侧对齐。

`App/materials.py` 先检查系统辅助功能和用户偏好，再检查运行系统及公开 API。支持时将真实控件交给 `NSGlassEffectView.contentView`，相邻的两个工具按钮放在 `NSGlassEffectContainerView` 内。旧系统只让侧栏的 `NSVisualEffectView` 透光，文字和按钮保持完整不透明度。参见 [Apple 的 AppKit 玻璃接入示例](https://developer.apple.com/videos/play/wwdc2025/310/)。

`UI/src/App.vue` 维护唯一的会话搜索弹层。工具栏与 ⌘F 共用入口，应用名称筛选与会话搜索复用 `SearchField.vue`。弹层打开时，下层页面进入 `inert` 状态并暂停独立滚动层，避免 WebKit 绕过滤镜直接合成文字。`UI/src/SheetLens.vue` 只在搜索或设置弹层打开时生成圆角边缘的折射方向和模糊范围。SVG 滤镜先模糊页面采样，再做位移。搜索结果改变尺寸时同步替换滤镜，等新贴图解码后再显示透明表面，避免旧文字穿出。降低透明度或增强对比度时停用。桌面测试在内存里检查测试页面的边缘位移，以及明暗模式下搜索列表缩放前后的条纹对比度，不捕获桌面。

Vue 首页使用 [LiquidGlass-Vue](https://github.com/TuDouPn/LiquidGlass-Vue) 的 `GlassCard`、`GlassTabs` 和 `GlassButton`。容量环的数字排除在背景采样之外，控件共用 WebGL2 渲染器，卡片和按钮关闭 `live`。缺少 WebGL2 时回退到 CSS。系统增强对比度、降低透明度或应用内关闭透光时卸载首页玻璃组件。组件随单文件网页交付，相关 MIT 和 Apache-2.0 许可放在应用资源的 `Licenses` 目录。

## 已接入的本机数据通道

`App/bridge.py` 使用独立的 `agentDiskData` 通道。桌面页面只加载内嵌资源，桥接检查主框架、页面地址和每次启动生成的随机凭据。原生目录选择器传入自选路径。前端可以回传当前快照的不透明 ID、筛选条件、别名和选择，不接受路径或命令作为操作目标。单个工作线程管理扫描、查询和 SQLite 事务。常规列表每页 50 条，图片每页 12 组或 12 张，活动每页 30 条。

`App/entries.py` 在 macOS 按 [getattrlistbulk](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/man/man2/getattrlistbulk.2) 批量读取目录项，接口不可用时使用 `os.scandir`。目录以不跟随链接的描述符逐层打开，限制为同一卷、最多 100 万个目录项、96 层及 10 分钟。中断保留上次报告，达到限额的部分结果不用于增长比较。

`App/catalog.py` 用临时 SQLite 索引保存目录和会话成员，结束时关闭。只在 `App/journal.py` 的本地数据库保存来源汇总、范围摘要、别名、保留标记和操作回执。完成的扫描才会替换当前结果。扫描期间未读取文件内容，文件定位会重新检查文件标识。

### 启动检查与风险分级

`App/safe_cleanup.py` 启动时先检查 `App/storage.py` 里的固定缓存位置。网络缓存匹配 `~/Library/Caches/com.openai.codex/fsCachedData` 下的 UUID。浏览器缓存只认 `~/Library/Application Support/Codex` 或 `~/Library/Caches/Codex/Default` 下的 `Cache/Cache_Data`、`Code Cache/js` 和 `Code Cache/wasm`，文件名必须符合已知散列和后缀格式。两次扫描共用规则，要求同卷、当前用户、单链接普通文件、有已分配块且至少 24 小时未写入。启动检查限 5 万目录项，按 750 毫秒预算检查进度。遇到超限或不可信的目录时，等待完整索引。

`App/risk.py` 在索引建好后生成风险分级。符合条件的可重建缓存为安全项，未受保护的历史日志需谨慎，合格的旧任务工作文件为高风险。各根目录扣除这些文件后的其余已统计数据全部受保护。分开核算全部、Codex、Claude Code 三种范围。硬链接只计算一次，归入共享数据。目录标签描述内容，无法凭目录标签移走整个目录。明细按需分页，保留会话时同步更新日志分级。模型输出无法添加候选项。

### 用途分析与任务生命周期

`App/insights.py` 在遍历期间按来源和用途统计已分配块，向临时目录索引写入分类。每个文件只落入一个用途，目录和各个建议的数字不能参与二次加总。工作目录中的图片、视频、音频和源码占用按扩展名归纳，仅用于解释。风险分级由 `RiskIndex` 独立计算。

`UI/src/insights.ts` 把这些统计整理为直接打开核对列表或只读明细的建议。保留任务只写入日期、任务名和目录身份组合的本地摘要。修改标记会使旧审核凭据失效，并重新计算风险分级。任务不受用户保留标记约束后，仍要通过目录、时间、文件身份等核对。

### 连续图片与原图预览

`App/pictures.py` 复用扫描时的目录、文件名、已分配块和版本。每个工作目录遍历完即处理连续编号，固定其他字段，断号或同一编号有歧义时切断。只保留至少 30 张的序列。多维编号优先长序列，同一文件只计一组。默认生成目录下的图片单张索引。两个入口合计最多 5 万张，达到上限后结果仅供查看。扫描和分析都不解码图片，分析只增加固定的数量与容量统计。

`App/picture_review.py` 只接受当前页签发的 ID 与图片位置。按需读取前后通过 `App/storage.py` 校验目录链、打开的文件描述符和原路径的版本。`App/thumbnails.py` 在独立自动释放池中调用 macOS ImageIO，限制原图字节数、像素和格式。重绘后返回最大边长 256 或 768 像素的 JPEG，避免把原图、元数据和文件 URL 交给 WebView。预览凭据只保留在当前页，切换页面或快照失效。

近期任务能手选单组停写至少 5 分钟的独立图片。需要成功预览首、中、末三张，手动勾选并经原生确认。检查任务保留状态、交付目录身份、组内文件以及相邻编号变化。独立的共享硬链接会阻止整目录移除，但不会挡住同目录里无关的单链接图片组。生成原图按张核对，要求已预览且图片及匹配的会话至少 24 小时未写入。以上文件不进入缓存清单，通用目标接口不能拆选图片组。

`App/targets.py` 预检时对同一目录复用打开的描述符，按参数长度分批核实占用。单项存疑时整批跳过。真正移动时逐个重新打开父目录并核实身份。整组的路径先写为待核对，连续图片每 50 条提交一次结果。清理中断保留已提交的回执，其余逐项核对，不自动重试。

### 仅按需比对媒体

`App/media.py` 只在内建的 Codex 日期任务下的 `work`、`tmp`、`outputs` 及 `~/.codex/generated_images/<UUID>` 索引受支持的媒体。按逻辑长度筛选同大小文件，门槛为 1 MiB，上限为 5 万份。排除隐藏路径、非当前用户文件、硬链接、符号链接、云端占位、自定义数据根和无已分配块的文件。

默认只核对同一可复核任务的工作副本和同大小交付物。完整比对另行发起。原生授权后才打开媒体描述符，以 1 MiB 为单位计算 SHA-256，分块检查取消信号。打开前后核实路径、身份、长度、修改时间、元数据变化时间及链接数。计算结果仅用于本次进程内的分组。分组、组内文件分别按 50 项分页。只有同任务的交付文件仍在且内容一致，才开放对应工作副本。执行前按任务复查整棵目录的最近写入时间。每次移动前重新核实工作副本和交付物的版本、位置以及原路径是否受保护。

### 操作授权与回执

一键清单保存在后端，按来源签发独立的随机凭据。AppKit 按钮点击后签发与当前清单绑定、三秒内有效的一次性授权。桥接核对两者后中断尚未完成的首次扫描，再在同一个工作线程执行。完整索引恰在点击期间完成时，只有缓存集合、父目录链、文件版本和占用全部一致才沿用原凭据。页面无法通过这一入口指定路径、等级、文件 ID 或工作目录。完成后复扫，忽略旧扫描结果，不自动触发第二次模型请求。

手动选择和卸载通过 `App/library.py` 生成两分钟内有效的单次核对清单，需原生弹窗确认。两种清理流程都先写入待核对回执，再由 `App/cleanup.py` 核实父目录链、类型、所有者、文件标识、时间、大小、链接数和打开情况。通过 [FileManager 的废纸篓接口](https://developer.apple.com/documentation/foundation/filemanager/trashitem(at:resultingitemurl:)) 逐项处理，返回位置需与原文件标识相符。无法确认的结果保留为待核对，不自动重试。

一键操作按系统命令参数长度拆分，每批最多 512 项。macOS 的 `lsof` 部分命中时，保留检测到的占用项，再单独核对其余路径。无法核实时跳过。每批结果写入同一次操作，进程中断时未提交的项目保持待核对状态。一键操作中跳过、失败和待核对的路径仅在下一次复扫中从候选项移除，归入已保护。之后重新扫描再按文件状态判断。操作记录按整次操作汇总，逐项结果每页最多 50 条。

## 当前本机接口

| 操作 | 权限和边界 |
| --- | --- |
| `boot`、`cleanSafe` | 启动只返回容量、上次汇总和本次安全清单摘要。一键操作只接受清单凭据与原生点击授权。 |
| `scan`、`choose`、`forget`、`cancel` | 自选目录只能来自系统选择器。自选数据保持只读。 |
| `items`、`sessions`、`edit`、`reveal` | 仅使用快照绑定的条目 ID 和会话 ID。本地别名与保护设置不写回 Agent 文件。 |
| `sessionExcerpt`、`setSessionPreviews` | 自动摘录只接受一条当前快照的会话令牌。关闭后后端拒绝读取，清除已有摘录并保存开关。 |
| `summarizeSessions`、`clearSessionBriefs` | 可选的本页批量摘录单独请求原生许可。清除摘录不影响原生索引中的标题和时间。 |
| `previewSession` | 仅接收一个会话令牌。后端重建全部已识别的记录清单，沿用一次性确认凭据。无法交给通用目标接口拆选。 |
| `candidates`、`preview` | 默认排除最近 24 小时写入的文件。按来源和风险级别筛选可重建缓存或可选日志。候选 ID 和展开后手动勾选的任务目录 ID 合计最多 50 项。 |
| `tasks`、`inspectTask`、`releaseTasks` | 后端默认排除最近 7 天的任务，独立交付目录有文件的可选任务优先，再按可核对占用降序分页。展开指定任务才逐项复核工作目录。收起、翻页或离开时释放检查凭据。 |
| `picturePage`、`pictureThumbnail`、`releasePictures` | 内建分类、页凭据、当前图片或组 ID、组内位置与预览尺寸。离开时释放。 |
| `previewPictures` | 只接收一组连续图片或当前页手选的生成图片。后端核对预览范围并生成一次性清单。 |
| `timeline`、`pinTask` | 只接收当前任务 ID 或分页参数。保留标记写入应用自身数据库。 |
| `compareMedia`、`mediaPage`、`mediaMembers`、`releaseMedia` | 只接受当前快照及固定比对范围，原生确认后读取。后续调用按比对凭据分页或释放，移动仍需手动勾选和单独确认。 |
| `applications`、`inspectApp`、`revealApp` | 枚举第三方应用时生成短期 ID，核对应用时再次读取应用包标识。 |
| `revealInspected`、`previewTargets` | 只接受本次展开的检查凭据、行号或候选 ID。受保护项只能定位。 |
| `confirm`、`decline` | 确认或撤回手动清单，执行需要原生弹窗批准。 |
| `history`、`receipts` | 分页读取操作汇总和单次操作明细。 |
| `agentStatus`、`agentConfigure`、`agentInstall`、`agentCheck` | 探测可执行文件，原生确认授权或安装。连接测试只做握手。 |
| `agentAnalyze`、`agentCancel` | 分析只接收当前快照 ID 和是否主动请求授权，后端调用 `adviceSummary` 生成固定统计。取消会停止本轮子进程。 |

桥接不接受用户输入的文件路径、脚本、任意命令或自由格式提示词作为操作目标。

### 旧任务与应用卸载

`App/tasks.py` 只从内建的 Codex 工作根查询带有效日期、有独立 `outputs`、且至少一个 `work` 或 `tmp` 含文件的任务。比较目录日期和整棵任务树的最近写入时间。扫描时同步标记仓库、嵌套交付目录、共享硬链接、自定义数据根重叠、其他用户数据和读取异常。待核对体积扣除这些目录，近期任务可在占用列表中查看和标记保留。展开时重新确认任务及 `outputs` 身份。只有直接子目录 `work` 和 `tmp` 可以进入选择，含 `.git`、`output`、`outputs` 或其他用户数据的目录受到保护。

`App/applications.py` 按需从系统与个人应用目录枚举第三方应用包，最多进入一层厂商目录。只读取不超过 2 MB 的常规 `Info.plist`。系统图标缩略图的总传输量限制为 1 MiB。排除 Apple 应用和 AgentDisk。应用运行中、标识符冲突或检测到专用卸载程序时停止卸载。通用规则只允许处理当前用户 Library 中与应用标识符和已知后缀精确匹配的位置。同名目录和沙盒容器只做定位。

Codex 以 `com.openai.codex` 识别，支持名称为 ChatGPT 的组合应用。运行中只返回已知位置和可用的扫描统计，不创建可选目标。退出应用和同一用户的 Codex CLI 后，通过系统 `codesign` 检查应用签名、标识符和开发团队，再开放固定的桌面数据、运行时、缓存、日志以及单独勾选的 `~/.codex`。独立 CLI、通知容器和 `~/Documents/Codex` 不参与卸载。与自定义 `CODEX_HOME` 重叠的专属数据路径受保护。只在已核对的个人目录和桌面数据目录内部允许随目录移走退出后遗留的 Unix 套接字。程序不打开或连接套接字。

`App/targets.py` 逐级打开目录，检查卷、类型、云占位和身份。用元数据及相对层级构造 SHA-256 指纹，不读普通文件正文。单个目标最多检查 30 万项、96 层或 25 秒。根链接不允许，内部链接作为链接本身处理，不跟随指向外部的目标。缓存与多个任务可共用一次原生确认。确认后逐组重新检查，每个任务都在移动前复验所选目录的内容和占用，再逐项复查身份。文件沿用正数索引 ID，检查过的目录在本次操作内分配不同的负数回执 ID。应用本体必须在清单中且先移动，任何一项未完成就停止后续操作。已经移走的项目保留逐项回执，不自动回滚或重试。

本体已移走时，最近一次 Codex 卸载的失败和跳过项目可在回执有效期内复查。复查先用回执过滤内建固定位置，再核对原元数据指纹，不使用数据库中的路径直接构造操作目标。已处理、待核对或未勾选的项目不会加入复查。发现重新安装、CLI 启动或数据变化时停止相应操作。复查必须重新勾选、预览并通过系统确认。

## 目录适配与计量

1. 使用 provider 描述发现根、记录布局版本、归属证据、保护原因。通过平台接口获取卷信息、原生文件标识、云文件状态和本机废纸篓能力。用户自定义根与默认根合并，避免重入。
2. Codex 先发现 `~/.codex`、`~/Documents/Codex`、`~/.cache/codex-runtimes` 及明确属于 Codex 的应用支持目录。单列当前记录、归档、生成资源、工作树、运行时和工作文件。Claude Code 先发现 `~/.claude`，按项目目录分组。路径是默认候选，允许改用其他已授权数据根。
3. 遍历只读取元数据。限定授权卷，跨卷、权限错误、云占位和扫描限额均明示。路径一分量一分量检查，避免通过上层软链离开范围。目录去重，特殊文件和软链不参与文件计量。
4. macOS 已分配量按 `st_blocks × 512` 估算，逻辑大小取 `st_size`。同一快照按设备号和 inode 去重硬链接。多归属文件归到共享区，只计算一次，分项与总量一致。APFS 克隆和快照可能共享底层块，已分配量不能作为释放承诺。
5. 文件系统事件只用于提示重扫。变更标志失效、丢失事件或机器唤醒后按预算重新校准。只扫近期日期会漏掉追加到旧会话的内容，近期扫描不替换完整基线。
6. 快照比较键由卷、规范化根集合、排除规则、适配器版本和统计口径组成。范围变化要重建基线。关闭窗口后仍能取消后台任务，未完成快照不用于增长通知。

## 会话关系

依据 [Codex 的记录命名约定](https://github.com/openai/codex/blob/main/codex-rs/rollout/src/rollout_file_name.rs)，单标识和双标识文件统一使用第一个 UUID 归并会话。对照同一数据根的生成图片与附件目录，或 Claude Code 同项目的工具输出目录，仅提供明确 ID 的关联入口。多个 Claude Code 项目使用同一标识时不关联项目外的文件历史。同一 Codex 标识同时存在于多个根时也不关联。关联目录只做定位，不计入会话记录大小。

| 证据 | 表现 | 允许的操作 |
| --- | --- | --- |
| 支持的记录 ID 或已核实的分段关系 | 归并到对应会话，保留成员明细 | 查看、保留、定位、本机摘录，单独确认移走本地记录 |
| 同项目目录内的 Claude Code 子会话记录 | 归入主会话，不提取子会话正文 | 查看、定位，清理主会话时一并列明 |
| 多个会话共用工作目录，缺乏唯一文件所有者 | 共享目录，列出关联证据 | 定位、标记保留 |
| 仅日期相近或命名不匹配 | 未归属，仍计入该来源总量 | 查看、定位 |

磁盘扫描只记录会话文件和索引的元数据。首次查询会话或搜索时，`App/session_index.py` 把有明确归属的会话与本机索引匹配。标题、时间和父子关系保留至下一次成功扫描或退出。已有别名优先，详情保留原名。全局搜索按名称直接命中、名称部分匹配和其他线索排序，避免子智能体盖过所属会话。

- **Codex** 使用默认目录下版本号最大的 `state_N.sqlite`。通过 [SQLite 只读连接](https://www.sqlite.org/uri.html)按已扫描 ID 查询至多 2 万条记录。先核实目录、所有者、文件身份和伴随文件。已有 WAL 和共享内存时读取一致的已提交快照。无伴随文件时使用 `immutable=1`，结束后检查版本，文件有变化则放弃结果。伴随文件不全、出现链接、数据库忙或损坏时回退至名称索引。
- 根据 [Codex 的会话字段](https://github.com/openai/codex/blob/main/codex-rs/state/src/runtime/threads.rs)，分页会话优先采用 `name`，缺失时使用[追加式名称索引](https://github.com/openai/codex/blob/main/codex-rs/rollout/src/session_index.rs)和 `title`。旧格式优先使用 `title`。名称索引只从末尾反查 2 MiB、至多 2 万行。不会把改名时间当成对话时间。子智能体仅按明确的父子关系显示所属会话，不能据此扩大清理范围。
- **Claude Code** 按项目与 ID 对应 `sessions-index.json`。每份至多 2 MiB，累计至多 32 MiB。预览主记录时也识别 [Claude Agent SDK 使用的两类标题](https://github.com/anthropics/claude-agent-sdk-python/blob/main/src/claude_agent_sdk/_internal/sessions.py)，自定义标题优先于自动标题。未读取的对话不参与正文搜索。
- 会话创建与活动按来源读取，兼容 Unix 秒、毫秒和带时区的 ISO 日期。Codex 最近活动优先用 `recency_at_ms`，其次采用更新时间。缺少索引时间时，详情可以使用匹配 ID 的创建事件、完整记录的首末消息时间，或明确标注的文件修改时间。保留和清理复核始终使用实际文件状态。

自动摘录开启时，只有当前可见详情在选中稳定 120 毫秒后请求一条本机摘录。切换、隐藏、弹窗和重扫会取消等待或忽略迟到的结果。批量操作单独确认，最多接受 50 个互不重复的当前快照令牌。关闭开关会清空摘录，设置写入 AgentDisk 自身数据库。摘录缓存上限 1,000 条，不写入 SQLite、别名或分析请求。

`App/session_records.py` 只取最早和最近写入的主记录。读取前后逐级核对目录标识、文件描述符及名称对应的版本。普通记录先读首尾各 32 KiB，缺少有效消息才扩大到各 512 KiB。Zstandard 只读开头，压缩输入上限 2 MiB，解压输出最多 1 MiB 加 1 字节截断探针。每个采样区最多处理 5,000 条 JSON 事件，单行超过 256 KiB 跳过。

`App/session_brief.py` 只提取白名单角色的文字，排除工具事件、思考块、图片和已知指令包装。识别到 Codex 分支边界时丢弃之前的父会话片段。部分密钥、网址、路径和邮箱会被遮盖，结果仍视为私人信息。解析失败仅显示原因，截断时标注片段，不推断任务完成度。取消批量操作则整批不发布。

删除记录和查看摘录相互独立。仅按扫描时已核实的组生成清单。保留、五分钟内有写入、来源不明、自定义根、仅剩子记录、扫描达到上限或单组超过 50 份记录时不生成计划。选中会话内任一文件预检失败则整组跳过。原生确认后逐项复查，系统移动中断则停止并留下回执。不写原应用的数据库、索引、云端或整个项目目录。此操作没有调用会连同派生会话永久删除的 [Codex thread/delete](https://developers.openai.com/codex/app-server/#delete-a-thread)。

## 扫描后自动分析

操作完成后 `outcome` 按该次操作的回执汇总数量，只对状态为 `moved` 的项目合计移入量。用户可直接留在首页查看复扫结果。

`UI/src/library.ts` 将分析状态绑定到扫描结果。启动与手动快速扫描完成后，先展示本地清单，再异步请求分析。切换页面不重发。取消、重新扫描或保护范围变化后，旧请求不能覆盖当前结果。清理后的复扫、自选目录变动不触发新推理。

`App/planner.py` 只接受 Python 从快照计算的固定汇总。先探测 Codex，其次 Claude Code。首次扫描只展示可用入口。用户点击分析按钮后才询问授权，可选择仅本机、仅本次或自动分析。持久偏好只记录分析方式。仅本次授权用完后不会为新摘要自动发起请求。最近一次汇总的哈希和建议只保存在进程内。没有可选项目时不请求模型。

`App/cli_profile.py` 为每次 CLI 调用创建临时 HOME 和独立工作目录。Codex 的 [全局指令](https://developers.openai.com/codex/guides/agents-md/) 和技能可以独立于项目指令加载，因此还会隔离 `CODEX_HOME`，禁用内置技能和技能说明。若存在用户所有的常规[登录文件](https://developers.openai.com/codex/auth/)，仅在私有临时目录创建符号链接供 CLI 使用。AgentDisk 不打开或复制凭据。调用结束时清除临时配置。

Codex 的本机配置只提取模型名称和使用 OpenAI 登录的连接选项，排除工具、钩子和自定义端点。可继承 macOS 上无用户名和密码的本机回环 HTTP 代理。不会转发宿主 API Key 或改写用户配置。CLI 仍可能自行加入临时工作目录和日期。`Tests/codex_loopback.py` 用模拟的 Responses 服务检查实际请求。

- 使用 [Codex 非交互执行](https://developers.openai.com/codex/noninteractive/) 时，指定 `--ephemeral`、`--ignore-user-config` 和只读沙盒，关闭记忆、项目说明、Shell、联网搜索与子 Agent。用 JSON Schema 限定返回字段。
- 使用 [Claude Code CLI](https://code.claude.com/docs/en/cli-reference) 时，指定 `-p` 和 `--no-session-persistence`，禁用工具、额外 MCP 服务和自动记忆。两个 CLI 均在独立临时目录接收标准输入，不使用会话恢复参数。调用方不记录对话，服务商仍可能记录请求。
- 只提交固定说明和两种来源的分类数量、占用。可重建缓存、历史日志、可核对工作区、受保护工作区和近期工作区分开统计。可提供待核对会话数、同大小媒体数和各用途的占用，排除原始文件名、目录 ID、内容和指纹。CLI 标准输出限制 16 KiB，忽略错误流。仅采用 `focus` 和 `reason` 两个字段，校验类别有候选项且理由是短文本。渲染时只显示建议，不生成操作目标。
- CLI 与 ACP 共用一个工作线程。单次分析最长 90 秒。超时、手动停止、提供方不可用或响应无效时仍保留本机清单，不自动改用另一提供方。

## 可选的 ACP 客户端

`App/advisor.py` 通过标准输入输出运行 [Codex 适配器](https://github.com/agentclientprotocol/codex-acp) 或 [Claude Agent 适配器](https://github.com/agentclientprotocol/claude-agent-acp)。只探测用户常用安装目录、Homebrew、nvm 和应用私有目录。启动不执行 shell 配置，不转发宿主的 API Key、`NODE_OPTIONS` 或原工作目录。适配器仍以当前用户身份读取自身配置和登录状态，可能连接服务商并产生本地记录。这一权限边界不等同于操作系统沙盒。

- 安装须经原生确认。npm 在私有临时目录安装固定版本，禁用安装脚本，使用临时下载缓存并验证入口未越出安装目录。CLI 版本满足当前适配器要求时省略可选二进制依赖，按需传递 `CODEX_PATH` 或 `CLAUDE_CODE_EXECUTABLE`。CLI 不兼容时保留适配器配套依赖。
- 连接测试仅执行 [ACP v1 初始化](https://agentclientprotocol.com/protocol/v1/initialization)。分析使用[独立临时目录的会话](https://agentclientprotocol.com/protocol/v1/session-setup)，不注册 MCP 服务，不声明文件或终端能力。优先选择 `read-only`，其次 `plan`，无可用模式则不发摘要。收到权限申请一律取消，其他反向请求一律拒绝。
- 发起[单轮提示](https://agentclientprotocol.com/protocol/v1/prompt-turn)时复用相同的聚合输入和结构校验。只读取当前 ACP 会话的文本块。单轮响应总量上限 4 MiB，文本最多取 8,000 个字符。握手上限 20 秒，下载上限 10 分钟。

## 数据留存与性能

逐文件索引仅存在于当前运行期。SQLite 在启动时清理超过 30 天的扫描汇总和操作回执，保留会话别名和保护状态。旧版本回执兼容迁移为文件清理记录。应用不把模型提示词或回复写入操作记录。

建议目标为历史数据 50 MiB 以内、扫描并发 1、进度每秒最多刷新 4 次。适配器安装体积、Agent 运行内存和 WebView 辅助进程开销单独测量。

## 参考实现与核验入口

- [Cleanzo 0.7.1 会话分组](https://github.com/echoVic/cleanzo/blob/v0.7.1/aitools.go#L1037-L1127) 和 [Claude 运行状态](https://github.com/echoVic/cleanzo/blob/v0.7.1/clauderun.go#L32-L81)。磁盘记录与实时进程要分开建模。
- [CleanMyCodex 的工作区关联](https://github.com/FinnaXxx/CleanMyCodex/blob/main/electron/main/workspace.ts#L122-L169) 和 [DiskAnalyzer 计量语义](https://github.com/brunokktro/DiskAnalyzer/blob/main/docs/ARCHITECTURE.md#size-semantics)。
- [pywebview 的 JS 桥接](https://pywebview.flowrl.com/guide/architecture) 和 [Apple 应用卸载说明](https://support.apple.com/zh-cn/102610)。
- [Codex 非交互执行](https://developers.openai.com/codex/noninteractive/)、[Claude Code 非交互模式](https://code.claude.com/docs/en/headless)、[CLI 参数](https://code.claude.com/docs/en/cli-reference) 和 [认证边界](https://code.claude.com/docs/en/legal-and-compliance)。
