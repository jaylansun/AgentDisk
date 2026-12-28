"""Local, short-lived startup disk inventory. Never reads contents or follows links."""

from collections import Counter, defaultdict
from itertools import islice
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import stat
import time

if __package__:
    from .project_search import MANIFESTS, MAX_HINTS
    from .disk_policy import DiskPolicy, GROUP_RULES, IMPACT, MIB, REASONS, folded
    from .entries import entries
    from .storage import (Cancelled, DATA_VOLUME, DIRECTORY, SignedNodes, Unavailable,
                          identity, offline, open_directory)
    from .targets import FileInventory, Inspection, Target, verify_files
else:
    from project_search import MANIFESTS, MAX_HINTS
    from disk_policy import DiskPolicy, GROUP_RULES, IMPACT, MIB, REASONS, folded
    from entries import entries
    from storage import (Cancelled, DATA_VOLUME, DIRECTORY, SignedNodes, Unavailable,
                         identity, offline, open_directory)
    from targets import FileInventory, Inspection, Target, verify_files


PAGE = 50
BATCH = 2000
LIMIT = 8_000_000
DEPTH = 128
BLOCKING = {"没有读取权限", "目录发生变化", "读取失败", "云端占位", "目录层级过深", "文件名不可用",
            "达到扫描上限", "临时空间不足", "文件属性超出范围"}
EXCLUDE = {("dev",), ("net",), ("network",), ("home",), ("volumes",), ("system", "volumes")}
LABELS = {"downloads": "下载", "desktop": "桌面", "documents": "文稿", "personal": "个人文件",
          "media": "媒体", "apps": "应用", "library": "资源库", "agent": "Agent 数据",
          "cache": "缓存", "developer": "开发文件", "logs": "日志", "users": "其他用户",
          "system": "系统目录", "trash": "废纸篓"}
REVIEW_SQL = "rule IN (" + ",".join("'" + k + "'" for k in IMPACT) + ")"
MASK = (1 << 64) - 1
INDEXES = (
    "CREATE INDEX children ON nodes(parent,amount)",
    f"CREATE INDEX largest ON nodes(amount) WHERE folder=0 AND amount>={MIB}",
    f"CREATE INDEX actionable ON nodes(rule,amount) WHERE {REVIEW_SQL}",
    "CREATE INDEX grouped ON nodes(rule,batch,amount) WHERE batch>0",
)
INSERT_FILE = "INSERT INTO nodes VALUES(?,?,0,?,?,1,?,?,?,?,?,0,?)"
PRIORITY = ("downloads", "desktop", "movies", "documents", ".codex", ".claude",
            "projects", "developer", "pictures", "library", "applications")


def inode(value):
    # APFS inode numbers are unsigned. SQLite INTEGER is signed.
    return value if value < 1 << 63 else value - (1 << 64)


class Limit(Exception):
    pass


