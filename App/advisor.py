"""Opt-in local Agent Client Protocol v1 client. No file or terminal capabilities."""

import json
import os
from pathlib import Path
import re
import selectors
import shutil
import signal
import subprocess
import tempfile
import time

if __package__:
    from .journal import support_directory
    from .storage import Cancelled, Unavailable, open_directory
else:
    from journal import support_directory
    from storage import Cancelled, Unavailable, open_directory


ADAPTERS = {
    "codex": ("codex-acp", "@agentclientprotocol/codex-acp@2.15.0"),
    "claude": ("claude-agent-acp", "@agentclientprotocol/claude-agent-acp@0.117.1"),
}
# Keep these in sync with the CLI dependency or minimum version of each pin.
CLI_VERSIONS = {"codex": (0, 177, 4), "claude": (2, 1, 328)}


def locations(home):
    # Finder launches do not normally inherit shell startup files or nvm paths.
    dirs = [home / ".local/bin", home / ".npm-global/bin", home / ".volta/bin", home / ".bun/bin"]
    versions = home / ".nvm/versions/node"
    try:
        installed = [p for p in versions.glob("v*") if re.fullmatch(r"v\d+\.\d+\.\d+", p.name)]
        dirs.extend(p / "bin" for p in sorted(installed, reverse=True,
                    key=lambda node: tuple(map(int, node.name[1:].split(".")))))
    except OSError:
        pass
    dirs.extend(Path(p) for p in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"))
    return os.pathsep.join(str(p) for p in dirs if p.is_dir())


def private_folder(home, provider):
    return support_directory(home) / "adapters" / provider


def tools(home, provider):
    name, package = ADAPTERS[provider]
    path = locations(home)
    folder = private_folder(home, provider)
    private = folder / "node_modules/.bin"
    installed = shutil.which(name, path=str(private))
    adapter = installed or shutil.which(name, path=path)
    cli = shutil.which(provider, path=path)
    if provider == "codex" and not cli:
        bundled = Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex")
        if bundled.is_file() and os.access(bundled, os.X_OK):
            cli = str(bundled)
    uses_cli = bool(installed and (folder / ".use-local-cli").is_file())
    return dict(id=provider, command=name, package=package, adapter=adapter, cli=cli, usesCli=uses_cli,
                npm=shutil.which("npm", path=path), path=path)


def status(home):
    return [{k: v for k, v in tools(home, provider).items() if k != "path"} for provider in ADAPTERS]


def environment(home, path):
    # Never forward the host's API keys, NODE_OPTIONS, shell functions or cwd.
    env = {key: os.environ[key] for key in ("LANG", "TMPDIR", "USER", "LOGNAME") if key in os.environ}
    env.update(HOME=str(home), PATH=path, NO_COLOR="1")
    return env


def stop(process):
    if process.stdin:
        try:
            process.stdin.close()
        except OSError:
            pass
    # Only signal a live process in the isolated group we created for this job.
    for timeout, sig in ((.35, signal.SIGTERM), (.4, signal.SIGKILL)):
        try:
            process.wait(timeout=timeout)
            break
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, sig)
            except ProcessLookupError:
                break
    if process.stdout:
        process.stdout.close()
    process.wait(timeout=2)


