"""Application service. A single worker owns all SQLite connections and scan state."""

import os
import secrets
import time
from pathlib import Path

if __package__:
    from .catalog import Catalog, PAGE
    from .cleanup import execute
    from .journal import Journal
    from .storage import Cancelled, LABELS, Unavailable, roots, volume
else:
    from catalog import Catalog, PAGE
    from cleanup import execute
    from journal import Journal
    from storage import Cancelled, LABELS, Unavailable, roots, volume


def require(valid):
    if not valid:
        raise Unavailable("请求无效或已过期，请重新选择")


def fields(args, **schema):
    require(set(args) == schema.keys())
    for key, kind in schema.items():
        value = args[key]
        require(type(value) is kind)
        if kind is str:
            require(len(value) <= 256)
        if kind is int:
            require(0 <= value <= 1_000_000)


def free_space():
    reading = volume()
    return reading["free"] if reading else None


class Library:
    def __init__(self, home=None, *, confirm=None, reveal=None, mover=execute):
        self.home = Path.home() if home is None else home
        override = os.environ.get("CODEX_HOME") if home is None else None
        self.codex_home = Path(override) if override else None
        self.confirm = confirm
        self.reveal = reveal
        self.mover = mover
        self.catalog = self.extra = self.plan = None
        self.journal = Journal(self.home)
        self.saved, self.aliases = self.journal.preferences()

    def close(self):
        if self.catalog is not None:
            self.catalog.close()
        self.journal.db.close()

    def scan(self, cancel, progress, extra):
        self.plan = None
        catalog = Catalog(self.home, roots(self.home, extra, self.codex_home), cancel, progress)
        try:
            catalog.scan()
            if cancel.is_set():
                raise Cancelled()
            report = self.journal.snapshot(catalog)
        except BaseException:
            catalog.close()
            raise
        if self.catalog:
            self.catalog.close()
        self.catalog = catalog
        self.extra = extra
        return dict(report=report, volume=volume(), eligible=self.eligible())

    def eligible(self):
        known = {g.uuid for g in self.catalog.groups.values() if g.source == "claude"}
        protected = {g.uuid for g in self.catalog.groups.values() if g.key in self.saved}
        self.active = {i: c for i, c in self.catalog.candidates.items()
                       if not c.owner or (c.owner in known and c.owner not in protected)}
        return dict(count=len(self.active), amount=sum(c.amount for c in self.active.values()))

    def candidate(self, item):
        c = self.catalog
        root = c.roots[item.root]
        return dict(id=c.token(item.node), name=item.kind, path=str(root.path.joinpath(*item.parts)),
                    amount=item.amount, source=root.source, modified=item.modified,
                    impact="下次使用时可能重新下载或编译。" if "缓存" in item.kind else "可能失去历史排障线索。")

    def request(self, op, args):
        if op == "boot":
            fields(args)
            return dict(volume=volume(), last=self.journal.latest())
        if op == "volume":
            fields(args)
            return volume()
        if op == "history":
            fields(args, offset=int)
            return self.journal.history(args["offset"])
        c = self.catalog
        if not c or args.get("snapshot") != c.snapshot:
            raise Unavailable("扫描结果已更新，请重新选择")
        args = {k: v for k, v in args.items() if k != "snapshot"}
        if op == "items":
            fields(args, parent=str, group=str, largest=bool, descending=bool, offset=int)
            require(sum(bool(args[k]) for k in ("parent", "group", "largest")) <= 1)
            return c.items(**args)
        if op == "sessions":
            args.setdefault("anchor", "")
            fields(args, scope=str, order=str, query=str, minimum=int, offset=int, anchor=str)
            require(args["scope"] in (*LABELS, "saved", "all", "search") and args["order"] in ("recent", "size"))
            require(args["minimum"] in (0, 1, 10, 100, 1024))
            args["minimum"] *= 1024 * 1024
            return c.sessions(self.saved, self.aliases, **args)
        if op == "edit":
            fields(args, id=str, saved=bool, alias=str)
            group = c.groups[c.decode(args["id"], "g")]
            alias = args["alias"].strip()
            require(group.uuid and len(alias) <= 64 and (not alias or alias.isprintable()))
            self.journal.update(group.key, args["saved"], alias)
            self.saved, self.aliases = self.journal.preferences()
            self.plan = None
            return self.eligible()
        if op == "reveal":
            fields(args, id=str)
            path = c.reveal(args["id"])
            require(self.reveal)
            self.reveal(path)
            return True
        if op == "candidates":
            fields(args, offset=int)
            choices = sorted(self.active.values(), key=lambda x: -x.amount)
            start = args["offset"]
            return dict(rows=[self.candidate(x) for x in choices[start:start + PAGE]],
                        more=len(choices) > start + PAGE)
        if op == "preview":
            self.plan = None
            fields(args, ids=list)
            ids = args["ids"]
            require(0 < len(ids) <= PAGE and all(type(x) is str for x in ids) and len(set(ids)) == len(ids))
            numbers = [c.decode(x) for x in ids]
            require(all(n in self.active for n in numbers))
            selected = [self.active[n] for n in numbers]
            token = secrets.token_hex(16)
            self.plan = (token, time.monotonic() + 120, selected)
            return dict(token=token, rows=[self.candidate(x) for x in selected])
        if op in ("decline", "confirm"):
            fields(args, token=str)
            plan, self.plan = self.plan, None
            require(plan and args["token"] == plan[0] and time.monotonic() < plan[1])
            if op == "decline":
                return False
            require(self.confirm)
            selected = plan[2]
            if not self.confirm([self.candidate(x) for x in selected], plan[1]):
                return False
            require(time.monotonic() < plan[1] and all(self.active.get(x.node) == x for x in selected))
            operation = self.journal.begin(c, selected, free_space())
            try:
                self.mover(c, selected, lambda *result: self.journal.record(operation, *result))
                self.journal.end(operation, free_space())
            finally:
                c.close()
                self.catalog = None
                self.active = {}
            return True
        raise Unavailable("不支持的操作")
