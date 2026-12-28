"""Bounded, metadata-only reviews of specific directories. No arbitrary path RPC."""

from dataclasses import dataclass, field
import hashlib
from itertools import groupby
import os
from pathlib import Path
import secrets
import stat
import subprocess
import time
from typing import Callable

if __package__:
    from .cleanup import busy_files, mac_trash, path_batches
    from .disk_policy import BLOCK_FLAGS, sensitive_name
    from .storage import DIRECTORY, Unavailable, offline, open_directory, protected_work, validate_file, version
else:
    from cleanup import busy_files, mac_trash, path_batches
    from disk_policy import BLOCK_FLAGS, sensitive_name
    from storage import DIRECTORY, Unavailable, offline, open_directory, protected_work, validate_file, version


@dataclass(frozen=True)
class Inventory:
    stamp: bytes
    amount: int
    files: int
    modified: float
    examples: tuple


def inspect_tree(path, *, work=False, codex_data=False, generated=False, limit=300_000, timeout=25):
    """Fingerprint metadata below an anchored parent. Never open file contents."""
    digest = hashlib.sha256()
    deadline = time.monotonic() + timeout
    amount = files = entries = 0
    modified = 0
    examples = []
    linked = set()

    def visit(fd, name, depth):
        nonlocal amount, files, modified, entries
        entries += 1
        if entries > limit or depth > 96 or time.monotonic() >= deadline:
            raise Unavailable("目录过大，无法完整核对，请在 Finder 查看")
        item = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if offline(item) or item.st_dev != device:
            raise Unavailable("包含云端占位或其他卷，已保护")
        if depth == 0 and not (stat.S_ISREG(item.st_mode) or stat.S_ISDIR(item.st_mode)):
            raise Unavailable("链接或特殊文件不参与清理")
        if codex_data and item.st_uid != os.getuid():
            raise Unavailable("包含其他用户的数据，已保护")
        if (work or generated) and protected_work(name, item):
            raise Unavailable("包含仓库、交付目录或其他用户的数据，已保护")
        if generated and (name.casefold() in (".hg", ".svn", ".env", ".ssh", ".gitmodules", ".npmrc",
                                              ".yarnrc", ".cargo")
                          or sensitive_name(name) or getattr(item, "st_flags", 0) & BLOCK_FLAGS
                          or stat.S_ISREG(item.st_mode) and item.st_nlink != 1):
            raise Unavailable("含版本库、密钥、数据库或其他受保护文件，已保留整个目录")
        if depth == 1 and len(examples) < 6 and name.isprintable():
            examples.append(name)
        digest.update(repr((depth, name, version(item), item.st_mode, item.st_uid)).encode("utf-8", "backslashreplace"))
        modified = max(modified, item.st_mtime)
        if stat.S_ISDIR(item.st_mode):
            child = os.open(name, DIRECTORY, dir_fd=fd)
            try:
                if not os.path.samestat(item, os.fstat(child)):
                    raise Unavailable("目录位置已变化")
                for filename in sorted(os.listdir(child)):
                    visit(child, filename, depth + 1)
                if version(os.fstat(child)) != version(item):
                    raise Unavailable("目录正在变化，请稍后重试")
            finally:
                os.close(child)
        elif stat.S_ISREG(item.st_mode):
            if item.st_nlink > 1:
                if item.st_ino in linked:
                    return
                linked.add(item.st_ino)
            amount += item.st_blocks * 512
            files += 1
        elif codex_data and stat.S_ISSOCK(item.st_mode):
            # The desktop app can leave an IPC socket after exit. Move it only
            # inside the whole reviewed directory, never open or connect to it.
            pass
        elif not stat.S_ISLNK(item.st_mode):
            raise Unavailable("包含特殊文件，已保护")
        # A symlink inside the directory moves as a link, never as its target.

    with open_directory(path.parent) as parent:
        device = os.fstat(parent).st_dev
        digest.update(repr((str(path), device, os.fstat(parent).st_ino)).encode())
        visit(parent, path.name, 0)
    return Inventory(digest.digest(), amount, files, modified, tuple(examples))


def inventory(path, kind):
    return inspect_tree(path, work=kind == "work", codex_data=kind in ("profile", "codexData"),
                        generated=kind == "dependency")


@dataclass(frozen=True, slots=True)
class FileInventory:
    """An exact file version under an anchored, scanned chain of directories."""
    parents: tuple
    stamp: tuple
    amount: int
    files = 1

    @property
    def modified(self):
        return self.stamp[2] / 1e9

    def check(self, parent, name):
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        validate_file(info, self.stamp)
        if info.st_blocks * 512 != self.amount:
            raise Unavailable("文件占用已变化，请重新扫描")
        return info


def verify_files(selected):
    """Each run shares its descriptor only during a single, read-only preflight."""
    def location(item):
        if not isinstance(item.inventory, FileInventory):
            raise Unavailable("无法核实文件位置")
        return item.path.parent, item.inventory.parents

    for (folder, parents), group in groupby(selected, location):
        with open_directory(folder, expected=parents) as fd:
            for item in group:
                item.inventory.check(fd, item.path.name)


