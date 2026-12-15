"""Batch directory metadata on macOS with a portable os.scandir fallback."""

import ctypes as ct
import os
import stat
import struct
import sys
from contextlib import closing
from dataclasses import dataclass


# sys/attr.h. getattrlistbulk packs common attributes first (4-byte aligned),
# then the directory OR file attributes and variable-length filename.
COMMON = (0x80000000 | 0x20000000 | 0x01 | 0x02 | 0x08 | 0x400 |
          0x800 | 0x8000 | 0x40000 | 0x02000000)
FILE = 0x01 | 0x04 | 0x200  # link count, allocated bytes, data fork length
ATTRS = struct.pack("=HH5I", 5, 0, COMMON, 0, 4, FILE, 0)
HEADER = struct.Struct("=7IiIiI4q2IQ")
PAYLOAD = struct.Struct("=Iqq")
PACK_INVALID = 8
BULK = None
if sys.platform == "darwin":
    BULK = getattr(ct.CDLL(None, use_errno=True), "getattrlistbulk", None)
    if BULK:
        BULK.argtypes = (ct.c_int, ct.c_char_p, ct.c_void_p, ct.c_size_t, ct.c_uint64)
        BULK.restype = ct.c_int


@dataclass(slots=True)
class Metadata:
    name: str
    st_dev: int
    st_ino: int
    st_uid: int
    st_mode: int
    st_flags: int
    st_nlink: int
    st_blocks: int
    st_size: int
    st_mtime_ns: int
    st_ctime_ns: int

    @property
    def st_mtime(self):
        return self.st_mtime_ns / 1e9

    def stat(self, *, follow_symlinks):
        if follow_symlinks:
            raise ValueError()
        return self


def batched(fd):
    buf = ct.create_string_buffer(32768)
    first = True
    while True:
        count = BULK(fd, ATTRS, buf, len(buf), PACK_INVALID)
        if count < 0:
            if first:
                with os.scandir(fd) as stream:
                    yield from stream
                return
            raise OSError(ct.get_errno(), "getattrlistbulk")
        if not count:
            return
        first = False
        pos = 0
        for _ in range(count):
            if pos + HEADER.size > len(buf):
                raise OSError("invalid directory entry")
            (length, present, _, directory, file, _, error, relative, size, dev, kind,
             mt, mn, ct_sec, cn, uid, flags, inode) = HEADER.unpack_from(buf, pos)
            name_start = pos + 28 + relative
            end = pos + length
            if (present != COMMON or error or length < HEADER.size or end > len(buf)
                    or name_start < pos + HEADER.size or size < 2 or name_start + size > end):
                raise OSError("incomplete directory entry")
            name = os.fsdecode(buf[name_start:name_start + size - 1])
            if "/" in name or name in (".", "..") or "\0" in name:
                raise OSError("invalid name")
            links = blocks = logical = 0
            if kind == 1:  # VREG
                if file != FILE or name_start < pos + HEADER.size + PAYLOAD.size:
                    raise OSError("incomplete file attributes")
                links, allocated, logical = PAYLOAD.unpack_from(buf, pos + HEADER.size)
                blocks = allocated // 512
                mode = stat.S_IFREG
            elif kind == 2:  # VDIR
                if directory != 4 or name_start < pos + HEADER.size + 4:
                    raise OSError("incomplete directory attributes")
                if struct.unpack_from("=I", buf, pos + HEADER.size)[0] & 1:
                    dev = -1  # mount point, do not cross into a child volume
                mode = stat.S_IFDIR
            else:
                mode = stat.S_IFLNK if kind == 5 else 0
            yield Metadata(name, dev, inode, uid, mode, flags, links, blocks, logical,
                           mt * 1_000_000_000 + mn, ct_sec * 1_000_000_000 + cn)
            pos = end


def entries(fd):
    return closing(batched(fd)) if BULK else os.scandir(fd)
