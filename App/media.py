"""Optional, local-only comparison. Scanning indexes metadata and never opens media."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from functools import partial
from hashlib import sha256
import os
import re
import stat
import time

if __package__:
    from .insights import MEDIA
    from .storage import Cancelled, Unavailable, UUID, offline, open_directory, overlaps, version
    from .targets import Inspection, inspect_tree
else:
    from insights import MEDIA
    from storage import Cancelled, Unavailable, UUID, offline, open_directory, overlaps, version
    from targets import Inspection, inspect_tree


MINIMUM = 1024 * 1024
MAX_FILES = 50_000
CHUNK = 1024 * 1024
PAGE_SIZE = 50


@dataclass(slots=True, frozen=True)
class MediaFile:
    node: int
    stamp: tuple
    amount: int
    role: str
    task: tuple


def validated(info, item):
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
            or offline(info) or version(info) != item.stamp):
        raise Unavailable("文件已变化，已跳过")


def current(catalog, item):
    path = catalog.reveal(catalog.token(item.node))
    with open_directory(path.parent) as folder:
        validated(os.stat(path.name, dir_fd=folder, follow_symlinks=False), item)
    return path


def fingerprint(catalog, item, cancel, tick):
    """Bound memory, verify the actual descriptor, then verify its name again."""
    path = current(catalog, item)
    with open_directory(path.parent) as folder:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(path.name, flags, dir_fd=folder)
        try:
            validated(os.fstat(fd), item)
            remaining = item.stamp[1]
            result = sha256()
            while remaining:
                if cancel.is_set():
                    raise Cancelled()
                chunk = os.read(fd, min(remaining, CHUNK))
                if not chunk:
                    raise Unavailable("文件不完整")
                remaining -= len(chunk)
                result.update(chunk)
                tick(len(chunk))
            validated(os.fstat(fd), item)
            validated(os.stat(path.name, dir_fd=folder, follow_symlinks=False), item)
        finally:
            os.close(fd)
    return result.digest()


class MediaIndex:
    def __init__(self):
        self.sizes = defaultdict(list)
        self.count = 0
        self.limited = False

    def observe(self, catalog, root, parts, node, info, ext, amount):
        if (ext not in MEDIA or info.st_size < MINIMUM or info.st_nlink != 1
                or info.st_uid != os.getuid() or not amount):
            return
        if self.count >= MAX_FILES:
            self.limited = True
            return
        if any(not p.isprintable() or p.startswith(".") for p in parts):
            return
        if root.key == "work" and len(parts) >= 4 and parts[2] in ("work", "tmp", "outputs"):
            try:
                if date.fromisoformat(parts[0]).isoformat() != parts[0]:
                    return
            except ValueError:
                return
            task = parts[:2]
            role = parts[2]
            if any(p.casefold() in ("outputs", "output") for p in parts[3:-1]):
                return
        elif (root.key == "codex" and len(parts) == 3 and parts[0] == "generated_images"
              and re.fullmatch(UUID, parts[1]) and ext in ("png", "jpg", "jpeg", "webp")):
            role, task = "generated", ()
        else:
            return
        external = catalog.roots.get("external")
        if external and overlaps(root.path.joinpath(*parts), external.path):
            return
        self.sizes[info.st_size].append(MediaFile(node, version(info), amount, role, task))
        self.count += 1

    def candidates(self, risk=None):
        groups = [items for items in self.sizes.values() if len(items) > 1]
        if risk is None:
            return groups
        # A focused comparison only needs files that can form a selectable
        # working copy / protected deliverable pair in the same dated task.
        focused = []
        for group in groups:
            deliverables = {x.task for x in group if x.role == "outputs"}
            tasks = {x.task for x in group if x.task in deliverables and (*x.task, x.role) in risk.work}
            if tasks:
                focused.append([x for x in group if x.task in tasks and
                                (x.role == "outputs" or (*x.task, x.role) in risk.work)])
        return focused

    def summary(self, risk=None):
        groups = self.candidates(risk)
        copies = [item for group in groups for item in group if item.role in ("tmp", "work")]
        return dict(count=sum(map(len, groups)), groups=len(groups), limited=self.limited,
                    copies=len(copies), working=sum(item.amount for item in copies),
                    amount=sum(item.amount for group in groups for item in group),
                    logical=sum(items[0].stamp[1] * len(items) for items in groups))

    def compare(self, catalog, risk, cancel, progress, *, focused):
        targets = risk if focused else None
        groups = []
        scanned = skipped = done = 0
        total = self.summary(targets)["logical"]
        next_tick = 0

        def tick(size):
            nonlocal done, next_tick
            done += size
            if time.monotonic() >= next_tick:
                progress(dict(done=done, total=total))
                next_tick = time.monotonic() + .2

        for items in self.candidates(targets):
            by_hash = defaultdict(list)
            for item in items:
                if cancel.is_set():
                    raise Cancelled()
                try:
                    by_hash[fingerprint(catalog, item, cancel, tick)].append(item)
                    scanned += 1
                except (OSError, Unavailable):
                    skipped += 1
            for matches in by_hash.values():
                if len(matches) > 1:
                    groups.append(matches)
        if cancel.is_set():
            raise Cancelled()
        progress(dict(done=done, total=total))
        return Comparison(catalog, risk, groups, scanned, skipped, cancel)


def verify_tasks(catalog, matches, cutoff, selected):
    """Recheck each task once before moving anything. A move itself will
    change its parent timestamp, so this must not run between individual moves.
    """
    tasks = {matches[target.path][0].task for target in selected}
    for task in tasks:
        root = catalog.roots["work"].path.joinpath(*task)
        if inspect_tree(root).modified > cutoff:
            raise Unavailable("任务已有新写入，请重新扫描")


def verify_copy(catalog, matches, target):
    # Revalidate both file versions immediately before each move.
    item, keep = matches[target.path]
    if current(catalog, item) != target.path or current(catalog, keep) == target.path:
        raise Unavailable("交付物已变化，请重新比对")
    root = catalog.roots["work"].path.joinpath(*item.task, item.role)
    folder = target.path.parent
    while folder.is_relative_to(root):
        with open_directory(folder) as fd:
            if os.fstat(fd).st_uid != os.getuid() or any(
                    name.casefold() in (".git", "outputs", "output") for name in os.listdir(fd)):
                raise Unavailable("任务含仓库或交付目录，已保护")
        folder = folder.parent


class Comparison:
    """No hash or file contents leave this process. Only identical copies in
    reviewable work/tmp with an independent outputs match can be selected.
    """

    def __init__(self, catalog, risk, groups, scanned, skipped, cancel):
        self.scanned = scanned
        self.skipped = skipped
        self.groups = []
        self.matches = {}
        self.inspection = Inspection("重复媒体", "duplicates", lambda: None,
                                     verify_target=partial(verify_copy, catalog, self.matches),
                                     verify_batch=partial(verify_tasks, catalog, self.matches, risk.work_cutoff))
        self.amount = self.copies = 0
        for group in groups:
            if cancel.is_set():
                raise Cancelled()
            valid = []
            for item in group:
                if cancel.is_set():
                    raise Cancelled()
                try:
                    valid.append((item, current(catalog, item)))
                except (OSError, Unavailable):
                    self.skipped += 1
                    self.scanned -= 1
            if len(valid) < 2:
                continue
            valid.sort(key=lambda pair: (pair[0].role != "outputs", pair[0].role != "generated", pair[0].node))
            outputs = {item.task: (item, path) for item, path in valid if item.role == "outputs"}
            rows = []
            for item, path in valid:
                if cancel.is_set():
                    raise Cancelled()
                keep, destination = outputs.get(item.task, (None, None))
                target = ""
                if item.role in ("generated", "outputs"):
                    note = "生成原图" if item.role == "generated" else "交付物"
                elif (*item.task, item.role) not in risk.work:
                    note = "近期或受保护任务"
                elif not keep:
                    note = "同任务的 outputs 中未核实相同副本"
                else:
                    note = "文件已变化"
                    review = self.inspection
                    length = len(review.targets)
                    review.add(path, path.name, "已在同一任务的 outputs 核实相同内容。移走会影响原路径引用。",
                               "duplicate", single_file=True)
                    if len(review.targets) > length:
                        try:
                            current(catalog, item)
                            current(catalog, keep)
                        except (OSError, Unavailable):
                            review.targets.pop()
                        else:
                            self.matches[path] = (item, keep)
                            target = review.targets[-1].token
                            note = "保留同一任务的 " + str(destination.relative_to(
                                catalog.roots["work"].path.joinpath(*item.task)))
                rows.append(dict(id=catalog.token(item.node), path=catalog.display(path), amount=item.amount,
                                 role=item.role, note=note, target=target))
            amount = sum(r["amount"] for r in rows[1:])
            self.amount += amount
            self.copies += len(rows) - 1
            self.groups.append(dict(rows=rows, amount=amount, size=valid[0][0].stamp[1],
                                    selectable=sum(r["amount"] for r in rows if r["target"])))
        self.groups.sort(key=lambda g: (-g["selectable"], -g["amount"]))

    def members(self, group, offset):
        if not 0 <= group < len(self.groups):
            raise Unavailable("请重新展开比对结果")
        rows = self.groups[group]["rows"]
        return dict(rows=rows[offset:offset + PAGE_SIZE], count=len(rows), more=offset + PAGE_SIZE < len(rows))

    def page(self, offset=0):
        # A single size/hash group can have thousands of files. Send names
        # and selection capabilities for its members only when expanded.
        groups = [dict(index=index, name=g["rows"][0]["path"].rsplit("/", 1)[-1],
                       count=len(g["rows"]), size=g["size"], selectable=g["selectable"])
                  for index, g in enumerate(self.groups[offset:offset + PAGE_SIZE], offset)]
        return dict(rows=groups, more=offset + PAGE_SIZE < len(self.groups),
                    count=len(self.groups), copies=self.copies, amount=self.amount,
                    inspected=self.scanned, skipped=self.skipped, token=self.inspection.token,
                    selectable=sum(r["selectable"] for r in self.groups))
