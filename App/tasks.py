"""Old Codex desktop tasks, kept separate from regenerable files."""

from datetime import date
import os

if __package__:
    from .catalog import PAGE
    from .storage import Unavailable, digest, open_directory, identity
    from .targets import Inspection
else:
    from catalog import PAGE
    from storage import Unavailable, digest, open_directory, identity
    from targets import Inspection


AGES = (7, 30, 90)


def collect(catalog, days):
    if days not in AGES:
        raise Unavailable("请重新选择任务时间")
    cutoff = catalog.started - days * 86400
    # Only direct children of the built-in, dated Codex root with a separate
    # outputs directory qualify. Never infer a task from a custom scan root.
    before = date.fromtimestamp(cutoff)
    cursor = catalog.db.execute("""
        SELECT t.rowid AS number, t.fid, t.name, d.name AS day, t.modified, o.amount AS kept,
               w.name AS child, w.amount, w.files, o.fid AS outputs, o.rowid AS output_node
        FROM nodes r JOIN nodes d ON d.parent=r.rowid AND d.folder=1
        JOIN nodes t ON t.parent=d.rowid AND t.folder=1
        JOIN nodes o ON o.parent=t.rowid AND o.folder=1 AND o.name='outputs'
        JOIN nodes w ON w.parent=t.rowid AND w.folder=1 AND w.name IN ('work','tmp')
        WHERE r.root='work' AND r.parent=0 AND w.amount>0
        ORDER BY t.rowid
    """)
    items = {}
    for row in cursor:
        number = row["number"]
        if number not in items:
            try:
                day = date.fromisoformat(row["day"])
            except ValueError:
                continue
            if day.isoformat() != row["day"] or not row["name"].isprintable():
                continue
            key = digest("task", row["day"], row["name"], row["fid"])
            composition = catalog.insights.composition.get((row["day"], row["name"]), {})
            items[number] = dict(number=number, name=row["name"], day=row["day"], modified=row["modified"],
                                 key=key, pinned=key in catalog.saved_tasks, composition=dict(composition),
                                 kept=row["kept"], outputs=row["outputs"], output_node=row["output_node"],
                                 recent=day > before or row["modified"] > cutoff,
                                 amount=0, held=0, files=0, blocked=0, children=[])
        item = items[number]
        if item["pinned"] or (row["day"], row["name"], row["child"]) in catalog.protected_work:
            item["held"] += row["amount"]
            item["blocked"] += 1
        else:
            item["children"].append((row["child"], row["files"], row["amount"]))
            item["amount"] += row["amount"]
            item["files"] += row["files"]
    return list(items.values())


def partition(catalog, days, *, rows=None):
    old = []
    recent = count = 0
    if rows is None:
        rows = collect(catalog, days)
    for item in rows:
        if item["recent"]:
            recent += item["amount"] + item["held"]
            count += 1
        else:
            old.append(item)
    # Show independently delivered work before tasks with an empty outputs
    # directory. Neither signal implies the user is finished with a task.
    old.sort(key=lambda r: (not r["files"], not r["kept"], -r["amount"], -r["files"], -r["held"]))
    return old, recent, count


def summary(catalog, days, offset=0):
    return page(catalog, *partition(catalog, days), offset)


def public(catalog, r):
    return dict(id=catalog.token(r["number"]), name=r["name"], date=r["day"],
                modified=r["modified"], kept=r["kept"], amount=r["amount"], files=r["files"],
                held=r["held"], blocked=r["blocked"], recent=r["recent"], pinned=r["pinned"],
                composition=r["composition"])


def timeline(catalog, tasks, offset):
    ordered = sorted(tasks, key=lambda r: -(r["amount"] + r["held"]))
    return dict(count=len(ordered), more=len(ordered) > offset + PAGE,
                rows=[public(catalog, r) for r in ordered[offset:offset + PAGE]])


def page(catalog, rows, recent, count, offset):
    return dict(count=len(rows), reviewable=sum(row["files"] > 0 for row in rows),
                amount=sum(row["amount"] for row in rows), held=sum(row["held"] for row in rows),
                blocked=sum(row["blocked"] for row in rows),
                recent=recent, recentCount=count, more=len(rows) > offset + PAGE,
                rows=[public(catalog, r) for r in rows[offset:offset + PAGE]])


def inspect_task(catalog, token, days):
    n = catalog.decode(token)
    row = next((r for r in partition(catalog, days)[0] if r["number"] == n), None)
    if row is None or row["pinned"]:
        raise Unavailable("任务已失效，请重新扫描")
    folder = catalog.reveal(token)
    out = folder / "outputs"

    def check():
        if row["key"] in catalog.saved_tasks or catalog.reveal(token) != folder:
            raise Unavailable("任务路径已变化")
        with open_directory(out) as output:
            meta = os.fstat(output)
            if identity(meta) != row["outputs"] or meta.st_mtime > catalog.started - days * 86400:
                raise Unavailable("交付目录已变化，请重新扫描")

    check()
    review = Inspection(row["name"], "task", check)
    review.protect(out, "交付物始终保留，本次只处理勾选的目录")
    for child in catalog.db.execute("""
        SELECT rowid, name FROM nodes WHERE parent=? AND folder=1 AND name IN ('work','tmp') AND amount>0
        ORDER BY amount DESC
    """, (n,)):
        path = catalog.reveal(catalog.token(child["rowid"]))
        if (row["day"], row["name"], child["name"]) in catalog.protected_work:
            review.protect(path, "包含仓库、交付物、共享或自定义数据，或未能完整读取，已保护")
            continue
        review.add(path, child["name"], "可能包含源码、原始素材或中间结果，移走后可能无法继续任务。", "work",
                   cutoff=catalog.started - days * 86400)
    return review