@dataclass(frozen=True)
class Target:
    node: int
    name: str
    path: Path
    inventory: Inventory | FileInventory
    impact: str
    kind: str
    token: str = field(default_factory=lambda: secrets.token_hex(16))

    def public(self):
        info = self.inventory
        return dict(id=self.token, name=self.name, path=str(self.path), amount=info.amount, kind=self.kind,
                    modified=info.modified, impact=self.impact, files=info.files,
                    examples=info.examples if self.kind in ("work", "dependency") else ())


@dataclass
class Inspection:
    name: str
    kind: str
    check: Callable
    targets: list = field(default_factory=list)
    protected: list = field(default_factory=list)
    blocked: str = ""
    token: str = field(default_factory=lambda: secrets.token_hex(16))
    verify_target: Callable | None = None
    verify_batch: Callable | None = None

    def add(self, path, name, impact, kind, *, cutoff=None, single_file=False, expected_stamp=None):
        try:
            if not str(path).isprintable():
                raise Unavailable("路径包含控制字符，已保护")
            with open_directory(path.parent) as parent:
                meta = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            if kind != "app" and meta.st_uid != os.getuid():
                raise Unavailable("其他用户的数据，已保护")
            expected = stat.S_ISREG if single_file else stat.S_ISDIR
            if not expected(meta.st_mode):
                raise Unavailable("项目类型不匹配，已保护")
            info = inventory(path, kind)
            if expected_stamp is not None and info.stamp != expected_stamp:
                raise Unavailable("内容与卸载时不同，已保护。请在 Finder 核对。")
            if cutoff is not None and info.modified > cutoff:
                raise Unavailable("上次扫描后有新写入，请重新扫描")
            self.targets.append(Target(len(self.targets) + 1, name, path, info, impact, kind))
        except (OSError, Unavailable) as exc:
            self.protect(path, str(exc) if isinstance(exc, Unavailable) else "没有权限或位置已变化")

    def protect(self, path, reason, **details):
        self.protected.append(dict(path=str(path), reason=reason, **details))

    def public(self):
        return dict(token=self.token, name=self.name, kind=self.kind,
                    rows=[t.public() for t in self.targets], protected=self.protected, blocked=self.blocked)

    def select(self, token, ids):
        if (token != self.token or not 1 <= len(ids) <= 50 or not all(type(i) is str for i in ids)
                or len(set(ids)) != len(ids)):
            raise Unavailable("请展开项目并重新选择")
        selected = [t for t in self.targets if t.token in ids]
        requires_app = self.kind in ("uninstall", "codexUninstall")
        if len(selected) != len(ids) or (requires_app and selected[0].kind != "app"):
            raise Unavailable("请重新选择要卸载的应用及关联数据")
        return selected


def idle(path):
    if not stat.S_ISDIR(os.lstat(path).st_mode):
        return busy_files([path]) == set()
    # lsof +D is recursive, without traversing symlinks or other volumes.
    try:
        result = subprocess.run(["/usr/sbin/lsof", "-nP", "-t", "+D", str(path)],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
        return result.returncode == 1 and not result.stdout and not result.stderr
    except (OSError, subprocess.SubprocessError):
        return False


def execute_targets(inspection, selected, record, *, check_idle=idle, move=mac_trash):
    """Fail before moving anything on a stale selection. Move the app first."""
    def verify(item):
        if inspection.verify_target:
            inspection.verify_target(item)
        current = inventory(item.path, item.kind)
        if current != item.inventory:
            raise Unavailable("内容或位置已变化，请重新检查")

    try:
        inspection.check()
        if inspection.verify_batch:
            inspection.verify_batch(selected)
        exact_files = inspection.kind in ("frames", "generated", "disk", "manifest")
        grouped = exact_files and check_idle is idle
        if exact_files:
            verify_files(selected)
        for item in selected:
            if not exact_files:
                verify(item)
            if not grouped and not check_idle(item.path):
                raise Unavailable("项目正在使用或无法核实，请退出相关程序后重试")
        if grouped:
            for batch in path_batches(selected, lambda item: item.path):
                if busy_files([item.path for item in batch]) != set():
                    raise Unavailable("文件正在使用或无法核实，请退出相关程序后重试")
    except (OSError, Unavailable) as exc:
        for item in selected:
            record(item, "skipped", str(exc) if isinstance(exc, Unavailable) else "项目已变化或没有权限", "")
        return
    blocked = False
    for item in selected:
        status, reason, destination = "skipped", "前一项未完成，已停止后续操作", ""
        if not blocked:
            try:
                inspection.check()
                parents = item.inventory.parents if exact_files else ()
                with open_directory(item.path.parent, expected=parents) as parent:
                    if exact_files:
                        info = item.inventory.check(parent, item.path.name)
                    else:
                        info = os.stat(item.path.name, dir_fd=parent, follow_symlinks=False)
                        verify(item)
                    if version(os.lstat(item.path)) != version(info):
                        raise Unavailable("项目位置已变化")
                    status, reason, destination = move(item.path, info)
            except (Unavailable, OSError) as exc:
                reason = str(exc) if isinstance(exc, Unavailable) else "项目已变化或没有权限"
            except Exception:
                status, reason = "pending", "系统返回异常，请在废纸篓核对"
            blocked = status != "moved"
        record(item, status, reason, destination)
