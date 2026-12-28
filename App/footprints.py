"""Read-only app footprints. An absent bundle never grants permission to move its files."""

from collections import Counter
import os
import secrets
import stat
import time

if __package__:
    from .applications import BUNDLE_ID, CODEX_ID, LOCATIONS, PROTECTED, codex_locations, library_locations
    from .changes import Location
    from .measure import measure
    from .storage import Unavailable, digest, offline, open_directory, version
else:
    from applications import BUNDLE_ID, CODEX_ID, LOCATIONS, PROTECTED, codex_locations, library_locations
    from changes import Location
    from measure import measure
    from storage import Unavailable, digest, offline, open_directory, version


def fingerprint(identifier):
    return digest("seen-app", identifier.casefold())


def stamp(path, single):
    with open_directory(path.parent) as fd:
        info = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
        expected = stat.S_ISREG if single else stat.S_ISDIR
        if (not expected(info.st_mode) or offline(info) or info.st_uid != os.getuid()
                or single and info.st_nlink != 1 or os.fstat(fd).st_dev != info.st_dev):
            raise Unavailable("位置不可核对")
        return info


def size_of(path, deadline, single=False):
    if time.monotonic() >= deadline:
        return None
    try:
        info = stamp(path, single)
        if single:
            return info.st_blocks * 512
        sample = measure(path, timeout=min(.45, deadline - time.monotonic()), device=info.st_dev)
        return sample[0] if sample else None
    except FileNotFoundError:
        return 0
    except (OSError, Unavailable):
        return None


