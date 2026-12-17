"""Local metadata policy. The scanner never opens the contents of a file."""

import hashlib
import os
import re
import secrets
import shutil
import stat
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from hashlib import blake2s
from pathlib import Path


DATA_VOLUME = Path("/System/Volumes/Data")
DATALESS = getattr(stat, "SF_DATALESS", 0x40000000)
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
UUID = r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}"
# A rollout can carry a second UUID after an underscore. The first is the thread.
ROLLOUT = re.compile(r"rollout-\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d-(" + UUID + r")(?:_" + UUID + r")?\.jsonl(?:\.zst)?")
CLAUDE = re.compile(r"(" + UUID + r")\.jsonl(?:\.zst)?")
SUBAGENT = re.compile(r"agent-[0-9a-fA-F]+\.jsonl(?:\.zst)?")
DESKTOP_LOG = re.compile(r"codex-desktop-" + UUID + r"-\d+-t\d+-i\d+-\d{6}-\d+\.log")
ROTATED = re.compile(r"codex-tui\.log\.(?:\d{1,3}|\d{4}-\d\d-\d\d)(?:\.gz)?")
CACHE = re.compile(r"[0-9a-f]{16}_[01s]")
# Fixed Chromium cache leaves only. Never walk a browser profile, guess the
# purpose of a file from its extension, or touch cookies, storage or history.
APP_CACHES = {
    **{"web-" + key: ("Library/Caches/" + branch + "/Default/Cache/Cache_Data", app + " 网络缓存")
       for key, branch, app in (
           ("chrome", "Google/Chrome", "Chrome"),
           ("edge", "Microsoft Edge", "Edge"),
           ("brave", "BraveSoftware/Brave-Browser", "Brave"),
       )},
    **{"editor-" + key + "-" + kind: ("Library/Application Support/" + branch + "/" + leaf, app + " " + label)
       for key, branch, app in (("code", "Code", "VS Code"), ("cursor", "Cursor", "Cursor"))
       for kind, leaf, label in (("http", "Cache/Cache_Data", "网络缓存"),
                                 ("js", "Code Cache/js", "脚本缓存"),
                                 ("wasm", "Code Cache/wasm", "编译缓存"))},
}
# The startup pass and the full inventory use exactly the same leaves, patterns
# and labels. No other cache-like name grants permission to move a file.
CACHE_RULES = {
    **{(key, ()): (CACHE, label) for key, (_, label) in APP_CACHES.items()},
    ("cache", ("fsCachedData",)): (re.compile(UUID), "Codex 网络缓存"),
    **{(root, prefix + leaf): (CACHE, "Codex 可重建缓存")
       for root, prefix in (("desktop", ()), ("browser", ("Default",)))
       for leaf in (("Cache", "Cache_Data"), ("Code Cache", "js"), ("Code Cache", "wasm"))},
}
DEBUG = re.compile(UUID + r"\.txt")
MONTH = 30 * 86400
RETENTION_DAYS = (1, 7, 30, 90)
LABELS = {"codex": "Codex", "claude": "Claude Code", "shared": "共享与未归属"}
POLICY = "blocks-v1"
ROOTS = (
    ("codex", ".codex", "Codex 数据"),
    ("work", "Documents/Codex", "Codex 工作目录"),
    ("runtime", ".cache/codex-runtimes", "Codex 运行时"),
    ("desktop", "Library/Application Support/Codex", "Codex 应用数据"),
    ("cache", "Library/Caches/com.openai.codex", "Codex 系统缓存"),
    ("browser", "Library/Caches/Codex", "Codex 桌面缓存"),
    ("logs", "Library/Logs/com.openai.codex", "Codex 运行日志"),
    ("claude", ".claude", "Claude Code 数据"),
)


class Unavailable(Exception):
    """User-facing errors contain a reason, never an OS exception or traceback."""


class Cancelled(Exception):
    pass


class SignedNodes:
    """Node IDs are scoped to one private index and one operation family."""

    def token(self, number, kind="n"):
        data = f"{kind}{number:x}"
        return data + "." + blake2s(data.encode(), key=self.secret, digest_size=12).hexdigest()

    def decode(self, value, kind="n"):
        if isinstance(value, str) and value.isascii() and 26 < len(value) <= 40:
            try:
                n = int(value[1:].split(".", 1)[0], 16)
                if n > 0 and secrets.compare_digest(self.token(n, kind), value):
                    return n
            except ValueError:
                pass
        raise Unavailable("此项目已失效，请刷新后重试")


def digest(*values):
    return hashlib.sha256(repr(values).encode()).hexdigest()


def volume():
    try:
        usage = shutil.disk_usage(DATA_VOLUME)
        return dict(total=usage.total, free=usage.free)
    except OSError:
        return None


def identity(info):
    return f"{info.st_dev:x}.{info.st_ino:x}"


