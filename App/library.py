"""Application service. One worker owns published scans and journal transactions."""

import os
import secrets
import time
from dataclasses import replace
from pathlib import Path

if __package__:
    from . import docker_usage, safe_cleanup, session_records, tasks, workspaces
    from .changes import Changes
    from .footprints import Footprints
    from .projects import Projects
    from .risk import RiskIndex
    from .applications import Applications, present
    from .catalog import Catalog, PAGE
    from .cleanup import execute
    from .disk_index import DiskIndex
    from .journal import Journal
    from .pictures import PICTURE_KINDS
    from .picture_review import PicturePage
    from .storage import Cancelled, LABELS, RETENTION_DAYS, Unavailable, roots, volume
    from .targets import execute_targets
else:
    import docker_usage
    import safe_cleanup
    import workspaces
    from changes import Changes
    from footprints import Footprints
    from projects import Projects
    import session_records
    import tasks
    from risk import RiskIndex
    from applications import Applications, present
    from catalog import Catalog, PAGE
    from cleanup import execute
    from disk_index import DiskIndex
    from journal import Journal
    from pictures import PICTURE_KINDS
    from picture_review import PicturePage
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
        # A disposable home supplied by the host is also the outer scan boundary.
        self.disk_root = Path("/") if home is None else self.home
        self.disk = self.disk_plan = None
        override = os.environ.get("CODEX_HOME") if home is None else None
        self.codex_home = Path(override) if override else None
        self.confirm = confirm
        self.reveal = reveal
        self.mover = mover
        self.target_mover = target_mover
        self.applications = Applications(self.home, system=home is None)
        self.catalog = self.extra = self.plan = self.inspection = None
        self.risk = self.quick = self.comparison = self.pictures = None
        self.hold_next_scan = set()
        self.task_reviews = {}
        self.journal = Journal(self.home)
        self.changes = Changes(self.journal.db, self.home)
        self.footprints = Footprints(self.applications, self.changes)
        self.projects = Projects(self.home, self.changes)
        self.jobs = workspaces.Workspaces(self.journal.directory, self.journal.db)
        self.auto_preview = self.journal.auto_preview()
        self.saved, self.aliases = self.journal.preferences()

    def close(self):
        self.drop_disk()
        if self.catalog is not None:
            self.catalog.close()
        self.journal.db.close()

    def drop_disk(self):
        self.projects.pending = None
        if self.disk is not None:
            self.disk.close()
        self.disk = self.disk_plan = None
        self.changes.forget_kind("volume")

    def build_disk(self, cancel, progress):
        # This job uses only immutable paths. Agent inventory and journal stay
        # available on their owning worker until the result is handed back.
        index = DiskIndex(self.disk_root, self.home, cancel, progress, codex_home=self.codex_home)
        try:
            return index.scan()
        except BaseException:
            index.close()
            raise

    def install_disk(self, index):
        if index.cancel.is_set():
            index.close()
            raise Cancelled()
        self.drop_disk()
        self.disk = index
        self.changes.volume(index)
        return dict(disk=index.summary(), volume=volume())

    def disk_request(self, op, args, progress):
        disk = self.disk
        require(disk and args.get("snapshot") == disk.snapshot)
        args = {k: v for k, v in args.items() if k != "snapshot"}
        if op == "releaseDisk":
            fields(args)
            self.drop_disk()
            return dict(volume=volume())
        if op == "diskGroups":
            fields(args, topic=str, offset=int)
            return disk.groups(**args)
        if op == "diskItems":
            args.setdefault("group", "")
            fields(args, folders=bool, parent=str, category=str, topic=str, group=str, descending=bool,
                   minimum=int, selectable=bool, offset=int)
            return disk.items(**args)
        if op == "revealDisk":
            fields(args, id=str)
            require(self.reveal)
            self.reveal(disk.reveal(args["id"]))
            return True
        if op == "previewDisk":
            self.disk_plan = None
            args.setdefault("group", "")
            args.setdefault("topic", "")
            fields(args, ids=list, group=str, topic=str)
            review = disk.inspect(**args)
            self.disk_plan = (review, time.monotonic() + 120)
            return dict(token=review.token)
        require(op == "confirmDisk" and self.disk_plan and self.confirm)
        fields(args, token=str)
        review, deadline = self.disk_plan
        self.disk_plan = None
        require(time.monotonic() < deadline and args["token"] == review.token)
        review.check()
        rows = [item.public() for item in review.targets]
        if not self.confirm(rows, deadline):
            return False
        require(self.disk is disk and time.monotonic() < deadline)
        review.check()
        operation = self.journal.begin_paths(
            ((t.node, t.path, t.inventory.amount) for t in review.targets), free_space(), "disk")
        moved, pending = [], []
        done = 0

        def record(item, status, reason, destination):
            nonlocal done
            pending.append((item, status, reason, destination))
            done += 1
            if len(pending) == PAGE or done == len(rows):
                self.journal.record_batch(operation, pending)
                pending.clear()
                if progress:
                    progress(done, len(rows))
            if status == "moved":
                moved.append(item.node)
        try:
            if progress:
                progress(0, len(rows))
            self.target_mover(review, review.targets, record)
            if pending:
                self.journal.record_batch(operation, pending)
            self.journal.end(operation, free_space())
            if moved:
                # The report is adjusted in memory. Only a fresh complete scan
                # can establish the new allocation, including the Trash.
                self.projects.pending = None
                self.changes.forget_kind("volume")
            return dict(outcome=self.journal.outcome(operation), disk=disk.update(moved), volume=volume())
        except BaseException:
            self.drop_disk()
            raise

    def reset_reviews(self):
        self.plan = self.inspection = self.comparison = self.pictures = None
        self.task_reviews.clear()

    def scan(self, cancel, progress, extra):
        self.reset_reviews()
        catalog = Catalog(self.home, roots(self.home, extra, self.codex_home), cancel, progress)
        try:
            catalog.scan()
            if cancel.is_set():
                raise Cancelled()
            report = self.journal.snapshot(catalog)
            self.changes.quick(catalog)
        except BaseException:
            catalog.close()
            raise
        startup = self.quick if self.catalog is None else None
        if self.catalog:
            self.catalog.close()
        # An automatic rescan must not advertise an occupied, changed or
        # unverified file as immediately actionable again. A subsequent
        # fresh scan starts with a new inventory and rechecks it normally.
        if self.hold_next_scan:
            catalog.candidates = {n: x for n, x in catalog.candidates.items()
                                  if (x.root, x.parts) not in self.hold_next_scan}
            self.hold_next_scan.clear()
        self.catalog = catalog
        self.projects.pending = None
        self.projects.index.clear()
        self.extra = extra
        return dict(report=report, volume=volume(), eligible=self.eligible(startup))

    def eligible(self, startup=None):
        self.risk = RiskIndex(self.catalog, self.saved)
        self.active = self.risk.active
        self.quick = safe_cleanup.CachePlan(self.catalog.roots, self.active.values())
        self.quick.inherit_startup(startup)
        return dict(**self.risk.public(), quick=self.quick.summary,
                    insights=self.catalog.insights.summary(self.catalog, self.risk, self.saved))

    def invalidate(self):
        self.drop_disk()
        if self.catalog:
            self.catalog.close()
        self.catalog = self.risk = self.quick = None
        self.active = {}
        self.projects.index.clear()
        self.changes.forget_kind("root", "task", "project", "build", "app")
        self.changes.task_nodes.clear()
        self.reset_reviews()

    def discover_projects(self, folder=None, *, cursor=None):
        require(self.catalog)
        excluded = [r.path for r in self.catalog.roots.values()]
        hints = self.disk.project_hints() if self.disk else ()
        result = self.projects.collect(self.saved, excluded, hints=hints, chosen=folder, cursor=cursor)
        if "rows" in result and self.inspection and self.inspection.kind == "project":
            self.reset_reviews()
        return result

    def register_project(self, folder):
        require(folder is not None)
        return self.discover_projects(folder)

    def clean_safe(self, token, progress):
        """Called only by the trusted native action. No paths, IDs or levels from the page."""
        plan = self.quick
        require(plan and type(token) is str)
        selected = plan.take(token)
        self.quick = None
        self.reset_reviews()
        try:
            entries = ((x.node, plan.roots[x.root].path.joinpath(*x.parts), x.amount) for x in selected)
            op = self.journal.begin_paths(entries, free_space(), "safe")
            done = 0
            next_update = time.monotonic() + .2

            def record(item, status, reason, destination):
                nonlocal next_update
                results.append((item, status, reason, destination))
                if status != "moved":
                    self.hold_next_scan.add((item.root, item.parts))
                if time.monotonic() >= next_update and done + len(results) < len(selected):
                    progress(done + len(results), len(selected))
                    next_update = time.monotonic() + .2

            for batch in safe_cleanup.batches(plan, selected):
                results = []
                self.mover(plan, batch, record)
                self.journal.record_batch(op, results)
                done += len(batch)
                progress(done, len(selected))
            self.journal.end(op, free_space())
            return self.journal.outcome(op)
        finally:
            self.invalidate()

    def choices(self, days, source):
        require(days in RETENTION_DAYS and source in ("all", *LABELS))
        cutoff = self.catalog.started - days * 86400
        return [item for item in self.active.values() if item.modified <= cutoff
                and (source == "all" or self.catalog.roots[item.root].source == source)]

    def candidate(self, item):
        c = self.catalog
        root = c.roots[item.root]
        return dict(id=c.token(item.node), name=item.kind, path=str(root.path.joinpath(*item.parts)),
                    amount=item.amount, source=root.source, modified=item.modified,
                    risk=item.risk, rebuildable=item.rebuildable,
                    impact="可重新生成，下次使用可能需要下载。" if item.rebuildable else "不再需要排查问题时可删除。")

    def compare_media(self, snapshot, cancel, progress, authorize, *, scope):
        """Only the native bridge can authorize reading media. Accept no paths or file IDs."""
        c = self.catalog
        require(c and c.snapshot == snapshot)
        require(scope in ("pairs", "all"))
        summary = c.media.summary(self.risk if scope == "pairs" else None)
        require(summary["count"] and not cancel.is_set())
        if not authorize(summary) or cancel.is_set():
            raise Cancelled()
        self.reset_reviews()
        result = c.media.compare(c, self.risk, cancel, progress, focused=scope == "pairs")
        if cancel.is_set():
            raise Cancelled()
        self.comparison = result
        self.inspection = result.inspection
        return result.page()

    def request(self, op, args, *, picture_progress=None, disk_progress=None):
        if op in ("diskItems", "diskGroups", "previewDisk", "confirmDisk", "revealDisk", "releaseDisk"):
            return self.disk_request(op, args, disk_progress)
        if op == "boot":
            fields(args)
            if self.quick is None and not self.hold_next_scan:
                locations = {r.key: r for r in roots(self.home, codex_home=self.codex_home)}
                self.quick = safe_cleanup.discover(self.home, locations)
            return dict(volume=volume(), last=self.journal.latest(), quick=self.quick.summary if self.quick else None)
        if op == "volume":
            fields(args)
            return volume()
        if op == "changes":
            fields(args)
            return self.changes.summary()
        if op == "setMonitoring":
            fields(args, enabled=bool)
            self.changes.enable(args["enabled"])
            return self.changes.summary()
        if op == "history":
            fields(args, offset=int)
            return self.journal.history(args["offset"])
        if op == "receipts":
            fields(args, op=int, offset=int)
            return self.journal.receipts(args["op"], args["offset"])
        c = self.catalog
        if not c or args.get("snapshot") != c.snapshot:
            raise Unavailable("扫描结果已更新，请重新选择")
        args = {k: v for k, v in args.items() if k != "snapshot"}
        if op == "revealPersonal":
            fields(args, id=str)
            require(self.reveal and self.changes.enabled)
            self.reveal(self.changes.personal_folder(args["id"]))
            return True
        if op == "dockerUsage":
            fields(args)
            return docker_usage.usage(self.home)
        if op == "jobs":
            fields(args)
            return dict(rows=self.jobs.list(), server=workspaces.command())
        if op in ("inspectJob", "revealJob"):
            fields(args, id=str)
            if op == "revealJob":
                require(self.reveal)
                self.reveal(self.jobs.folder(args["id"]))
                return True
            self.reset_reviews()
            self.inspection = self.jobs.inspect(args["id"])
            return self.inspection.public()
        if op == "projects":
            fields(args, **({"cursor": str} if "cursor" in args else {}))
            return self.discover_projects(cursor=args.get("cursor"))
        if op == "forgetProjectLocation":
            fields(args, id=str)
            self.projects.forget(args["id"])
            return self.discover_projects()
        if op in ("revealProject", "pinProject", "inspectProject"):
            fields(args, id=str, **({"saved": bool} if op == "pinProject" else {}))
            key = args["id"]
            path = self.projects.lookup(key)
            if op == "revealProject":
                require(self.reveal)
                self.reveal(path)
                return True
            self.reset_reviews()
            if op == "pinProject":
                self.journal.update(key, args["saved"], "")
                self.saved, self.aliases = self.journal.preferences()
                return True
            self.inspection = self.projects.inspect(key, self.saved)
            return self.inspection.public()
        if op == "items":
            args.setdefault("category", "")
            fields(args, parent=str, group=str, largest=bool, descending=bool, offset=int, category=str)
            require(sum(bool(args[k]) for k in ("parent", "group", "largest", "category")) <= 1)
            if args["category"]:
                require(tuple(args["category"].split("/")) in c.insights.totals)
            return c.items(**args, classify=self.risk.level)
        if op == "sessions":
            args.setdefault("anchor", "")
            args.setdefault("subset", "")
            fields(args, scope=str, order=str, query=str, minimum=int, offset=int, anchor=str, subset=str)
            require(args["subset"] in ("", "inactive", "dormant", "archived"))
            require(args["scope"] in (*LABELS, "saved", "all", "search"))
            require(args["order"] in ("recent", "size", "created"))
            require(args["minimum"] in (0, 1, 10, 100, 1024))
            args["minimum"] *= 1024 * 1024
            return dict(**c.sessions(self.saved, self.aliases, **args), autoPreview=self.auto_preview)
        if op == "sessionExcerpt":
            fields(args, id=str)
            require(self.auto_preview)
            group = session_records.lookup(c, args["id"])
            require(group.files > group.subrecords)
            if group.number not in c.briefs:
                result = session_records.extract(c, group, lambda: None)
                session_records.cache(c, group.number, result)
            return c.session_preview(group, self.aliases)
        if op in ("clearSessionBriefs", "setSessionPreviews"):
            if op == "setSessionPreviews":
                fields(args, enabled=bool)
                self.journal.set_auto_preview(args["enabled"])
                self.auto_preview = args["enabled"]
                if self.auto_preview:
                    return True
            else:
                fields(args)
            c.briefs.clear()
            if self.inspection and self.inspection.kind == "session":
                self.reset_reviews()
            return True
        if op == "previewSession":
            self.reset_reviews()
            fields(args, id=str)
            group = session_records.lookup(c, args["id"])
            title = c.session_title(group, self.aliases)
            review = session_records.inspect_session(c, group, self.saved, PAGE, title)
            self.inspection = review
            return self.prepare([(review, review.targets)])
        if op == "edit":
            fields(args, id=str, saved=bool, alias=str)
            group = c.groups[c.decode(args["id"], "g")]
            alias = args["alias"].strip()
            require(group.uuid and len(alias) <= 64 and (not alias or alias.isprintable()))
            self.journal.update(group.key, args["saved"], alias)
            self.saved, self.aliases = self.journal.preferences()
            self.reset_reviews()
            return self.eligible()
        if op == "reveal":
            fields(args, id=str)
            path = c.reveal(args["id"])
            require(self.reveal)
            self.reveal(path)
            return True
        if op == "candidates":
            args.setdefault("days", 1)
            args.setdefault("source", "all")
            args.setdefault("level", "all")
            fields(args, offset=int, days=int, source=str, level=str)
            require(args["level"] in ("all", "safe", "caution"))
            choices = self.choices(args["days"], args["source"])
            if args["level"] != "all":
                choices = [x for x in choices if x.risk == args["level"]]
            choices.sort(key=lambda x: (not x.rebuildable, -x.amount))
            shorter = self.choices(1, args["source"]) if not choices and args["days"] > 1 else []
            start = args["offset"]
            return dict(rows=[self.candidate(x) for x in choices[start:start + PAGE]],
                        suggestedCount=sum(x.rebuildable for x in choices),
                        suggestedAmount=sum(x.amount for x in choices if x.rebuildable),
                        shorterCount=len(shorter), shorterAmount=sum(x.amount for x in shorter),
                        count=len(choices), amount=sum(x.amount for x in choices), more=len(choices) > start + PAGE)
        if op == "adviceSummary":
            fields(args)
            # Only fixed labels and aggregate values leave the library. No
            # project names, timestamps, aliases, paths, IDs or custom roots.
            def mib(amount):
                return round(amount / 1048576, 3)
            data = {}
            insights = c.insights.summary(c, self.risk, self.saved)
            sessions = insights["sessions"]
            pictures = insights["pictures"]
            for source in ("codex", "claude"):
                group = {"占用 MiB": mib(c.sizes[source])}
                rows = self.choices(1, source)
                for category, rebuildable in (("可重建缓存", True), ("历史日志", False)):
                    sizes = [x.amount for x in rows if x.rebuildable == rebuildable]
                    group[category + " MiB"] = mib(sum(sizes))
                    group[category + "数"] = len(sizes)
                group.update(c.insights.stats(source))
                group["待核对会话数"] = sessions[source]["inactiveCount"] + sessions[source]["archivedCount"]
                data[LABELS[source]] = group
            old = self.risk.task_page()
            data["Codex"].update({
                "待人工核对的旧任务数": old["reviewable"],
                "旧任务工作区 MiB": mib(old["amount"]),
                "受保护工作目录数": old["blocked"],
                "受保护工作区 MiB": mib(old["held"]),
                "近期任务数": old["recentCount"],
                "近期工作区 MiB": mib(old["recent"]),
                "未比对的同大小媒体数": insights["media"]["count"],
                "连续图片组数": pictures["frames"]["groups"],
                "连续图片 MiB": mib(pictures["frames"]["amount"]),
                "可供预览的生成图片数": pictures["generated"]["count"],
            })
            return data
        if op == "picturePage":
            fields(args, category=str, offset=int)
            require(args["category"] in PICTURE_KINDS)
            self.reset_reviews()
            self.pictures = PicturePage(c, **args)
            return self.pictures.public(self.risk, self.saved)
        if op == "releasePictures":
            fields(args, page=str)
            if self.pictures and args["page"] == self.pictures.token:
                self.pictures = None
                if self.inspection and self.inspection.kind in PICTURE_KINDS:
                    self.plan = self.inspection = None
            return True
        if op == "pictureThumbnail":
            fields(args, page=str, id=str, index=int, large=bool)
            require(self.pictures and self.pictures.token == args["page"])
            return self.pictures.preview(args["id"], args["index"], args["large"])
        if op == "previewPictures":
            self.plan = None
            fields(args, page=str, ids=list)
            require(self.pictures and self.pictures.token == args["page"])
            review = self.pictures.inspect(args["ids"], self.risk, self.saved)
            self.inspection = review
            return self.prepare([(review, review.targets)])
        if op in ("mediaPage", "mediaMembers"):
            fields(args, inspection=str, offset=int, **({"group": int} if op == "mediaMembers" else {}))
            require(self.comparison and self.inspection is self.comparison.inspection
                    and self.inspection.token == args["inspection"])
            if op == "mediaMembers":
                return self.comparison.members(args["group"], args["offset"])
            return self.comparison.page(args["offset"])
        if op == "releaseMedia":
            fields(args, inspection=str)
            if self.comparison and self.comparison.inspection.token == args["inspection"]:
                if self.inspection is self.comparison.inspection:
                    self.inspection = self.plan = None
                self.comparison = None
            return True
        if op == "timeline":
            args.setdefault("focus", "")
            fields(args, offset=int, focus=str)
            key = args["focus"]
            rows = self.risk.timeline
            if key:
                require(key in self.changes.task_nodes)
                rows = [r for r in rows if r["key"] == key]
            return dict(**tasks.timeline(c, rows, args["offset"]), location=self.changes.task_nodes.get(key))
        if op == "pinTask":
            fields(args, id=str, saved=bool)
            number = c.decode(args["id"])
            row = next((r for r in self.risk.timeline if r["number"] == number), None)
            require(row)
            c.reveal(args["id"])
            self.journal.update(row["key"], args["saved"], "")
            self.saved, self.aliases = self.journal.preferences()
            self.reset_reviews()
            return self.eligible()
        if op == "tasks":
            args.setdefault("days", tasks.AGES[0])
            if "delivered" in args:
                require(type(args["delivered"]) is bool)
            delivered = args.pop("delivered", None)
            args.setdefault("withoutFrames", False)
            args.setdefault("temporaryOnly", False)
            fields(args, days=int, offset=int, withoutFrames=bool, temporaryOnly=bool)
            limited = args.pop("withoutFrames")
            temporary = args.pop("temporaryOnly")
            require(not (limited or temporary) or delivered is True)
            if args["days"] == tasks.AGES[0]:
                return self.risk.task_page(args["offset"], delivered=delivered,
                                           without_frames=limited, temporary_only=temporary)
            require(delivered is None)
            return tasks.summary(c, **args)
        if op == "applications":
            args.setdefault("refresh", False)
            fields(args, refresh=bool)
            self.reset_reviews()
            rows = self.applications.list(self.journal.codex_leftovers())
            self.footprints.note()
            self.footprints.restore_sizes(rows, c.snapshot, args["refresh"])
            return rows
        if op == "appBundleSizes":
            fields(args, ids=list)
            ids = args["ids"]
            require(self.footprints.body_snapshot == c.snapshot and 1 <= len(ids) <= 8
                    and all(type(key) is str and key in self.applications.installed for key in ids)
                    and len(set(ids)) == len(ids))
            return self.footprints.bundle_sizes(ids)
        if op == "appSizes":
            args.setdefault("cursor", "")
            fields(args, cursor=str)
            return self.footprints.collect(cursor=args["cursor"])
        if op == "revealLeftover":
            fields(args, id=str)
            require(self.reveal)
            self.reveal(self.footprints.reveal(args["id"]))
            return True
        if op == "revealApp":
            fields(args, id=str)
            require(self.reveal)
            self.reveal(self.applications.lookup(args["id"]).path)
            return True
        if op == "inspectTask":
            args.setdefault("days", tasks.AGES[0])
            args.setdefault("temporaryOnly", False)
            fields(args, id=str, days=int, temporaryOnly=bool)
            if args["temporaryOnly"]:
                number = c.decode(args["id"])
                require(args["days"] == tasks.AGES[0] and any(
                    row["number"] == number and row["temporary"] for row in self.risk.timeline))
            self.plan = None
            require(args["id"] in self.task_reviews or len(self.task_reviews) < PAGE)
            self.inspection = tasks.inspect_task(c, args["id"], args["days"], temporary_only=args["temporaryOnly"])
            self.task_reviews[args["id"]] = self.inspection
            return self.inspection.public()
        if op == "releaseTasks":
            fields(args, inspections=list)
            tokens = args["inspections"]
            require(len(tokens) <= PAGE and all(type(t) is str for t in tokens))
            for key, review in list(self.task_reviews.items()):
                if review.token not in tokens:
                    continue
                del self.task_reviews[key]
                if review is self.inspection:
                    self.inspection = None
                if self.plan and any(group is review for group, _ in self.plan[2]):
                    self.plan = None
            return True
        if op == "inspectApp":
            fields(args, id=str)
            self.reset_reviews()
            sizes = {c.roots[r["key"]].path: r["amount"] for r in c.root_info
                     if r["id"] and not r["state"] and r["source"] == "codex"}
            external = c.roots.get("external")
            self.inspection = self.applications.inspect(args["id"], sizes=sizes,
                                                       external=external.path if external else None)
            return self.inspection.public()
        if op == "revealInspected":
            fields(args, inspection=str, protected=bool, index=int)
            review = self.inspection
            if not review or review.token != args["inspection"]:
                review = next((r for r in self.task_reviews.values() if r.token == args["inspection"]), None)
            require(self.reveal and review)
            entries = review.protected if args["protected"] else review.targets
            require(args["index"] < len(entries))
            entry = entries[args["index"]]
            path = Path(entry["path"]) if args["protected"] else entry.path
            require((not args["protected"] or entry.get("revealable", True)) and path.is_absolute() and present(path))
            self.reveal(path)
            return True
        if op == "previewTargets":
            self.plan = None
            fields(args, inspection=str, ids=list)
            require(self.inspection and self.inspection.kind not in ("session", *PICTURE_KINDS))
            selected = self.inspection.select(args["inspection"], args["ids"])
            return self.prepare([(self.inspection, selected)])
        if op == "preview":
            self.plan = None
            args.setdefault("days", 1)
            args.setdefault("source", "all")
            args.setdefault("work", [])
            fields(args, ids=list, days=int, source=str, work=list)
            ids, work = args["ids"], args["work"]
            require(0 < len(ids) + len(work) <= PAGE and all(type(x) is str for x in ids)
                    and len(set(ids)) == len(ids) and (not work or args["source"] in ("all", "codex")))
            numbers = [c.decode(x) for x in ids]
            available = {x.node: x for x in self.choices(args["days"], args["source"])}
            require(all(n in available for n in numbers))
            batches = []
            if ids:
                batches.append((None, [replace(available[n], days=args["days"]) for n in numbers]))
            reviews = {r.token: r for r in self.task_reviews.values()}
            for entry in work:
                require(type(entry) is dict)
                fields(entry, inspection=str, ids=list)
                review = reviews.pop(entry["inspection"], None)
                require(review and review.kind == "task")
                batches.append((review, review.select(entry["inspection"], entry["ids"])))
            return self.prepare(batches)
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
            batches = plan[2]
            rows = self.plan_rows(batches)
            if not self.confirm(rows, plan[1]):
                return False
            require(time.monotonic() < plan[1] and c is self.catalog)
            for review, items in batches:
                if review:
                    require(review is self.inspection or any(review is r for r in self.task_reviews.values()))
                else:
                    require(all(self.active.get(x.node) == replace(x, days=1) for x in items))
            kinds = {review.kind if review else "files" for review, _ in batches}
            kind = next(iter(kinds)) if len(kinds) == 1 else "cleanup"
            items = (x for _, group in batches for x in group)
            operation = self.journal.begin_paths(
                ((x.node, row["path"], row["amount"]) for x, row in zip(items, rows)), free_space(), kind)
            try:
                pending = []
                if kind == "frames" and picture_progress:
                    picture_progress(0, len(rows))

                def record(item, status, reason, destination):
                    if kind == "frames":
                        pending.append((item, status, reason, destination))
                        if len(pending) == PAGE:
                            self.journal.record_batch(operation, pending)
                            pending.clear()
                            if picture_progress:
                                picture_progress(-item.node, len(rows))
                        return
                    retain = (kind == "codexUninstall" and item.kind != "app" and status in ("failed", "skipped"))
                    self.journal.record(operation, item, status, reason, destination,
                                        fingerprint=item.inventory.stamp if retain else None)
                    if kind == "project" and status == "moved":
                        self.projects.retired(item.path)
                    if kind == "manifest" and status == "moved":
                        self.jobs.removed(item.path)
                for review, selected in batches:
                    if review:
                        self.target_mover(review, selected, record)
                    else:
                        self.mover(c, selected, record)
                if pending:
                    self.journal.record_batch(operation, pending)
                    if picture_progress:
                        picture_progress(len(rows), len(rows))
                self.journal.end(operation, free_space())
                return self.journal.outcome(operation)
            finally:
                self.invalidate()
        raise Unavailable("不支持的操作")

    def plan_rows(self, batches):
        return [x.public() if review else self.candidate(x) for review, items in batches for x in items]

    def prepare(self, batches):
        count = sum(len(items) for _, items in batches)
        # Only a complete server-built run can exceed the general selection cap.
        review, targets = batches[0] if len(batches) == 1 else (None, None)
        run = review and review.kind == "frames" and targets is review.targets
        require(count > 0 and (count <= PAGE or run))
        # File node IDs are positive. Give each reviewed directory a distinct
        # negative receipt key, including work/tmp from different tasks.
        keys = iter(range(-1, -count - 1, -1))
        groups = [(review, [replace(item, node=next(keys)) for item in items] if review else items)
                  for review, items in batches]
        token = secrets.token_hex(16)
        self.plan = (token, time.monotonic() + 120, groups)
        if review and review.kind in PICTURE_KINDS:
            return dict(token=token)  # Native confirmation owns the exact list of paths.
        return dict(token=token, rows=self.plan_rows(groups))
