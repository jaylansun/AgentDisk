"""A single, short-lived metadata index per completed scan."""

import os
import secrets
import sqlite3
import stat
import time
from collections import Counter
from dataclasses import dataclass
from hashlib import blake2s

if __package__:
    from .entries import entries as directory_entries
    from .insights import Insights, family_for
    from .media import MediaIndex
    from .pictures import PictureIndex
    from . import session_index, session_records
    from .storage import (Cancelled, LABELS, POLICY, DIRECTORY, Unavailable, allowed_kind, cache_kind,
                          digest, identity, offline, open_directory, overlaps, protected_work, session_info, version)
else:
    from entries import entries as directory_entries
    from insights import Insights, family_for
    from media import MediaIndex
    from pictures import PictureIndex
    import session_index
    import session_records
    from storage import (Cancelled, LABELS, POLICY, DIRECTORY, Unavailable, allowed_kind, cache_kind,
                         digest, identity, offline, open_directory, overlaps, protected_work, session_info, version)


PAGE = 50
MAX_ENTRIES = 1_000_000
MAX_DEPTH = 96
MAX_SECONDS = 600
BLOCKING = {"没有读取权限", "读取失败", "目录发生变化", "云端占位", "达到扫描上限", "目录层级过深", "文件名不可用",
            "已跳过链接、云端占位或非目录", "目录位置无效"}


@dataclass(slots=True)
class Group:
    number: int
    key: str
    source: str
    title: str
    uuid: str = ""
    project: str = ""
    files: int = 0
    amount: int = 0
    logical: int = 0
    modified: float = 0
    archived: int = 0
    record_root: str | None = None
    subrecords: int = 0


@dataclass(frozen=True, slots=True)
class Candidate:
    node: int
    root: str
    parts: tuple
    chain: tuple
    stamp: tuple
    kind: str
    owner: str
    amount: int
    modified: float
    days: int = 1

    @property
    def rebuildable(self):
        return self.kind is not None and self.kind == cache_kind(self.root, self.parts)

    @property
    def risk(self):
        return "safe" if self.rebuildable else "caution"


class Limit(Exception):
    pass


