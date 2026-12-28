//! Bounded metadata totals for change notifications and project discovery.
//! The host opens the directory without following links. No path or cleanup API.
use std::collections::HashSet;
use std::ffi::{c_char, c_int, c_void};
use std::fs::File;
use std::os::fd::{AsRawFd, FromRawFd};
use std::os::macos::fs::MetadataExt;
use std::time::{Duration, Instant};

// sys/attr.h, same attributes as App/entries.py. Darwin packs on 4-byte
// boundaries, so 64-bit values must not be read through aligned pointers.
const COMMON: u32 = 0xa2048c0b;
const FILE: u32 = 0x205;
const ATTR: [u32; 6] = [5, COMMON, 0, 4, FILE, 0];
const DIRECTORY: c_int = 0x100000 | 0x100 | 0x1000000; // O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC
const DATALESS: u32 = 0x40000000;

unsafe extern "C" {
    fn getattrlistbulk(fd: c_int, attrs: *const u32, buf: *mut c_void, size: usize, flags: u64) -> c_int;
    fn openat(fd: c_int, name: *const c_char, flags: c_int, ...) -> c_int;
}

fn word(b: &[u8], pos: usize) -> u32 {
    u32::from_ne_bytes(b[pos..pos + 4].try_into().unwrap())
}
fn wide(b: &[u8], pos: usize) -> u64 {
    u64::from_ne_bytes(b[pos..pos + 8].try_into().unwrap())
}

struct Scan {
    until: Instant,
    remaining: u64,
    device: u32,
    linked: HashSet<u64>,
    dirs: HashSet<u64>,
    bytes: u64,
    count: u64,
}

impl Scan {
    fn visit(&mut self, fd: i32, depth: usize) -> Option<()> {
        if depth > 80 || Instant::now() >= self.until {
            return None;
        }
        let mut buf = vec![0u8; 32768];
        loop {
            let n = unsafe {
                getattrlistbulk(fd, ATTR.as_ptr(), buf.as_mut_ptr().cast(), buf.len(), 8)
            };
            if n == 0 {
                return Some(());
            }
            if n < 0 || Instant::now() >= self.until {
                return None;
            }
            self.remaining = self.remaining.checked_sub(n as u64)?;
            let mut data = &buf[..];
            for _ in 0..n {
                data.get(..92)?;
                let len = word(data, 0) as usize;
                let row = data.get(..len)?;
                data = data.get(len..)?;
                if len < 92 || word(row, 4) != COMMON || word(row, 24) != 0 {
                    return None;
                }
                if word(row, 36) != self.device || word(row, 80) & DATALESS != 0 {
                    continue;
                }
                let ino = wide(row, 84);
                let start = 28 + word(row, 28) as usize;
                let end = start + word(row, 32) as usize;
                let name = row.get(start..end)?;
                if name.len() < 2 || name.last() != Some(&0) || name[..name.len()-1].contains(&0)
                    || name.contains(&b'/') || name == b".\0" || name == b"..\0" {
                    return None;
                }
                match word(row, 40) {
                    1 => {
                        if start < 112 || word(row, 16) != FILE {
                            return None;
                        }
                        if word(row, 92) > 1 && !self.linked.insert(ino) {
                            continue;
                        }
                        self.bytes = self.bytes.checked_add(wide(row, 96) / 512 * 512)?;
                        self.count += 1;
                    }
                    2 => {
                        if start < 96 || word(row, 12) != 4 {
                            return None;
                        }
                        if word(row, 92) & 1 != 0 || !self.dirs.insert(ino) {
                            continue;
                        }
                        let raw = unsafe { openat(fd, name.as_ptr().cast(), DIRECTORY) };
                        if raw < 0 {
                            return None;
                        }
                        let file = unsafe { File::from_raw_fd(raw) };
                        let meta = file.metadata().ok()?;
                        if meta.st_dev() as u32 != self.device || meta.st_ino() != ino
                            || meta.st_flags() & DATALESS != 0 {
                            return None;
                        }
                        self.visit(file.as_raw_fd(), depth + 1)?;
                    }
                    _ => {} // Includes symlinks. Never follow them.
                }
            }
        }
    }
}

/// # Safety
/// fd is a borrowed fresh directory descriptor. out points to two writable u64s.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn agentdisk_measure(
    fd: i32, device: u32, limit: u64, millis: u32, out: *mut u64,
) -> bool {
    if out.is_null() || fd < 0 {
        return false;
    }
    let mut scan = Scan {
        until: Instant::now() + Duration::from_millis(millis as u64), remaining: limit, device,
        linked: HashSet::new(), dirs: HashSet::new(), bytes: 0, count: 0,
    };
    if scan.visit(fd, 0).is_none() || scan.bytes > i64::MAX as u64 {
        return false;
    }
    unsafe {
        out.write(scan.bytes);
        out.add(1).write(scan.count);
    }
    true
}
