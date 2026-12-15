"""Synthetic metadata shared by unit and native UI tests."""

import os
import time

CODEX_ID = "12345678-1234-1234-1234-aaaa12345678"
CLAUDE_ID = "87654321-1234-1234-1234-bbbb87654321"
RECORD = f".codex/sessions/2026/01/02/rollout-2026-01-02T10-30-00-{CODEX_ID}.jsonl"
CLAUDE_RECORD = f".claude/projects/-demo/{CLAUDE_ID}.jsonl"
ROTATION = ".codex/log/codex-tui.log.2"
CACHE = "Library/Application Support/Codex/Cache/Cache_Data/abcdef1234567890_0"
DEBUG = f".claude/debug/{CLAUDE_ID}.txt"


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
    put(home, ".codex/config.toml")
