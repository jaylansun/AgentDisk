"""Private application state. No persistent directory index or conversation data."""

import json
import os
import sqlite3
import stat
import time

if __package__:
    from .storage import MONTH, Unavailable, open_directory
else:
    from storage import MONTH, Unavailable, open_directory


class Journal:
    def __init__(self, home):
        parent = home / "Library" / "Application Support"
        with open_directory(parent) as fd:
            try:
                os.mkdir("AgentDisk", 0o700, dir_fd=fd)
            except FileExistsError:
                pass
        directory = parent / "AgentDisk"
        with open_directory(directory) as fd:
            if os.fstat(fd).st_uid != os.getuid():
                raise Unavailable("本地记录目录不可用")
            os.fchmod(fd, 0o700)
            file = os.open("state.sqlite3", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK,
                           0o600, dir_fd=fd)
            try:
                info = os.fstat(file)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
                    raise Unavailable("本地记录文件不可用")
                os.fchmod(file, 0o600)
            finally:
                os.close(file)
            self.db = sqlite3.connect(directory / "state.sqlite3", timeout=2)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA foreign_keys = ON;
            PRAGMA secure_delete = ON;
            CREATE TABLE IF NOT EXISTS preferences(
                key TEXT PRIMARY KEY, saved INTEGER NOT NULL, alias TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS scans(
                ts REAL, scope TEXT, complete INTEGER, custom INTEGER, summary TEXT);
            CREATE TABLE IF NOT EXISTS operations(
                id INTEGER PRIMARY KEY, ts REAL, before INTEGER, after INTEGER, kind TEXT DEFAULT 'files');
            CREATE TABLE IF NOT EXISTS receipts(
                op INTEGER REFERENCES operations(id) ON DELETE CASCADE,
                node INTEGER, original TEXT, destination TEXT DEFAULT '', amount INTEGER,
                status TEXT DEFAULT 'pending', reason TEXT DEFAULT '操作中断，请核对原位置和废纸篓',
                PRIMARY KEY(op,node));
        """)
        with self.db:
            if "kind" not in {row["name"] for row in self.db.execute("PRAGMA table_info(operations)")}:
                self.db.execute("ALTER TABLE operations ADD COLUMN kind TEXT DEFAULT 'files'")
            cutoff = time.time() - MONTH
            self.db.execute("DELETE FROM scans WHERE ts < ?", (cutoff,))
            self.db.execute("DELETE FROM operations WHERE ts < ?", (cutoff,))

    def preferences(self):
        rows = self.db.execute("SELECT * FROM preferences").fetchall()
        return ({row["key"] for row in rows if row["saved"]},
                {row["key"]: row["alias"] for row in rows if row["alias"]})

    def update(self, key, saved, alias):
        with self.db:
            if not alias and not saved:
                self.db.execute("DELETE FROM preferences WHERE key=?", (key,))
            else:
                self.db.execute("INSERT OR REPLACE INTO preferences VALUES(?,?,?)", (key, saved, alias))

    def latest(self):
        row = self.db.execute("SELECT summary FROM scans WHERE custom=0 ORDER BY ts DESC LIMIT 1").fetchone()
        return json.loads(row[0]) if row else None

    def snapshot(self, catalog):
        counts = {"codex": 0, "claude": 0, "shared": 0}
        attributed = {"codex": 0, "claude": 0, "shared": 0}
        for group in catalog.groups.values():
            counts[group.source] += 1
            attributed[group.source] += group.amount
        summary = dict(when=catalog.finished, seconds=round(catalog.finished-catalog.started, 2),
                       sizes=catalog.sizes, counts=counts, files=catalog.files, logical=catalog.logical,
                       complete=catalog.complete, skips=dict(catalog.skips))
        with self.db:
            self.db.execute("INSERT INTO scans VALUES(?,?,?,?,?)", (
                catalog.finished, catalog.scope, catalog.complete, "extra" in catalog.roots, json.dumps(summary)))
        samples = []
        if catalog.complete:
            rows = self.db.execute(
                """SELECT ts,summary FROM scans WHERE scope=? AND complete=1 AND ts BETWEEN ? AND ?
                   ORDER BY ts""", (catalog.scope, catalog.finished - 7 * 86400, catalog.finished))
            for row in rows:
                samples.append(dict(when=row["ts"], sizes=json.loads(row["summary"])["sizes"]))
        return dict(**summary, snapshot=catalog.snapshot, roots=catalog.root_info, samples=samples,
                    attributed=attributed)

    def begin(self, catalog, selected, before):
        return self.begin_paths(((c.node, catalog.roots[c.root].path.joinpath(*c.parts), c.amount)
                                 for c in selected), before)

    def begin_paths(self, entries, before, kind="files"):
        # Commit all intentions before calling the OS. On a crash nothing is
        # automatically re-run and every unfinished item stays 'pending'.
        with self.db:
            op = self.db.execute("INSERT INTO operations(ts,before,kind) VALUES(?,?,?)",
                                 (time.time(), before, kind)).lastrowid
            self.db.executemany("INSERT INTO receipts(op,node,original,amount) VALUES(?,?,?,?)", (
                (op, number, str(path), amount) for number, path, amount in entries))
        return op

    def record(self, op, item, status, reason, destination):
        with self.db:
            self.db.execute("UPDATE receipts SET status=?,reason=?,destination=? WHERE op=? AND node=?",
                            (status, reason, destination, op, item.node))

    def end(self, op, after):
        with self.db:
            self.db.execute("UPDATE operations SET after=? WHERE id=?", (after, op))

    def history(self, offset):
        page = self.db.execute("""
            SELECT ts, summary, NULL AS op, NULL AS free0, NULL AS free1, NULL AS kind FROM scans
            UNION ALL SELECT ts, NULL, id, before, after, kind FROM operations
            ORDER BY ts DESC LIMIT 31 OFFSET ?
        """, (offset,)).fetchall()
        rows = []
        for row in page[:30]:
            if row["summary"]:
                rows.append(dict(type="scan", **json.loads(row["summary"])))
            else:
                results = self.db.execute(
                    "SELECT original,destination,amount,status,reason FROM receipts WHERE op=?", (row["op"],))
                rows.append(dict(type="move", kind=row["kind"], when=row["ts"], before=row["free0"], after=row["free1"],
                                 items=[dict(item) for item in results]))
        return dict(rows=rows, more=len(page) > 30)
