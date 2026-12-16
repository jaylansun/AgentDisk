"""Session-specific permissions. A digest never grants the right to move data."""

from contextlib import contextmanager
import json
import os
import stat

if __package__:
    from .session_brief import Brief, clean, sample, short
    from .storage import Cancelled, LABELS, Unavailable, offline, open_directory, overlaps, session_info, version
    from .targets import Inspection
else:
    from session_brief import Brief, clean, sample, short
    from storage import Cancelled, LABELS, Unavailable, offline, open_directory, overlaps, session_info, version
    from targets import Inspection


MAX_BRIEFS = 1000
INDEX_BYTES = 2 * 1024 * 1024
RECENT = 300  # A writer may close the file between turns.
CHANGED = "会话记录或位置已变化，请重新扫描"


def supported(group):
    return bool(group.uuid and group.record_root == group.source and group.source in ("codex", "claude"))


def protection(catalog, group, saved, limit):
    if not supported(group):
        return "来源不唯一或位于自定义目录，仅供查看"
    if group.key in saved:
        return "已保留此会话，取消保留后才能删除记录"
    if group.modified > catalog.started - RECENT:
        return "刚有写入，暂时保护。停止写入 5 分钟后可重新扫描"
    if group.files > limit or catalog.limit_hit:
        return "记录过多或扫描未完成，请在原应用核对"
    if group.files == group.subrecords:
        return "仅发现子会话，无法核对主记录"
    return ""


def lookup(catalog, token):
    group = catalog.groups.get(catalog.decode(token, "g"))
    if group is None or not supported(group):
        raise Unavailable("请选择来自默认目录的独立会话")
    return group


def members(catalog, group, *, main_only):
    predicate = " AND kind != '子会话记录'" if main_only else ""
    sql = "SELECT rowid FROM nodes WHERE grp=?" + predicate + " ORDER BY modified {}, name {}, rowid {}"
    if not main_only:
        return [r[0] for r in catalog.db.execute(sql.format("ASC", "ASC", "ASC"), (group.number,))]
    # A paginated rollout may contain hundreds of segments. Sample at most two.
    ids = []
    for order in ("ASC", "DESC"):
        row = catalog.db.execute(sql.format(order, order, order) + " LIMIT 1", (group.number,)).fetchone()
        if row and row[0] not in ids:
            ids.append(row[0])
    return ids


def validate(info, stamp):
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
            or offline(info) or version(info) != stamp):
        raise Unavailable(CHANGED)


@contextmanager
def checked_stream(path, parents, stamp):
    with open_directory(path.parent, expected=parents) as folder:
        validate(os.stat(path.name, dir_fd=folder, follow_symlinks=False), stamp)
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path.name, flags, dir_fd=folder), "rb", buffering=0) as stream:
            validate(os.fstat(stream.fileno()), stamp)
            yield stream
            validate(os.fstat(stream.fileno()), stamp)
    # A concurrent rename may have detached a still-valid descriptor.
    with open_directory(path.parent, expected=parents) as folder:
        validate(os.stat(path.name, dir_fd=folder, follow_symlinks=False), stamp)


def match_titles(catalog, data, cancel):
    """Codex appends renames. A newer empty name also supersedes an old title."""
    titles, seen = {}, set()
    end = len(data)
    for _ in range(20000):
        if cancel.is_set():
            raise Cancelled()
        if end <= 0:
            break
        start = data.rfind(b"\n", 0, end) + 1
        line = data[start:end]
        end = start - 1
        if not line or len(line) > 16384:
            continue
        try:
            entry = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            continue
        group = catalog.by_key.get(("codex", "", entry["id"].lower()))
        if not group or group.number in seen or not supported(group):
            continue
        if not isinstance(entry.get("thread_name"), str):
            continue
        seen.add(group.number)
        name = clean(entry["thread_name"])
        if name:
            titles[group.number] = short(name, 80)
    return titles


