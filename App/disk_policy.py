"""Classification for the startup disk. Visibility never grants Trash access."""

from dataclasses import dataclass
import os
from pathlib import Path
import stat
import unicodedata

if __package__:
    from .storage import APP_CACHES, DATA_VOLUME, offline, roots
else:
    from storage import APP_CACHES, DATA_VOLUME, offline, roots


MIB = 1 << 20
DAY = 86400
QUIET = 300
GROUP_RULES = ("cache", "build", "logs")
# Only these fixed paths extend manual review into otherwise protected locations.
# Never infer recoverability from a word such as "cache" in an arbitrary path.
REVIEW_ROOTS = {
    ("library", "caches"): ("cache", "cache"),
    ("library", "logs"): ("logs", "logs"),
    ("library", "developer", "xcode", "deriveddata"): ("developer", "build"),
    (".npm", "_cacache"): ("developer", "build"),
    (".npm", "_logs"): ("logs", "logs"),
    (".gradle", "caches"): ("developer", "build"),
    (".cargo", "registry", "cache"): ("developer", "build"),
    **{(".cache", name): ("developer", "build") for name in ("pip", "uv", "yarn", "go-build")},
}
LOCATIONS = {
    "downloads": "downloads", "movies": "media", "pictures": "media", "music": "media",
    "desktop": "desktop", "documents": "documents", "applications": "apps", ".trash": "trash",
    "library": "library", ".cache": "cache", ".npm": "developer", ".gradle": "developer",
    ".cargo": "developer", ".m2": "developer", ".rustup": "developer", ".docker": "developer",
}
PACKAGES = (".app", ".appex", ".bundle", ".plugin", ".framework", ".kext", ".photoslibrary",
            ".photolibrary", ".imovielibrary", ".musiclibrary", ".library", ".sparsebundle",
            ".pvm", ".vmbundle", ".vmwarevm", ".xcodeproj", ".xcworkspace", ".playground",
            ".pages", ".numbers", ".key", ".rtfd", ".logicx", ".fcpbundle", ".backupdb",
            ".download", ".icloud", ".crdownload")
RESERVED = {"outputs", "output", "node_modules", "__pycache__", "lost+found", "backups.backupdb"}
SENSITIVE = (".keychain", ".keychain-db", ".pem", ".key", ".p12", ".pfx", ".kdbx", ".mobileprovision",
             ".sqlite", ".sqlite3", ".db", "-wal", "-shm", "-journal", ".ldb", ".realm",
             ".icloud", ".crdownload", ".part", ".download")
INSTALLERS = (".dmg", ".pkg", ".mpkg", ".iso", ".xip", ".exe", ".msi", ".apk")
ARCHIVES = (".zip", ".7z", ".rar", ".gz", ".tgz", ".tar", ".xz", ".bz2", ".zst")
VIDEO = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mpg", ".mpeg", ".mts")
LOGS = (".log", ".log.gz", ".crash", ".ips", ".tracev3")
BLOCK_FLAGS = (getattr(stat, "UF_IMMUTABLE", 2) | getattr(stat, "SF_IMMUTABLE", 0x20000)
               | getattr(stat, "UF_APPEND", 4) | getattr(stat, "SF_APPEND", 0x40000)
               | getattr(stat, "SF_RESTRICTED", 0x80000))

REASONS = {
    "quick": "固定缓存目录，仅首页识别的可重建项可清理",
    "system": "系统和其他用户的文件仅供查看",
    "app": "应用包受保护，请到应用管理中核对",
    "agent": "请在 Agent 专项清理中核对，保留交付物",
    "library": "应用数据、配置和数据库受保护",
    "trash": "已在废纸篓中，不会自动清空",
    "protected": "共享、隐藏、同步目录或受保护的文件",
    "recent": "最近仍有写入，稍后重新扫描",
    "log": "仅可手选已停写的历史日志",
    "empty": "没有分配磁盘空间",
}

IMPACT = {
    "cache": "应用可能需要重新下载数据，请先退出相关应用。",
    "build": "可能需要重新构建或下载依赖，请先停止构建。",
    "logs": "移走后可能缺少排查问题的记录。",
    "installers": "请确认安装已完成，并且无需保留此安装文件。",
    "archives": "请检查压缩包是否包含唯一副本。",
    "videos": "请确认不再使用这段视频。",
    "personal": "个人文件可能是唯一副本，移走后原路径将失效。",
}


