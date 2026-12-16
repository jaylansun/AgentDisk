"""Resolve native session titles and dates lazily. Never query messages or write to an agent."""

from contextlib import closing
from dataclasses import dataclass
import json
import os
import re
import sqlite3
import stat
import time

if __package__:
    from .session_brief import native_title, timestamp
    from .session_records import checked_stream, supported
    from .storage import Unavailable, offline, open_directory, overlaps, version
else:
    from session_brief import native_title, timestamp
    from session_records import checked_stream, supported
    from storage import Unavailable, offline, open_directory, overlaps, version


INDEX_BYTES = 2 * 1024 * 1024
STATE = re.compile(r"state_([1-9]\d{0,2})\.sqlite")
MAX_ROWS = 20_000
BATCH = 400


@dataclass(slots=True)
class Header:
    title: str = ""
    kind: str = ""
    created: float = 0
    activity: float = 0
    updated: float = 0
    nickname: str = ""
    parent: str = ""
    parent_title: str = ""


EMPTY = Header()


def observe(catalog, root, parts, node, item):
    """Capture known index identities, without opening a single file during the scan."""
    if item.st_uid != os.getuid() or item.st_nlink != 1 or not item.st_size:
        return
    if root == "codex" and len(parts) == 1:
        if parts[0] != "session_index.jsonl" and not STATE.fullmatch(parts[0]):
            return
    elif not (root == "claude" and len(parts) == 3 and parts[0] == "projects"
              and parts[-1] == "sessions-index.json"):
        return
    catalog.title_indexes[root, parts] = node, version(item)


def location(catalog, key):
    node, stamp = catalog.title_indexes[key]
    root, parts = key
    path = catalog.roots[root].path.joinpath(*parts)
    external = catalog.roots.get("external")
    if catalog.path(node) != path or (external and overlaps(path, external.path)):
        raise Unavailable("索引位置不明确")
    parents = tuple(row["fid"] for row in catalog.ancestry(node)[:-1])
    return path, parents, stamp


def codex_names(data, ids):
    """Append-only renames. The last indexed value, even an explicit clear, supersedes older names."""
    result = {}
    end = len(data)
    for _ in range(MAX_ROWS):
        if end <= 0:
            break
        start = data.rfind(b"\n", 0, end) + 1
        line, end = data[start:end], start - 1
        if not line or len(line) > 16384:
            continue
        try:
            obj = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(obj, dict) or not isinstance(obj.get("id"), str):
            continue
        uuid = obj["id"].lower()
        if uuid in ids and uuid not in result and isinstance(obj.get("thread_name"), str):
            result[uuid] = native_title(obj["thread_name"])
            if len(result) == len(ids):
                break
    return result


def read_names(catalog, key, ids):
    path, parents, stamp = location(catalog, key)
    with checked_stream(path, parents, stamp) as stream:
        offset = max(0, stamp[1] - INDEX_BYTES)
        stream.seek(offset)
        data = stream.read(INDEX_BYTES)
    return codex_names(data.partition(b"\n")[2] if offset else data, ids)