def compatible_cli(lookup, folder):
    """After explicit install approval, reuse a compatible CLI to avoid a second large binary."""
    if not lookup["cli"]:
        return False
    try:
        version = subprocess.run([lookup["cli"], "--version"], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5, cwd=folder,
                                 env=environment(folder, lookup["path"]))
        match = re.search(rb"\b(\d+)\.(\d+)\.(\d+)\b", version.stdout[:512])
        return bool(not version.returncode and match and tuple(map(int, match.groups())) >= CLI_VERSIONS[lookup["id"]])
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def install(home, provider, cancel):
    """Explicit install only. Keep npm dependencies out of the application bundle."""
    lookup = tools(home, provider)
    if not lookup["npm"] or lookup["adapter"]:
        raise Unavailable("请确认已安装 Node.js 和 npm，或刷新适配器状态")
    destination = private_folder(home, provider)
    if cancel.is_set():
        raise Cancelled()
    with open_directory(destination.parent.parent) as parent:
        if os.fstat(parent).st_uid != os.getuid():
            raise Unavailable("适配器目录不可用")
        try:
            os.mkdir("adapters", 0o700, dir_fd=parent)
        except FileExistsError:
            pass
    with open_directory(destination.parent) as root:
        if os.fstat(root).st_uid != os.getuid() or os.fstat(root).st_mode & 0o022 or os.path.lexists(destination):
            raise Unavailable("适配器目录已存在或不可写，请核对本机安装")
    env = environment(home, lookup["path"])
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        stage = Path(folder) / "package"
        stage.mkdir()
        command = [lookup["npm"], "install", "--prefix", str(stage), "--ignore-scripts",
                   "--cache", str(Path(folder) / "cache"), "--no-fund", "--no-audit", "--no-update-notifier",
                   "--fetch-retries=1"]
        reuse = compatible_cli(lookup, folder)
        if reuse:
            command.append("--omit=optional")
        command.append(lookup["package"])
        if cancel.is_set():
            raise Cancelled()
        process = subprocess.Popen(command, env=env, cwd=folder, start_new_session=True,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 600
            while process.poll() is None:
                if cancel.wait(.15):
                    raise Cancelled()
                if time.monotonic() > deadline:
                    raise Unavailable("下载超时，请检查网络后重试")
            executable = stage / "node_modules/.bin" / lookup["command"]
            if (process.returncode or not executable.is_file() or not os.access(executable, os.X_OK)
                    or not executable.resolve().is_relative_to(stage.resolve())):
                raise Unavailable("适配器安装失败，请检查网络和 Node.js 版本")
            if cancel.is_set():
                raise Cancelled()
            if os.path.lexists(destination):
                raise Unavailable("适配器目录已变化，请重新检测")
            if reuse:
                (stage / ".use-local-cli").touch(exist_ok=False)
            stage.rename(destination)
        finally:
            stop(process)
    return status(home)


class Client:
    def __init__(self, process, cancel, timeout):
        self.process = process
        self.cancel = cancel
        self.deadline = time.monotonic() + timeout
        self.buffer = bytearray()
        self.session = None
        self.serial = self.total = 0
        self.text = ""

    def send(self, **message):
        data = json.dumps(dict(jsonrpc="2.0", **message), ensure_ascii=False).encode() + b"\n"
        self.process.stdin.write(data)
        self.process.stdin.flush()

    def read(self, selector):
        while True:
            if self.cancel.is_set() or time.monotonic() >= self.deadline:
                if self.session:
                    try:
                        self.send(method="session/cancel", params=dict(sessionId=self.session))
                    except OSError:
                        pass
                if self.cancel.is_set():
                    raise Cancelled()
                raise Unavailable("Agent 响应超时，已停止本次请求")
            end = self.buffer.find(b"\n")
            if end >= 0:
                line = self.buffer[:end]
                del self.buffer[:end + 1]
                if not line.strip():
                    continue
                obj = json.loads(line)
                if not isinstance(obj, dict) or obj.get("jsonrpc") != "2.0":
                    raise Unavailable("适配器返回的消息不符合 ACP")
                return obj
            if not selector.select(.12):
                continue
            chunk = os.read(self.process.stdout.fileno(), 65536)
            if not chunk:
                raise Unavailable("适配器已退出，请检查版本和本机登录状态")
            self.total += len(chunk)
            if len(self.buffer) + len(chunk) > 1024 * 1024 or self.total > 4 * 1024 * 1024:
                raise Unavailable("适配器返回内容过长，已终止")
            self.buffer.extend(chunk)

    def request(self, method, **params):
        self.serial += 1
        self.send(id=self.serial, method=method, params=params)
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            while True:
                msg = self.read(selector)
                if "method" in msg:
                    if "id" in msg:
                        if type(msg["id"]) not in (str, int) or len(str(msg["id"])) > 256:
                            raise Unavailable("适配器返回的请求标识无效")
                        if msg["method"] == "session/request_permission":
                            self.send(id=msg["id"], result={"outcome": {"outcome": "cancelled"}})
                        else:
                            self.send(id=msg["id"], error={"code": -32601, "message": "Unsupported method"})
                    elif msg["method"] == "session/update" and method == "session/prompt":
                        self.collect(msg.get("params"))
                    continue
                if msg.get("id") != self.serial:
                    continue
                if "error" in msg:
                    raise Unavailable("Agent 拒绝了请求，请先在对应 CLI 登录并检查适配器版本")
                result = msg.get("result")
                if not isinstance(result, dict):
                    raise Unavailable("适配器返回内容无效")
                return result

    def collect(self, params):
        if not isinstance(params, dict) or params.get("sessionId") != self.session:
            return
        update = params.get("update")
        if not isinstance(update, dict) or update.get("sessionUpdate") != "agent_message_chunk":
            return
        content = update.get("content")
        if isinstance(content, dict) and content.get("type") == "text" and isinstance(content.get("text"), str):
            self.text = (self.text + content["text"])[:8000]

    def run(self, cwd, question):
        hello = self.request("initialize", protocolVersion=1, clientCapabilities={},
                             clientInfo={"name": "diskmori", "version": "1.0"})
        if type(hello.get("protocolVersion")) is not int or hello["protocolVersion"] != 1:
            raise Unavailable("此适配器不支持 ACP v1")
        if question is None:
            return dict(text="ACP v1 握手成功。尚未请求模型回答。")
        session = self.request("session/new", cwd=str(cwd), mcpServers=[])
        self.session = session.get("sessionId")
        if not isinstance(self.session, str) or not 0 < len(self.session) < 1024:
            raise Unavailable("未能创建 ACP 会话")
        modes = session.get("modes")
        available = modes.get("availableModes") if isinstance(modes, dict) else None
        ids = [m.get("id") for m in available if isinstance(m, dict)] if isinstance(available, list) else []
        mode = next((value for value in ("read-only", "plan") if value in ids), None)
        if not mode:
            raise Unavailable("适配器没有提供只读或计划模式，未发送摘要")
        if modes.get("currentModeId") != mode:
            self.request("session/set_mode", sessionId=self.session, modeId=mode)
        reply = self.request("session/prompt", sessionId=self.session, prompt=[{"type": "text", "text": question}])
        if reply.get("stopReason") != "end_turn" or not self.text.strip():
            raise Unavailable("Agent 没有返回完整建议，请重试")
        return dict(text=self.text.strip())


def invoke(command, env, question, cancel, *, timeout=90):
    if cancel.is_set():
        raise Cancelled()
    with tempfile.TemporaryDirectory(prefix="diskmori-acp-") as work:
        try:
            process = subprocess.Popen(command, cwd=work, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, start_new_session=True)
            try:
                os.set_blocking(process.stdin.fileno(), False)
                return Client(process, cancel, timeout).run(Path(work).resolve(), question)
            finally:
                stop(process)
        except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
            raise Unavailable("无法完成 ACP 通信，请检查适配器和本机登录状态") from None


def run(home, provider, question, cancel):
    lookup = tools(home, provider)
    if not lookup["adapter"]:
        raise Unavailable("未找到本地 ACP 适配器")
    env = environment(home, lookup["path"])
    if lookup["usesCli"]:
        if not lookup["cli"]:
            raise Unavailable("适配器需要原有的本机 CLI，请恢复后重试")
        env["CODEX_PATH" if provider == "codex" else "CLAUDE_CODE_EXECUTABLE"] = lookup["cli"]
    return invoke([lookup["adapter"]], env, question, cancel, timeout=90 if question else 20)