def sensitive_name(name):
    lower = name.casefold()
    return lower.endswith(SENSITIVE) or lower in (
        "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "credentials", "credentials.json", "auth.json",
    )


def folded(parts):
    return tuple(unicodedata.normalize("NFD", part).casefold() for part in parts)


def starts(parts, prefix):
    return parts[:len(prefix)] == prefix


QUICK_LEAVES = {folded(Path(path).parts) for path, _ in APP_CACHES.values()}


@dataclass(frozen=True, slots=True)
class Area:
    family: str
    rule: str  # One of the three explicit review roots, personal, or a protection reason.


class DiskPolicy:
    def __init__(self, root, home, now, codex_home=None):
        self.uid = os.getuid()
        self.home = folded(home.relative_to(root).parts) if home.is_relative_to(root) else None
        self.agent = []
        for location in roots(home, codex_home=codex_home, common=False):
            path = location.path
            if path.is_relative_to(DATA_VOLUME):
                path = Path("/") / path.relative_to(DATA_VOLUME)
            if path.is_relative_to(root):
                self.agent.append(folded(path.relative_to(root).parts))
        self.now = now

    def area(self, parts):
        """Calculated once per directory. Parts are normalized relative to the scan root."""
        if self.home is None or not starts(parts, self.home):
            first = parts[0] if parts else ""
            if first == "applications" or parts[:2] == ("system", "applications"):
                return Area("apps", "app")
            if first == "users":
                return Area("users", "system")
            if first == "library":
                return Area("library", "system")
            return Area("system", "system")
        p = parts[len(self.home):]
        if any(starts(parts, path) for path in self.agent):
            return Area("agent", "agent")
        if p in QUICK_LEAVES:
            return Area("cache", "quick")
        if not p:
            return Area("personal", "personal")
        family = LOCATIONS.get(p[0], "personal")
        if family == "trash":
            return Area(family, "trash")
        if family == "apps" or any(s.endswith(".app") for s in p):
            return Area("apps", "app")
        if p[:2] == ("library", "developer"):
            family = "developer"
        if p[0] != "library" and any(s in ("target", "build", "venv") for s in p):
            return Area(family, "protected")
        if any(s in RESERVED or s.endswith(PACKAGES) or not s.isprintable() for s in p):
            return Area(family, "protected")
        for prefix, (group, rule) in REVIEW_ROOTS.items():
            if starts(p, prefix):
                # Xcode checkouts and archives may contain changes or the only copy of a product.
                if prefix[-1] == "deriveddata" and (len(p) < 6 or p[5] not in ("build", "index.noindex", "logs")):
                    return Area(group, "library")
                if any(s.startswith(".") for s in p[len(prefix):]):
                    return Area(group, "protected")
                return Area(group, rule)
        if p[0] == "library":
            return Area(family, "library")
        if (any(s.startswith(".") for s in p) or p[0] in ("public", "shared", "sites")
                or p[0].startswith(("icloud", "dropbox", "onedrive", "google drive", "box sync"))):
            return Area(family, "protected")
        return Area(family, "personal")

    def group_depth(self, parts):
        """Group manual reviews by app/tool, never by a parent containing unrelated documents."""
        base = len(self.home)
        p = parts[base:]
        if p[:2] == ("library", "developer"):
            return base + 5  # Xcode DerivedData project
        if p[0] == "library":
            return base + min(3, len(p))  # app under Caches or Logs, or loose files at the root
        return base + 2  # one exact package manager cache

    def classify(self, area, name, info):
        """Return one mutually exclusive review topic or a reason to keep the file."""
        rule = area.rule
        if rule not in ("personal", "cache", "build", "logs"):
            return rule
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != self.uid
                or offline(info) or getattr(info, "st_flags", 0) & BLOCK_FLAGS
                or name.startswith(".") or not name.isprintable()):
            return "protected"
        if not info.st_blocks:
            return "empty"
        if sensitive_name(name):
            return "protected"
        lower = name.casefold()
        if info.st_mtime > self.now - (QUIET if rule == "personal" else DAY):
            return "recent"
        if rule == "logs" and not lower.endswith(LOGS):
            return "log"
        if rule != "personal":
            return rule
        if lower.endswith(INSTALLERS):
            return "installers"
        if lower.endswith(ARCHIVES):
            return "archives"
        if lower.endswith(VIDEO):
            return "videos"
        return "personal"
