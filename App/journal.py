"""Private application state. No persistent directory index or conversation data."""

from contextlib import closing
import json
import os
import sqlite3
import stat
import time

if __package__:
    from .storage import MONTH, Unavailable, offline, open_directory
else:
    from storage import MONTH, Unavailable, offline, open_directory


def support_directory(home):
    """Keep an existing installation in place, including absolute paths in its receipts."""
    parent = home / "Library/Application Support"
    current = parent / "DiskMori"
    if os.path.lexists(current):
        return current
    legacy = parent / "AgentDisk"
    # Other products used this name. Only adopt our private v0.1.0 journal,
    # never a directory just because its name matches, and never follow links.
    try:
        with open_directory(legacy) as fd:
            folder = os.fstat(fd)
            if folder.st_uid != os.getuid() or folder.st_mode & 0o077:
                return current
            info = os.stat("state.sqlite3", dir_fd=fd, follow_symlinks=False)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or info.st_mode & 0o077 or offline(info)):
                return current
            uri = (legacy / "state.sqlite3").as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
                names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if {"preferences", "session_options", "scans", "operations", "receipts"} <= names:
                    return legacy
    except (FileNotFoundError, Unavailable):
        pass
    except sqlite3.Error as exc:
        # A busy journal must not cause a second, empty history to be created.
        if getattr(exc, "sqlite_errorcode", None) != sqlite3.SQLITE_NOTADB:
            raise Unavailable("暂时无法核对旧版记录，请退出旧版后重试") from exc
    return current


class Journal:
    def __init__(self, home, *, maintain=True):
        self.directory = directory = support_directory(home)
        with open_directory(directory.parent) as fd:
            try:
                os.mkdir(directory.name, 0o700, dir_fd=fd)
            except FileExistsError:
                pass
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
            CREATE TABLE IF NOT EXISTS session_options(
                id INTEGER PRIMARY KEY CHECK(id=1), auto_preview INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS scans(
                ts REAL, scope TEXT, complete INTEGER, custom INTEGER, summary TEXT);
            CREATE TABLE IF NOT EXISTS operations(
                id INTEGER PRIMARY KEY, ts REAL, before INTEGER, after INTEGER, kind TEXT DEFAULT 'files');
            CREATE TABLE IF NOT EXISTS receipts(
                op INTEGER REFERENCES operations(id) ON DELETE CASCADE,
                node INTEGER, original TEXT, destination TEXT DEFAULT '', amount INTEGER, fingerprint BLOB,
                status TEXT DEFAULT 'pending', reason TEXT DEFAULT '操作中断，请核对原位置和废纸篓',
                PRIMARY KEY(op,node));
        """)
        with self.db:
            if "kind" not in {row["name"] for row in self.db.execute("PRAGMA table_info(operations)")}:
                self.db.execute("ALTER TABLE operations ADD COLUMN kind TEXT DEFAULT 'files'")
            if "fingerprint" not in {row["name"] for row in self.db.execute("PRAGMA table_info(receipts)")}:
                self.db.execute("ALTER TABLE receipts ADD COLUMN fingerprint BLOB")
            if maintain:
                cutoff = time.time() - MONTH
                self.db.execute("DELETE FROM scans WHERE ts < ?", (cutoff,))
                self.db.execute("DELETE FROM operations WHERE ts < ?", (cutoff,))

    def auto_preview(self):
        row = self.db.execute("SELECT auto_preview FROM session_options WHERE id=1").fetchone()
        return bool(row[0]) if row else True

    def set_auto_preview(self, enabled):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO session_options VALUES(1, ?)", (enabled,))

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

    def begin_paths(self, entries, before, kind="files"):
        # Commit all intentions before calling the OS. On a crash nothing is
        # automatically re-run and every unfinished item stays 'pending'.
        with self.db:
            op = self.db.execute("INSERT INTO operations(ts,before,kind) VALUES(?,?,?)",
                                 (time.time(), before, kind)).lastrowid
            self.db.executemany("INSERT INTO receipts(op,node,original,amount) VALUES(?,?,?,?)", (
                (op, number, str(path), amount) for number, path, amount in entries))
        return op

    def record(self, op, item, status, reason, destination, *, fingerprint=None):
        with self.db:
            self.db.execute("""
                UPDATE receipts SET status=?, reason=?, destination=?, fingerprint=? WHERE op=? AND node=?
            """, (status, reason, destination, fingerprint, op, item.node))

    def record_batch(self, op, results):
        # All intentions already exist as pending. If the app is interrupted
        # before committing this batch, the receipts stay explicitly pending.
        with self.db:
            self.db.executemany("""
                UPDATE receipts SET status=?, reason=?, destination=? WHERE op=? AND node=?
            """, ((status, reason, destination, op, item.node) for item, status, reason, destination in results))

    def codex_leftovers(self):
        """Only failed/skipped data after a verified bundle move. Never replay pending work."""
        last = self.db.execute("""
            SELECT max(id) FROM operations WHERE kind='codexUninstall' AND ts>=?
        """, (time.time() - MONTH,)).fetchone()[0]
        if last is None:
            return {}
        rows = self.db.execute("""
            SELECT r.op, r.node, r.original, r.status, r.fingerprint
            FROM receipts r JOIN operations o ON o.id=r.op
            WHERE r.op=? OR (r.op>? AND o.kind='codexRetry')
            ORDER BY r.op, r.rowid
        """, (last, last))
        bundle = next(rows, None)
        if not bundle or bundle["op"] != last or bundle["node"] != -1 or bundle["status"] != "moved":
            return {}
        remaining = {}
        for row in rows:
            path = row["original"]
            if row["op"] == last and row["status"] in ("failed", "skipped") and row["fingerprint"]:
                remaining[path] = row["fingerprint"]
            elif row["status"] in ("moved", "pending"):
                remaining.pop(path, None)
        return remaining

    def end(self, op, after):
        with self.db:
            self.db.execute("UPDATE operations SET after=? WHERE id=?", (after, op))

    def outcome(self, op):
        # Report this operation only. A scan or another window can add newer
        # journal rows before the user sees the result.
        result = dict(moved=0, skipped=0, failed=0, pending=0, amount=0)
        rows = self.db.execute("""
            SELECT status, count(*) AS n, sum(amount) AS bytes
            FROM receipts WHERE op=? GROUP BY status
        """, (op,))
        for row in rows:
            result[row["status"]] = row["n"]
            if row["status"] == "moved":
                result["amount"] = row["bytes"]
                result["freeDelta"] = self.db.execute(
                    "SELECT after - before FROM operations WHERE id=?", (op,)).fetchone()[0]
        return result

    def receipts(self, op, offset=0):
        rows = self.db.execute("""
            SELECT original,destination,amount,status,reason FROM receipts
            WHERE op=? ORDER BY rowid LIMIT 51 OFFSET ?
        """, (op, offset)).fetchall()
        return dict(rows=[dict(item) for item in rows[:50]], more=len(rows) > 50, offset=offset)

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
                results = self.receipts(row["op"])
                rows.append(dict(type="move", kind=row["kind"], when=row["ts"], before=row["free0"], after=row["free1"],
                                 items=results["rows"], op=row["op"], more=results["more"], outcome=self.outcome(row["op"])))
        return dict(rows=rows, more=len(page) > 30)
