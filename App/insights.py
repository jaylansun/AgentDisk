"""Explain the scan by purpose. A label or an age never grants permission to move data."""

from collections import Counter, defaultdict
from dataclasses import dataclass
import re

if __package__:
    from .storage import MONTH, UUID
else:
    from storage import MONTH, UUID


VIDEO = frozenset("mp4 mov mkv webm m4v avi".split())
IMAGE = frozenset("png jpg jpeg webp heic heif gif tif tiff avif pgm bmp".split())
AUDIO = frozenset("mp3 wav m4a aac flac ogg aiff".split())
CODE = frozenset("py swift ts js tsx jsx vue svelte java rb go rs sh c cpp h cs sql html css ipynb".split())
EDITABLE = frozenset(("psd psb ai svg fig sketch blend fbx aep prproj fcpxml drp kra xcf "
                      "doc docx xls xlsx ppt pptx pages numbers key odt ods odp md txt tex").split())
MEDIA = VIDEO | IMAGE | AUDIO
DATABASE = re.compile(r".+\.(?:sqlite3?|db)(?:-wal|-shm|-journal)?", re.I)
CODEX = {
    "generated_images": "generated", "attachments": "attachments", "worktrees": "worktrees",
    "shell_snapshots": "shell", "log": "logs", "plugins": "plugins", "vendor_imports": "plugins",
    "cache": "cache", "skills": "settings", "memories": "settings", "rules": "settings",
    "config.toml": "settings", "auth.json": "settings", "AGENTS.md": "settings",
}
CLAUDE = {
    "file-history": "history", "todos": "settings", "backups": "history",
    "debug": "logs", "plugins": "plugins", "cache": "cache", "shell-snapshots": "shell",
    "paste-cache": "attachments", "image-cache": "attachments", "skills": "settings",
    "settings.json": "settings", "CLAUDE.md": "settings", "plans": "settings",
}
BUILTIN = {"runtime": "runtime", "logs": "logs", "cache": "cache", "browser": "cache"}
# These names, never paths or user-defined labels, may be sent as aggregate counters.
STATS = {"sessions": "会话记录", "archives": "已归档记录", "tools": "工具输出",
         "generated": "生成图片", "history": "版本历史", "outputs": "交付物", "worktrees": "工作树",
         "databases": "数据库", "runtime": "运行时", "plugins": "插件与资源", "shell": "终端快照"}


def family_for(root, parts, kind):
    if kind == "多重硬链接":
        return "linked"
    if kind == "归档记录":
        return "archives"
    if kind in ("会话记录", "子会话记录"):
        return "sessions"
    if root in BUILTIN:
        return BUILTIN[root]
    if root == "work":
        if "outputs" in parts[2:-1] or "output" in parts[2:-1]:
            return "outputs"
        if len(parts) >= 4 and parts[2] in ("work", "tmp"):
            return "working"
        return "other"
    if root in ("codex", "external", "desktop", "claude"):
        if root == "claude" and parts[0] == "projects" and "tool-results" in parts[2:-1]:
            return "tools"
        table = CLAUDE if root == "claude" else CODEX
        if root != "desktop" and parts[0] in table:
            return table[parts[0]]
        if DATABASE.fullmatch(parts[-1]):
            return "databases"
        if root == "desktop":
            if parts[0] in ("Cache", "Code Cache", "GPUCache", "DawnGraphiteCache", "DawnWebGPUCache"):
                return "cache"
            return "desktop"
    return "other"


def file_type(ext):
    if ext in VIDEO:
        return "video"
    if ext in IMAGE:
        return "image"
    if ext in AUDIO:
        return "audio"
    if ext in CODE:
        return "code"
    if ext in EDITABLE:
        return "editable"
    return "other"


@dataclass(slots=True)
class Usage:
    count: int = 0
    amount: int = 0
    old: int = 0


def related_directory(root, parts):
    """Explicit IDs only. A date or a similar name cannot establish ownership."""
    if root in ("codex", "external") and len(parts) == 2:
        if parts[0] in ("generated_images", "attachments") and re.fullmatch(UUID, parts[1]):
            return parts[1].lower(), "", CODEX[parts[0]]
    if root == "claude" and len(parts) == 2 and parts[0] == "file-history" and re.fullmatch(UUID, parts[1]):
        return parts[1].lower(), "", "history"
    if (root == "claude" and len(parts) == 4 and parts[0] == "projects"
            and parts[3] == "tool-results" and re.fullmatch(UUID, parts[2])):
        return parts[2].lower(), parts[1], "tools"


