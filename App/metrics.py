"""Local macOS counters for the menu bar. No process list or directory walks."""

import ctypes as ct
import os
import shutil
from dataclasses import dataclass


HOST_CPU_LOAD_INFO = 3
HOST_VM_INFO64 = 4
WORD = ct.c_uint32


class VMStatistics(ct.Structure):
    # mach/vm_statistics.h, vm_statistics64_data_t (revision 1). Keep the
    # 64-bit event counters in the layout even though we only use page counts.
    _fields_ = [
        ("free", WORD), ("active", WORD), ("inactive", WORD), ("wired", WORD),
        ("events", ct.c_uint64 * 9),
        ("purgeable", WORD), ("speculative", WORD),
        ("compression_events", ct.c_uint64 * 4),
        ("compressor", WORD), ("throttled", WORD), ("external", WORD), ("internal", WORD),
        ("uncompressed", ct.c_uint64),
    ]


def memory_used(vm, page_size, total):
    """Estimate app + wired + compressed RAM without counting file cache."""
    app_pages = max(0, vm.internal - vm.purgeable)
    return min(total, (app_pages + vm.wired + vm.compressor) * page_size)


def cpu_percent(previous, current):
    """Non-blocking machine-wide load from user, system, idle and nice ticks."""
    if previous is None or current is None:
        return None
    ticks = [(b - a) & 0xffffffff for a, b in zip(previous, current)]
    total = sum(ticks)
    return 100 * (total - ticks[2]) / total if total else None


@dataclass(frozen=True)
class Reading:
    used: int | None
    total: int
    cpu: float | None
    disk_free: int | None
    disk_total: int | None = None

    @property
    def memory_fraction(self):
        if self.used is not None and self.total > 0:
            return self.used / self.total

    @property
    def free_fraction(self):
        if self.disk_free is not None and self.disk_total and self.disk_total > 0:
            return self.disk_free / self.disk_total


class SystemMonitor:
    def __init__(self):
        self.page_size = os.sysconf("SC_PAGE_SIZE")
        self.total = os.sysconf("SC_PHYS_PAGES") * self.page_size
        self.previous = None
        self.lib = ct.CDLL(None)
        self.lib.mach_host_self.restype = WORD
        self.lib.mach_host_self.argtypes = ()
        self.lib.mach_port_deallocate.argtypes = (WORD, WORD)
        for fn in (self.lib.host_statistics64, self.lib.host_statistics):
            fn.argtypes = (WORD, ct.c_int, ct.c_void_p, ct.POINTER(WORD))
        self.host = self.lib.mach_host_self()

    def close(self):
        if self.host:
            self.lib.mach_port_deallocate(WORD.in_dll(self.lib, "mach_task_self_"), self.host)
            self.host = 0

    def _read(self, fn, flavor, buffer):
        # Mach takes a count in integer_t units, not bytes.
        length = ct.sizeof(buffer) // ct.sizeof(WORD)
        count = WORD(length)
        result = fn(self.host, flavor, ct.byref(buffer), ct.byref(count))
        return result == 0 and count.value == length

    def sample(self):
        vm = VMStatistics()
        used = None
        if self._read(self.lib.host_statistics64, HOST_VM_INFO64, vm):
            used = memory_used(vm, self.page_size, self.total)

        ticks = (WORD * 4)()
        ok = self._read(self.lib.host_statistics, HOST_CPU_LOAD_INFO, ticks)
        current = tuple(ticks) if ok else None
        cpu = cpu_percent(self.previous, current)
        self.previous = current

        try:
            disk = shutil.disk_usage("/System/Volumes/Data")
        except OSError:
            return Reading(used, self.total, cpu, None)
        return Reading(used, self.total, cpu, disk.free, disk.total)
