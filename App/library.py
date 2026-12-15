"""Application service. A single worker owns all SQLite connections and scan state."""

import os
import secrets
import time
from dataclasses import replace
from pathlib import Path

if __package__:
    from . import tasks
    from .applications import Applications, present
    from .catalog import Catalog, PAGE
    from .cleanup import execute
    from .journal import Journal
    from .storage import Cancelled, LABELS, RETENTION_DAYS, Unavailable, roots, volume
    from .targets import execute_targets
else:
    import tasks
    from applications import Applications, present
    from catalog import Catalog, PAGE
    from cleanup import execute
    from journal import Journal
    from storage import Cancelled, LABELS, RETENTION_DAYS, Unavailable, roots, volume
    from targets import execute_targets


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
    def __init__(self, home=None, *, confirm=None, reveal=None, mover=execute, target_mover=execute_targets):
        self.home = Path.home() if home is None else home
        override = os.environ.get("CODEX_HOME") if home is None else None
        self.codex_home = Path(override) if override else None
        self.confirm = confirm
        self.reveal = reveal
        self.mover = mover
        self.target_mover = target_mover
        self.applications = Applications(self.home, system=home is None)
        self.catalog = self.extra = self.plan = self.inspection = None
        self.journal = Journal(self.home)
        self.saved, self.aliases = self.journal.preferences()

    def close(self):
        if self.catalog is not None:
            self.catalog.close()
        self.journal.db.close()

    def scan(self, cancel, progress, extra):
        self.plan = self.inspection = None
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
        standard = self.choices(30, "all")
        return dict(count=len(standard), amount=sum(c.amount for c in standard),
                    tasks=tasks.summary(self.catalog, 7)["amount"])

    def choices(self, days, source):
        require(days in RETENTION_DAYS and source in ("all", "codex", "claude"))
        cutoff = self.catalog.started - days * 86400
        return [item for item in self.active.values() if item.modified <= cutoff
                and (source == "all" or self.catalog.roots[item.root].source == source)]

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
            self.plan = self.inspection = None
            return self.eligible()
        if op == "reveal":
            fields(args, id=str)
            path = c.reveal(args["id"])
            require(self.reveal)
            self.reveal(path)
            return True
        if op == "candidates":
            args.setdefault("days", 30)
            args.setdefault("source", "all")
            fields(args, offset=int, days=int, source=str)
            choices = sorted(self.choices(args["days"], args["source"]), key=lambda x: -x.amount)
            shorter = self.choices(1, args["source"]) if not choices and args["days"] > 1 else []
            start = args["offset"]
            return dict(rows=[self.candidate(x) for x in choices[start:start + PAGE]],
                        shorterCount=len(shorter), shorterAmount=sum(x.amount for x in shorter),
                        count=len(choices), amount=sum(x.amount for x in choices), more=len(choices) > start + PAGE)
        if op == "adviceSummary":
            fields(args)
            # Only fixed labels and aggregate values leave the library. No
            # project names, timestamps, aliases, paths, IDs or custom roots.
            def mib(amount):
                return round(amount / 1048576, 1)
            data = {}
            for source in ("codex", "claude"):
                rows = self.choices(30, source)
                data[LABELS[source]] = {
                    "占用 MiB": mib(c.sizes[source]),
                    "30 天缓存与日志 MiB": mib(sum(x.amount for x in rows)),
                    "7 天缓存与日志 MiB": mib(sum(x.amount for x in self.choices(7, source))),
                    "30 天候选文件数": len(rows),
                }
            old = tasks.summary(c, 7)
            data["Codex"]["待人工核对的旧任务数"] = old["count"]
            data["Codex"]["旧任务工作区 MiB"] = mib(old["amount"])
            return data
        if op == "tasks":
            fields(args, days=int, offset=int)
            return tasks.summary(c, **args)
        if op == "applications":
            fields(args)
            self.inspection = self.plan = None
            return self.applications.list()
        if op == "revealApp":
            fields(args, id=str)
            require(self.reveal)
            self.reveal(self.applications.lookup(args["id"]).path)
            return True
        if op in ("inspectTask", "inspectApp"):
            self.inspection = self.plan = None
            if op == "inspectTask":
                fields(args, id=str, days=int)
                self.inspection = tasks.inspect_task(c, args["id"], args["days"])
            else:
                fields(args, id=str)
                self.inspection = self.applications.inspect(args["id"])
            return self.inspection.public()
        if op == "revealInspected":
            fields(args, inspection=str, protected=bool, index=int)
            review = self.inspection
            require(self.reveal and review and review.token == args["inspection"])
            entries = review.protected if args["protected"] else review.targets
            require(args["index"] < len(entries))
            entry = entries[args["index"]]
            path = Path(entry["path"]) if args["protected"] else entry.path
            require(present(path))
            self.reveal(path)
            return True
        if op == "previewTargets":
            self.plan = None
            fields(args, inspection=str, ids=list)
            require(self.inspection)
            selected = self.inspection.select(args["inspection"], args["ids"])
            token = secrets.token_hex(16)
            self.plan = (token, time.monotonic() + 120, selected, self.inspection)
            return dict(token=token, rows=[item.public() for item in selected])
        if op == "preview":
            self.plan = None
            args.setdefault("days", 30)
            args.setdefault("source", "all")
            fields(args, ids=list, days=int, source=str)
            ids = args["ids"]
            require(0 < len(ids) <= PAGE and all(type(x) is str for x in ids) and len(set(ids)) == len(ids))
            numbers = [c.decode(x) for x in ids]
            available = {x.node: x for x in self.choices(args["days"], args["source"])}
            require(all(n in available for n in numbers))
            selected = [replace(available[n], days=args["days"]) for n in numbers]
            token = secrets.token_hex(16)
            self.plan = (token, time.monotonic() + 120, selected, None)
            return dict(token=token, rows=[self.candidate(x) for x in selected])
        if op in ("decline", "confirm"):
            fields(args, token=str)
            plan = self.plan
            if op == "decline":
                # An old component can unmount after a newer inspection starts.
                if plan and args["token"] == plan[0]:
                    self.plan = None
                return False
            require(plan and args["token"] == plan[0])
            self.plan = None
            require(time.monotonic() < plan[1])
            require(self.confirm)
            selected, inspection = plan[2:]
            rows = [x.public() if inspection else self.candidate(x) for x in selected]
            if not self.confirm(rows, plan[1]):
                return False
            require(time.monotonic() < plan[1] and c is self.catalog)
            if inspection:
                require(inspection is self.inspection)
                operation = self.journal.begin_paths(
                    ((x.node, x.path, x.inventory.amount) for x in selected), free_space(), inspection.kind)
            else:
                require(all(self.active.get(x.node) == replace(x, days=30) for x in selected))
                operation = self.journal.begin(c, selected, free_space())
            try:
                def record(*result):
                    self.journal.record(operation, *result)
                if inspection:
                    self.target_mover(inspection, selected, record)
                else:
                    self.mover(c, selected, record)
                self.journal.end(operation, free_space())
            finally:
                c.close()
                self.catalog = None
                self.active = {}
                self.inspection = None
            return True
        raise Unavailable("不支持的操作")
