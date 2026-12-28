"""Opt-in agent task manifests. Only files inside newly created workspaces qualify."""

import json
import os
from pathlib import Path
import re
import secrets
import sys
import time

if __package__:
    from .disk_policy import BLOCK_FLAGS, PACKAGES, sensitive_name
    from .storage import Unavailable, identity, open_directory, validate_file, version
    from .targets import FileInventory, Inspection, Target, verify_files
else:
    from disk_policy import BLOCK_FLAGS, PACKAGES, sensitive_name
    from storage import Unavailable, identity, open_directory, validate_file, version
    from targets import FileInventory, Inspection, Target, verify_files


def command():
    return dict(command=sys.executable,
                args=([] if getattr(sys, "frozen", False) else [str(Path(__file__).with_name("preview.py").resolve())])
                + ["--mcp"])


def require(ok):
    if not ok:
        raise Unavailable("登记无效或位置发生变化，请核对任务与工作目录")


def valid_id(value):
    require(type(value) is str and re.fullmatch("[0-9a-f]{32}", value))


def parts_of(relative):
    require(type(relative) is str and relative.isprintable() and len(relative) <= 512)
    parts = relative.split("/")
    require(2 <= len(parts) <= 20 and parts[0] in ("work", "outputs"))
    require(all(p and not p.startswith(".") and p.casefold() not in ("outputs", "output")
                and len(os.fsencode(p)) <= 255 for p in parts[1:]))
    if parts[0] == "work":
        require(not any(sensitive_name(p) or p.casefold().endswith(PACKAGES) for p in parts[1:]))
    return parts


