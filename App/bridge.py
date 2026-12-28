"""A narrow WKWebView channel. Only AppKit work runs on the main thread."""

import json
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import AppKit as NS
import objc
from PyObjCTools import AppHelper

if __package__:
    from . import advisor, planner
    from .artwork import app_thumbnails
    from .library import Library, fields, require
    from .storage import Cancelled, Unavailable
    from .watch import Watcher
else:
    import advisor
    import planner
    from artwork import app_thumbnails
    from library import Library, fields, require
    from storage import Cancelled, Unavailable
    from watch import Watcher


CHANNEL = "agentDiskData"
AGENT_ACTIONS = ("agentCheck", "agentAnalyze", "agentConfigure", "agentInstall")


def project_panel():
    panel = NS.NSOpenPanel.openPanel()
    panel.setTitle_("添加项目或项目所在的文件夹")
    panel.setMessage_("可选择一个项目或包含多个项目的文件夹。找到项目后会在本机记住这个位置，随时可以移除。")
    panel.setPrompt_("查找项目")
    panel.setCanChooseFiles_(False)
    panel.setCanChooseDirectories_(True)
    panel.setAllowsMultipleSelection_(False)
    panel.setCanCreateDirectories_(False)
    panel.setResolvesAliases_(False)
    return panel


def readable_size(amount):
    value = float(amount)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            number = f"{value:.2f}" if value < 10 else f"{value:.1f}"
            return number.rstrip("0").rstrip(".") + " " + unit
        value /= 1024