def version(info):
    return (identity(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_nlink)


def offline(info):
    return bool(getattr(info, "st_flags", 0) & DATALESS)


@contextmanager
def open_directory(path, *, expected=()):
    """Resolve components once without symlinks, checking an optional scanned suffix."""
    base = len(path.parts) - len(expected)
    if base < 1 or not path.is_absolute() or ".." in path.parts:
        raise Unavailable("目录位置无效")
    fd = os.open("/", DIRECTORY)
    try:
        for index, part in enumerate(path.parts[1:], start=1):
            info = os.stat(part, dir_fd=fd, follow_symlinks=False)
            if not stat.S_ISDIR(info.st_mode) or offline(info):
                raise Unavailable("已跳过链接、云端占位或非目录")
            child = os.open(part, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
            if (not os.path.samestat(os.fstat(fd), info)
                    or (index >= base and identity(info) != expected[index - base])):
                raise Unavailable("目录在扫描期间发生变化")
        yield fd
    finally:
        os.close(fd)


def validate_file(info, stamp, changed="文件已变化，已跳过"):
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
            or offline(info) or version(info) != stamp):
        raise Unavailable(changed)


@contextmanager
def checked_stream(path, parents, stamp, changed="文件已变化，已跳过"):
    """Read a single owned file by its scanned parent chain and exact version."""
    with open_directory(path.parent, expected=parents) as folder:
        validate_file(os.stat(path.name, dir_fd=folder, follow_symlinks=False), stamp, changed)
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path.name, flags, dir_fd=folder), "rb", buffering=0) as stream:
            validate_file(os.fstat(stream.fileno()), stamp, changed)
            yield stream
            validate_file(os.fstat(stream.fileno()), stamp, changed)
    # A concurrent rename may have detached a still-valid descriptor.
    with open_directory(path.parent, expected=parents) as folder:
        validate_file(os.stat(path.name, dir_fd=folder, follow_symlinks=False), stamp, changed)


@dataclass(frozen=True, slots=True)
class Root:
    key: str
    path: Path
    label: str
    source: str
    custom: bool = False


def roots(home, extra=None, codex_home=None, *, common=True):
    result = [Root(key, home / relative, label, "claude" if key == "claude" else "codex")
              for key, relative, label in ROOTS]
    # Explicit override, never interpret an arbitrary path as a cleanup root.
    if (codex_home and codex_home.is_absolute() and codex_home != home / ".codex"
            and not home.is_relative_to(codex_home) and ".." not in codex_home.parts):
        result.append(Root("external", codex_home, "Codex 自定义数据", "codex"))
    if common:
        for key, (leaf, label) in APP_CACHES.items():
            try:
                with open_directory(home / leaf):
                    result.append(Root(key, home / leaf, label, "shared"))
            except (OSError, Unavailable):
                continue
    if extra is not None:
        result.append(Root("extra", extra, extra.name or "所选卷", "shared", True))
    return result


def overlaps(left, right):
    """Treat case and Unicode variants conservatively on macOS volumes."""
    a = Path(unicodedata.normalize("NFD", str(left)).casefold())
    b = Path(unicodedata.normalize("NFD", str(right)).casefold())
    return a.is_relative_to(b) or b.is_relative_to(a)


def session_info(root, parts):
    """Return a verified grouping key, project label and member type, or None."""
    if root in ("codex", "external") and parts[0] in ("sessions", "archived_sessions"):
        if len(parts) == 5 and not valid_date(parts[1:4]):
            return
        if len(parts) not in (2, 5):
            return
        if match := ROLLOUT.fullmatch(parts[-1]):
            return match[1].lower(), "", "归档记录" if parts[0] == "archived_sessions" else "会话记录"
    if root == "claude" and parts[0] == "projects":
        if len(parts) == 3 and (match := CLAUDE.fullmatch(parts[2])):
            return match[1].lower(), parts[1], "会话记录"
        if (len(parts) == 5 and parts[3] == "subagents" and re.fullmatch(UUID, parts[2])
                and SUBAGENT.fullmatch(parts[-1])):
            return parts[2].lower(), parts[1], "子会话记录"


def valid_date(parts):
    try:
        return len(parts) == 3 and date.fromisoformat("-".join(parts)).isoformat() == "-".join(parts)
    except ValueError:
        return False


def protected_work(name, item):
    return item.st_uid != os.getuid() or name.casefold() in (".git", "output", "outputs")


def cache_kind(root, parts):
    if not parts:
        return
    rule = CACHE_RULES.get((root, parts[:-1]))
    if rule and rule[0].fullmatch(parts[-1]):
        return rule[1]


def allowed_kind(root, parts, info, now, days=30):
    """Exact locations and names only. No recursive or generic extension rules."""
    if days not in RETENTION_DAYS:
        return
    if len(parts) not in (2, 3, 4) and not (len(parts) == 1 and root in APP_CACHES):
        return
    if (info.st_uid != os.getuid() or not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1 or offline(info) or info.st_mtime > now - days * 86400):
        return
    if root == "codex" and len(parts) == 2 and parts[0] == "log" and ROTATED.fullmatch(parts[1]):
        return "Codex 轮转日志"
    if root == "logs" and len(parts) == 4 and valid_date(parts[:3]) and DESKTOP_LOG.fullmatch(parts[3]):
        return "Codex 历史运行日志"
    if root == "claude" and len(parts) == 2 and parts[0] == "debug" and DEBUG.fullmatch(parts[1]):
        return "Claude Code 调试日志"
    return cache_kind(root, parts)
