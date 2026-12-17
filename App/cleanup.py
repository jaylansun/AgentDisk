"""Narrow, revalidated macOS Trash operations. Never unlink or empty Trash."""

import os
import stat
import subprocess
import time
from contextlib import contextmanager

if __package__:
    from .storage import DIRECTORY, Unavailable, allowed_kind, identity, offline, open_directory, version
else:
    from storage import DIRECTORY, Unavailable, allowed_kind, identity, offline, open_directory, version


def path_batches(selected, path_for):
    """Bound each lsof invocation by both encoded path length and item count."""
    budget = min(256 * 1024, os.sysconf("SC_ARG_MAX") // 2)
    batch, used = [], 0
    for item in selected:
        size = len(os.fsencode(path_for(item))) + 1
        if batch and (used + size > budget or len(batch) >= 512):
            yield batch
            batch, used = [], 0
        batch.append(item)
        used += size
    if batch:
        yield batch


def busy_files(paths, *, confirm_mixed=True):
    """Check only the selected targets. Unknown or incomplete answers fail closed."""
    if not paths:
        return set()
    try:
        result = subprocess.run(["/usr/sbin/lsof", "-nP", "-Fpi", "--", *paths],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=8)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.stderr:
        return None
    if result.returncode == 1 and not result.stdout:
        return set()
    lines = result.stdout.splitlines()
    inodes = [int(line[1:]) for line in lines if line.startswith(b"i") and line[1:].isdigit()]
    if not inodes or len(inodes) != sum(x.startswith(b"f") for x in lines):
        return None
    busy = set(inodes)
    if result.returncode == 0:
        return busy
    # macOS lsof exits 1 when only *some* path arguments matched. Keep the
    # reported files protected and verify the remaining paths independently.
    if result.returncode != 1 or not confirm_mixed:
        return None
    try:
        rest = [path for path in paths if os.lstat(path).st_ino not in busy]
    except OSError:
        return None
    if not rest or len(rest) == len(paths):
        return None
    verified_busy = busy_files(rest, confirm_mixed=False)
    return None if verified_busy is None else busy | verified_busy


@contextmanager
def verified(root, candidate):
    """Keep the verified parent open until the platform operation completes."""
    with open_directory(root.path) as top:
        fd = os.dup(top)
        try:
            for i, expected in enumerate(candidate.chain):
                if i:
                    name = candidate.parts[i - 1]
                    meta = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    if not stat.S_ISDIR(meta.st_mode) or offline(meta):
                        raise Unavailable("上级目录已改变")
                    child = os.open(name, DIRECTORY, dir_fd=fd)
                    os.close(fd)
                    fd = child
                if identity(os.fstat(fd)) != expected:
                    raise Unavailable("上级目录已改变")
            info = os.stat(candidate.parts[-1], dir_fd=fd, follow_symlinks=False)
            if (version(info) != candidate.stamp
                    or allowed_kind(root.key, candidate.parts, info, time.time(), candidate.days) != candidate.kind):
                raise Unavailable("身份、大小、时间或保护状态已改变")
            path = root.path.joinpath(*candidate.parts)
            if not os.path.samestat(info, os.lstat(path)):
                raise Unavailable("文件位置已改变")
            yield path, info
        finally:
            os.close(fd)


def mac_trash(path, info):
    import Foundation as NS
    import objc

    with objc.autorelease_pool():
        url = NS.NSURL.fileURLWithPath_isDirectory_(str(path), stat.S_ISDIR(info.st_mode))
        reference = url.fileReferenceURL()
        if (reference is None or str(reference.path()) != str(path)
                or version(os.lstat(path)) != version(info)):
            raise Unavailable("无法确认文件身份")
        manager = NS.NSFileManager.defaultManager()
        ok, target, _ = manager.trashItemAtURL_resultingItemURL_error_(reference, None, None)
        if not ok:
            return "failed", "系统未能移入废纸篓", ""
        if target is not None:
            location = str(target.path())
            try:
                if os.path.samestat(info, os.lstat(location)) and not os.path.lexists(path):
                    return "moved", "已核对文件标识", location
            except OSError:
                pass
        return "pending", "系统已响应，请在废纸篓核对", ""


def execute(catalog, selected, record, *, checker=busy_files, move=mac_trash):
    ready = {}
    for item in selected:
        try:
            with verified(catalog.roots[item.root], item) as (path, _):
                ready[item.node] = path
        except (Unavailable, OSError):
            record(item, "skipped", "文件或上级目录已改变，或没有权限", "")
    busy = checker(list(ready.values()))
    for item in selected:
        if item.node not in ready:
            continue
        status, reason, destination = "skipped", "未能确认文件空闲", ""
        if busy is not None:
            try:
                with verified(catalog.roots[item.root], item) as (path, info):
                    if info.st_ino in busy:
                        reason = "文件正在使用"
                    else:
                        status, reason, destination = move(path, info)
            except Unavailable as exc:
                reason = str(exc)
            except OSError:
                reason = "文件已改变或没有权限"
            except Exception:
                # The OS might already have moved it. Never retry automatically.
                status, reason = "pending", "系统返回异常，请在废纸篓核对"
        record(item, status, reason, destination)
