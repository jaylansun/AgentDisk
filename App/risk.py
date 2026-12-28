"""The local risk policy. Unknown data is protected, including in custom scans."""

from collections import defaultdict

if __package__:
    from . import pictures, tasks
    from .storage import overlaps
else:
    import pictures
    import tasks
    from storage import overlaps


LEVELS = ("safe", "caution", "danger", "protected")
SCOPES = ("all", "codex", "claude", "shared")


def permitted(roots, item):
    """An alternate Codex home may overlap a built-in cache or log root."""
    root = roots[item.root]
    if root.custom:
        return False
    external = roots.get("external")
    return not external or not overlaps(root.path.joinpath(*item.parts), external.path)


class RiskIndex:
    """An exhaustive partition of measured files, without another filesystem walk.

    Store overrides only for eligible files and task subtrees. Every other byte
    stays in the protected remainder of its root. Directory labels describe
    contents and confer no permission to move the directory.
    """

    def __init__(self, catalog, saved):
        self.scopes = {key: {level: dict(count=0, amount=0) for level in LEVELS} for key in SCOPES}
        self.retained = []
        self.work = set()
        self.folders = defaultdict(dict)
        self.active = {}
        self.catalog = catalog
        catalog.saved_tasks = saved
        self.work_cutoff = catalog.started - tasks.AGES[0] * 86400
        self.timeline = tasks.collect(catalog, tasks.AGES[0])
        task_map = pictures.task_map(self)
        self.frame_tasks = set()
        for group in catalog.pictures.rows["frames"]:
            key = group.items[0].task
            self.frame_tasks.add(key)
            if key in task_map:
                task = task_map[key]
                task["temporary"] = 0  # Prefer checking groups over moving the whole folder.
                if not pictures.protection(catalog, saved, task_map, group):
                    task["frames"] += group.amount
        self.tasks = tasks.partition(catalog, tasks.AGES[0], rows=self.timeline)
        known = {g.uuid for g in catalog.groups.values() if g.source == "claude"}
        held = {g.uuid for g in catalog.groups.values() if g.key in saved}
        measured = {r["key"]: r for r in catalog.root_info if r["id"] and not r.get("duplicate")}
        balance = {key: [r["files"], r["amount"]] for key, r in measured.items()}

        def add(source, level, count, amount):
            for scope in ("all", source):
                if scope in self.scopes:
                    stat = self.scopes[scope][level]
                    stat["count"] += count
                    stat["amount"] += amount

        def classify(root, parts, level, count, amount):
            add(catalog.roots[root].source, level, count, amount)
            balance[root][0] -= count
            balance[root][1] -= amount
            for i in range(len(parts)):
                folder = self.folders[root, parts[:i]]
                folder[level] = folder.get(level, 0) + count

        for node, item in catalog.candidates.items():
            if item.owner and (item.owner not in known or item.owner in held):
                continue
            if item.root not in measured or not permitted(catalog.roots, item):
                continue
            self.active[node] = item
            classify(item.root, item.parts, item.risk, 1, item.amount)

        for task in self.tasks[0]:
            for name, files, amount in task["children"]:
                path = task["day"], task["name"], name
                self.work.add(path)
                classify("work", path, "danger", files, amount)

        def retain(row, source, files, amount, suffix=""):
            if not files:
                return
            add(source, "protected", files, amount)
            self.retained.append(dict(key=row["key"] + suffix, name=row["name"] + suffix, id=row["id"],
                                      path=row["path"], source=source, count=files, amount=amount))

        for key, (files, amount) in balance.items():
            row = measured[key]
            row["risk"] = self.folder_level(key, (), row["files"])
            # Match Disk's source totals. Multiple links share one allocation
            # and never authorize deleting a link or its containing work tree.
            linked = catalog.linked.get(key)
            if linked and row["source"] != "shared":
                retain(row, "shared", linked.files, linked.amount, " · 共享硬链接")
                files -= linked.files
                amount -= linked.amount
            retain(row, row["source"], files, amount)
        self.retained.sort(key=lambda r: -r["amount"])

    def folder_level(self, root, parts, files):
        levels = self.folders.get((root, parts))
        if not levels:
            return "protected"
        if len(levels) == 1 and sum(levels.values()) == files:
            return next(iter(levels))
        return "mixed"

    def level(self, root, parts, row):
        if root == "work" and parts[:3] in self.work:
            return "danger"
        if row["folder"]:
            return self.folder_level(root, parts, row["files"])
        item = self.active.get(row["rowid"])
        return item.risk if item else "protected"

    def task_page(self, offset=0, *, delivered=None, without_frames=False, temporary_only=False):
        rows, recent, count = self.tasks
        if delivered is not None:
            rows = [r for r in rows if bool(r["kept"]) == delivered and r["files"]]
        if without_frames:
            rows = [r for r in rows if (r["day"], r["name"]) not in self.frame_tasks]
        if temporary_only:
            # A capacity goal must not count the rest of the task or offer it
            # in the checklist. Keep the full task available in manual review.
            candidates = []
            for r in rows:
                if not r["temporary"]:
                    continue
                count = next(files for name, files, _ in r["children"] if name == "tmp")
                composition = self.catalog.insights.sections[(r["day"], r["name"], "tmp")]
                candidates.append(dict(r, files=count, amount=r["temporary"], composition=dict(composition)))
            rows = sorted(candidates, key=lambda row: -row["amount"])
            recent = count = 0
        return tasks.page(self.catalog, rows, recent, count, offset)

    def public(self):
        all_data = self.scopes["all"]
        return dict(count=len(self.active), amount=all_data["safe"]["amount"] + all_data["caution"]["amount"],
                    taskCount=sum(bool(row["files"]) for row in self.tasks[0]), tasks=all_data["danger"]["amount"],
                    levels=self.scopes, retained=self.retained)
