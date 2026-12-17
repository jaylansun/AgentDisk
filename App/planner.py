"""One aggregate per scan, one short-lived read-only analysis, no file actions."""

import hashlib
import json
import os
from pathlib import Path
import selectors
import subprocess
import tempfile
import time

if __package__:
    from . import advisor, cli_profile
    from .storage import Cancelled, Unavailable
else:
    import advisor
    import cli_profile
    from storage import Cancelled, Unavailable


PREFERENCE = "cleanupAnalyzer"
PROVIDERS = {"codex": "Codex", "claude": "Claude Code"}
MODES = ("local", *PROVIDERS, *(f"{name}-acp" for name in PROVIDERS))
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "focus": {"type": "string", "enum": ["files", "tasks", "media", "sessions", "frames", "generated"]},
        "reason": {"type": "string"},
    },
    "required": ["focus", "reason"],
}
INSTRUCTION = (
    '你负责 AgentDisk 的磁盘清理建议。只根据末尾分类统计输出单个 JSON 对象，'
    '例如 {"focus":"tasks","reason":"工作文件占用较多，请先核对并备份需要保留的源码。"}。'
    'focus 只能为 files（缓存与日志）、tasks（旧任务）、media（同大小媒体）、sessions（归档或长期未写入会话）、'
    'frames（连续图片）或 generated（生成图片）。连续图片可能是渲染帧，包含在工作区中，统计有重叠。'
    '图片只能建议本机预览，不能断言重复或无用。优先核对占用大的组。'
    '同大小媒体只能建议本机比对，不能断言重复。会话只能建议查看标题和时间，不可推荐删除。'
    '可重建缓存和历史日志分开统计。受保护和近期工作区不可选。'
    '只推荐清理可重建缓存，日志和工作文件需要用户按需核对，不要求用户选择保留天数。'
    'reason 用一句简短中文说明为什么以及如何核对，限 60 字。不要复述数字或路径。'
    '缓存可重建，日志可用于排障。旧任务的 work 和 tmp 可能有唯一副本，outputs 始终保留。'
    '不得调用工具，不访问文件、网络或记忆，不提供命令，不假称已执行或承诺释放空间。'
)


def parse_answer(text, choices):
    try:
        text = text.strip()
        if text.startswith("```json\n") and text.endswith("```"):
            text = text[8:-3]
        answer = json.loads(text)
        if (isinstance(answer, dict) and answer.keys() == SCHEMA["properties"].keys()
                and answer["focus"] in choices and isinstance(answer["reason"], str)):
            reason = answer["reason"].strip()
            if 0 < len(reason) <= 100 and reason.isprintable() and not any(s in reason for s in ("<", ">", "`", "://")):
                return dict(focus=answer["focus"], reason=reason)
    except (TypeError, ValueError, RecursionError):
        pass
    raise Unavailable("建议格式无效")


def arguments(provider, executable, directory, routing=()):
    if provider == "codex":
        schema = directory / "result.json"
        schema.write_text(json.dumps(SCHEMA), encoding="utf-8")
        instructions = directory / "role.txt"
        instructions.write_text("只对标准输入中的磁盘统计给出简短中文建议，不使用工具。", encoding="utf-8")
        options = [
            *routing, "model_instructions_file=" + json.dumps(str(instructions)),
            "skills.bundled.enabled=false", "skills.include_instructions=false",
            "features.goals=false", "features.view_image=false", "features.send_message_to_user_async=false",
            "features.memories=false", "features.hooks=false", "features.shell_snapshot=false",
            "features.request_permissions_tool=false", "features.default_mode_request_user_input=false",
            "check_for_update_on_startup=false", "analytics.enabled=false", "feedback.enabled=false",
            'approval_policy="never"', 'web_search="disabled"', "project_doc_max_bytes=0",
            "features.shell_tool=false", "features.unified_exec=false", "features.multi_agent=false",
            "features.plugins=false", "memories.use_memories=false", "memories.generate_memories=false",
            'model_reasoning_effort="low"',
        ]
        return [executable, "exec", "--ephemeral", "--sandbox", "read-only", "--skip-git-repo-check",
                "--ignore-user-config", "--color", "never", *[arg for opt in options for arg in ("-c", opt)],
                "--output-schema", str(schema), "-"]
    return [executable, "-p", "--no-session-persistence", "--tools", "", "--permission-mode", "dontAsk",
            "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--disable-slash-commands",
            "--no-chrome", "--setting-sources", "", "--system-prompt", INSTRUCTION]


def read_reply(process, question, cancel, timeout):
    deadline = time.monotonic() + timeout
    output = bytearray()
    process.stdin.write(question.encode("utf-8"))
    process.stdin.close()
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while True:
            if cancel.is_set():
                raise Cancelled()
            if time.monotonic() >= deadline:
                raise Unavailable("分析超时")
            if selector.select(.15):
                chunk = os.read(process.stdout.fileno(), 4096)
                if not chunk:
                    break
                output.extend(chunk)
                if len(output) > 16384:
                    raise Unavailable("建议过长")
    while process.poll() is None:
        if cancel.wait(.05):
            raise Cancelled()
        if time.monotonic() >= deadline:
            raise Unavailable("分析超时")
    if process.returncode or not output:
        raise Unavailable("请检查本机 CLI 版本和登录状态")
    return output.decode("utf-8")


