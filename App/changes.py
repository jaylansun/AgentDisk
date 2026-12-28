"""Bounded, per-location space history. Display names and routes live only in memory."""

from dataclasses import dataclass
import os
from pathlib import Path
import time

if __package__:
    from .storage import digest, open_directory, Unavailable
    from .measure import measure
else:
    from storage import digest, open_directory, Unavailable
    from measure import measure

WEEK = 7 * 86400
SPIKE = 1024 ** 3


@dataclass(frozen=True)
class Location:
    path: Path
    name: str
    kind: str
    key: str = ""

    @property
    def fingerprint(self):
        return digest("size-1", self.kind, self.path, self.key)


class Changes:
    """Keep an anchor per observed location, never an on-disk file list."""

    def __init__(self, db, home):
        self.db, self.home = db, home
        self.device = os.stat(home).st_dev
        self.rows = {}
        self.live = {}
        self.targets = {}
        self.task_nodes = {}
        self.observations = {}
        self.complete = True
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS growth(
                id TEXT PRIMARY KEY, base INTEGER, start REAL, amount INTEGER, updated REAL);
            CREATE TABLE IF NOT EXISTS change_settings(
                id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL);
        """)
        with db:
            db.execute("DELETE FROM growth WHERE updated < ?", (time.time() - WEEK,))
            db.execute("DELETE FROM growth WHERE id IN (SELECT id FROM growth ORDER BY updated DESC LIMIT -1 OFFSET 4000)")
        row = db.execute("SELECT enabled FROM change_settings").fetchone()
        self.enabled = bool(row and row[0])

    def enable(self, enabled):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO change_settings VALUES(1,?)", (enabled,))
        self.enabled = enabled
        self.observations.clear()
        self.live.clear()

    def record(self, place, amount, *, now=None):
        stamp = time.time() if now is None else now
        key = place.fingerprint
        if amount is None:
            self.rows.pop(key, None)
            return
        old = self.db.execute("SELECT base,start,amount,updated FROM growth WHERE id=?", (key,)).fetchone()
        if not old or old[3] > stamp or stamp - old[3] > WEEK:
            base, start = amount, stamp
        elif stamp - old[1] >= 86400:
            base, start = old[2], old[3]
        else:
            base, start = old[0], old[1]
        self.db.execute("INSERT OR REPLACE INTO growth VALUES(?,?,?,?,?)", (key, base, start, amount, stamp))
        self.rows[key] = dict(name=place.name, kind=place.kind, key=place.key, amount=amount,
                              delta=amount - base, since=start, when=stamp, live=False,
                              spike=amount - base >= SPIKE)

    def forget_kind(self, *kinds):
        self.rows = {k: v for k, v in self.rows.items() if v["kind"] not in kinds}
        self.live = {k: v for k, v in self.live.items() if v["kind"] not in kinds}
        self.targets = {k: v for k, v in self.targets.items() if v.kind not in kinds}

    def register(self, place):
        self.targets[place.fingerprint] = place

    def quick(self, catalog):
        self.forget_kind("root", "task")
        self.task_nodes.clear()
        self.complete = catalog.complete
        work_ready = False
        with self.db:
            for r in catalog.root_info:
                if not r["id"] or r["state"] or r.get("duplicate") or r.get("custom"):
                    continue
                path = catalog.roots[r["key"]].path
                if r["key"] == "work":
                    work_ready = True
                place = Location(path, r["name"], "root", r["key"])
                self.register(place)
                # Independent watches count links within a single root. Do not
                # combine them with the de-duplicated multi-root scan.
                self.record(place, r["amount"])
            if work_ready:
                for row in catalog.db.execute("""
                    SELECT d.name AS day,t.name,t.amount,t.fid,t.rowid AS node
                    FROM nodes r JOIN nodes d ON d.parent=r.rowid AND d.folder=1
                    JOIN nodes t ON t.parent=d.rowid AND t.folder=1
                    WHERE r.parent=0 AND r.root='work' ORDER BY t.amount DESC LIMIT 200
                """):
                    if not row["name"].isprintable() or not row["day"].isprintable():
                        continue
                    path = catalog.roots["work"].path / row["day"] / row["name"]
                    task = digest("task", row["day"], row["name"], row["fid"])
                    place = Location(path, row["name"], "task", task)
                    self.task_nodes[task] = catalog.token(row["node"])
                    self.record(place, row["amount"])
                    if len(self.task_nodes) <= 12:
                        self.register(place)
        self.observations = {k: v for k, v in self.observations.items() if k in self.targets}

    def volume(self, index):
        self.forget_kind("volume")
        if index.errors:
            return
        with self.db:
            for key, item in index.totals.items():
                self.record(Location(index.root, index.label(key), "volume", key), item["amount"])

    def watch_paths(self):
        if not self.enabled:
            return {}
        result = {}
        seen = set()
        for directory, name in (("Downloads", "下载"), ("Desktop", "桌面"), ("Movies", "影片")):
            path = self.home / directory
            try:
                with open_directory(path) as fd:
                    if os.fstat(fd).st_dev == self.device:
                        self.register(Location(path, name, "personal", directory))
            except (OSError, Unavailable):
                pass
        # Prime popular roots first. Do not enqueue a full dependency scan for
        # every known project on machines with hundreds of projects.
        order = {"personal": 0, "root": 1, "task": 2, "build": 3, "app": 4}
        for k, p in sorted(self.targets.items(), key=lambda pair: order.get(pair[1].kind, 5)):
            if p.path not in seen and p.path.is_relative_to(self.home) and p.path != self.home:
                seen.add(p.path)
                result[k] = str(p.path)
                if len(result) >= 64:
                    break
        self.observations = {k: v for k, v in self.observations.items() if k in result}
        self.live = {k: v for k, v in self.live.items() if k in result}
        return result

    def personal_folder(self, key):
        for place in self.targets.values():
            if place.kind == "personal" and place.key == key:
                with open_directory(place.path) as fd:
                    if os.fstat(fd).st_dev == self.device:
                        return place.path
        raise Unavailable("位置已经变化，请重新核对")

    def refresh(self, keys, *, seconds=2):
        """Recount only dirty locations. No model, report invalidation or cleanup."""
        if not self.enabled:
            return
        deadline = time.monotonic() + seconds
        for key in keys:
            p = self.targets.get(key)
            if not p:
                continue
            if time.monotonic() >= deadline:
                break
            data = measure(p.path, timeout=min(.65, deadline - time.monotonic()), device=self.device)
            if data is None:
                self.observations.pop(key, None)
                self.live.pop(key, None)
                continue
            now = time.time()
            amount = data[0]
            old = self.observations.get(key)
            if old is None:
                self.observations[key] = amount, now
                continue
            base, since = old
            delta = amount - base
            if now - since >= 86400:
                self.observations[key] = amount, now
            if delta:
                self.live[key] = dict(name=p.name, kind=p.kind, key=p.key, amount=amount,
                                      delta=delta, since=since, when=now, live=True, spike=delta >= SPIKE)
            else:
                self.live.pop(key, None)

    def summary(self):
        changes = [v for v in (self.rows | self.live).values() if v["delta"]]
        changes.sort(key=lambda r: (-r["delta"], -r["when"]))
        return dict(rows=changes[:40], baselines=len(self.rows), enabled=self.enabled,
                    complete=self.complete, watched=len(self.observations) if self.enabled else 0)
