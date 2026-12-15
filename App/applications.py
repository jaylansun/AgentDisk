"""On-demand inventory of third-party app bundles and their user-level data."""

from collections import Counter
from dataclasses import dataclass
import os
from pathlib import Path
import plistlib
import re
import secrets
import stat
from xml.parsers.expat import ExpatError

if __package__:
    from .storage import open_directory, offline, version, Unavailable
    from .targets import Inspection
else:
    from storage import open_directory, offline, version, Unavailable
    from targets import Inspection


BUNDLE_ID = re.compile(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
PROTECTED = ("com.apple.", "app.agentdisk.")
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
            or (key.casefold() + ".").startswith(PROTECTED) or path.stem.casefold() == "agentdisk"):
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


class Applications:
    def __init__(self, home, *, system=False, is_running=running):
        self.home = home
        self.roots = ([Path("/Applications")] if system else []) + [home / "Applications"]
        self.is_running = is_running
        self.installed = {}

    def list(self):
        apps = sorted(bundles(self.roots), key=lambda a: a.name.casefold())
        self.installed = {secrets.token_hex(16): app for app in apps}
        counts = Counter(app.identifier.casefold() for app in apps)
        return [dict(id=token, name=a.name, identifier=a.identifier, path=str(a.path),
                     release=a.release, duplicate=counts[a.identifier.casefold()] > 1)
                for token, a in self.installed.items()]

    def lookup(self, token):
        app = self.installed.get(token)
        if app is None or read_bundle(app.path) != app:
            raise Unavailable("应用已变化，请刷新列表")
        return app

    def inspect(self, token):
        app = self.lookup(token)
        key = app.identifier

        def check():
            if self.is_running(key):
                raise Unavailable("应用仍在运行，请退出应用后再检查")
            if os.path.lexists(app.path):
                self.lookup(token)
                if has_uninstaller(app):
                    raise Unavailable("发现原厂卸载程序，请优先使用")
            if any(other.identifier.casefold() == key.casefold() and other.path != app.path
                   for other in bundles(self.roots)):
                raise Unavailable("检测到其他同标识应用，无法独占其关联数据")

        review = Inspection(app.name, "uninstall", check)
        if self.is_running(key):
            review.protect(app.path, "正在运行，请先退出应用再重新检查。不会强制结束进程。")
            return review
        if has_uninstaller(app):
            review.protect(app.path, "发现原厂卸载程序。请优先使用它处理扩展和后台服务。")
            return review
        if any(a.identifier.casefold() == key.casefold() and a != app for a in self.installed.values()):
            review.protect(app.path, "发现多个相同标识的副本，关联数据可能共用。请在 Finder 核对。")
            return review
        review.add(app.path, app.name + ".app", "应用本体。卸载不会取消订阅。", "app")
        if not review.targets:
            return review
        library = self.home / "Library"
        for folder, suffix, name, impact in LOCATIONS:
            location = library / folder / (key + suffix)
            if present(location):
                review.add(location, name, impact, "data", single_file=suffix in (".plist", ".binarycookies"))
        for parent in ("Application Support", "Logs", "Caches"):
            path = library / parent / app.name
            if app.name.casefold() != key.casefold() and present(path):
                review.protect(path, "仅名称相同，可能共用。请在 Finder 核实。")
        container = library / "Containers" / key
        if present(container):
            review.protect(container, "沙盒容器可能存有文稿，需手动确认。")
        return review
