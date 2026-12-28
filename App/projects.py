"""Discovery and manual retirement of generated development directories."""

from dataclasses import dataclass
import os
import stat
import time

if __package__:
    from .changes import Location
    from .measure import measure
    from .storage import Unavailable, digest, identity, offline, open_directory, overlaps, version
    from .targets import Inspection
else:
    from changes import Location
    from measure import measure
    from storage import Unavailable, digest, identity, offline, open_directory, overlaps, version
    from targets import Inspection

# Only the native folder picker can extend this list. An analysis-only root
# never authorizes a project. No project command or manifest is executed.
BASES = ("Developer", "Projects", "Code", "IdeaProjects", "Documents/GitHub", "Documents/Projects")
EXCLUDED = {"Library", "Applications", "node_modules", "target", "build", "dist", "work",
            "outputs", "output", "vendor", "Dropbox", "OneDrive", "Google Drive"}
MAX_PROJECTS = 180
QUIET = 300


@dataclass(frozen=True)
class Recipe:
    tool: str
    manifest: str
    folder: str
    locks: tuple
    markers: tuple


NODE_MARKERS = {
    "package-lock.json": (".package-lock.json",),
    "pnpm-lock.yaml": (".modules.yaml",),
    "yarn.lock": (".yarn-integrity", ".yarn-state.yml"),
    "bun.lock": (".bun",),
}
RECIPES = (
    Recipe("Node.js", "package.json", "node_modules",
           (("package-lock.json", "npm ci"), ("pnpm-lock.yaml", "pnpm install --frozen-lockfile"),
            ("yarn.lock", "yarn install --frozen-lockfile"),
            ("bun.lock", "bun install --frozen-lockfile")),
           tuple(name for markers in NODE_MARKERS.values() for name in markers)),
    Recipe("Python", "pyproject.toml", ".venv",
           (("uv.lock", "uv sync --frozen"), ("poetry.lock", "poetry install"),
            ("requirements.txt", "python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt")),
           ("pyvenv.cfg",)),
    Recipe("Rust", "Cargo.toml", "target", (("Cargo.lock", "cargo build --locked"),),
           (".rustc_info.json", "CACHEDIR.TAG")),
    Recipe("Maven", "pom.xml", "target", (("pom.xml", "mvn package"),),
           ("maven-status", "maven-archiver")),
    Recipe("Gradle", "build.gradle", "build", (("build.gradle", "gradle build"),),
           ("generated", "intermediates", "reports")),
)
SKIP = {s.casefold() for s in EXCLUDED}


def child(fd, name):
    try:
        entry = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if offline(entry) or entry.st_uid != os.getuid() or stat.S_ISLNK(entry.st_mode):
        return None
    return entry


def manifest(fd, name):
    item = child(fd, name)
    if item and stat.S_ISREG(item.st_mode) and item.st_nlink == 1 and item.st_size > 0:
        return version(item)


def recipe_match(fd, recipe):
    name = recipe.manifest
    marker = manifest(fd, name)
    if not marker and name in ("pyproject.toml", "build.gradle"):
        name = "requirements.txt" if name == "pyproject.toml" else "build.gradle.kts"
        marker = manifest(fd, name)
    if not marker:
        return
    lock = command = ""
    signature = None
    for file, hint in recipe.locks:
        file = name if file == recipe.manifest else file
        stamp = manifest(fd, file)
        if not stamp:
            continue
        if lock:
            # requirements.txt can be an export of a locked Python project.
            if file == "requirements.txt":
                continue
            return name, marker, "", None, ""
        lock, signature, command = file, stamp, hint
    return name, marker, lock, signature, command


