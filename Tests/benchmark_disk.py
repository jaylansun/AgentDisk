"""Repeatable local scanner measurement. No argument can select a real directory."""

import os
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from App.disk_index import DiskIndex


def populate(root, home):
    areas = (home / "Library/Caches/app", root / "System/Library/CoreServices",
             root / "Applications/Example.app", home / "Documents", home / "Downloads")
    for i in range(1000):
        folder = areas[i % len(areas)] / str(i)
        folder.mkdir(parents=True)
        for j in range(100):
            path = folder / f"part-{j}.dat"
            if j % 10:
                path.touch()
            else:
                path.write_bytes(b"unit test")
                os.utime(path, (1_700_000_000, 1_700_000_000))


def measure(index_type, root, home):
    first = None

    def progress(row):
        nonlocal first
        if first is None and row["files"]:
            first = monotonic() - start

    start = monotonic()
    index = index_type(root, home, Event(), progress)
    try:
        result = index.scan().summary()
        elapsed = monotonic() - start
        ordered = (sorted(result[key], key=lambda row: row["id"]) for key in ("categories", "topics"))
        signature = (result["files"], result["amount"], *ordered, result["skips"])
        if result["files"] != 100_000:
            raise AssertionError("Incomplete synthetic inventory")
        return signature, elapsed, first, result["indexBytes"]
    finally:
        index.close()


def benchmark(implementations):
    reference = None
    timings = {name: [] for name, _ in implementations}
    with TemporaryDirectory(prefix="agentdisk-bench-") as directory:
        root = Path(directory).resolve()
        home = root / "Users/guest"
        populate(root, home)
        for i in range(3):
            for name, index_type in implementations[::(-1 if i % 2 else 1)]:
                result, elapsed, first, index_bytes = measure(index_type, root, home)
                if reference is None:
                    reference = result
                if result != reference:
                    raise AssertionError("Count, bytes, categories, cleanup topics or skips changed")
                timings[name].append(elapsed)
                latency = "n/a" if first is None else f"{first:.3f}s"
                print(f"{name} run {i + 1}  {result[0]} files  {elapsed:.3f}s  first update {latency}"
                      f"  index {index_bytes / 2**20:.2f} MiB", flush=True)
    for name, rows in timings.items():
        print(f"{name} median {median(rows):.3f}s")


if __name__ == "__main__":
    benchmark([("DiskIndex", DiskIndex)])