class DiskIndex(SignedNodes):
    """The scanner alone writes until handoff to the library's serial worker."""

    @staticmethod
    def label(category):
        return LABELS[category]

    def __init__(self, root, home, cancel, progress, *, codex_home=None, limit=LIMIT):
        self.root, self.home = root, home
        self.started = time.time()
        self.begin = time.monotonic()
        self.pending = []
        self.project_nodes = {}
        self.policy = DiskPolicy(root, home, self.started, codex_home)
        self.cancel, self.progress, self.limit = cancel, progress, limit
        self.secret = secrets.token_bytes(16)
        self.snapshot = secrets.token_hex(16)
        self.next_update = 0
        self.files = self.amount = self.visited = self.errors = 0
        self.transferred = self.transfer_count = 0
        self.skips = Counter()
        self.totals = defaultdict(Counter)
        self.topics = defaultdict(Counter)
        self.ancestors = {}
        self.limited = False
        # A private unnamed SQLite file has a bounded page cache, no path log and
        # is removed on close. A result crosses threads once, never concurrently.
        self.db = sqlite3.connect("", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA cache_size = -4096;
            PRAGMA journal_mode = OFF;
            PRAGMA synchronous = OFF;
            PRAGMA temp_store = FILE;
            CREATE TABLE nodes(parent INTEGER, name TEXT, folder INTEGER, amount INTEGER,
                logical INTEGER, files INTEGER, ino INTEGER, mtime INTEGER, ctime INTEGER,
                area TEXT, rule TEXT, partial INTEGER, batch INTEGER);
            CREATE UNIQUE INDEX directories ON nodes(ino) WHERE folder=1;
            CREATE TABLE linked(ino INTEGER PRIMARY KEY);
        """)

    def close(self):
        self.db.close()

    def skip(self, reason):
        self.skips[reason] += 1
        if reason in BLOCKING:
            self.errors += 1

    def tick(self, area):
        if self.cancel.is_set():
            raise Cancelled()
        if self.visited >= self.limit:
            raise Limit("达到扫描上限")
        if self.visited % 16384 == 0 and shutil.disk_usage(self.root).free < 64 * MIB:
            raise Limit("临时空间不足")
        self.visited += 1
        if self.visited in (1, 65) or self.visited % 64 == 0:
            self.publish(area, force=self.visited == 65)

    def publish(self, area, *, force=False, phase="scan"):
        now = time.monotonic()
        if force or now >= self.next_update:
            self.next_update = now + .2
            elapsed = now - self.begin
            categories = sorted((dict(id=k, amount=v["amount"], count=v["count"])
                                 for k, v in self.totals.items() if v["count"]), key=lambda r: -r["amount"])
            self.progress(dict(label=LABELS[area], phase=phase, files=self.files, bytes=self.amount,
                               elapsed=round(elapsed, 2), speed=round(self.files / max(elapsed, .01)),
                               skipped=sum(self.skips.values()), categories=categories))

    def flush(self):
        if self.pending:
            self.db.executemany(INSERT_FILE, self.pending)
            self.pending.clear()

    def finish_index(self):
        # Sorted bulk builds avoid updating four B-trees for each file. The
        # temporary connection is never exposed until all indexes are complete.
        self.flush()
        self.publish("system", phase="index", force=True)
        self.db.set_progress_handler(self.cancel.is_set, 8000)
        try:
            for sql in INDEXES:
                if self.cancel.is_set():
                    raise Cancelled()
                self.db.execute(sql)
                self.publish("system", phase="index")
        except sqlite3.OperationalError:
            if self.cancel.is_set():
                raise Cancelled() from None
            raise
        finally:
            self.db.set_progress_handler(None, 0)

    def scan(self):
        with open_directory(self.root) as fd:
            info = os.fstat(fd)
            self.device = info.st_dev
            self.root_id = self.insert_folder(0, "", info, "system")
            self.walk(fd, (), self.root_id, self.policy.area(()))
            # Finder paths are visited first. A second pass only enters data-volume
            # directories that weren't already reached through a firmlink.
            if self.root == Path("/") and not self.limited:
                self.data_remainder()
        if self.cancel.is_set():
            raise Cancelled()
        self.finish_index()
        self.db.commit()
        self.finished = time.time()
        return self

    def data_remainder(self):
        try:
            with open_directory(DATA_VOLUME) as fd:
                info = os.fstat(fd)
                if info.st_dev != self.device:
                    self.skip("其他卷")
                    return
                node = self.insert_folder(self.root_id, str(DATA_VOLUME), info, "system")
                if node:
                    parts = folded(DATA_VOLUME.parts[1:])
                    info = self.walk(fd, parts, node, self.policy.area(parts))
                    self.add_totals(self.root_id, *info, self.errors > 0)
        except FileNotFoundError:
            return
        except PermissionError:
            self.skip("没有读取权限")
        except OSError:
            self.skip("读取失败")

    def insert_folder(self, parent, name, info, family):
        # An unusual directory timestamp must not hide all of its children.
        stamp = info.st_mtime_ns
        if not -(1 << 63) <= stamp < 1 << 63:
            stamp = 0
        row = self.db.execute("INSERT OR IGNORE INTO nodes VALUES(?,?,1,0,0,0,?,?,0,?,'',0,0)",
                              (parent, name, inode(info.st_ino), stamp, family))
        return row.lastrowid if row.rowcount else None

    def add_totals(self, node, amount, logical, files, partial):
        self.db.execute("""UPDATE nodes SET amount=amount+?, logical=logical+?, files=files+?,
                           partial=partial OR ? WHERE rowid=?""", (amount, logical, files, partial, node))

    def stream(self, fd, parent):
        """An unsupported bulk attribute on one item must not hide the rest of the folder."""
        try:
            with entries(fd) as batch:
                yield from batch
            return
        except OSError:
            pass
        fresh = os.open(".", DIRECTORY, dir_fd=fd)
        try:
            self.flush()
            scanned = {row[0] for row in self.db.execute(
                "SELECT name FROM nodes WHERE rowid>? AND parent=?", (parent, parent))}
            with os.scandir(fresh) as batch:
                for entry in batch:
                    if self.cancel.is_set():
                        raise Cancelled()
                    if entry.name not in scanned:
                        # A prioritized batch may outlive the retry descriptor.
                        try:
                            entry.stat(follow_symlinks=False)
                        except OSError:
                            self.skip("读取失败")
                            continue
                        yield entry
        finally:
            os.close(fresh)

    def ordered(self, fd, parts, parent):
        """Prefer useful user data. Bound sorting to the first 256 top-level entries."""
        home = self.policy.home
        stream = self.stream(fd, parent)
        if home is None or parts != home[:len(parts)]:
            yield from stream
            return
        priorities = PRIORITY if parts == home else (home[len(parts)], "applications", "library")
        rank = {name: i for i, name in enumerate(priorities)}
        batch = {}
        for entry in islice(stream, 256):
            # A bulk retry can include names that haven't reached SQLite yet.
            if self.cancel.is_set():
                raise Cancelled()
            batch[entry.name] = entry
        yield from sorted(batch.values(), key=lambda e: rank.get(e.name.casefold(), 99))
        for entry in stream:
            if entry.name not in batch:
                yield entry

    def walk(self, fd, parts, parent, area):
        errors = self.errors
        amount = logical = files = 0
        self.ancestors[len(parts)] = parent
        group = self.ancestors[self.policy.group_depth(parts)] if area.rule in GROUP_RULES else 0
        try:
            for entry in self.ordered(fd, parts, parent):
                if self.limited:
                    break
                self.tick(area.family)
                try:
                    name = entry.name
                    name.encode("utf-8")
                    info = entry.stat(follow_symlinks=False)
                    if offline(info):
                        self.skip("云端占位")
                    elif stat.S_ISLNK(info.st_mode):
                        self.skip("符号链接")
                    elif info.st_dev != self.device:
                        self.skip("其他卷")
                    elif stat.S_ISDIR(info.st_mode):
                        if (area.rule == "personal" and len(self.project_nodes) < MAX_HINTS
                                and (name == ".git" or name.endswith(".xcodeproj"))):
                            self.project_nodes[parent] = None
                        child_parts = parts + folded((name,))
                        if child_parts in EXCLUDE or child_parts == ("system", "volumes", "data", "volumes"):
                            self.skip("挂载与虚拟目录")
                            continue
                        if len(parts) >= DEPTH:
                            self.skip("目录层级过深")
                            continue
                        a, length, count = self.descend(fd, parent, name, child_parts, info)
                        amount += a
                        logical += length
                        files += count
                    elif stat.S_ISREG(info.st_mode):
                        if (area.rule == "personal" and len(self.project_nodes) < MAX_HINTS
                                and (name in MANIFESTS or name.endswith((".csproj", ".sln")))):
                            self.project_nodes[parent] = None
                        if info.st_nlink > 1 and not self.db.execute(
                                "INSERT OR IGNORE INTO linked VALUES(?)", (inode(info.st_ino),)).rowcount:
                            self.skip("重复硬链接")
                            continue
                        size = info.st_blocks * 512
                        rule = self.policy.classify(area, name, info)
                        if (not 0 <= size < 1 << 63 or not 0 <= info.st_size < 1 << 63
                                or not -(1 << 63) <= info.st_mtime_ns < 1 << 63
                                or not -(1 << 63) <= info.st_ctime_ns < 1 << 63):
                            self.skip("文件属性超出范围")
                            continue
                        self.pending.append((parent, name, size, info.st_size, inode(info.st_ino),
                                             info.st_mtime_ns, info.st_ctime_ns, area.family, rule,
                                             group if rule in GROUP_RULES else 0))
                        if len(self.pending) >= 1024:
                            self.flush()
                        amount += size
                        logical += info.st_size
                        files += 1
                        self.amount += size
                        self.files += 1
                        self.count(area.family, rule, size, 1)
                    else:
                        self.skip("特殊文件")
                except UnicodeError:
                    self.skip("文件名不可用")
                except OverflowError:
                    # SQLite stores the exact file version in signed 64-bit columns.
                    # Never truncate a value that will be checked before a move.
                    self.skip("文件属性超出范围")
                except PermissionError:
                    self.skip("没有读取权限")
                except FileNotFoundError:
                    self.skip("目录发生变化")
                except OSError:
                    self.skip("读取失败")
        except Limit as exc:
            self.skip(str(exc))
            self.limited = True
        except PermissionError:
            self.skip("没有读取权限")
        except OSError:
            self.skip("读取失败")
        self.add_totals(parent, amount, logical, files, self.errors != errors)
        return amount, logical, files

    def descend(self, fd, parent, name, parts, expected):
        # getattrlistbulk can return the system-side inode for a firmlink such
        # as /Users. Check the actual no-follow directory before counting it.
        child = os.open(name, DIRECTORY, dir_fd=fd)
        try:
            real = os.fstat(child)
            if real.st_dev != self.device:
                self.skip("其他卷")
            elif offline(real):
                self.skip("云端占位")
            elif not os.path.samestat(expected, real) and not os.path.samestat(
                    os.stat(name, dir_fd=fd, follow_symlinks=False), real):
                self.skip("目录发生变化")
            else:
                area = self.policy.area(parts)
                node = self.insert_folder(parent, name, real, area.family)
                if node:
                    return self.walk(child, parts, node, area)
                self.skip("重复目录")
        finally:
            os.close(child)
        return 0, 0, 0

    def count(self, family, rule, amount, quantity):
        self.totals[family]["amount"] += amount
        self.totals[family]["count"] += quantity
        if rule in IMPACT:
            self.topics[rule]["amount"] += amount
            self.topics[rule]["count"] += quantity
            self.totals[family]["selectable"] += amount

    def summary(self):
        def ordered(totals):
            return sorted((dict(id=key, **row) for key, row in totals.items() if row["count"]),
                          key=lambda row: -row["amount"])

        pages = self.db.execute("PRAGMA page_count").fetchone()[0]
        page_size = self.db.execute("PRAGMA page_size").fetchone()[0]
        return dict(snapshot=self.snapshot, when=self.finished, seconds=round(self.finished - self.started, 2),
                    files=self.files, amount=self.amount, categories=ordered(self.totals), topics=ordered(self.topics),
                    complete=not self.errors, skips=dict(self.skips), transferred=self.transferred,
                    transferCount=self.transfer_count, batchLimit=BATCH, indexBytes=pages * page_size)

    def project_hints(self):
        """Resolve only candidate parents already found during the user's disk scan."""
        for number in self.project_nodes:
            row = self.node(number)
            yield self.path(self.ancestry(row)), self.fid(row)

    def node(self, number):
        row = self.db.execute("SELECT rowid,* FROM nodes WHERE rowid=?", (number,)).fetchone()
        if not row:
            raise Unavailable("此项目已过期，请重新扫描")
        return row

    def ancestry(self, row):
        chain = [row]
        while chain[-1]["parent"]:
            chain.append(self.node(chain[-1]["parent"]))
        return chain[::-1]

    def path(self, chain):
        return self.root.joinpath(*(item["name"] for item in chain[1:]))

    def display(self, path):
        if path == DATA_VOLUME:
            return "数据卷其他目录"
        if path.is_relative_to(self.home):
            return "~/" + str(path.relative_to(self.home))
        return str(path)

    def fid(self, row):
        return f"{self.device:x}.{row['ino'] & MASK:x}"

    def describe(self, row):
        path = self.path(self.ancestry(row))
        rule = row["rule"]
        return dict(id=self.token(row["rowid"], "d"), name="数据卷其他目录" if path == DATA_VOLUME else row["name"],
                    path=self.display(path), folder=bool(row["folder"]), category=row["area"],
                    amount=row["amount"], logical=row["logical"], files=row["files"],
                    topic=rule if rule in IMPACT else "", reason=REASONS.get(rule, ""),
                    partial=bool(row["partial"]), modified=row["mtime"] / 1e9)

    def groups(self, topic, offset):
        if topic not in GROUP_RULES:
            raise Unavailable("此类文件不能成组清理")
        records = self.db.execute("""SELECT batch, sum(amount) AS amount, count(*) AS files
            FROM nodes WHERE batch>0 AND rule=? GROUP BY batch
            ORDER BY amount DESC,batch LIMIT ? OFFSET ?""", (topic, PAGE + 1, offset)).fetchall()
        rows = []
        for item in records[:PAGE]:
            row = self.describe(self.node(item["batch"]))
            row.update(group=self.token(item["batch"], "b"), amount=item["amount"], files=item["files"])
            rows.append(row)
        return dict(rows=rows, more=len(records) > PAGE)

    def items(self, *, parent, category, topic, descending, folders, minimum, selectable, offset, group=""):
        if (minimum not in (0, 1, 10, 100, 500, 1024) or sum(map(bool, (parent, category, topic))) > 1
                or (folders and (category or topic or minimum or selectable)) or (parent and not folders)
                or (category and category not in LABELS) or (topic and topic not in IMPACT)
                or (group and topic not in GROUP_RULES)):
            raise Unavailable("请重新选择磁盘范围")
        crumbs = []
        params = []
        if folders:
            number = self.decode(parent, "d") if parent else self.root_id
            directory = self.node(number)
            if not directory["folder"]:
                raise Unavailable("请选择文件夹")
            where = "parent=?"
            params.append(number)
            crumbs = [dict(id=self.token(x["rowid"], "d"),
                           name="数据卷其他目录" if x["name"] == str(DATA_VOLUME) else x["name"],
                           amount=x["amount"], files=x["files"])
                      for x in self.ancestry(directory)[1:]]
        else:
            where = "folder=0"
            if category:
                where += " AND area=?"
                params.append(category)
            if topic or selectable:
                where += " AND " + REVIEW_SQL
            if topic:
                where += " AND rule=?"
                params.append(topic)
            if group:
                where += " AND batch>0 AND batch=?"
                params.append(self.decode(group, "b"))
            if minimum:
                where += f" AND amount>={MIB} AND amount>=?"
                params.append(minimum * MIB)
        order = "DESC" if descending else "ASC"

        def page(clause):
            return self.db.execute(f"""SELECT rowid,* FROM nodes WHERE {clause}
                ORDER BY amount {order}, rowid {order} LIMIT ? OFFSET ?""",
                                   (*params, PAGE + 1, offset)).fetchall()

        # Avoid a full table sort for the common first page of large files.
        if not folders and not minimum and not topic and descending:
            rows = page(where + f" AND amount>={MIB}")
            if len(rows) <= PAGE:
                rows = page(where)
        else:
            rows = page(where)
        return dict(rows=[self.describe(row) for row in rows[:PAGE]], more=len(rows) > PAGE, crumbs=crumbs)

    def reveal(self, token):
        row = self.node(self.decode(token, "d"))
        chain = self.ancestry(row)
        path = self.path(chain)
        if self.root == Path("/"):
            chain = chain[1:]  # open_directory anchors / itself, then checks each component.
        parents = tuple(self.fid(item) for item in chain[:-1])
        if row["folder"]:
            with open_directory(path, expected=(*parents, self.fid(row))):
                pass
        else:
            with open_directory(path.parent, expected=parents) as fd:
                info = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or offline(info) or identity(info) != self.fid(row):
                    raise Unavailable("文件位置已变化，请重新扫描")
        return path

    def target(self, token):
        row = self.node(self.decode(token, "d"))
        if row["folder"] or row["rule"] not in IMPACT:
            raise Unavailable("此项目受保护，无法加入清理")
        chain = self.ancestry(row)
        path = self.path(chain)
        if not path.is_relative_to(self.home) or not str(path).isprintable():
            raise Unavailable("文件路径不符合清理条件")
        stamp = (self.fid(row), row["logical"], row["mtime"], row["ctime"], 1)
        directories = chain[1:-1] if self.root == Path("/") else chain[:-1]
        inventory = FileInventory(tuple(self.fid(x) for x in directories), stamp, row["amount"])
        return Target(row["rowid"], path.name, path, inventory, IMPACT[row["rule"]], "disk")

    def inspect(self, ids, *, topic="", group=""):
        if group and topic in GROUP_RULES and not ids:
            items = self.db.execute("""SELECT rowid FROM nodes WHERE batch>0 AND rule=? AND batch=?
                ORDER BY amount DESC, rowid DESC LIMIT ?""", (topic, self.decode(group, "b"), BATCH))
            ids = [self.token(row["rowid"], "d") for row in items]
            if not ids:
                raise Unavailable("此组已更新，请重新选择")
        elif (group or topic or not 1 <= len(ids) <= PAGE or not all(type(i) is str for i in ids)
              or len(set(ids)) != len(ids)):
            raise Unavailable("请重新选择 1 至 50 个不同文件")
        snapshot = self.snapshot

        def check():
            if snapshot != self.snapshot:
                raise Unavailable("磁盘清单已更新，请重新选择")

        targets = [self.target(token) for token in ids]
        if group:
            targets.sort(key=lambda target: target.path.parent)
        verify_files(targets)
        return Inspection("磁盘文件", "disk", check, targets=targets)

    def update(self, moved):
        """Retire only verified moves. Keep their bytes in a separate Trash tally until rescan."""
        self.snapshot = secrets.token_hex(16)
        changes = defaultdict(lambda: [0, 0, 0])
        for node in moved:
            row = self.node(node)
            amount, logical = row["amount"], row["logical"]
            delta = changes[row["parent"]]
            delta[0] -= amount
            delta[1] -= logical
            delta[2] -= 1
            self.db.execute("DELETE FROM nodes WHERE rowid=?", (node,))
            self.count(row["area"], row["rule"], -amount, -1)
            self.transferred += amount
            self.transfer_count += 1
        for number, delta in changes.items():
            for parent in self.ancestry(self.node(number)):
                self.add_totals(parent["rowid"], *delta, False)
        self.db.commit()
        return self.summary()