def run_cli(home, lookup, question, cancel, *, timeout=90):
    if cancel.is_set():
        raise Cancelled()
    if not lookup["cli"]:
        raise Unavailable("未找到本机 CLI")
    try:
        parent = "/private/tmp" if Path("/private/tmp").is_dir() else None
        with tempfile.TemporaryDirectory(prefix="agentdisk-plan-", dir=parent) as folder:
            scratch = Path(folder).resolve()
            work = scratch / "work"
            work.mkdir(mode=0o700)
            env, routing = cli_profile.prepare(home, lookup, scratch)
            command = arguments(lookup["id"], lookup["cli"], work, routing)
            if cancel.is_set():
                raise Cancelled()
            process = subprocess.Popen(command, cwd=work, env=env, start_new_session=True,
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            try:
                return read_reply(process, question, cancel, timeout)
            finally:
                advisor.stop(process)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise Unavailable("无法完成本机 CLI 分析") from None


class Planner:
    def __init__(self, home, preferences, authorize):
        self.home = home if home is not None else Path.home()
        self.fixture = home is not None
        self.preferences = preferences
        self.authorize = authorize
        self.once = None
        self.previous = self.result = None

    def lookup(self, provider):
        data = advisor.tools(self.home, provider)
        # Test homes must never fall through to the Mac user's installed CLI.
        if self.fixture:
            for key in ("cli", "adapter"):
                if data[key] and not Path(data[key]).resolve().is_relative_to(self.home.resolve()):
                    data[key] = None
            data["npm"] = None
        return data

    def mode(self):
        saved = self.preferences.stringForKey_(PREFERENCE)
        return saved if saved in MODES else "ask"

    def status(self):
        providers = []
        for name in PROVIDERS:
            lookup = self.lookup(name)
            providers.append(dict(id=name, cli=bool(lookup["cli"]), adapter=bool(lookup["adapter"]),
                                  npm=bool(lookup["npm"]), package=lookup["package"]))
        return dict(mode=self.mode(), providers=providers, once=self.once is not None)

    def configure(self, mode, cancel):
        if mode not in MODES:
            raise Unavailable("请选择分析方式")
        if mode != "local":
            provider, _, acp = mode.partition("-")
            if not self.lookup(provider)["adapter" if acp else "cli"]:
                raise Unavailable("未找到所选的本机 Agent")
            if self.authorize(mode, cancel, False) != "auto" or cancel.is_set():
                raise Cancelled()
        self.preferences.setObject_forKey_(mode, PREFERENCE)
        self.once = None
        self.previous = self.result = None
        return self.status()

    def analyze(self, summary, cancel, *, prompt=False):
        if cancel.is_set():
            raise Cancelled()
        choices = set()
        if any(group["可重建缓存数"] or group["历史日志数"] for group in summary.values()):
            choices.add("files")
        if summary["Codex"]["待人工核对的旧任务数"]:
            choices.add("tasks")
        if summary["Codex"].get("未比对的同大小媒体数"):
            choices.add("media")
        if summary["Codex"].get("连续图片组数"):
            choices.add("frames")
        if summary["Codex"].get("可供预览的生成图片数"):
            choices.add("generated")
        if any(group.get("待核对会话数") for group in summary.values()):
            choices.add("sessions")
        mode = self.mode()
        if not choices or mode == "local":
            return dict(status="local")
        question = INSTRUCTION + "\n" + json.dumps(summary, ensure_ascii=False, separators=(",", ":"))
        digest = hashlib.sha256(question.encode()).digest()
        if mode == "ask":
            if self.once:
                return self.result if self.previous == (self.once, digest) and self.result else dict(status="local")
            mode = next((name for name in PROVIDERS if self.lookup(name)["cli"]), None)
            if not mode:
                return dict(status="local")
            # A scan must never block first use of the local checklist. Only
            # an explicit click can open the native first-use consent sheet.
            if not prompt:
                return dict(status="available", provider=mode)
            consent = self.authorize(mode, cancel, True)
            if cancel.is_set():
                raise Cancelled()
            if consent == "auto":
                self.preferences.setObject_forKey_(mode, PREFERENCE)
            elif consent == "once":
                self.once = mode
            else:
                if consent == "local":
                    self.preferences.setObject_forKey_("local", PREFERENCE)
                return dict(status="local")
        key = (mode, digest)
        if key == self.previous and self.result:
            return self.result
        provider, _, acp = mode.partition("-")
        try:
            lookup = self.lookup(provider)
            if acp:
                if not lookup["adapter"]:
                    raise Unavailable("未找到 ACP 适配器")
                text = advisor.run(self.home, provider, question, cancel)["text"]
            else:
                text = run_cli(self.home, lookup, question, cancel)
            result = dict(status="done", provider=provider, **parse_answer(text, choices))
        except Unavailable as exc:
            result = dict(status="error", provider=provider, error=str(exc))
        if cancel.is_set():
            raise Cancelled()
        # Only the latest aggregate digest and display card live in memory.
        # Reopening a menu, or rescanning unchanged totals, costs no extra call.
        self.previous, self.result = key, result
        return result
