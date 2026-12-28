"""Discovery and manual retirement of generated development directories."""

from collections import Counter
from dataclasses import dataclass
import os
import secrets
import stat
import time

if __package__:
    from .changes import Location
    from .measure import measure
    from .project_search import ProjectSearch
    from .storage import Unavailable, digest, identity, offline, open_directory, version
    from .targets import Inspection
else:
    from changes import Location
    from measure import measure
    from project_search import ProjectSearch
    from storage import Unavailable, digest, identity, offline, open_directory, version
    from targets import Inspection

QUIET = 300
DISCOVERY_SLICE = .15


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
        self.index = {}
        self.pending = None
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS dormant(
                id TEXT, tool TEXT, ts REAL, PRIMARY KEY(id, tool));
            CREATE TABLE IF NOT EXISTS project_locations(
                id TEXT PRIMARY KEY, relative TEXT NOT NULL, anchor TEXT NOT NULL);
        """)

    def forget(self, key):
        with self.db:
            if not self.db.execute("DELETE FROM project_locations WHERE id=?", (key,)).rowcount:
                raise Unavailable("位置已移除，请刷新项目列表")

    def collect(self, saved, excluded, *, hints=(), chosen=None, budget=3.0, cursor=None):
        """An empty cursor starts a cooperative search. Native pickers run to completion."""
        if cursor:
            if not self.pending or self.pending[0] != cursor:
                raise Unavailable("项目列表已更新，请重新查找")
            walk = self.pending[1]
        else:
            walk = self.inventory(saved, excluded, hints, chosen, budget)
        self.pending = None
        until = time.monotonic() + DISCOVERY_SLICE
        while True:
            try:
                checked = next(walk)
            except StopIteration as complete:
                return complete.value
            if cursor is not None and time.monotonic() >= until:
                token = secrets.token_hex(16)
                self.pending = token, walk
                return dict(cursor=token, checked=checked)

    def inventory(self, saved, excluded, hints, chosen, budget):
        search = ProjectSearch(self.home, self.device, excluded)
        sources, roots = [], []
        stored = list(self.db.execute("SELECT * FROM project_locations ORDER BY rowid DESC"))
        selection = None
        if chosen is not None:
            try:
                anchor = search.check(chosen)
            except OSError:
                raise Unavailable("无法打开这个位置，请检查读取权限或选择其他本机文件夹") from None
            relative = str(chosen.relative_to(self.home))
            selection = digest("project-location", relative)
            if len(stored) >= 20 and not any(r["id"] == selection for r in stored):
                raise Unavailable("已记住 20 个位置，请先移除不再使用的位置")
            roots.append((chosen, anchor))
        for row in stored:
            if row["id"] == selection:
                continue
            path = self.home / row["relative"]
            available = True
            try:
                search.check(path, row["anchor"])
                roots.append((path, row["anchor"]))
            except (OSError, Unavailable):
                available = False
            sources.append(dict(id=row["id"], path="~/" + row["relative"], available=available))
        yield from search.discover(roots, hints)
        # A cold directory listing must not consume the size measurement budget.
        deadline = time.monotonic() + budget
        items = search.rows
        # Avoid displaying an empty repository row alongside its nested modules.
        parents = {p for path, _, _ in items for p in path.parents if p.is_relative_to(self.home)}
        scope = {path for path, _, _ in items}
        siblings = Counter(path.parent for path in scope)
        rows, matches = [], []
        previous, self.index = self.index, {}
        observations = []
        try:
            for path, node, markers in items:
                if path in parents and markers <= {".git", "source"}:
                    continue
                try:
                    with open_directory(path, expected=(node,)) as fd:
                        info = os.fstat(fd)
                        if info.st_uid != os.getuid() or info.st_dev != self.device:
                            search.skipped += 1
                            continue
                        tools = [(recipe, m) for recipe in RECIPES if (m := recipe_match(fd, recipe))]
                        label = path.name
                        module = path.name.casefold() in (
                            "ui", "app", "frontend", "backend", "client", "server", "web", "api", "src-tauri")
                        if path.parent in scope or (siblings[path.parent] > 1 and module
                                and path.parent.name not in ("Projects", "Code", "Desktop", "Documents")):
                            label = path.parent.name + " / " + path.name
                        row = self.describe(path, fd, info, tools, saved, deadline, label, observations)
                        if chosen and path.is_relative_to(chosen):
                            matches.append(row["id"])
                        rows.append(row)
                except (OSError, Unavailable, UnicodeError):
                    search.skipped += 1
            if chosen is not None:
                if not matches:
                    if search.limited:
                        raise Unavailable("这个位置文件较多，未找到项目。请直接选择里面的项目文件夹。")
                    if search.skipped:
                        raise Unavailable("未能完整读取所选位置，请检查权限或选择里面的项目文件夹。")
                    raise Unavailable("未发现项目。请选择含源代码、Git 仓库或项目清单的文件夹，也可以选择多个项目的上级目录。")
                search.check(chosen, anchor)
                with self.db:
                    self.db.execute("INSERT OR REPLACE INTO project_locations VALUES(?,?,?)",
                                    (selection, relative, anchor))
                sources.insert(0, dict(id=selection, path="~/" + relative, available=True))
        except BaseException:
            self.index = previous
            raise
        self.changes.forget_kind("project", "build")
        with self.db:
            for place, amount in observations:
                if place.kind == "project":
                    self.changes.record(place, amount)
                else:
                    self.changes.register(place)
        return dict(rows=sorted(rows, key=lambda r: (-r["amount"], r["name"])),
                    limited=search.limited, skipped=search.skipped, locations=sources, matches=matches)

    def describe(self, path, fd, info, tools, saved, deadline, label, observations):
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
                # Large dependency trees should not hide other projects already found.
                remaining = deadline - time.monotonic()
                measured = measure(path / leaf, timeout=min(.75, remaining), device=self.device) if remaining > 0 else None
                size = measured[0] if measured else None
                amount += size or 0
                if size is None:
                    reason = "未能完整统计，已保留"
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
        place = Location(path, label, "project", key)
        # Project size here means generated dependencies and build products only.
        if records and all(row["amount"] is not None for row in records):
            observations.append((place, amount))
        for leaf in names:
            observations.append((Location(path / leaf, label + " · " + leaf, "build", key), None))
        return dict(id=key, name=label, path="~/" + str(path.relative_to(self.home)),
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