def evidence(path, recipe, device):
    """The root, manifest, lock and output signature must all still match."""
    with open_directory(path) as fd:
        info = os.fstat(fd)
        match = recipe_match(fd, recipe)
        item = child(fd, recipe.folder)
        if (not match or not match[2] or not item or not stat.S_ISDIR(item.st_mode)
                or info.st_dev != device or info.st_uid != os.getuid() or item.st_dev != device):
            raise Unavailable("缺少恢复依据，或项目位置已变化")
        if any(recipe_match(fd, other) for other in RECIPES if other != recipe and other.folder == recipe.folder):
            raise Unavailable("多个构建工具共用同一目录")
    with open_directory(path / recipe.folder, expected=(identity(info), identity(item))) as target:
        allowed = NODE_MARKERS.get(match[2], recipe.markers)
        if any(child(target, name) for name in recipe.markers if name not in allowed):
            raise Unavailable("安装痕迹与依赖锁不一致")
        for name in allowed:
            flag = child(target, name)
            if flag and (stat.S_ISDIR(flag.st_mode) if name in ("maven-status", "maven-archiver",
                    "generated", "intermediates", "reports", ".bun") else stat.S_ISREG(flag.st_mode)):
                return identity(info), match, identity(item), version(flag)
    raise Unavailable("未识别出工具生成的目录，已保留")


