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
    from . import advisor
    from .artwork import app_thumbnails
    from .library import Library, fields, require
    from .storage import Cancelled, Unavailable
else:
    import advisor
    from artwork import app_thumbnails
    from library import Library, fields, require
    from storage import Cancelled, Unavailable


CHANNEL = "agentDiskData"


class DataBridge(NS.NSObject):
    @objc.python_method
    def install(self, window):
        self.window = window.native
        self.web = window.chrome.web
        self.secret = window.channel_secret
        self.home = window.data_home
        self.library = None
        self.worker = ThreadPoolExecutor(1, thread_name_prefix="AgentDisk")
        self.agent_worker = ThreadPoolExecutor(1, thread_name_prefix="AgentDisk-ACP")
        self.agent_job = None
        self.closed = False
        self.cancel = None
        self.pending = 0
        self.web.configuration().userContentController().addScriptMessageHandler_name_(self, CHANNEL)
        NS.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self, "closing:", NS.NSWindowWillCloseNotification, self.window)

    def closing_(self, notification):
        if self.closed:
            return
        self.closed = True
        if self.cancel:
            self.cancel.set()
        if self.agent_job:
            self.agent_job.set()
        self.agent_worker.shutdown(wait=False, cancel_futures=True)
        self.web.configuration().userContentController().removeScriptMessageHandlerForName_(CHANNEL)
        NS.NSNotificationCenter.defaultCenter().removeObserver_(self)
        self.worker.submit(self.cleanup)
        self.worker.shutdown(wait=False)

    @objc.python_method
    def cleanup(self):
        if self.library:
            self.library.close()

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
        title = f"将已核对的 {len(rows)} 个文件移入废纸篓？"
        warning = "不会清空废纸篓，磁盘可用空间可能不变。"
        if rows[0].get("kind") == "work":
            title = "将所选旧任务目录移入废纸篓？"
            warning = "保留 outputs。工作目录可能有源码或唯一副本，移走后可能无法继续任务。"
        if rows[0].get("kind") == "app":
            title = f"卸载 {rows[0]['name']} 并移走所选数据？"
            warning = "关联数据可能含偏好和个人内容。不会取消订阅或清空废纸篓。"
        details = "\n".join(row["path"] for row in rows[:3])
        if len(rows) > 3:
            details += f"\n另有 {len(rows) - 3} 项，详见核对清单。"
        total = sum(row["amount"] for row in rows)
        return self.ask(title, f"合计 {total:,} 字节。{warning}\n\n" + details, "移入废纸篓", deadline, True)

    @objc.python_method
    def ask(self, title, details, action, deadline, destructive=False, cancel=None):
        reply = Future()
        dialogs = []

        def show():
            if self.closed or time.monotonic() >= deadline:
                reply.set_result(False)
                return
            alert = NS.NSAlert.alloc().init()
            alert.setMessageText_(title)
            alert.setInformativeText_(details)
            alert.addButtonWithTitle_("取消").setKeyEquivalent_("\r")
            accept = alert.addButtonWithTitle_(action)
            if destructive and hasattr(accept, "setHasDestructiveAction_"):
                accept.setHasDestructiveAction_(True)
            dialogs.append(alert.window())

            def answered(result):
                if not reply.done():
                    reply.set_result(result == NS.NSAlertSecondButtonReturn)

            alert.beginSheetModalForWindow_completionHandler_(self.window, answered)

        def dismiss():
            if dialogs and self.window.attachedSheet() == dialogs[0]:
                self.window.endSheet_returnCode_(dialogs[0], NS.NSAlertFirstButtonReturn)

        AppHelper.callAfter(show)
        while not self.closed and time.monotonic() < deadline and not (cancel and cancel.is_set()):
            try:
                return reply.result(timeout=.5) and not self.closed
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
    def run_agent(self, request, op, provider, question, event):
        response = dict(request=request)
        try:
            home = self.home or Path.home()
            if event.is_set() or self.closed:
                raise Cancelled()
            if op == "agentInstall":
                package = advisor.ADAPTERS[provider][1]
                if not self.ask("下载并安装 ACP 适配器？",
                                f"将通过 npm 下载 {package} 和依赖，可能占用数百 MB。"
                                "将检查本机 CLI 版本，兼容时复用。仅安装在 AgentDisk 的本机支持目录。",
                                "安装", time.monotonic() + 120, cancel=event):
                    raise Cancelled()
                result = advisor.install(home, provider, event)
            else:
                result = advisor.run(home, provider, question, event)
            response["result"] = result
        except Cancelled:
            response["cancelled"] = True
        except Unavailable as exc:
            response["error"] = str(exc)
        except Exception:
            response["error"] = "无法使用本地 Agent，请检查安装、权限和登录状态"
        AppHelper.callAfter(self.finish, response, event)

    @objc.python_method
    def work(self, request, op, args, event, folder):
        if self.closed:
            return
        response = dict(request=request)
        try:
            if self.library is None:
                self.library = Library(self.home, confirm=self.confirm, reveal=self.reveal)
            if op == "agentStatus":
                fields(args)
                result = advisor.status(self.library.home)
            elif op in ("agentCheck", "agentAsk", "agentInstall"):
                question = None
                if op == "agentAsk":
                    fields(args, snapshot=str, provider=str, goal=str, summary=dict)
                    require(args["goal"] in advisor.GOALS)
                    summary = self.library.request("adviceSummary", dict(snapshot=args["snapshot"]))
                    require(summary == args["summary"])
                    question = advisor.prompt(summary, args["goal"])
                else:
                    fields(args, provider=str)
                require(args["provider"] in advisor.ADAPTERS)
                self.agent_worker.submit(self.run_agent, request, op, args["provider"], question, event)
                return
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
        self.send(response)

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
            if op in ("agentCheck", "agentAsk", "agentInstall"):
                require(self.agent_job is None and self.cancel is None)
                event = self.agent_job = threading.Event()
            if op in ("scan", "choose", "forget"):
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
                if self.agent_job:
                    self.agent_job.set()
                event = self.cancel = threading.Event()
            self.worker.submit(self.work, request, op, args, event, folder)
        except Unavailable as exc:
            self.send(dict(request=request, error=str(exc)))
