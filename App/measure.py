"""Time-bounded measurements. Estimates have no authority to select or move files."""

import ctypes as ct
from functools import lru_cache
import os
from pathlib import Path
import stat
import sys
import time

if __package__:
    from .entries import entries
    from .storage import DIRECTORY, Unavailable, offline, open_directory
else:
    from entries import entries
    from storage import DIRECTORY, Unavailable, offline, open_directory


@lru_cache(maxsize=1)
def native():
    if sys.platform != "darwin":
        return None
    root = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1] / ".build"
    try:
        fn = ct.CDLL(str(root / "libagentdisk.dylib")).agentdisk_measure
        fn.argtypes = [ct.c_int, ct.c_uint32, ct.c_uint64, ct.c_uint32, ct.POINTER(ct.c_uint64)]
        fn.restype = ct.c_bool
        return fn
    except (AttributeError, OSError):
        return None


def measure(path, *, timeout=1.5, limit=300_000, device=None):
    """Return (allocated bytes, regular files) or None. Never publish a partial total."""
    deadline = time.monotonic() + timeout
    if timeout <= 0 or limit <= 0:
        return None
    try:
        with open_directory(path) as fd:
            info = os.fstat(fd)
            if device is not None and info.st_dev != device:
                return None
            fn = native()
            if fn:
                result = (ct.c_uint64 * 2)()
                if fn(fd, info.st_dev, limit, max(1, int(timeout * 1000)), result):
                    return tuple(result)
                if time.monotonic() >= deadline:
                    return None
                # The native reader may have consumed a partial batch.
                with open_directory(path) as fresh:
                    if not os.path.samestat(os.fstat(fresh), info):
                        return None
                    return portable(fresh, info.st_dev, deadline, limit)
            return portable(fd, info.st_dev, deadline, limit)
    except (OSError, Unavailable, UnicodeError):
        return None


def portable(root, device, deadline, limit):
    amount = count = visited = 0
    linked = set()

    def visit(fd, depth):
        nonlocal amount, count, visited
        if depth > 80 or time.monotonic() >= deadline:
            raise Unavailable()
        with entries(fd) as stream:
            for entry in stream:
                visited += 1
                if visited > limit or visited % 128 == 0 and time.monotonic() >= deadline:
                    raise Unavailable()
                item = entry.stat(follow_symlinks=False)
                if item.st_dev != device or offline(item):
                    continue
                if stat.S_ISDIR(item.st_mode):
                    child = os.open(entry.name, DIRECTORY, dir_fd=fd)
                    try:
                        real = os.fstat(child)
                        if not os.path.samestat(item, real) or offline(real):
                            raise Unavailable()
                        visit(child, depth + 1)
                    finally:
                        os.close(child)
                elif stat.S_ISREG(item.st_mode):
                    if item.st_nlink > 1:
                        if item.st_ino in linked:
                            continue
                        linked.add(item.st_ino)
                    count += 1
                    amount += item.st_blocks * 512
    visit(root, 0)
    return amount, count