class Projects:
    def __init__(self, home, changes):
        self.home, self.changes = home, changes
        self.device, self.db = changes.device, changes.db
        self.registered = []
        self.index = {}
        self.db.execute("""CREATE TABLE IF NOT EXISTS dormant(
            id TEXT, tool TEXT, ts REAL, PRIMARY KEY(id, tool))""")

    def supported(self, path, excluded):
        if not path.is_absolute() or not path.is_relative_to(self.home) or path == self.home:
            return False
        if any(overlaps(path, other) for other in excluded):
            return False
        for part in path.relative_to(self.home).parts:
            if (not part.isprintable() or part.startswith(".") or part.casefold() in SKIP
                    or part.casefold().endswith((".app", ".bundle", ".photoslibrary", ".framework"))
                    or part.casefold().startswith(("onedrive -", "dropbox ("))):
                return False
        return True

    def add(self, path, excluded):
        if not self.supported(path, excluded):
            raise Unavailable("请选择主目录中独立的本地开发项目，避开同步、系统和 Agent 数据目录")
        with open_directory(path) as fd:
            if not any(recipe_match(fd, r) for r in RECIPES) or os.fstat(fd).st_dev != self.device:
                raise Unavailable("请选择含项目清单的本机目录，例如 package.json、pyproject.toml 或 Cargo.toml")
        if path not in self.registered:
            if len(self.registered) >= 20:
                raise Unavailable("本次运行已添加 20 个项目")
            self.registered.append(path)

    def collect(self, saved, excluded, *, budget=3.0):
        deadline = time.monotonic() + budget
        stack = [(self.home / name, 0) for name in reversed(BASES)] + [(p, 2) for p in self.registered]
        self.index = {}
        self.changes.forget_kind("project", "build")
        seen = set()
        skipped = 0
        rows = []
        while stack and len(seen) < 2000 and len(rows) < MAX_PROJECTS and time.monotonic() < deadline:
            path, depth = stack.pop()
            if not self.supported(path, excluded):
                continue
            try:
                with open_directory(path) as fd:
                    info = os.fstat(fd)
                    if info.st_dev != self.device or info.st_ino in seen or info.st_uid != os.getuid():
                        continue
                    seen.add(info.st_ino)
                    tools = [(recipe, m) for recipe in RECIPES if (m := recipe_match(fd, recipe))]
                    if tools:
                        rows.append(self.describe(path, fd, info, tools, saved, deadline))
                    elif depth < 2:
                        with os.scandir(fd) as stream:
                            for entry in stream:
                                if len(stack) >= 2400 or time.monotonic() > deadline:
                                    skipped += 1
                                    break
                                if not entry.name.startswith(".") and entry.is_dir(follow_symlinks=False):
                                    stack.append((path / entry.name, depth + 1))
            except FileNotFoundError:
                continue
            except (OSError, Unavailable, UnicodeError):
                skipped += 1
        return dict(rows=sorted(rows, key=lambda r: (-r["amount"], r["name"])),
                    limited=bool(stack), skipped=skipped)

    def describe(self, path, fd, info, tools, saved, deadline):
        key = digest("project", str(path), identity(info))
        retired = {x[0] for x in self.db.execute("SELECT tool FROM dormant WHERE id=?", (key,))}
        folders = {}
        records = []
        amount = 0
        names = set()
        for recipe, match in tools:
            leaf = recipe.folder
            item = child(fd, leaf)
            reason = ""
            if not item or not stat.S_ISDIR(item.st_mode):
                reason = "当前已休眠" if recipe.tool in retired else "没有已识别的生成目录"
            elif not match[2]:
                reason = "缺少依赖锁或恢复清单不明确"
            elif sum(r.folder == leaf for r, _ in tools) != 1:
                reason = "多个构建工具共用同一目录"
            elif item.st_mtime > time.time() - QUIET:
                reason = "近期仍有写入"
            if item and leaf not in names and stat.S_ISDIR(item.st_mode):
                names.add(leaf)
                measured = measure(path / leaf, timeout=min(.75, deadline-time.monotonic()), device=self.device)
                size = measured[0] if measured else None
                amount += size or 0
                if size is None:
                    reason = "未能完整统计"
                elif not size:
                    reason = "目录没有分配空间"
            else:
                size = 0
            if not reason:
                try:
                    folders[leaf] = recipe, evidence(path, recipe, self.device)
                except Unavailable as exc:
                    reason = str(exc) or "无法确认工具生成的目录"
                except OSError:
                    reason = "无法确认工具生成的目录"
            records.append(dict(name=leaf, tool=recipe.tool, amount=size, reason=reason, manifest=match[0],
                                lock=match[2], command=match[4] if not reason or not item and recipe.tool in retired else "",
                                asleep=recipe.tool in retired and not item))
        self.index[key] = (path, identity(info), folders)
        place = Location(path, path.name, "project", key)
        # Project size here means generated dependencies and build products only.
        if all(row["amount"] is not None for row in records):
            with self.db:
                self.changes.record(place, amount)
        for leaf in names:
            self.changes.register(Location(path / leaf, path.name + " · " + leaf, "build", key))
        return dict(id=key, name=path.name, path="~/" + str(path.relative_to(self.home)),
                    amount=amount, pinned=key in saved, folders=records)

    def lookup(self, key):
        project = self.index.get(key)
        if not project:
            raise Unavailable("请刷新项目列表")
        path, anchor, _ = project
        with open_directory(path, expected=(anchor,)):
            return path

    def inspect(self, key, saved):
        path = self.lookup(key)
        _, _, folders = self.index[key]
        if key in saved or not folders:
            raise Unavailable("项目受保护或没有可核对的生成目录")

        def check():
            if key in saved or self.lookup(key) != path:
                raise Unavailable("项目已变化或已保留")

        def verify(item):
            recipe, original = folders[item.path.name]
            if evidence(path, recipe, self.device) != original:
                raise Unavailable("项目、依赖锁或生成目录已变化")

        review = Inspection(path.name, "project", check, verify_target=verify)
        for leaf, (recipe, original) in folders.items():
            if evidence(path, recipe, self.device) != original:
                raise Unavailable("项目已变化，请刷新后重新核对")
            review.add(path / leaf, leaf, "可能包含本地修改。重新使用需下载依赖或编译。", "dependency",
                       cutoff=time.time() - QUIET)
        return review

    def retired(self, path):
        for key, (root, _, folders) in self.index.items():
            if root == path.parent and path.name in folders:
                recipe = folders[path.name][0]
                with self.db:
                    self.db.execute("INSERT OR REPLACE INTO dormant VALUES(?,?,?)", (key, recipe.tool, time.time()))
                return
