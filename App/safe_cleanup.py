"""A bounded startup pass and single-use, backend-owned cache selections."""

from collections import Counter
from contextlib import ExitStack
import os
import secrets
import time

if __package__:
    from .catalog import Candidate
    from .entries import entries
    from .risk import permitted
    from .storage import (CACHE_RULES, DIRECTORY, Unavailable, allowed_kind, identity, offline,
                          open_directory, version)
else:
    from catalog import Candidate
    from entries import entries
    from risk import permitted
    from storage import (CACHE_RULES, DIRECTORY, Unavailable, allowed_kind, identity, offline,
                         open_directory, version)


class CachePlan:
    """An opaque ticket binds the displayed source to every matching page."""

    def __init__(self, roots, candidates):
        self.roots = roots
        self.items = tuple(item for item in candidates if item.rebuildable and permitted(roots, item))
        self.tickets = {}
        self.summary = {}
        sizes = Counter()
        counts = Counter()
        for item in self.items:
            for scope in ("all", roots[item.root].source):
                sizes[scope] += item.amount
                counts[scope] += 1
        for scope, count in counts.items():
            token = secrets.token_hex(16)
            self.tickets[token] = scope
            self.summary[scope] = dict(token=token, count=count, amount=sizes[scope])

    def inherit_startup(self, earlier):
        # The first full index can finish in between pressing the native
        # button and handling its message. Only an identical cache set may
        # honor that press. Index row numbers and enumeration order can differ.
        if not earlier or not self.items or len(self.items) != len(earlier.items):
            return
        def key(item):
            return item.root, item.parts, item.chain, item.stamp, item.amount
        seen = {key(item) for item in earlier.items}
        if all(key(item) in seen for item in self.items):
            self.tickets = earlier.tickets
            self.summary = earlier.summary

    def take(self, token):
        scope = self.tickets.get(token)
        if not scope:
            raise Unavailable("安全清单已更新，请重新检查")
        self.tickets.clear()
        selected = [item for item in self.items if scope == "all" or self.roots[item.root].source == scope]
        if not selected or any(not item.rebuildable or not permitted(self.roots, item) for item in selected):
            raise Unavailable("安全清单已失效，请重新扫描")
        return selected


def discover(home, roots, *, timeout=.75, limit=50_000):
    """Check known cache leaves only. A slow or incomplete pass defers to the full scan."""
    now = time.time()
    deadline = time.monotonic() + timeout
    device = os.stat(home).st_dev
    found = []
    count = 0
    for key, parents in CACHE_RULES:
        try:
            with ExitStack() as stack:
                fd = stack.enter_context(open_directory(roots[key].path))
                base = os.fstat(fd)
                if offline(base) or base.st_dev != device:
                    return
                chain = [identity(base)]
                for part in parents:
                    expected = os.stat(part, dir_fd=fd, follow_symlinks=False)
                    if offline(expected) or expected.st_dev != device:
                        return
                    fd = os.open(part, DIRECTORY, dir_fd=fd)
                    stack.callback(os.close, fd)
                    info = os.fstat(fd)
                    if not os.path.samestat(expected, info) or offline(info) or info.st_dev != device:
                        return
                    chain.append(identity(info))
                with entries(fd) as stream:
                    for entry in stream:
                        count += 1
                        if count > limit or time.monotonic() >= deadline:
                            return
                        parts = (*parents, entry.name)
                        try:
                            meta = entry.stat(follow_symlinks=False)
                        except FileNotFoundError:
                            continue
                        kind = allowed_kind(key, parts, meta, now, days=1)
                        if not kind or meta.st_dev != device or not meta.st_blocks:
                            continue
                        found.append(Candidate(count, key, parts, tuple(chain), version(meta), kind,
                                               "", meta.st_blocks * 512, meta.st_mtime))
        except FileNotFoundError:
            continue
        except (OSError, Unavailable):
            return
    return CachePlan(roots, found)


def batches(plan, selected):
    """Keep the lsof argument list within the OS limit independently of page size."""
    budget = min(256 * 1024, os.sysconf("SC_ARG_MAX") // 2)
    batch, used = [], 0
    for item in selected:
        size = len(os.fsencode(plan.roots[item.root].path.joinpath(*item.parts))) + 1
        if batch and (used + size > budget or len(batch) >= 512):
            yield batch
            batch, used = [], 0
        batch.append(item)
        used += size
    if batch:
        yield batch