def load_titles(catalog, authorize, cancel):
    if not catalog.title_index:
        raise Unavailable("本次扫描未发现可用的 Codex 标题索引")
    if catalog.titles is not None:
        return dict(count=len(catalog.titles))
    if cancel.is_set() or not authorize() or cancel.is_set():
        raise Cancelled()
    node, stamp = catalog.title_index
    path = catalog.home / ".codex" / "session_index.jsonl"
    external = catalog.roots.get("external")
    if catalog.path(node) != path or (external and overlaps(path, external.path)):
        raise Unavailable("标题索引位置不明确，已跳过")
    parents = (catalog.ancestry(node)[0]["fid"],)
    with checked_stream(path, parents, stamp) as stream:
        offset = max(0, stamp[1] - INDEX_BYTES)
        stream.seek(offset)
        data = stream.read(INDEX_BYTES)
        if offset:
            data = data.partition(b"\n")[2]
        titles = match_titles(catalog, data, cancel)
    if cancel.is_set():
        raise Cancelled()
    catalog.titles = titles
    return dict(count=len(titles))


def location(catalog, group, node):
    root = catalog.roots[group.record_root]
    chain = catalog.ancestry(node)
    item = chain[-1]
    if item["grp"] != group.number or item["root"] != root.key or node not in catalog.session_stamps:
        raise Unavailable(CHANGED)
    parts = tuple(x["name"] for x in chain[1:])
    path = root.path.joinpath(*parts)
    external = catalog.roots.get("external")
    if (session_info(root.key, parts) != (group.uuid, group.project, item["kind"])
            or not str(path).isprintable() or (external and overlaps(path, external.path))):
        raise Unavailable(CHANGED)
    return path, tuple(x["fid"] for x in chain[:-1]), catalog.session_stamps[node]


def checked_path(catalog, group, node):
    path, parents, stamp = location(catalog, group, node)
    with open_directory(path.parent, expected=parents) as folder:
        validate(os.stat(path.name, dir_fd=folder, follow_symlinks=False), stamp)
    return path


def read_record(catalog, group, node, brief, checkpoint):
    path, parents, stamp = location(catalog, group, node)
    with checked_stream(path, parents, stamp) as stream:
        sample(stream, path.suffix == ".zst", stamp[1], brief, group.source, group.uuid, checkpoint)


def summarize(catalog, groups, aliases, authorize, cancel, progress):
    """Preflight uses only metadata. Publish nothing before native consent or on cancellation."""
    def checkpoint():
        if cancel.is_set():
            raise Cancelled()

    checkpoint()
    labels = [f"{catalog.session_title(g, aliases)}\n{LABELS[g.source]} · {g.uuid}" for g in groups]
    if not authorize(labels):
        raise Cancelled()
    checkpoint()
    results = {}
    for group in groups:
        checkpoint()
        ids = members(catalog, group, main_only=True)
        brief = Brief()
        brief.partial = len(ids) < group.files - group.subrecords
        try:
            for node in ids:
                checkpoint()
                read_record(catalog, group, node, brief, checkpoint)
            result = brief.result() or dict(reason="未找到可识别的用户消息，已保留原名称")
        except (OSError, Unavailable):
            result = dict(reason="无法核对文件或记录有新写入，请重新扫描")
        except (ValueError, ImportError):
            result = dict(reason="未能解析这条会话，已保留原名称")
        results[group.number] = result
        progress(dict(done=len(results), count=len(groups)))
    checkpoint()
    for number, info in results.items():
        catalog.briefs.pop(number, None)
        catalog.briefs[number] = info
    while len(catalog.briefs) > MAX_BRIEFS:
        del catalog.briefs[next(iter(catalog.briefs))]
    ready = sum("title" in b for b in results.values())
    return dict(ready=ready, skipped=len(results) - ready)


def inspect_session(catalog, group, saved, limit, title):
    """Build a single conversation plan from the verified group, never from UI file paths."""
    def check():
        reason = protection(catalog, group, saved, limit)
        if reason:
            raise Unavailable(reason)

    check()
    ids = members(catalog, group, main_only=False)
    if not ids or len(ids) != group.files:
        raise Unavailable(CHANGED)
    inspection = Inspection(title, "session", check)
    by_path = {}
    for node in ids:
        path = checked_path(catalog, group, node)
        by_path[path] = node
        inspection.add(path, title, "移走后可能无法继续这段对话。保留项目、附件和交付物。",
                       "transcript", single_file=True)
    if (inspection.protected or len(by_path) != group.files or len(inspection.targets) != group.files
            or sum(t.inventory.amount for t in inspection.targets) != group.amount):
        raise Unavailable(CHANGED)

    def verify_target(item):
        if item.path not in by_path or checked_path(catalog, group, by_path[item.path]) != item.path:
            raise Unavailable(CHANGED)

    inspection.verify_target = verify_target
    return inspection
