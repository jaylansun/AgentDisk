"""On-demand inventory of third-party app bundles and their user-level data."""

from collections import Counter
from dataclasses import dataclass
import os
from pathlib import Path
import plistlib
import re
import secrets
import stat
import subprocess
from xml.parsers.expat import ExpatError

if __package__:
    from .storage import open_directory, offline, overlaps, version, Unavailable
    from .targets import Inspection, inspect_tree
else:
    from storage import open_directory, offline, overlaps, version, Unavailable
    from targets import Inspection, inspect_tree


BUNDLE_ID = re.compile(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
PROTECTED = ("com.apple.", "app.agentdisk.", "app.diskmori.")
LOCATIONS = (
    ("Caches", "", "应用缓存", "下次启动可能需要重新下载。"),
    ("Logs", "", "应用日志", "可能失去历史排障线索。"),
    ("Saved Application State", ".savedState", "窗口状态", "再次安装后不再恢复窗口。"),
    ("Preferences", ".plist", "偏好设置", "移走后会丢失本机偏好。"),
    ("WebKit", "", "网页数据", "可能包含本地网站数据和登录状态。"),
    ("HTTPStorages", "", "网络存储", "可能包含 Cookie 和登录状态。"),
    ("HTTPStorages", ".binarycookies", "网络 Cookie", "可能需要重新登录。"),
    ("Application Support", "", "应用支持数据", "可能包含个人数据和数据库。请先备份并逐项核对。"),
)


@dataclass(frozen=True)
class Bundle:
    path: Path
    name: str
    identifier: str
    release: str
    stamp: tuple


def read_bundle(path):
    """Read just the app's own Info.plist. Do not load an app's code or plugins."""
    if path.suffix.lower() != ".app" or path.stem in (".", "..") or not path.name.isprintable():
        return
    with open_directory(path) as folder:
        outer = os.fstat(folder)
    with open_directory(path / "Contents") as contents:
        fd = os.open("Info.plist", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=contents)
        with os.fdopen(fd, "rb") as file:
            meta = os.fstat(file.fileno())
            if not stat.S_ISREG(meta.st_mode) or offline(meta) or meta.st_size > 2_000_000:
                return
            try:
                data = plistlib.loads(file.read(2_000_001))
            except (ValueError, TypeError, OverflowError, RecursionError, IndexError, ExpatError,
                    plistlib.InvalidFileException):
                return
    if not isinstance(data, dict) or data.get("CFBundlePackageType") != "APPL":
        return
    key = data.get("CFBundleIdentifier")
    if (not isinstance(key, str) or len(key) > 200 or not BUNDLE_ID.fullmatch(key)
            or (key.casefold() + ".").startswith(PROTECTED) or path.stem.casefold() in ("agentdisk", "diskmori")):
        return
    release = data.get("CFBundleShortVersionString", "")
    return Bundle(path, path.stem, key, release[:60] if isinstance(release, str) and release.isprintable() else "",
                  (version(outer), version(meta)))


def running(identifier):
    import AppKit as NS
    import objc

    with objc.autorelease_pool():
        return bool(NS.NSRunningApplication.runningApplicationsWithBundleIdentifier_(identifier))


def entries(directory):
    try:
        with open_directory(directory) as fd:
            return [directory / name for name in os.listdir(fd) if not name.startswith(".")]
    except (Unavailable, OSError):
        return []


def bundles(roots):
    for root in roots:
        for path in entries(root):
            # Also support a vendor's folder, never descend into another app.
            paths = [path] if path.suffix.lower() == ".app" else entries(path)
            for location in paths:
                try:
                    app = read_bundle(location)
                    if app:
                        yield app
                except (OSError, Unavailable):
                    continue


def has_uninstaller(app):
    locations = [app.path / "Contents/Resources", app.path / "Contents/Library"]
    locations.append(app.path.parent)
    for folder in locations:
        for path in entries(folder):
            title = path.stem.casefold()
            if folder.name == "Applications" and app.name.casefold() not in title:
                continue
            if (title.startswith(("uninstall", "卸载")) or title.endswith(("uninstaller", "卸载程序"))) and (
                    path.suffix.casefold() in (".app", ".pkg", "", ".command")):
                return True
    return False


def present(path):
    try:
        with open_directory(path.parent) as parent:
            meta = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            return not stat.S_ISLNK(meta.st_mode) and not offline(meta)
    except (OSError, Unavailable):
        return False


CODEX_ID = "com.openai.codex"
CODEX_TEAM = "2DC432GLL2"


def verified_codex(path):
    """A copied bundle identifier must never authorize access to the profile."""
    requirement = (f'anchor apple generic and identifier "{CODEX_ID}" '
                   f'and certificate leaf[subject.OU] = "{CODEX_TEAM}"')
    try:
        result = subprocess.run(["/usr/bin/codesign", "--verify", "--strict", "-R=" + requirement, str(path)],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def codex_cli_busy():
    try:
        result = subprocess.run(["/usr/bin/pgrep", "-x", "-u", str(os.getuid()), "codex"],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=3)
        return result.returncode != 1 or bool(result.stdout or result.stderr)
    except (OSError, subprocess.SubprocessError):
        return True


def library_locations(home, key):
    for folder, suffix, name, impact in LOCATIONS:
        yield (home / "Library" / folder / (key + suffix), name, impact, "data",
               suffix in (".plist", ".binarycookies"))


def codex_locations(home):
    # Fixed destinations only. Do not match "OpenAI", arbitrary app names,
    # environment variables, or project-local .codex folders.
    profile = "包含会话、登录信息、配置、技能、数据库、生成图片和工作树。也会影响独立 CLI，请先备份。"
    yield home / ".codex", "Codex 个人数据（~/.codex）", profile, "profile", False
    desktop = home / "Library/Application Support/Codex"
    yield desktop, "Codex 桌面数据", "含本地存储、登录状态和缓存。", "codexData", False
    yield home / ".cache/codex-runtimes", "Codex 运行时", "其他 Codex 工具可能需要重新下载。", "data", False
    yield home / "Library/Caches/Codex", "Codex 桌面缓存", "重新安装后可再生成。", "data", False
    yield home / "Library/Logs/Codex", "Codex 桌面日志", "移走后无法再查看这些诊断记录。", "data", False
    yield from library_locations(home, CODEX_ID)


def codex_retained(home, external):
    yield home / "Documents/Codex", "Codex 任务与交付物", "保留 outputs。工作文件可在「项目管理 → Codex 任务」中单独核对。"
    group = f"{CODEX_TEAM}.{CODEX_ID}.notifications"
    yield home / "Library/Group Containers" / group, "通知共享容器", "由系统和通知扩展管理，保留。"
    if external:
        yield external, "自定义 CODEX_HOME", "可能包含其他项目或共享内容，请在 Finder 核对。"


def codex_location(review, path, name, reason, kind, sizes, *, single_file=False, stamp=None, external=None):
    try:
        with open_directory(path.parent) as parent:
            meta = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        if stat.S_ISLNK(meta.st_mode) or offline(meta):
            raise Unavailable("链接或云端占位，已保护")
    except FileNotFoundError:
        return
    except (OSError, Unavailable) as exc:
        message = str(exc) if isinstance(exc, Unavailable) else "无法读取，已保护"
        review.protect(path, message, name=name, revealable=False)
        return
    if external and kind != "keep" and overlaps(external, path):
        review.protect(path, "与自定义 CODEX_HOME 重叠，已保护。", name=name, amount=sizes.get(path))
    elif review.blocked or kind == "keep":
        amount = sizes.get(path)
        if amount is None and kind == "data" and meta.st_uid == os.getuid():
            # Some bundle-ID locations are outside the daily scan. Bound
            # the extra work while the app is still writing to its storage.
            try:
                amount = inspect_tree(path, limit=20_000, timeout=.4).amount
            except (OSError, Unavailable):
                pass
        review.protect(path, reason, name=name, amount=amount)
    else:
        review.add(path, name, reason, kind, single_file=single_file, expected_stamp=stamp)


class Applications:
    def __init__(self, home, *, system=False, is_running=running):
        self.home = home
        self.roots = ([Path("/Applications")] if system else []) + [home / "Applications"]
        self.is_running = is_running
        self.cli_busy = codex_cli_busy if system else lambda: False
        self.verify_codex = verified_codex
        self.installed = {}
        self.retry_token = None
        self.remaining = {}

    def list(self, remaining=None):
        apps = sorted(bundles(self.roots), key=lambda a: a.name.casefold())
        self.installed = {secrets.token_hex(16): app for app in apps}
        counts = Counter(app.identifier.casefold() for app in apps)
        rows = [dict(id=token, name=a.name, identifier=a.identifier, path=str(a.path),
                     release=a.release, duplicate=counts[a.identifier.casefold()] > 1, codex=a.identifier == CODEX_ID)
                for token, a in self.installed.items()]
        self.retry_token = None
        self.remaining = {}
        if remaining and not counts[CODEX_ID]:
            # A receipt only filters the built-in paths. Never take a target
            # path from the database or a WebView request.
            self.remaining = {p: remaining[str(p)] for p, *_ in codex_locations(self.home)
                              if str(p) in remaining and present(p)}
            if self.remaining:
                self.retry_token = secrets.token_hex(16)
                rows.insert(0, dict(id=self.retry_token, name="Codex 卸载残留", identifier=CODEX_ID,
                                    path="", release="", duplicate=False, codex=True, retry=True))
        return rows

    def lookup(self, token):
        app = self.installed.get(token)
        if app is None or read_bundle(app.path) != app:
            raise Unavailable("应用已变化，请刷新列表")
        return app

    def inspect_leftovers(self, token, sizes, external):
        def check():
            if self.is_running(CODEX_ID) or self.cli_busy():
                raise Unavailable("请退出 Codex 和 CLI 后重新检查")
            if token != self.retry_token or any(app.identifier.casefold() == CODEX_ID for app in bundles(self.roots)):
                raise Unavailable("应用列表已变化，请刷新列表")

        review = Inspection("Codex 卸载残留", "codexRetry", check)
        try:
            check()
        except Unavailable as exc:
            review.blocked = str(exc)
        for path, name, impact, kind, single in codex_locations(self.home):
            if path in self.remaining:
                codex_location(review, path, name, impact, kind, sizes, single_file=single,
                               stamp=self.remaining[path], external=external)
        return review

    def inspect(self, token, *, sizes=None, external=None):
        if self.retry_token and token == self.retry_token:
            return self.inspect_leftovers(token, sizes or {}, external)
        app = self.lookup(token)
        key = app.identifier
        codex = key.casefold() == CODEX_ID
        sizes = sizes or {}

        def busy():
            return self.is_running(key) or (codex and self.cli_busy())

        def check():
            if busy():
                raise Unavailable("应用或 CLI 正在运行，请退出后重新检查")
            if os.path.lexists(app.path):
                self.lookup(token)
                if has_uninstaller(app):
                    raise Unavailable("发现原厂卸载程序，请优先使用")
            if any(other.identifier.casefold() == key.casefold() and other.path != app.path
                   for other in bundles(self.roots)):
                raise Unavailable("检测到其他同标识应用，无法独占其关联数据")

        review = Inspection(app.name, "codexUninstall" if codex else "uninstall", check)
        if has_uninstaller(app):
            review.protect(app.path, "发现原厂卸载程序。请优先使用它处理扩展和后台服务。")
            return review
        if any(a.identifier.casefold() == key.casefold() and a != app for a in self.installed.values()):
            review.protect(app.path, "发现多个相同标识的副本，关联数据可能共用。请在 Finder 核对。")
            return review
        if busy():
            if not codex:
                review.protect(app.path, "正在运行，请先退出应用再重新检查。不会强制结束进程。")
                return review
            # Leave the inventory visible even when the app is in use. No
            # target IDs are issued until a fresh inspection after exit.
            review.blocked = f"请退出 {app.name} 和 Codex CLI 后重新检查。当前仅供查看。"
        else:
            impact = "应用本体。卸载不会取消订阅。"
            if codex:
                impact = f"将移走整个 {app.name}.app 和随附的 Codex CLI。不会取消订阅。"
            review.add(app.path, app.name + ".app", impact, "app")
            if not review.targets:
                return review
            if codex and (key != CODEX_ID or not self.verify_codex(app.path)):
                review.targets.clear()
                review.protect(app.path, "无法验证 Codex 的开发者签名，已保护应用和关联数据。")
                return review
        library = self.home / "Library"
        if codex:
            reserved = set()
            for path, name, impact, kind, single in codex_locations(self.home):
                reserved.add(path)
                codex_location(review, path, name, impact, kind, sizes, single_file=single, external=external)
            for path, name, reason in codex_retained(self.home, external):
                if path not in reserved:
                    codex_location(review, path, name, reason, "keep", sizes)
        else:
            for path, name, impact, kind, single in library_locations(self.home, key):
                if present(path):
                    review.add(path, name, impact, kind, single_file=single)
        for parent in ("Application Support", "Logs", "Caches"):
            path = library / parent / app.name
            if codex and app.name.casefold() == "codex":
                continue
            if app.name.casefold() != key.casefold() and present(path):
                review.protect(path, "仅名称相同，可能共用。请在 Finder 核实。")
        container = library / "Containers" / key
        if present(container):
            review.protect(container, "沙盒容器可能存有文稿，需手动确认。")
        return review