class DataBridge(NS.NSObject):
    @objc.python_method
    def install(self, window):
        self.window = window.native
        self.web = window.chrome.web
        self.chrome = window.chrome
        self.secret = window.channel_secret
        self.home = window.data_home
        self.library = None
        self.worker = ThreadPoolExecutor(1, thread_name_prefix="AgentDisk")
        self.disk_worker = ThreadPoolExecutor(1, thread_name_prefix="AgentDisk-Volume")
        self.planner = planner.Planner(self.home, window.preferences, self.authorize)
        self.agent_worker = ThreadPoolExecutor(1, thread_name_prefix="AgentDisk-Analysis")
        self.agent_job = None
        self.closed = False
        self.picker = None
        self.cancel = None
        self.pending = 0
        self.watcher = Watcher(self.changed)
        self.web.configuration().userContentController().addScriptMessageHandler_name_(self, CHANNEL)
        NS.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self, "closing:", NS.NSWindowWillCloseNotification, self.window)

    def closing_(self, notification):
        if self.closed:
            return
        self.closed = True
        if self.picker:
            self.picker.cancel_(None)
        self.watcher.close()
        if self.cancel:
            self.cancel.set()
        if self.agent_job:
            self.agent_job.set()
        self.agent_worker.shutdown(wait=False, cancel_futures=True)
        self.disk_worker.shutdown(wait=False, cancel_futures=True)
        self.web.configuration().userContentController().removeScriptMessageHandlerForName_(CHANNEL)
        NS.NSNotificationCenter.defaultCenter().removeObserver_(self)
        self.worker.submit(self.cleanup)
        self.worker.shutdown(wait=False)

    @objc.python_method
    def cleanup(self):
        if self.library:
            self.library.close()

    @objc.python_method
    def changed(self, keys):
        if self.closed:
            return
        if self.cancel or self.pending:
            self.watcher.schedule(keys, 4)
            return

        def measure_dirty():
            changes = self.library.changes
            if changes.enabled:
                changes.refresh(keys)
                AppHelper.callAfter(self.send, dict(changes=changes.summary()))

        self.worker.submit(measure_dirty)

    @objc.python_method
    def send(self, data):
        if self.closed:
            return
        if "request" in data:
            self.pending -= 1
        if str(self.web.URL()) != "about:blank":
            return
        script = "window.dispatchEvent(new CustomEvent('agentdisk:data',{detail:" + json.dumps(data) + "}))"
        self.web.evaluateJavaScript_completionHandler_(script, None)

    @objc.python_method
    def confirm(self, rows, deadline):
        title = f"将选中的 {len(rows)} 项移入废纸篓？"
        warning = "不会清空废纸篓，磁盘可用空间可能不变。"
        if rows[0].get("kind") == "disk":
            title = f"将选中的 {len(rows)} 个磁盘文件移入废纸篓？"
            warning = "个人文件可能是唯一副本。同步文件的变更可能影响其他设备。缓存可能需要重新下载或构建。" + warning
        if any(row.get("kind") == "work" for row in rows):
            warning = "保留 outputs。工作目录可能有源码或唯一副本，移走后可能无法继续任务。" + warning
        if rows[0].get("kind") == "registered":
            title = "将选中的临时文件移入废纸篓？"
            warning = "Agent 登记的用途可能不准确。确认无需再用这些文件，保留 outputs 和未选择的内容。" + warning
        if rows[0].get("kind") == "dependency":
            title = "将选中的项目依赖或构建目录移入废纸篓？"
            warning = "目录中的手动改动也会移走。请先停止构建并确认可重新安装。项目清单和源目录会保留。" + warning
        if rows[0].get("kind") == "frame":
            title = f"将这一组 {len(rows)} 张连续图片移入废纸篓？"
            warning = ("编号连续只是线索。将移走整组，包括未预览的图片，可能影响重新渲染。"
                       "保留原目录、其他工作文件和 outputs。" + warning)
        if rows[0].get("kind") == "generated":
            title = f"将这 {len(rows)} 张生成原图移入废纸篓？"
            warning = "图片可能是唯一副本，相关会话中的原图链接可能失效。保留会话记录和附件。" + warning
        if rows[0].get("kind") == "duplicate":
            warning = "保留同任务的 outputs 副本。工作文件被移走后，脚本中的原路径可能失效。" + warning
        if rows[0].get("kind") == "transcript":
            title = f"将「{rows[0]['name']}」的本地记录移入废纸篓？"
            warning = (f"仅移动下面的 {len(rows)} 个记录文件。这段对话可能无法继续，原应用的索引可能仍显示标题。"
                       "不改项目、交付物、附件、数据库或云端记录。" + warning)
        if rows[0].get("kind") == "app":
            title = f"卸载 {rows[0]['name']} 并移走所选数据？"
            warning = "关联数据可能含偏好和个人内容。不会取消订阅或清空废纸篓。"
        elif rows[0].get("kind") in ("data", "codexData", "profile"):
            title = "将选中的 Codex 卸载残留移入废纸篓？"
        if any(row.get("kind") == "profile" for row in rows):
            warning = ("将移走整个 ~/.codex，包括登录信息、会话、配置、生成图片和工作树。"
                       "独立 Codex CLI 也会受影响。保留 ~/Documents/Codex，不会清空废纸篓。")
        total = sum(row["amount"] for row in rows)
        return self.ask(title, f"合计 {readable_size(total)}。{warning}", "移入废纸篓", deadline, True,
                        paths=[row["path"] for row in rows])

    @objc.python_method
    def authorize(self, mode, cancel, first):
        provider, _, acp = mode.partition("-")
        name = planner.PROVIDERS[provider] + (" · ACP" if acp else "")
        details = ("AgentDisk 提供分类数量和占用，不发送扫描到的路径、文件名或会话内容。"
                   "分析可能联网并消耗额度。勾选和清理均由你确认。可在设置中改为仅本机。")
        if acp:
            details += "适配器可能附加本机上下文并保留记录。"
        else:
            details += "CLI 在临时目录中使用本机登录，可能附加运行环境信息。"
        answer = self.ask(f"用 {name} 分析清理计划？", details, "自动分析", time.monotonic() + 180,
                          cancel=cancel, once=first)
        if first:
            return answer
        return "auto" if answer else None

    @objc.python_method
    def ask(self, title, details, action, deadline, destructive=False, cancel=None, *, paths=None, once=False):
        reply = Future()
        dialogs = []

        def show():
            if self.closed or time.monotonic() >= deadline:
                reply.set_result(False)
                return
            alert = NS.NSAlert.alloc().init()
            alert.setMessageText_(title)
            alert.setInformativeText_(details)
            if paths:
                scroll = NS.NSScrollView.alloc().initWithFrame_(NS.NSMakeRect(0, 0, 360, min(160, 44 * len(paths) + 8)))
                scroll.setHasVerticalScroller_(True)
                scroll.setBorderType_(NS.NSBezelBorder)
                view = NS.NSTextView.alloc().initWithFrame_(NS.NSMakeRect(0, 0, 340, 44))
                view.setEditable_(False)
                view.setSelectable_(True)
                view.setFont_(NS.NSFont.systemFontOfSize_(11))
                view.setTextContainerInset_(NS.NSMakeSize(6, 5))
                view.setVerticallyResizable_(True)
                view.setHorizontallyResizable_(False)
                view.textContainer().setWidthTracksTextView_(True)
                view.setAutoresizingMask_(NS.NSViewWidthSizable)
                view.setString_("\n\n".join(paths))
                scroll.setDocumentView_(view)
                alert.setAccessoryView_(scroll)
            alert.addButtonWithTitle_("仅本机" if once else "取消").setKeyEquivalent_("\r")
            accept = alert.addButtonWithTitle_(action)
            if once:
                alert.addButtonWithTitle_("仅本次")
            if destructive and hasattr(accept, "setHasDestructiveAction_"):
                accept.setHasDestructiveAction_(True)
            dialogs.append(alert.window())

            def answered(result):
                if reply.done():
                    return
                if once:
                    reply.set_result({NS.NSAlertFirstButtonReturn: "local",
                                      NS.NSAlertSecondButtonReturn: "auto",
                                      NS.NSAlertThirdButtonReturn: "once"}.get(result))
                else:
                    reply.set_result(result == NS.NSAlertSecondButtonReturn)

            alert.beginSheetModalForWindow_completionHandler_(self.window, answered)

        def dismiss():
            if dialogs and self.window.attachedSheet() == dialogs[0]:
                self.window.endSheet_returnCode_(dialogs[0], NS.NSAlertFirstButtonReturn)

        AppHelper.callAfter(show)
        while not self.closed and time.monotonic() < deadline and not (cancel and cancel.is_set()):
            try:
                value = reply.result(timeout=.5)
                return value if not self.closed else False
            except TimeoutError:
                continue
        AppHelper.callAfter(dismiss)
        return False

    @objc.python_method
    def reveal(self, path):
        def select():
            if not self.closed:
                url = NS.NSURL.fileURLWithPath_(str(path))
                NS.NSWorkspace.sharedWorkspace().activateFileViewerSelectingURLs_([url])
        AppHelper.callAfter(select)

    @objc.python_method
    def run_agent(self, request, op, value, event):
        response = dict(request=request)
        try:
            home = self.planner.home
            if event.is_set() or self.closed:
                raise Cancelled()
            if op == "agentAnalyze":
                summary, prompt = value
                result = self.planner.analyze(summary, event, prompt=prompt)
            elif op == "agentConfigure":
                result = self.planner.configure(value, event)
            elif op == "agentInstall":
                require(not self.planner.fixture)
                package = advisor.ADAPTERS[value][1]
                if not self.ask("下载并安装 ACP 适配器？",
                                f"将通过 npm 下载 {package} 和依赖，可能占用数百 MB。"
                                "将检查本机 CLI 版本，兼容时复用。仅安装在 AgentDisk 的本机支持目录。",
                                "安装", time.monotonic() + 120, cancel=event):
                    raise Cancelled()
                advisor.install(home, value, event)
                result = self.planner.status()
            else:
                require(self.planner.lookup(value)["adapter"])
                result = advisor.run(home, value, None, event)
            response["result"] = result
        except Cancelled:
            response["cancelled"] = True
        except Unavailable as exc:
            response["error"] = str(exc)
        except Exception:
            response["error"] = "无法使用本地 Agent，请检查安装、权限和登录状态"
        AppHelper.callAfter(self.finish, response, event)

    @objc.python_method
    def disk_ready(self, request, event, future):
        # The UI loop serializes shutdown and this handoff. The new index is
        # never queried from the scanner thread after its Future completes.
        if self.closed:
            if not future.cancelled() and future.exception() is None:
                future.result().close()
            return
        self.worker.submit(self.work, request, "scanDisk", {}, event, future)

    @objc.python_method
    def work(self, request, op, args, event, folder):
        if self.closed:
            if op == "scanDisk" and folder and folder.exception() is None:
                folder.result().close()
            return
        response = dict(request=request)
        try:
            if self.library is None:
                self.library = Library(self.home, confirm=self.confirm, reveal=self.reveal)
            if op == "scanDisk":
                if folder is None:
                    def disk_progress(value):
                        if not event.is_set():
                            AppHelper.callAfter(self.send, dict(diskProgress=value))
                    future = self.disk_worker.submit(self.library.build_disk, event, disk_progress)
                    future.add_done_callback(lambda done: AppHelper.callAfter(self.disk_ready, request, event, done))
                    return
                result = self.library.install_disk(folder.result())
            elif op == "cleanSafe":
                def moving(done, count):
                    AppHelper.callAfter(self.send, dict(cleaning=dict(done=done, count=count)))
                result = self.library.clean_safe(args["ticket"], moving)
            elif op in ("confirm", "confirmDisk"):
                next_update = 0

                def moved(done, count):
                    nonlocal next_update
                    if done == count or time.monotonic() >= next_update:
                        key = "diskMoving" if op == "confirmDisk" else "pictures"
                        AppHelper.callAfter(self.send, {key: dict(done=done, count=count)})
                        next_update = time.monotonic() + .25

                result = self.library.request(op, args, picture_progress=moved, disk_progress=moved)
            elif op == "chooseProject":
                result = self.library.register_project(folder)
            elif op == "agentStatus":
                fields(args)
                result = self.planner.status()
            elif op in AGENT_ACTIONS:
                if op == "agentAnalyze":
                    prompt = args.pop("prompt", False)
                    require(type(prompt) is bool)
                    fields(args, snapshot=str)
                    value = self.library.request("adviceSummary", args), prompt
                elif op == "agentConfigure":
                    fields(args, mode=str)
                    value = args["mode"]
                else:
                    fields(args, provider=str)
                    require(args["provider"] in advisor.ADAPTERS)
                    value = args["provider"]
                self.agent_worker.submit(self.run_agent, request, op, value, event)
                return
            elif op == "compareMedia":
                def authorize(summary):
                    title = ("核对工作副本和同任务的交付物？" if args["scope"] == "pairs"
                             else "比对全部同大小的 Codex 媒体？")
                    return self.ask(title,
                                    f"读取 {summary['count']} 个同大小的媒体文件，共约 "
                                    f"{readable_size(summary['logical'])}。仅在本机计算 SHA-256，不上传，"
                                    "不保存指纹，不移动文件。比对期间可以停止。",
                                    "开始比对", time.monotonic() + 180, cancel=event)

                def comparing(value):
                    AppHelper.callAfter(self.send, dict(comparing=value))

                result = self.library.compare_media(args["snapshot"], event, comparing, authorize,
                                                    scope=args["scope"])
            elif event:
                if op == "scan":
                    folder = self.library.extra

                def progress(value):
                    AppHelper.callAfter(self.send, dict(progress=value))
                result = self.library.scan(event, progress, folder)
            else:
                result = self.library.request(op, args)
                if op == "applications":
                    app_thumbnails(result)
            response["result"] = result
            if (op == "projects" and "rows" in result) or op in (
                    "setMonitoring", "scan", "forget", "choose", "scanDisk", "releaseDisk", "confirmDisk",
                    "chooseProject", "forgetProjectLocation", "appSizes", "cleanSafe", "confirm"):
                response["_watch"] = self.library.changes.watch_paths()
                response["changes"] = self.library.changes.summary()
        except Cancelled:
            response["cancelled"] = True
        except Unavailable as exc:
            response["error"] = str(exc)
        except OSError:
            response["error"] = "无法读取本地位置，请检查权限或重新扫描"
        except Exception:
            response["error"] = "操作未完成，请查看操作记录或重新扫描"
        AppHelper.callAfter(self.finish, response, event)

    @objc.python_method
    def finish(self, response, event):
        if event and event is self.cancel:
            self.cancel = None
        if event and event is self.agent_job:
            self.agent_job = None
        paths = response.pop("_watch", None)
        if paths is not None and not self.closed and not self.watcher.configure(paths):
            response["changes"]["unavailable"] = True
        self.send(response)

    @objc.python_method
    def choose_project(self, request):
        # Returning to WebKit before the user picks a folder keeps its UI responsive.
        require(self.picker is None and self.window.attachedSheet() is None)
        panel = project_panel()

        def answered(response):
            self.picker = None
            if self.closed:
                return
            if response != NS.NSModalResponseOK:
                self.send(dict(request=request, cancelled=True))
                return
            url = panel.URL()
            if not url or not url.isFileURL() or not url.path():
                self.send(dict(request=request, error="请选择一个本机文件夹"))
                return
            self.worker.submit(self.work, request, "chooseProject", {}, None, Path(str(url.path())))

        self.picker = panel
        try:
            panel.beginSheetModalForWindow_completionHandler_(self.window, answered)
        except Exception:
            self.picker = None
            raise Unavailable("无法打开文件选择窗口，请关闭其他对话框后重试") from None

    def userContentController_didReceiveScriptMessage_(self, controller, message):
        if (self.closed or message.name() != CHANNEL or not message.frameInfo().isMainFrame()
                or str(self.web.URL()) != "about:blank"):
            return
        raw = message.body()
        if not isinstance(raw, str) or len(raw) > 8192:
            return
        try:
            envelope = json.loads(raw)
            require(isinstance(envelope, dict) and envelope.get("secret") == self.secret)
            request = envelope["request"]
            op, args = envelope["op"], envelope["args"]
            require(type(request) is int and 0 < request < 2**53 and type(op) is str and type(args) is dict)
        except (KeyError, ValueError, RecursionError, Unavailable):
            return
        self.pending += 1
        event = folder = None
        try:
            if op in ("cancel", "agentCancel"):
                fields(args)
                job = self.cancel if op == "cancel" else self.agent_job
                if job:
                    job.set()
                self.send(dict(request=request, result=True))
                return
            require(self.pending <= 24)
            if op == "cleanSafe":
                fields(args, ticket=str, grant=str)
                require(self.chrome.redeem(args["ticket"], args["grant"]))
                if self.cancel:
                    self.cancel.set()
                if self.agent_job:
                    self.agent_job.set()
            if op in ("previewDisk", "confirmDisk", "confirm"):
                require(self.cancel is None)
            if op == "chooseProject":
                fields(args)
                self.choose_project(request)
                return
            if op in AGENT_ACTIONS:
                require((self.agent_job is None or self.agent_job.is_set()) and self.cancel is None)
                event = self.agent_job = threading.Event()
            if op == "compareMedia":
                fields(args, snapshot=str, scope=str)
                require(self.cancel is None)
                event = self.cancel = threading.Event()
            if op in ("scan", "choose", "forget", "scanDisk"):
                fields(args)
                require(self.cancel is None)
                if op == "choose":
                    panel = NS.NSOpenPanel.openPanel()
                    panel.setTitle_("选择要扫描的本机文件夹")
                    panel.setMessage_("仅本次运行中扫描此目录。不会将此处的文件加入清理计划。")
                    panel.setPrompt_("选择并扫描")
                    panel.setCanChooseFiles_(False)
                    panel.setCanChooseDirectories_(True)
                    panel.setAllowsMultipleSelection_(False)
                    panel.setCanCreateDirectories_(False)
                    if panel.runModal() != NS.NSModalResponseOK:
                        self.send(dict(request=request, cancelled=True))
                        return
                    folder = Path(str(panel.URL().path()))
                if self.agent_job and op != "scanDisk":
                    self.agent_job.set()
                event = self.cancel = threading.Event()
            self.worker.submit(self.work, request, op, args, event, folder)
        except Unavailable as exc:
            self.send(dict(request=request, error=str(exc)))