def database_files(path, parents, stamp):
    """Do not let SQLite follow sidecar links, create journals or open a replaced database."""
    versions = {}
    with open_directory(path.parent, expected=parents) as folder:
        device = os.fstat(folder).st_dev
        for suffix in ("", "-wal", "-shm", "-journal"):
            try:
                info = os.stat(path.name + suffix, dir_fd=folder, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if (suffix == "-journal" or not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_dev != device or info.st_nlink != 1 or offline(info)):
                raise Unavailable("索引文件不可用")
            versions[suffix] = version(info)
    if not versions.get("") or versions[""][0] != stamp[0] or ("-wal" in versions) != ("-shm" in versions):
        raise Unavailable("索引已变化")
    return versions


def rows(db, table, key, ids, fields):
    # All identifiers are fixed by this module. Never select a view, virtual table,
    # generated column or transcript field such as first_user_message or preview.
    if not db.execute("SELECT 1 FROM pragma_table_list WHERE schema='main' AND name=? AND type='table'",
                      (table,)).fetchone():
        return
    available = {r[1] for r in db.execute(f"PRAGMA main.table_xinfo({table})") if not r[6]}
    if key not in available:
        return
    select = [key]
    for field in fields:
        if field not in available:
            continue
        if field in ("title", "name", "agent_nickname"):
            select.append(f"CASE WHEN length(CAST({field} AS BLOB)) <= 4096 THEN {field} END AS {field}")
        else:
            select.append(field)
    for i in range(0, len(ids), BATCH):
        group = ids[i:i + BATCH]
        params = [*group, *(uuid.upper() for uuid in group)]
        placeholders = ",".join("?" for _ in params)
        sql = f"SELECT {','.join(select)} FROM main.{table} WHERE {key} IN ({placeholders}) LIMIT {BATCH}"
        for row in db.execute(sql, params):
            if isinstance(row[0], str):
                yield row[0].lower(), dict(row)


def thread_header(row, indexed):
    """Prefer the visible name over search metadata. Legacy clients display title first."""
    def clock(field):
        return timestamp(row.get(field + "_ms")) or timestamp(row.get(field))

    created, updated = clock("created_at"), clock("updated_at")
    recent = clock("recency_at")
    activity = recent if recent and recent >= created else updated
    parent = row.get("attached_thread_parent_id")
    header = Header(created=created, activity=activity if activity >= created else 0, updated=updated,
                    nickname=native_title(row.get("agent_nickname")),
                    parent=parent.lower() if isinstance(parent, str) else "")
    # A derived search title can be much longer than the name. Skip it when the
    # display name is available. Names from the append-only index are already cleaned.
    order = ("title", "index", "name") if row.get("history_mode") == "legacy" else ("name", "index", "title")
    for kind in order:
        text = indexed if kind == "index" else native_title(row.get(kind))
        if text:
            header.title, header.kind = text, kind
            break
    return header


def read_state(catalog, key, ids, names):
    path, parents, stamp = location(catalog, key)
    before = database_files(path, parents, stamp)
    # A live database must see committed WAL rows. For a standalone file, do not
    # create -wal/-shm files. Discard that snapshot if its version changes.
    live = "-wal" in before
    uri = path.as_uri() + ("?mode=ro" if live else "?mode=ro&immutable=1")
    deadline = time.monotonic() + .5
    results = {}
    with closing(sqlite3.connect(uri, uri=True, timeout=.025)) as db:
        db.row_factory = sqlite3.Row
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA cache_size=-768")
        db.execute("BEGIN")
        fields = ("name", "title", "history_mode", "agent_nickname", "attached_thread_parent_id",
                  "created_at_ms", "updated_at_ms", "recency_at_ms", "created_at", "updated_at", "recency_at")
        for uuid, row in rows(db, "threads", "id", ids, fields):
            results[uuid] = thread_header(row, names.get(uuid))
        for uuid, row in rows(db, "thread_spawn_edges", "child_thread_id", ids, ("parent_thread_id",)):
            parent = row.get("parent_thread_id")
            if uuid in results and isinstance(parent, str):
                results[uuid].parent = parent.lower()
    after = database_files(path, parents, stamp)
    if live:
        before = {k: v[0] for k, v in before.items()}
        after = {k: v[0] for k, v in after.items()}
    if before != after:
        raise Unavailable("索引发生变化")
    return results


def claude_index(catalog, key, groups):
    path, parents, stamp = location(catalog, key)
    if stamp[1] > INDEX_BYTES:
        return {}
    with checked_stream(path, parents, stamp) as stream:
        index = json.loads(stream.read(INDEX_BYTES))
    entries = index.get("entries") if isinstance(index, dict) else None
    if not isinstance(entries, list):
        return {}
    result = {}
    for entry in entries[:MAX_ROWS]:
        if not isinstance(entry, dict) or not isinstance(entry.get("sessionId"), str) or entry.get("isSidechain"):
            continue
        group = groups.get(entry["sessionId"].lower())
        if not group:
            continue
        created, updated = timestamp(entry.get("created")), timestamp(entry.get("modified"))
        header = Header(created=created, activity=updated if updated >= created else 0, updated=updated)
        for field in ("customTitle", "aiTitle", "title", "summary"):
            if value := native_title(entry.get(field)):
                header.title, header.kind = value, field
                break
        result[group.number] = header
    return result


def load(catalog):
    """Best effort per source. Bad or missing agent metadata must never break the file inventory."""
    headers, codex, claude = {}, {}, {}
    for group in catalog.groups.values():
        if not supported(group):
            continue
        if group.source == "codex":
            codex[group.uuid] = group
        else:
            claude.setdefault(group.project, {})[group.uuid] = group

    if codex:
        key = ("codex", ("session_index.jsonl",))
        names, state = {}, {}
        if key in catalog.title_indexes:
            try:
                names = read_names(catalog, key, codex)
            except (Unavailable, OSError):
                pass
        dbs = [(int(m[1]), k) for k in catalog.title_indexes if k[0] == "codex" and (m := STATE.fullmatch(k[1][0]))]
        if dbs:
            try:
                state = read_state(catalog, max(dbs)[1], list(codex)[:MAX_ROWS], names)
            except (Unavailable, OSError, sqlite3.Error, UnicodeError):
                pass
        for uuid, title in names.items():
            if title and uuid not in state:
                state[uuid] = Header(title, "index")
        for uuid, header in state.items():
            if uuid not in codex:
                continue
            # Parent titles are context only, never a substitute for a child's own
            # name or a reason to move any extra files.
            parent, seen = header.parent, {uuid}
            while parent in state and parent not in seen and len(seen) <= 12:
                seen.add(parent)
                if state[parent].title:
                    header.parent_title = state[parent].title
                    break
                parent = state[parent].parent
            headers[codex[uuid].number] = header

    remaining = 16 * INDEX_BYTES
    for project, groups in claude.items():
        key = ("claude", ("projects", project, "sessions-index.json"))
        if key not in catalog.title_indexes:
            continue
        size = catalog.title_indexes[key][1][1]
        if size > min(INDEX_BYTES, remaining):
            continue
        remaining -= size
        try:
            headers.update(claude_index(catalog, key, groups))
        except (Unavailable, OSError, ValueError, RecursionError):
            pass
    return headers
