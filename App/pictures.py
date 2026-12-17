"""Recognize numbered image runs while indexing metadata. No image I/O here."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
import os
import re

if __package__:
    from .insights import IMAGE
    from .media import MediaFile
    from .storage import UUID, Cancelled, digest, overlaps, version
else:
    from insights import IMAGE
    from media import MediaFile
    from storage import UUID, Cancelled, digest, overlaps, version


MIN_RUN = 30
QUIET_SECONDS = 300
MAX_IMAGES = 50_000
MAX_FIELDS = 6
DIGITS = re.compile(r"(?<![0-9])[0-9]{1,9}(?![0-9])")
SKIP_FOLDERS = {"output", "outputs", "node_modules", "venv", "__pycache__", "site-packages"}
GENERATED = {"png", "jpg", "jpeg", "webp"}
PICTURE_KINDS = ("frames", "generated")


@dataclass(slots=True, frozen=True)
class Pictures:
    items: tuple
    name: str
    amount: int
    modified: float
    pattern: tuple = ()

    @property
    def samples(self):
        count = len(self.items)
        return (0,) if count == 1 else (0, count // 2, count - 1)


def runs(images, cancel):
    """Only one field can vary. Changing shot, extension, or directory ends a run.

    Build one numeric position at a time. In a numbered grid prefer longer
    runs and never use one allocation twice. Ambiguous ordinals split a run.
    """
    if len(images) < MIN_RUN:
        return
    fields = [list(DIGITS.finditer(name.rpartition(".")[0])) for name, _ in images]
    candidates = []
    for position in range(min(MAX_FIELDS, max(map(len, fields)))):
        if cancel.is_set():
            raise Cancelled()
        groups = defaultdict(list)
        for idx, numbers in enumerate(fields):
            if position >= len(numbers) or len(numbers) > MAX_FIELDS:
                continue
            token = numbers[position]
            name = images[idx][0]
            groups[name[:token.start()], name[token.end():]].append((int(token[0]), idx))
        for (prefix, suffix), members in groups.items():
            if len(members) < MIN_RUN:
                continue
            members.sort()
            start = 0
            for i, (value, _) in enumerate(members):
                if ((i and members[i - 1][0] == value)
                        or (i + 1 < len(members) and members[i + 1][0] == value)):
                    start = i + 1
                    continue
                if i + 1 < len(members) and members[i + 1][0] == value + 1:
                    # An ambiguous next number is a boundary even before its first occurrence.
                    if i + 2 == len(members) or members[i + 2][0] != value + 1:
                        continue
                if i + 1 - start >= MIN_RUN:
                    ids = [idx for _, idx in members[start:i + 1]]
                    label = prefix + fields[ids[0]][position][0] + "…" + fields[ids[-1]][position][0] + suffix
                    pattern = (prefix, suffix, members[start][0], value)
                    candidates.append((len(ids), label, ids, pattern))
                start = i + 1
    used = set()
    for _, label, ids, pattern in sorted(candidates, key=lambda x: (-x[0], x[1])):
        if not used.isdisjoint(ids):
            continue
        used.update(ids)
        items = tuple(images[idx][1] for idx in ids)
        yield Pictures(items, label, sum(item.amount for item in items),
                       max(item.stamp[2] for item in items) / 1e9, pattern)


def task_map(risk):
    return {(row["day"], row["name"]): row for row in risk.timeline}


def protection(catalog, saved, tasks, group):
    """A suggestion is never a grant. Re-evaluate against the current pins."""
    if catalog.limit_hit or catalog.pictures.limited:
        return "扫描达到上限，仅供查看"
    item = group.items[0]
    if item.role == "generated":
        uuid = item.task[0]
        if digest("codex", "", uuid) in saved:
            return "已保留关联会话"
        thread = catalog.by_key.get(("codex", "", uuid))
        if thread and thread.record_root != "codex":
            return "无法确认关联会话来源"
        if max(group.modified, thread.modified if thread else 0) > catalog.started - 86400:
            return "图片或会话刚有新写入"
        return ""
    task = tasks.get(item.task)
    if not task:
        return "未识别到独立交付目录"
    if task["pinned"]:
        return "已保留此任务"
    if group.modified > catalog.started - QUIET_SECONDS:
        return "刚有写入，停写 5 分钟后重新扫描"
    if (*item.task, item.role) in catalog.pictures.blocked:
        return "含仓库、受保护目录或未能核实的文件"
    return ""


class PictureIndex:
    def __init__(self):
        self.rows = {key: [] for key in PICTURE_KINDS}
        self.pending = defaultdict(list)
        self.blocked = set()
        self.count = 0
        self.limited = False

    def observe(self, catalog, root, parts, directory, node, info, ext, amount):
        if (ext not in IMAGE or not amount or not info.st_size or info.st_nlink != 1
                or info.st_uid != os.getuid() or root.custom):
            return
        if root.key == "work" and len(parts) >= 4 and parts[2] in ("work", "tmp"):
            if not DIGITS.search(parts[-1]) or any(p.casefold() in SKIP_FOLDERS for p in parts[3:-1]):
                return
            try:
                if date.fromisoformat(parts[0]).isoformat() != parts[0]:
                    return
            except ValueError:
                return
            role, task = parts[2], parts[:2]
        elif (root.key == "codex" and len(parts) == 3 and parts[0] == "generated_images"
              and re.fullmatch(UUID, parts[1]) and ext in GENERATED):
            role, task = "generated", (parts[1].lower(),)
        else:
            return
        if any(not p.isprintable() or p.startswith(".") for p in parts):
            return
        for key in ("external", "extra"):
            custom = catalog.roots.get(key)
            if custom and overlaps(root.path.joinpath(*parts), custom.path):
                return
        if self.count >= MAX_IMAGES:
            self.limited = True
            return
        self.count += 1
        item = MediaFile(node, version(info), amount, role, task)
        if role == "generated":
            self.rows[role].append(Pictures((item,), parts[-1], amount, info.st_mtime))
        else:
            self.pending[directory].append((parts[-1], item))

    def finish_directory(self, directory, cancel):
        images = self.pending.pop(directory, None)
        if images:
            self.rows["frames"].extend(runs(images, cancel))

    def finish(self):
        self.pending.clear()
        for groups in self.rows.values():
            groups.sort(key=lambda g: (-g.amount, -g.modified, g.name))

    def summary(self, catalog, risk, saved):
        tasks = task_map(risk)
        result = dict(limited=self.limited)
        for key, groups in self.rows.items():
            result[key] = dict(groups=len(groups), count=sum(len(g.items) for g in groups),
                               amount=sum(g.amount for g in groups),
                               reviewable=sum(g.amount for g in groups if not protection(catalog, saved, tasks, g)))
        return result