class Footprints:
    def __init__(self, applications, changes):
        self.apps, self.changes = applications, changes
        self.db = changes.db
        self.db.execute("CREATE TABLE IF NOT EXISTS seen_apps(id TEXT PRIMARY KEY, seen REAL)")
        self.hints = {}
        self.previous = {}
        self.cursor = ""
        self.offset = 0
        self.tracked = []
        self.bodies = {}
        self.body_snapshot = None

    def restore_sizes(self, rows, snapshot, refresh):
        """Only reuse a measured bundle with the same identity during this scan."""
        if refresh or snapshot != self.body_snapshot:
            self.bodies.clear()
        self.body_snapshot = snapshot
        self.bodies = {app: self.bodies[app] for app in self.apps.installed.values() if app in self.bodies}
        for row in rows:
            app = self.apps.installed.get(row["id"])
            if app in self.bodies:
                row["body"] = self.bodies[app]

    def bundle_size(self, token, app):
        if app in self.bodies:
            return self.bodies[app]
        result = measure(app.path, timeout=.6)
        self.apps.lookup(token)
        if result is not None:
            self.bodies[app] = result[0]
            return result[0]
        return None

    def bundle_sizes(self, tokens, seconds=.2):
        """Read app packages only. Yield between packages to keep the worker responsive."""
        deadline = time.monotonic() + seconds
        rows = []
        for token in tokens:
            if rows and time.monotonic() >= deadline:
                break
            try:
                body = self.bundle_size(token, self.apps.lookup(token))
            except (OSError, Unavailable):
                body = None
            rows.append(dict(id=token, body=body))
        return rows

    def note(self):
        """Persist only a hash and last observation time. Never store a path to reopen."""
        self.hints.clear()
        self.cursor = ""
        now = time.time()
        counts = Counter(fingerprint(a.identifier) for a in self.apps.installed.values())
        with self.db:
            self.db.execute("DELETE FROM seen_apps WHERE seen < ?", (now - 90 * 86400,))
            self.db.executemany("INSERT OR REPLACE INTO seen_apps VALUES(?,?)",
                                [(k, now) for k, n in counts.items() if n == 1])
            self.db.executemany("DELETE FROM seen_apps WHERE id=?", [(k,) for k, n in counts.items() if n > 1])
        self.previous = {k: t for k, t in self.db.execute("SELECT * FROM seen_apps") if k not in counts}
        if self.apps.retry_token:
            self.previous.pop(fingerprint(CODEX_ID), None)

    def leftovers(self, deadline):
        self.hints.clear()
        rows = []
        if not self.previous:
            return rows, False
        checked = 0
        for folder, suffix, label, _ in LOCATIONS:
            parent = self.apps.home / "Library" / folder
            single = suffix in (".plist", ".binarycookies")
            try:
                with open_directory(parent) as fd, os.scandir(fd) as stream:
                    for entry in stream:
                        checked += 1
                        if checked > 20000 or len(rows) >= 100 or time.monotonic() >= deadline:
                            return rows, True
                        if not entry.name.endswith(suffix):
                            continue
                        key = entry.name.removesuffix(suffix)
                        if (not BUNDLE_ID.fullmatch(key) or len(key) > 200
                                or (key.casefold() + ".").startswith(PROTECTED)):
                            continue
                        last = self.previous.get(fingerprint(key))
                        if not last:
                            continue
                        path = parent / entry.name
                        try:
                            old = version(stamp(path, single))
                        except (OSError, Unavailable):
                            continue
                        token = secrets.token_hex(16)
                        self.hints[token] = path, old, single
                        rows.append(dict(id=token, identifier=key, label=label, last=last,
                                         amount=size_of(path, deadline, single)))
            except (OSError, Unavailable):
                continue
        return rows, False

    def reveal(self, key):
        if key not in self.hints:
            raise Unavailable("请重新统计关联数据")
        path, old, single = self.hints[key]
        if version(stamp(path, single)) != old:
            raise Unavailable("目录已变化，请重新统计")
        return path

    def collect(self, seconds=1.5, *, cursor="", batch=24):
        """Yield between batches so the UI can stop or request a different page."""
        deadline = time.monotonic() + seconds
        if cursor and self.cursor != cursor:
            raise Unavailable("应用列表已变化，请重新统计")
        if not cursor:
            self.offset = 0
            self.tracked = []
            self.changes.forget_kind("app")
            self.leftover_rows, self.limited = self.leftovers(min(deadline, time.monotonic() + .6))
        self.cursor = ""
        apps = list(self.apps.installed.items())
        duplicates = Counter(a.identifier.casefold() for _, a in apps)
        rows = []
        start = self.offset
        while self.offset < len(apps) and self.offset - start < batch:
            if time.monotonic() >= deadline:
                break
            token, app = apps[self.offset]
            self.offset += 1
            try:
                self.apps.lookup(token)
                row = self.measure_app(token, app, duplicates[app.identifier.casefold()] == 1)
            except (OSError, Unavailable):
                self.limited = True
                continue
            rows.append(row)
        if self.offset < len(apps):
            if self.offset == start:
                self.limited = True
            else:
                self.cursor = secrets.token_hex(16)
        if not self.cursor:
            for _, place in sorted(self.tracked, key=lambda e: -e[0])[:24]:
                self.changes.register(place)
        return dict(rows=rows, leftovers=sorted(self.leftover_rows, key=lambda r: -(r["amount"] or 0)),
                    limited=self.limited, cursor=self.cursor, scanned=self.offset, total=len(apps))

    def measure_app(self, token, app, unique):
        body = self.bundle_size(token, app)
        key = app.identifier
        if unique and key == CODEX_ID:
            unique = self.apps.verify_codex(app.path)
        locations = codex_locations(self.apps.home) if key == CODEX_ID else library_locations(self.apps.home, key)
        related = 0
        parts, tracked = [], []
        complete = unique
        deadline = time.monotonic() + .65
        for path, label, _, _, single in (locations if unique else ()):
            amount = size_of(path, deadline, single)
            if amount is None:
                complete = False
                continue
            if amount:
                related += amount
                parts.append(dict(label=label, amount=amount))
                if not single:
                    tracked.append((amount, Location(path, app.name + " · " + label, "app", key)))
        self.apps.lookup(token)
        self.tracked.extend(tracked)
        if complete:
            with self.db:
                self.changes.record(Location(app.path, app.name + " · 关联数据", "app", key), related)
        return dict(id=token, body=body, related=related if unique else None,
                    complete=body is not None and complete, parts=sorted(parts, key=lambda r: -r["amount"]))