class Insights:
    def __init__(self, started):
        self.cutoff = started - MONTH
        self.totals = defaultdict(Usage)
        self.sections = defaultdict(Counter)
        self.references = defaultdict(list)
        self.related = {}

    def directory(self, root, parts, node, files, amount):
        if files and (identity := related_directory(root, parts)):
            uuid, project, family = identity
            self.references[root, uuid, project].append((node, family, files, amount))

    def link(self, catalog):
        """Keep references separate from membership and all size totals."""
        counts = Counter((g.source, g.uuid) for g in catalog.groups.values() if g.uuid)
        for group in catalog.groups.values():
            if not group.uuid or not group.record_root:
                continue
            key = group.record_root, group.uuid
            refs = list(self.references.get((*key, group.project), ()))
            # A project-independent file history needs an unambiguous thread.
            if group.project and counts[group.source, group.uuid] == 1:
                refs.extend(self.references.get((*key, ""), ()))
            if refs:
                self.related[group.number] = [
                    dict(id=catalog.token(n), family=family, count=count, amount=amount)
                    for n, family, count, amount in sorted(refs, key=lambda r: -r[3])[:8]]
        self.references.clear()

    def observe(self, family, source, parts, amount, modified, ext):
        row = self.totals[source, family]
        row.count += 1
        row.amount += amount
        if modified <= self.cutoff:
            row.old += amount
        if family == "working":
            # A task can have disposable previews in tmp and original work in
            # work. Keep their evidence separate without collecting filenames.
            self.sections[parts[:3]][file_type(ext)] += amount

    def breakdown(self):
        rows = [dict(source=source, family=key, count=row.count, amount=row.amount, old=row.old)
                for (source, key), row in self.totals.items()]
        return sorted(rows, key=lambda r: (-r["amount"], r["family"], r["source"]))

    def stats(self, source):
        return {title + " MiB": round(self.totals.get((source, key), Usage()).amount / 1048576, 3)
                for key, title in STATS.items()}

    def summary(self, catalog, risk, saved):
        # Count each thread once even when it has multiple rollout files.
        sessions = {key: dict(count=0, amount=0, inactive=0, inactiveCount=0, archived=0, archivedCount=0,
                              dormant=0, dormantCount=0, largest=0, saved=0) for key in ("codex", "claude")}
        for g in catalog.groups.values():
            if not g.uuid:
                continue
            row = sessions[g.source]
            row["count"] += 1
            row["amount"] += g.amount
            row["largest"] = max(row["largest"], g.amount)
            if g.key in saved:
                row["saved"] += g.amount
                continue
            if g.modified <= self.cutoff:
                row["dormant"] += g.amount
                row["dormantCount"] += 1
            if g.archived:
                row["archived"] += g.archived
                row["archivedCount"] += 1
            elif g.modified <= self.cutoff:
                row["inactive"] += g.amount
                row["inactiveCount"] += 1
        old, recent, count = risk.tasks
        todo = [r for r in old if r["files"]]
        pinned = [r for r in old if r["pinned"]]
        delivered = [r for r in todo if r["kept"]]
        # A frame run can also be part of a whole work directory. In goal
        # planning prefer group-level review and leave that entire task out.
        return dict(breakdown=self.breakdown(), sessions=sessions, media=catalog.media.summary(),
                    pairs=catalog.media.summary(risk), pictures=catalog.pictures.summary(catalog, risk, saved),
                    tasks=dict(count=len(todo), amount=sum(r["amount"] for r in todo),
                               outputs=sum(r["kept"] for r in todo), delivered=len(delivered),
                               deliveredAmount=sum(r["amount"] for r in delivered),
                               temporary=sum(r["temporary"] for r in delivered),
                               originals=sum(r["originals"] for r in delivered),
                               withoutFrames=sum(r["amount"] for r in delivered
                                                 if (r["day"], r["name"]) not in risk.frame_tasks),
                               recent=recent, recentCount=count, held=sum(r["held"] for r in old),
                               pinned=len(pinned), pinnedAmount=sum(r["held"] for r in pinned)))
