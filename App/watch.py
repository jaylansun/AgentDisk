"""AppKit main-loop FSEvents hints. Only opaque keys cross to the serial worker."""

import ctypes as ct
import os
import unicodedata

from Foundation import NSArray, NSTimer
import objc


_callback = ct.CFUNCTYPE(None, ct.c_void_p, ct.c_void_p, ct.c_size_t, ct.POINTER(ct.c_char_p),
                         ct.POINTER(ct.c_uint32), ct.POINTER(ct.c_uint64))
DROPPED = 0x01 | 0x02 | 0x04 | 0x08 | 0x20


def normalized(path):
    return unicodedata.normalize("NFD", path.rstrip("/")).casefold() + "/"


def dirty(keys, events):
    result = set()
    for path, flags in events:
        if flags & DROPPED:
            return set(keys)
        name = normalized(path)
        result.update(k for k, root in keys.items() if name.startswith(root) or root.startswith(name))
    return result


class Watcher:
    def __init__(self, deliver):
        self.deliver = deliver
        self.stream = self.timer = None
        self.keys, self.pending = {}, {}
        self.callback = _callback(self._events)

    def configure(self, paths):
        keys = {k: normalized(v) for k, v in paths.items()}
        if self.keys == keys:
            return True
        previous = set(self.keys)
        pending = [key for key in self.pending if key in keys]
        self.close()
        if not paths:
            return True
        try:
            cf = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
            api = ct.CDLL("/System/Library/Frameworks/CoreServices.framework/CoreServices")
            self.api = api
            ptr = ct.c_void_p
            cf.CFRunLoopGetMain.restype = ptr
            create = api.FSEventStreamCreate
            create.argtypes = [ptr, _callback, ptr, ptr, ct.c_uint64, ct.c_double, ct.c_uint32]
            create.restype = ptr
            api.FSEventStreamScheduleWithRunLoop.argtypes = [ptr, ptr, ptr]
            api.FSEventStreamScheduleWithRunLoop.restype = None
            api.FSEventStreamStart.argtypes = [ptr]
            api.FSEventStreamStart.restype = ct.c_bool
            for method in (api.FSEventStreamStop, api.FSEventStreamInvalidate, api.FSEventStreamRelease):
                method.argtypes = [ptr]
                method.restype = None
            roots = NSArray.arrayWithArray_(sorted(set(paths.values())))
            mode = ptr.in_dll(cf, "kCFRunLoopCommonModes")
            # Start now. Directory-level notifications suffice, file events are unnecessary.
            ref = create(None, self.callback, None, objc.pyobjc_id(roots), 2**64 - 1, 2., 0x04)
            if not ref:
                return False
            api.FSEventStreamScheduleWithRunLoop(ref, cf.CFRunLoopGetMain(), mode)
            if not api.FSEventStreamStart(ref):
                api.FSEventStreamInvalidate(ref)
                api.FSEventStreamRelease(ref)
                return False
            self.stream, self.keys = ref, keys
            self.schedule(pending + [k for k in keys if k not in previous], .2)
            return True
        except (AttributeError, OSError, ValueError):
            self.close()
            return False

    def _events(self, _, info, count, paths, flags, ids):
        if self.keys:
            events = ((os.fsdecode(paths[i]), flags[i]) for i in range(count))
            self.schedule(dirty(self.keys, events), 8)

    def schedule(self, keys, delay):
        self.pending.update(dict.fromkeys(k for k in keys if k in self.keys))
        if self.pending and self.timer is None:
            self.timer = NSTimer.scheduledTimerWithTimeInterval_repeats_block_(delay, False, self._flush)

    def _flush(self, timer):
        self.timer = None
        # Two bounded measurements fit the worker's time budget. FIFO keeps
        # hot directories from starving quieter locations during a burst.
        keys = list(self.pending)[:2]
        for key in keys:
            del self.pending[key]
        if keys:
            self.deliver(keys)
        self.schedule((), 2)

    def close(self):
        self.keys.clear()
        self.pending.clear()
        if self.timer:
            self.timer.invalidate()
            self.timer = None
        if self.stream:
            self.api.FSEventStreamStop(self.stream)
            self.api.FSEventStreamInvalidate(self.stream)
            self.api.FSEventStreamRelease(self.stream)
            self.stream = None
