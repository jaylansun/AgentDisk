"""Bounded directory discovery. Finding a project never authorizes moving its files."""

from collections import deque
import os
import stat
import time

if __package__:
    from .disk_policy import PACKAGES, folded, starts
    from .storage import Unavailable, identity, offline, open_directory
else:
    from disk_policy import PACKAGES, folded, starts
    from storage import Unavailable, identity, offline, open_directory

BASES = ("Developer", "Projects", "Code", "IdeaProjects", "Documents", "Desktop",
         "GitHub", "Workspace", "Repos", "Source", "Work", "Dev", "WebStormProjects",
         "PycharmProjects", "AndroidStudioProjects", "Documents/GitHub", "Documents/Projects")
MANIFESTS = frozenset(("package.json", "pyproject.toml", "requirements.txt", "Cargo.toml",
                       "pom.xml", "build.gradle", "build.gradle.kts", "go.mod", "Package.swift",
                       "composer.json", "Gemfile", "setup.py", "CMakeLists.txt", "pubspec.yaml"))
SOURCE_FILES = (".py", ".ipynb", ".js", ".ts", ".jsx", ".tsx", ".vue", ".swift", ".m", ".mm",
                ".java", ".kt", ".go", ".rs", ".c", ".cpp", ".cs", ".rb", ".php", ".dart")
EXCLUDED = frozenset(("library", "applications", "node_modules", "target", "build", "dist", "venv",
                      "outputs", "output", "vendor", "public", "shared", "sites", "box sync",
                      "site-packages", "__pycache__", "coverage", "deriveddata", "bower_components"))
MAX_PROJECTS = 180
MAX_DIRS = 2000
MAX_ENTRIES = 40000
MAX_HINTS = 384


def acceptable(name):
    return (bool(name) and name.isprintable() and not name.startswith(".")
            and name not in EXCLUDED and not name.endswith(PACKAGES)
            and not name.startswith(("onedrive", "dropbox", "google drive", "icloud")))


class ProjectSearch:
    def __init__(self, home, device, excluded):
        self.home, self.device = home, device
        self.excluded = tuple(folded(path.parts) for path in excluded)
        self.reset()

    def reset(self):
        self.pending = deque()
        self.visited = {}
        self.rows = []
        self.skipped = self.entries = 0
        self.limited = False

    def allowed(self, path, *, parent=False):
        if not path.is_relative_to(self.home) or path == self.home:
            return False
        if not all(acceptable(s) for s in folded(path.relative_to(self.home).parts)):
            return False
        full = folded(path.parts)
        return not any(starts(full, other) or not parent and starts(other, full) for other in self.excluded)

    def check(self, path, anchor=None):
        if not self.allowed(path, parent=True):
            raise Unavailable("请选择个人主目录中的本地文件夹。同步目录、Agent 数据和只读分析位置已排除。")
        with open_directory(path, expected=(anchor,) if anchor else ()) as fd:
            current = os.fstat(fd)
            if current.st_dev != self.device or current.st_uid != os.getuid():
                raise Unavailable("只能添加本人拥有、位于启动磁盘的文件夹")
            return identity(current)

    def contents(self, path, fd, depth, deadline):
        markers, children = set(), []
        with os.scandir(fd) as stream:
            for entry in stream:
                self.entries += 1
                if self.entries > MAX_ENTRIES or time.monotonic() > deadline:
                    self.limited = True
                    break
                name = entry.name
                # A directly selected folder may contain loose source files.
                # Do not infer a project from a random script during auto-discovery.
                source = depth == 4 and not markers and not name.startswith(".") and name.lower().endswith(SOURCE_FILES)
                if source or name in MANIFESTS or name == ".git" or name.endswith((".xcodeproj", ".csproj", ".sln")):
                    item = entry.stat(follow_symlinks=False)
                    if (not offline(item) and item.st_dev == self.device and item.st_uid == os.getuid()
                            and (stat.S_ISREG(item.st_mode) or stat.S_ISDIR(item.st_mode)
                                 and (name == ".git" or name.endswith(".xcodeproj")))):
                        markers.add("source" if source else name)
                if depth and acceptable(name.casefold()) and entry.is_dir(follow_symlinks=False):
                    if len(children) + len(self.pending) < MAX_DIRS:
                        children.append(path / name)
                    else:
                        self.limited = True
        return markers, children

    def search(self, roots, deadline):
        """Breadth first. A repository with multiple manifests can have several modules."""
        self.pending.extend(roots)
        while self.pending:
            if (len(self.visited) >= MAX_DIRS or len(self.rows) >= MAX_PROJECTS
                    or self.entries >= MAX_ENTRIES or time.monotonic() >= deadline):
                self.limited = True
                break
            path, depth, expected = self.pending.popleft()
            if not self.allowed(path, parent=True):
                continue
            try:
                with open_directory(path, expected=(expected,) if expected else ()) as fd:
                    meta = os.fstat(fd)
                    node = identity(meta)
                    previous = self.visited.get(node, -1)
                    if meta.st_dev != self.device or meta.st_uid != os.getuid() or previous >= depth:
                        continue
                    self.visited[node] = depth
                    markers, children = self.contents(path, fd, depth, deadline)
                    if previous < 0 and markers and self.allowed(path):
                        self.rows.append((path, node, markers))
                    # A selected folder may itself be a workspace with arbitrary package names.
                    if depth < 4 and markers - {".git"}:
                        children = [p for p in children if p.name.casefold() in (
                            "apps", "packages", "services", "client", "server", "app", "ui", "web",
                            "frontend", "backend", "api", "modules", "mobile", "desktop", "tools",
                            "core", "src-tauri", "android", "ios", "python", "js", "rust", "scripts")]
                    self.pending.extend((child, depth - 1, None) for child in children)
            except FileNotFoundError:
                continue
            except (OSError, Unavailable, UnicodeError):
                self.skipped += 1

    def discover(self, locations, hints, deadline):
        # Explicit additions get priority. A full-disk hint is only a starting
        # directory, not authority to use the old index or the manifest.
        self.search(((path, 4, anchor) for path, anchor in locations), deadline)
        if self.pending:
            return
        roots = [(self.home / name, 3, None) for name in BASES]
        for path, node in hints:
            if time.monotonic() >= deadline:
                self.limited = True
                break
            if node not in self.visited:
                roots.append((path, 0, node))
        self.search(roots, deadline)