class Catalog:
    def __init__(self, home, roots, cancel, progress, *, max_entries=MAX_ENTRIES):
        self.home = home
        self.roots = {r.key: r for r in roots}
        self.cancel = cancel
        self.progress = progress
        self.limit = max_entries
        self.limit_hit = False
        self.secret = secrets.token_bytes(16)
        self.snapshot = secrets.token_hex(16)
        self.device = os.stat(home).st_dev
        self.groups = {}
        self.session_stamps = {}
        self.title_indexes = {}
        self.headers = None
        self.briefs = {}  # In memory only, invalidated with this scan.
        self.by_key = {}
        self.linked = {}
        self.candidates = {}
        self.protected_work = set()
        self.seen = set()
        self.skips = Counter()
        self.root_info = []
        self.sizes = {s: 0 for s in LABELS}
        self.files = self.entries = self.logical = 0
        self.started = time.time()
        self.insights = Insights(self.started)
        self.media = MediaIndex()
        self.pictures = PictureIndex()
        self.saved_tasks = set()
        self.start_clock = time.monotonic()
        self.next_update = 0
        # An empty SQLite filename creates a private, automatically removed
        # temporary database. Do not persist the file or session inventory.
        self.db = sqlite3.connect("")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA cache_size = -3072;
            PRAGMA journal_mode = OFF;
            PRAGMA synchronous = OFF;
            CREATE TABLE nodes(parent INTEGER, root TEXT, name TEXT, folder INTEGER,
                amount INTEGER, logical INTEGER, modified REAL, files INTEGER,
                fid TEXT, grp INTEGER, kind TEXT, category TEXT);
        """)

    def close(self):
        self.briefs.clear()
        self.headers = None
        self.db.close()

    def token(self, number, kind="n"):
        data = f"{kind}{number:x}"
        return data + "." + blake2s(data.encode(), key=self.secret, digest_size=12).hexdigest()

    def decode(self, value, kind="n"):
        if isinstance(value, str) and value.isascii() and 26 < len(value) <= 40:
            try:
                n = int(value[1:].split(".", 1)[0], 16)
                if n > 0 and secrets.compare_digest(self.token(n, kind), value):
                    return n
            except ValueError:
                pass
        raise Unavailable("此项目已失效，请刷新后重试")

    def check(self, root):
        if self.cancel.is_set():
            raise Cancelled()
        now = time.monotonic()
        if now >= self.next_update:
            self.next_update = now + .25
            self.progress(dict(files=self.files, bytes=sum(self.sizes.values()), label=root.label))
        if self.entries >= self.limit or now - self.start_clock > MAX_SECONDS:
            raise Limit()

    def scan(self):
        limited = False
        for root in self.roots.values():
            row = dict(key=root.key, name=root.label, path=self.display(root.path), source=root.source,
                       state="", id="", amount=0, logical=0, files=0, modified=0, custom=root.custom)
            self.root_info.append(row)
            if limited:
                row["state"] = "达到扫描上限"
                continue
            try:
                self.check(root)
                with open_directory(root.path) as fd:
                    info = os.fstat(fd)
                    if info.st_dev != self.device:
                        raise Unavailable("其他卷")
                    if info.st_ino in self.seen:
                        if root.custom:
                            existing = self.db.execute("SELECT rowid FROM nodes WHERE folder=1 AND fid=?",
                                                       (identity(info),)).fetchone()
                            if existing:
                                row.update(id=self.token(existing["rowid"]), duplicate=True)
                        raise Unavailable("重复目录")
                    self.seen.add(info.st_ino)
                    errors = sum(self.skips[k] for k in BLOCKING)
                    n, amount, logical, files, modified = self.walk(root, fd, info, 0, (), ())
                    row.update(id=self.token(n), amount=amount, logical=logical, files=files, modified=modified)
                    limited = self.limit_hit
                    if sum(self.skips[k] for k in BLOCKING) > errors:
                        row["state"] = "部分未读"
            except FileNotFoundError:
                row["state"] = "未发现" if not root.custom else "目录发生变化"
            except PermissionError:
                row["state"] = "没有读取权限"
            except OSError:
                row["state"] = "读取失败"
            except Unavailable as exc:
                row["state"] = str(exc)
            except Limit:
                limited = True
                row["state"] = "达到扫描上限"
            if row["state"] not in ("", "部分未读", "未发现"):
                self.skips[row["state"]] += 1
        self.seen.clear()
        if self.cancel.is_set():
            raise Cancelled()
        self.db.set_progress_handler(lambda: int(self.cancel.is_set()), 2000)
        try:
            self.db.executescript("""
                CREATE INDEX child ON nodes(parent,amount);
                CREATE INDEX member ON nodes(grp,amount);
                CREATE INDEX largest ON nodes(amount) WHERE folder=0;
            """)
        except sqlite3.OperationalError:
            if self.cancel.is_set():
                raise Cancelled() from None
            raise
        finally:
            self.db.set_progress_handler(None, 0)
        self.insights.link(self)
        self.pictures.finish()
        self.finished = time.time()
        self.complete = not (BLOCKING & self.skips.keys())
        self.scope = digest(POLICY, self.device, [(r["key"], str(self.roots[r["key"]].path))
                                                 for r in self.root_info if r["id"] and not r.get("duplicate")])
        return self

    def walk(self, root, fd, info, parent, parts, chain):
        name = parts[-1] if parts else root.label
        directory = self.db.execute(
            "INSERT INTO nodes VALUES(?,?,?,1,0,0,0,0,?,0,'','')",
            (parent, root.key, name, identity(info))).lastrowid
        amount = logical = files = 0
        modified = info.st_mtime
        # Mark ineligible task trees while scanning. Re-read only a tree the
        # user expands, and verify it again before a move.
        work = parts[:3] if root.key == "work" and len(parts) >= 3 and parts[2] in ("work", "tmp") else None
        if work and len(parts) == 3:
            errors = self.work_errors()
            external = self.roots.get("external")
            if protected_work(name, info) or (external and overlaps(root.path.joinpath(*work), external.path)):
                self.protected_work.add(work)
                self.pictures.blocked.add(work)
        chain += (identity(info),)
        try:
            with directory_entries(fd) as entries:
                for entry in entries:
                    self.check(root)
                    self.entries += 1
                    try:
                        entry.name.encode("utf-8")
                        item = entry.stat(follow_symlinks=False)
                        mode = item.st_mode
                        if work and protected_work(entry.name, item):
                            self.protected_work.add(work)
                            self.pictures.blocked.add(work)
                        elif work and stat.S_ISREG(mode) and item.st_nlink > 1:
                            # A shared sibling blocks removal of the tree, not unrelated single-link frames.
                            self.protected_work.add(work)
                        if offline(item):
                            self.skips["云端占位"] += 1
                        elif stat.S_ISLNK(mode):
                            self.skips["符号链接"] += 1
                        elif item.st_dev != self.device:
                            self.skips["其他卷"] += 1
                        elif stat.S_ISDIR(mode):
                            if item.st_ino in self.seen:
                                self.skips["重复目录"] += 1
                                continue
                            if len(parts) >= MAX_DEPTH:
                                self.skips["目录层级过深"] += 1
                                continue
                            child = os.open(entry.name, DIRECTORY, dir_fd=fd)
                            try:
                                if not os.path.samestat(os.fstat(child), item):
                                    self.skips["目录发生变化"] += 1
                                    continue
                                self.seen.add(item.st_ino)
                                _, a, b, count, mtime = self.walk(
                                    root, child, item, directory, parts + (entry.name,), chain)
                                amount += a
                                logical += b
                                files += count
                                modified = max(modified, mtime)
                            finally:
                                os.close(child)
                        elif stat.S_ISREG(mode):
                            if item.st_nlink > 1:
                                if item.st_ino in self.seen:
                                    self.skips["重复硬链接"] += 1
                                    continue
                                self.seen.add(item.st_ino)
                            size = self.add(root, directory, parts + (entry.name,), item, chain)
                            amount += size
                            logical += item.st_size
                            files += 1
                            modified = max(modified, item.st_mtime)
                        else:
                            self.skips["特殊文件"] += 1
                    except UnicodeError:
                        self.skips["文件名不可用"] += 1
                    except PermissionError:
                        self.skips["没有读取权限"] += 1
                    except OSError:
                        self.skips["读取失败"] += 1
        except Limit:
            if not self.limit_hit:
                self.skips["达到扫描上限"] += 1
                self.limit_hit = True
        except PermissionError:
            self.skips["没有读取权限"] += 1
        except OSError:
            self.skips["读取失败"] += 1
        if work and len(parts) == 3 and self.work_errors() > errors:
            self.protected_work.add(work)
            self.pictures.blocked.add(work)
        self.db.execute("UPDATE nodes SET amount=?,logical=?,files=?,modified=? WHERE rowid=?",
                        (amount, logical, files, modified, directory))
        self.insights.directory(root.key, parts, directory, files, amount)
        if work:
            self.pictures.finish_directory(directory, self.cancel)
        return directory, amount, logical, files, modified

    def work_errors(self):
        return (sum(self.skips[key] for key in BLOCKING) + self.skips["其他卷"]
                + self.skips["特殊文件"] + self.skips["重复目录"])

    def add(self, root, directory, parts, item, chain):
        amount = item.st_blocks * 512
        source = root.source if item.st_nlink == 1 else "shared"
        meta = session_info(root.key, parts) if source != "shared" else None
        if meta:
            uuid, project, kind = meta
            key = (source, project, uuid)
        else:
            uuid = project = ""
            kind = "多重硬链接" if item.st_nlink > 1 else "未归属"
            key = ("shared", root.key, kind)
        group = self.by_key.get(key)
        if group is None:
            title = root.label + (" · 硬链接" if item.st_nlink > 1 else "")
            if meta:
                title = f"{LABELS[source]} · {uuid[-8:]}"
            group = Group(len(self.groups) + 1, digest(*key), key[0], title, uuid, project)
            self.groups[group.number] = self.by_key[key] = group
        if item.st_nlink > 1:
            self.linked[root.key] = group
        group.amount += amount
        group.logical += item.st_size
        group.files += 1
        group.modified = max(group.modified, item.st_mtime)
        if meta:
            if group.record_root is None:
                group.record_root = root.key
            elif group.record_root != root.key:
                group.record_root = ""  # A matching ID in two roots is ambiguous.
        if kind == "归档记录":
            group.archived += amount
        family = family_for(root.key, parts, kind)
        ext = ""
        if family in ("working", "outputs", "generated") and "." in parts[-1]:
            ext = parts[-1].rpartition(".")[2].lower()
        self.insights.observe(family, source, parts, amount, item.st_mtime, ext)
        node = self.db.execute(
            "INSERT INTO nodes VALUES(?,?,?,0,?,?,?,1,?,?,?,?)",
            (directory, root.key, parts[-1], amount, item.st_size, item.st_mtime,
             identity(item), group.number, kind, source + "/" + family)).lastrowid
        if root.key in ("codex", "claude") and len(parts) in (1, 3):
            session_index.observe(self, root.key, parts, node, item)
        if meta:
            if kind == "子会话记录":
                group.subrecords += 1
            if item.st_uid == os.getuid() and root.key in ("codex", "claude"):
                self.session_stamps[node] = version(item)
        if ext:
            self.media.observe(self, root, parts, node, item, ext, amount)
            self.pictures.observe(self, root, parts, directory, node, item, ext, amount)
        # Recheck the age and allowlist both at review and at execution.
        candidate = allowed_kind(root.key, parts, item, self.started, days=1)
        # Empty log placeholders still belong to the usage index but
        # removing them would not recover any allocated blocks.
        if candidate and amount > 0:
            owner = parts[-1][:-4].lower() if root.key == "claude" else ""
            self.candidates[node] = Candidate(node, root.key, parts, chain, version(item), candidate,
                                              owner, amount, item.st_mtime)
        self.files += 1
        self.logical += item.st_size
        self.sizes[source] += amount
        return amount

    def display(self, path):
        return "~/" + str(path.relative_to(self.home)) if path.is_relative_to(self.home) else str(path)

    def node(self, n):
        result = self.db.execute("SELECT rowid,* FROM nodes WHERE rowid=?", (n,)).fetchone()
        if not result:
            raise Unavailable("未找到项目")
        return result

    def ancestry(self, n):
        nodes = []
        while n:
            node = self.node(n)
            nodes.append(node)
            n = node["parent"]
        return nodes[::-1]

    def path(self, n):
        chain = self.ancestry(n)
        return self.roots[chain[0]["root"]].path.joinpath(*(node["name"] for node in chain[1:]))

    def reveal(self, token):
        n = self.decode(token)
        chain = self.ancestry(n)
        path = self.roots[chain[0]["root"]].path
        for i, item in enumerate(chain):
            if i:
                path /= item["name"]
            if item["folder"]:
                with open_directory(path) as fd:
                    info = os.fstat(fd)
            else:
                with open_directory(path.parent) as fd:
                    info = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
            if identity(info) != item["fid"] or stat.S_ISLNK(info.st_mode) or offline(info):
                raise Unavailable("位置已改变，请重新扫描")
        return path

    def items(self, parent="", group="", largest=False, descending=True, offset=0, *, classify=None, category=""):
        crumbs = []
        if group:
            where, args = "grp=?", (self.decode(group, "g"),)
        elif category:
            where, args = "folder=0 AND category=?", (category,)
        elif largest:
            where, args = "folder=0", ()
        elif parent:
            n = self.decode(parent)
            crumbs = [dict(id=self.token(x["rowid"]), name=x["name"], amount=x["amount"],
                           files=x["files"], logical=x["logical"]) for x in self.ancestry(n)]
            where, args = "parent=?", (n,)
        else:
            return dict(rows=sorted(self.root_info, key=lambda r: r["amount"], reverse=descending),
                        crumbs=[], more=False)
        order = "DESC" if descending else "ASC"
        results = self.db.execute(
            f"SELECT rowid,* FROM nodes WHERE {where} ORDER BY amount {order},rowid {order} LIMIT ? OFFSET ?",
            (*args, PAGE + 1, offset)).fetchall()
        rows = []
        for row in results[:PAGE]:
            item = {k: row[k] for k in ("name", "amount", "logical", "files", "modified", "kind")}
            root = self.roots[row["root"]]
            path = self.path(row["rowid"])
            item.update(id=self.token(row["rowid"]), folder=bool(row["folder"]),
                        source=root.source, path=self.display(path))
            if classify:
                item["risk"] = classify(root.key, path.relative_to(root.path).parts, row)
            rows.append(item)
        return dict(rows=rows, crumbs=crumbs, more=len(results) > PAGE)

    def header(self, group):
        if self.headers is None:
            self.headers = session_index.load(self)
        return self.headers.get(group.number, session_index.EMPTY)

    def native_name(self, group):
        header = self.header(group)
        if group.source == "claude":
            brief = self.briefs.get(group.number, {})
            if brief.get("customTitle"):
                return brief["customTitle"], "customTitle"
            if header.kind != "customTitle" and brief.get("aiTitle"):
                return brief["aiTitle"], "aiTitle"
        return header.title, header.kind

    def session_title(self, group, aliases):
        header = self.header(group)
        original, _ = self.native_name(group)
        child = f"子智能体 · {header.nickname}" if header.nickname else ""
        return (aliases.get(group.key) or original or child
                or self.briefs.get(group.number, {}).get("title") or group.title)

    def session_preview(self, group, aliases):
        original, kind = self.native_name(group)
        return dict(name=self.session_title(group, aliases), indexedTitle=original, titleKind=kind,
                    brief=self.briefs.get(group.number))

    def sessions(self, saved, aliases, scope="all", order="size", query="", minimum=0, offset=0,
                 anchor="", subset=""):
        matches, rank = [], {}
        query = query.strip().casefold()
        for group in self.groups.values():
            if scope == "saved" and group.key not in saved:
                continue
            if scope == "all" and group.source == "shared":
                continue
            if scope in LABELS and group.source != scope:
                continue
            if subset and (not group.uuid or group.key in saved):
                continue
            if subset == "archived" and not group.archived:
                continue
            if subset == "inactive" and (group.archived or group.modified > self.insights.cutoff):
                continue
            if subset == "dormant" and group.modified > self.insights.cutoff:
                continue
            if group.amount < minimum:
                continue
            if query:
                brief = self.briefs.get(group.number, {})
                header = self.header(group)
                own = (aliases.get(group.key, ""), self.native_name(group)[0], header.nickname, group.uuid)
                context = (header.parent_title, group.title, group.project, LABELS[group.source],
                           *(brief.get(k, "") for k in ("title", "start", "latest", "reply")))
                direct = tuple(name.casefold() for name in own if name)
                if query in direct:
                    rank[group.number] = 2
                elif any(query in name for name in direct):
                    rank[group.number] = 1
                elif query not in " ".join(context).casefold():
                    continue
            matches.append(group)

        def sort_key(group):
            header = self.header(group)
            if order == "created":
                return header.created, group.modified, group.number
            recent = header.activity or group.modified
            if order == "size":
                return group.amount, recent, group.number
            return recent, group.number

        matches.sort(key=sort_key, reverse=True)
        if scope == "search" and rank:
            # A title match should precede the many agents spawned from that thread.
            matches.sort(key=lambda g: rank.get(g.number, 0), reverse=True)
        if anchor:
            target = self.decode(anchor, "g")
            position = next((i for i, g in enumerate(matches) if g.number == target), 0)
            offset = position // PAGE * PAGE
        rows = []
        for g in matches[offset:offset + PAGE]:
            header = self.header(g)
            rows.append(dict(id=self.token(g.number, "g"), source=g.source, **self.session_preview(g, aliases),
                             subrecords=g.subrecords, nickname=header.nickname,
                             parentTitle=header.parent_title, created=header.created, activity=header.activity,
                             updated=header.updated,
                             readable=session_records.supported(g) and g.files > g.subrecords,
                             protection=session_records.protection(self, g, saved, PAGE),
                             uuid=g.uuid, project=g.project, files=g.files, amount=g.amount, logical=g.logical,
                             archived=g.archived, modified=g.modified, saved=g.key in saved, alias=aliases.get(g.key, ""),
                             related=self.insights.related.get(g.number, [])))
        return dict(rows=rows, count=len(matches), offset=offset, more=len(matches) > offset + PAGE)
