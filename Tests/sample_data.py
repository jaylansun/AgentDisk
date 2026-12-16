"""Synthetic metadata shared by unit and native UI tests."""

import json
import os
from pathlib import Path
import plistlib
import time

CODEX_ID = "12345678-1234-1234-1234-aaaa12345678"
CLAUDE_ID = "87654321-1234-1234-1234-bbbb87654321"
RECORD = f".codex/sessions/2026/01/02/rollout-2026-01-02T10-30-00-{CODEX_ID}.jsonl"
CLAUDE_RECORD = f".claude/projects/-demo/{CLAUDE_ID}.jsonl"
ROTATION = ".codex/log/codex-tui.log.2"
CACHE = "Library/Application Support/Codex/Cache/Cache_Data/abcdef1234567890_0"
DEBUG = f".claude/debug/{CLAUDE_ID}.txt"
APP_ID = "org.example.PaperGarden"


def put(home, name, data=b"sample", days=0):
    path = home / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    timestamp = time.time() - days * 86400
    os.utime(path, (timestamp, timestamp))
    return path


def populate(home):
    put(home, RECORD, b"no messages" * 4000)
    put(home, CLAUDE_RECORD, days=1)
    put(home, ROTATION, days=35)
    put(home, CACHE, days=60)
    put(home, DEBUG, days=50)
    put(home, ".codex/config.toml", b'model = "gpt-5.4"\n')


def lines(*events):
    return b"".join(json.dumps(row, ensure_ascii=False).encode() + b"\n" for row in events)


def sessions(home):
    """Deliberately synthetic conversations, including non-message events."""
    codex = lines(
        dict(type="session_meta", payload=dict(id=CODEX_ID, instructions="system instructions are private")),
        dict(type="response_item", payload=dict(type="message", role="user", content=[
            dict(type="input_text", text="# AGENTS.md instructions for example")])),
        dict(type="event_msg", payload=dict(type="user_message", message="帮我修复登录超时。点击登录后页面一直卡住。")),
        dict(type="event_msg", payload=dict(type="agent_message", message="正在排查", phase="commentary")),
        dict(type="event_msg", payload=dict(type="user_message", message="再补一个弱网测试。")),
        dict(type="response_item", payload=dict(type="function_call_output", output="private tool output")),
        dict(type="response_item", payload=dict(type="message", role="assistant", phase="final_answer", content=[
            dict(type="output_text", text="已提交登录修复，并补了弱网测试。尚未完成真机验证。")])),
    )
    claude = lines(
        dict(type="user", sessionId=CLAUDE_ID, message=dict(role="user", content="请汇总季度销售数据。按地区统计。")),
        dict(type="user", message=dict(role="user", content=[dict(type="tool_result", content="ignored")])),
        dict(type="assistant", message=dict(role="assistant", content=[
            dict(type="thinking", thinking="private thinking"),
            dict(type="text", text="已生成各地区汇总表，原始数据未改动。")])),
    )
    return put(home, RECORD, codex, days=3), put(home, CLAUDE_RECORD, claude, days=4)


def title_index(home):
    return put(home, ".codex/session_index.jsonl", lines(
        dict(id=CODEX_ID, thread_name="旧标题"),
        dict(id=CLAUDE_ID, thread_name="不应跨来源匹配"),
        dict(id=CODEX_ID, thread_name="商城登录故障排查"),
    ), days=1)


def age_tree(folder, days):
    timestamp = time.time() - days * 86400
    for path in [*folder.rglob("*"), folder]:
        if not path.is_symlink():
            os.utime(path, (timestamp, timestamp))


def old_task(home, name="旅行手册排版", days=20, date="2024-05-09", *, outputs=True):
    folder = home / "Documents/Codex" / date / name
    put(folder, "work/drafts/layout.py", b"sample" * 3000)
    put(folder, "work/notes.md")
    put(folder, "tmp/preview.png")
    if outputs:
        put(folder, "outputs/booklet.pdf")
    age_tree(folder, days)
    return folder


def app_bundle(home, name="Paper Garden", identifier=APP_ID):
    folder = home / "Applications" / (name + ".app")
    meta = dict(CFBundleIdentifier=identifier, CFBundlePackageType="APPL", CFBundleShortVersionString="2.4.0")
    put(folder, "Contents/Info.plist", plistlib.dumps(meta))
    put(folder, "Contents/MacOS/Example", b"demo" * 2000)
    return folder


def app_data(home):
    library = home / "Library"
    put(library, Path("Caches") / APP_ID / "cache.bin")
    put(library, "Preferences/" + APP_ID + ".plist")
    put(library, Path("Application Support") / APP_ID / "library.db")
    put(library, "Application Support/Paper Garden/personal.txt")
    put(library, Path("Containers") / APP_ID / "Data/notes.txt")


def install_peers(home, commands=("codex", "claude", "codex-acp")):
    """Only install disposable test peers in the fixture home."""
    import sys
    (home / ".test-agent-home").touch()
    folder = home / ".local/bin"
    folder.mkdir(parents=True, exist_ok=True)
    for command in commands:
        path = folder / command
        peer = "fake_acp.py" if command.endswith("-acp") else "fake_cli.py"
        path.write_text(f"#!{sys.executable}\n" + Path(__file__).with_name(peer).read_text())
        path.chmod(0o700)
    return home / ".test-agent-calls"
