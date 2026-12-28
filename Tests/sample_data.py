"""Synthetic metadata shared by unit and native UI tests."""

import json
import os
from pathlib import Path
import plistlib
import sqlite3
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


def disk_samples(home):
    """Whole-disk tests have no capability to enumerate outside this synthetic home."""
    put(home, "Downloads/海报编辑器.dmg", b"a" * (3 * 1024**2), days=2)
    put(home, "Downloads/字体素材.zip", b"b" * 65000, days=3)
    put(home, "Downloads/未完成.zip.crdownload", days=3)
    put(home, "Desktop/草稿.pdf", days=12)
    put(home, "Documents/工作笔记/讨论稿.txt", days=3)
    put(home, "Projects/实验/图纸.psd", days=1)
    put(home, "Movies/旅行剪辑.mov", b"c" * (2 * 1024**2), days=3)
    put(home, "Library/Developer/Xcode/DerivedData/Demo/Build/final.o", days=5)
    put(home, "Library/Logs/Editor/历史.log", days=5)
    put(home, "Library/Caches/PhotoDesk/写入中.bin")
    put(home, "Library/Caches/PhotoDesk/账户.sqlite", days=3)
    put(home, "Library/Caches/Google/Chrome/Default/Cache/Cache_Data/123456789abcdef0_0", days=3)
    for i in range(62):
        put(home, f"Library/Caches/PhotoDesk/Thumbnails/{i:03}.bin", b"x" * 8192, days=3)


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


def native_sessions(home):
    """An active Codex name, a different derived title, and a Claude project index."""
    db = sqlite3.connect(home / ".codex/state_5.sqlite")
    try:
        with db:
            db.executescript("""
                CREATE TABLE threads(id TEXT PRIMARY KEY, name TEXT, title TEXT, history_mode TEXT,
                    agent_nickname TEXT, created_at INTEGER, updated_at INTEGER, created_at_ms INTEGER,
                    updated_at_ms INTEGER, recency_at_ms INTEGER, preview TEXT, first_user_message TEXT);
                CREATE TABLE thread_spawn_edges(parent_thread_id TEXT, child_thread_id TEXT PRIMARY KEY);
            """)
            db.execute("""INSERT INTO threads VALUES(?, ?, ?, 'paginated', NULL, 1700000000, 1700000001,
                1788228000000, 1788430350000, 1788430222000, 'never show preview', 'never use first prompt')""",
                       (CODEX_ID, "商城登录故障排查", "推断出的旧标题"))
    finally:
        db.close()
    return put(home, ".claude/projects/-demo/sessions-index.json", lines(dict(version=1, entries=[
        dict(sessionId=CLAUDE_ID, customTitle="季度销售汇总", summary="旧的摘要", firstPrompt="private first prompt",
             created="2026-09-02T05:00:00.000Z", modified="2026-09-02T08:35:19.000Z"),
    ])))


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


def project_samples(home):
    web = home / "Projects/海报编辑器"
    put(web, "package.json", b"{}")
    put(web, "package-lock.json", b"{}")
    put(web, "src/editor.vue", b"source")
    put(web, "node_modules/.package-lock.json", b"{}")
    put(web, "node_modules/renderer/index.js", b"a" * 2**24)
    model = home / "Projects/本地文档检索"
    put(model, "pyproject.toml")
    put(model, "uv.lock")
    put(model, ".venv/pyvenv.cfg")
    put(model, ".venv/bin/tools", b"a" * 2**20)
    rust = home / "Projects/图像转换工具"
    put(rust, "Cargo.toml")
    put(rust, "target/.rustc_info.json", b"{}")
    age_tree(home / "Projects", 4)


def registered_job(jobs):
    job = jobs.begin("整理产品演示稿")
    put(Path(job["work"]), "draft.png", days=2)
    put(Path(job["outputs"]), "demo.pdf")
    jobs.register(job["task"], ["work/draft.png", "outputs/demo.pdf"])
    jobs.finish(job["task"])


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


def frame_run(task, count=64, *, start=1, pattern="work/frames/clip_{:04}_v2.pgm", days=1):
    frames = []
    for i in range(start, start + count):
        ramp = bytes((v + i * 3) % 256 for v in range(128))
        data = b"P5\n128 80\n255\n" + (ramp + ramp[::-1]) * 40
        frames.append(put(task, pattern.format(i), data, days))
    return frames


def sample_png(seed=1, size=64):
    """Create a valid disposable PNG without a third-party image dependency."""
    import struct
    import zlib

    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))

    header = struct.pack(">2I5B", size, size, 8, 2, 0, 0, 0)
    pixels = bytearray()
    for y in range(size):
        pixels.append(0)
        for x in range(size):
            pixels.extend(((x + seed * 27) % 256, (y * 2 + seed * 3) % 256, (x + y + seed * 9) % 256))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"tEXt", b"Comment\x00sample-private-metadata")
            + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))


def picture_samples(home):
    task = old_task(home, name="合成演示短片", days=1)
    frame_run(task)
    frame_run(task, 36, pattern="tmp/cut_{:04}.pgm", days=0)
    shared = put(task, "outputs/export.png", sample_png())
    os.link(shared, task / "work/shared.png")
    for i in range(14):
        put(home, f".codex/generated_images/{CLAUDE_ID}/draft-{i}.png",
            sample_png(i, 150 if i == 0 else 72), days=0 if i == 1 else 10 + i)
    put(home, RECORD.replace(CODEX_ID, "dddddddd-1234-1234-1234-aaaa12345678"), b"s" * 600000, days=46)
    return task