class Workspaces:
    def __init__(self, home, db):
        self.path = home / "Library/Application Support/AgentDisk/Workspaces"
        self.db = db
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, title TEXT, created REAL, done REAL, anchor TEXT);
            CREATE TABLE IF NOT EXISTS artifacts(
                job TEXT REFERENCES jobs(id) ON DELETE CASCADE, relative TEXT, stamp TEXT,
                amount INTEGER, removed INTEGER DEFAULT 0, PRIMARY KEY(job,relative));
        """)

    def begin(self, title):
        require(type(title) is str and title.isprintable() and 0 < len(title.strip()) <= 80)
        require(self.db.execute("SELECT count(*) FROM jobs WHERE done IS NULL").fetchone()[0] < 100)
        key = secrets.token_hex(16)
        with open_directory(self.path.parent) as parent:
            try:
                os.mkdir(self.path.name, 0o700, dir_fd=parent)
            except FileExistsError:
                pass
        with open_directory(self.path) as fd:
            info = os.fstat(fd)
            require(info.st_uid == os.getuid() and not info.st_mode & 0o077)
            os.mkdir(key, 0o700, dir_fd=fd)
        folder = self.path / key
        with open_directory(folder) as fd:
            anchor = identity(os.fstat(fd))
            for name in ("work", "outputs"):
                os.mkdir(name, 0o700, dir_fd=fd)
        with self.db:
            self.db.execute("INSERT INTO jobs VALUES(?,?,?,NULL,?)", (key, title.strip(), time.time(), anchor))
        return dict(task=key, work=str(folder / "work"), outputs=str(folder / "outputs"))

    def job(self, key):
        valid_id(key)
        row = self.db.execute("SELECT * FROM jobs WHERE id=?", (key,)).fetchone()
        require(row)
        return row

    def inventory(self, job, relative):
        parts = parts_of(relative)
        path = self.path / job["id"]
        parents = [job["anchor"]]
        for step in parts[:-1]:
            path /= step
            with open_directory(path) as fd:
                current = os.fstat(fd)
                require(current.st_uid == os.getuid() and current.st_dev == os.stat(self.path.parent).st_dev)
                parents.append(identity(current))
        with open_directory(path, expected=tuple(parents)) as fd:
            item = os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)
            require(not getattr(item, "st_flags", 0) & BLOCK_FLAGS)
            mark = version(item)
            validate_file(item, mark)
        return path / parts[-1], FileInventory(tuple(parents), mark, item.st_blocks * 512)

    def register(self, task, paths):
        row = self.job(task)
        require(not row["done"] and type(paths) is list and 1 <= len(paths) <= 50)
        require(all(type(x) is str for x in paths) and len(set(paths)) == len(paths))
        updates = []
        for relative in paths:
            _, inv = self.inventory(row, relative)
            updates.append((task, relative, json.dumps([inv.parents, inv.stamp]), inv.amount))
        with self.db:
            # Serialize against a concurrent finish and cap the whole task.
            self.db.execute("UPDATE jobs SET done=done WHERE id=?", (task,))
            require(not self.job(task)["done"])
            self.db.executemany("INSERT OR REPLACE INTO artifacts(job,relative,stamp,amount) VALUES(?,?,?,?)", updates)
            require(self.db.execute("SELECT count(*) FROM artifacts WHERE job=?", (task,)).fetchone()[0] <= 100)
            rows = self.db.execute("SELECT stamp FROM artifacts WHERE job=?", (task,)).fetchall()
            require(len({json.loads(r[0])[1][0] for r in rows}) == len(rows))
        return dict(registered=len(updates))

    def finish(self, task):
        valid_id(task)
        with self.db:
            require(self.db.execute("UPDATE jobs SET done=? WHERE id=? AND done IS NULL", (time.time(), task)).rowcount)
        return dict(status="ready_for_local_review", deleted=0)

    def list(self):
        rows = self.db.execute("""
            SELECT j.id, j.title AS name, j.created, j.done, count(a.relative) AS files,
                    sum(CASE WHEN a.relative LIKE 'work/%' THEN a.amount ELSE 0 END) AS amount,
                    sum(CASE WHEN a.relative LIKE 'outputs/%' THEN a.amount ELSE 0 END) AS kept
            FROM jobs j LEFT JOIN artifacts a ON a.job=j.id AND a.removed=0
            GROUP BY j.id ORDER BY j.created DESC LIMIT 100""")
        return [dict(row) for row in rows]

    def folder(self, key):
        job = self.job(key)
        folder = self.path / key
        with open_directory(folder, expected=(job["anchor"],)):
            return folder

    def inspect(self, key):
        job = self.job(key)
        require(job["done"])
        self.folder(key)
        outputs = []

        def check():
            self.folder(key)
            require(outputs)
            verify_files(outputs)

        review = Inspection(job["title"], "manifest", check)
        seen = set()
        files = self.db.execute("SELECT * FROM artifacts WHERE job=? AND removed=0 ORDER BY amount DESC", (key,))
        for row in files:
            relative = row["relative"]
            try:
                parts = parts_of(relative)
                path, inv = self.inventory(job, relative)
                require(json.dumps([inv.parents, inv.stamp]) == row["stamp"] and row["amount"] == inv.amount)
                require(inv.stamp[0] not in seen)
                seen.add(inv.stamp[0])
            except (OSError, Unavailable):
                review.protect(relative, "登记后有变化、不可读或已移走", revealable=False)
                continue
            item = Target(len(review.targets)+1, relative, path, inv,
                          "Agent 登记为临时文件，仍需核对用途。", "registered")
            if parts[0] == "outputs":
                review.protect(path, "登记的交付物，始终保留", amount=inv.amount)
                if inv.stamp[1] > 0:
                    outputs.append(item)
            elif inv.modified > time.time() - 300:
                review.protect(path, "最近仍有写入，稍后再核对")
            elif inv.amount:
                review.targets.append(item)
        if not outputs:
            review.blocked = "缺少可验证的交付物，全部保留"
            review.targets.clear()
        return review

    def removed(self, path):
        key, *parts = path.relative_to(self.path).parts
        with self.db:
            self.db.execute("UPDATE artifacts SET removed=1 WHERE job=? AND relative=?", (key, "/".join(parts)))
