"""Real local file metadata only. All data is under a temporary home."""

import os
import stat
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from App.catalog import Catalog
from App.entries import BULK, entries
from App.storage import DATALESS, Cancelled, Unavailable, offline, open_directory, roots
from sample_data import CLAUDE_ID, CLAUDE_RECORD, CODEX_ID, RECORD, populate, put


class CatalogTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.cancel = Event()

    def catalog(self, extra=None, progress=lambda _: None, **opts):
        catalog = Catalog(self.home, roots(self.home, extra), self.cancel, progress, **opts)
        self.addCleanup(catalog.close)
        return catalog

    def test_file_metadata_only_and_aggregate_invariants(self):
        populate(self.home)
        secret = put(self.home, ".codex/auth.json", b"contents-never-read")
        sparse = put(self.home, ".codex/generated/large.bin")
        with sparse.open("ab") as output:
            output.truncate(24 * 1024**2)
        files = [p for p in self.home.rglob("*") if p.is_file()]
        progress = []
        catalog = self.catalog(progress=progress.append)
        original = os.open

        def only_directory(name, flags, *args, **kwargs):
            self.assertTrue(flags & os.O_DIRECTORY and flags & os.O_NOFOLLOW)
            return original(name, flags, *args, **kwargs)

        with patch("os.open", only_directory), patch("builtins.open", side_effect=AssertionError):
            c = catalog.scan()
        self.assertGreaterEqual(len(progress), 1)
        self.assertEqual(c.files, len(files))
        self.assertEqual(c.logical, sum(p.stat().st_size for p in files))
        expected = sum(p.stat().st_blocks * 512 for p in files)
        self.assertEqual(sum(c.sizes.values()), expected)
        self.assertEqual(sum(x["amount"] for x in c.root_info), expected)
        self.assertEqual(sum(g.amount for g in c.groups.values()), expected)
        self.assertLess(expected, c.logical)
        self.assertTrue(c.complete)
        self.assertFalse(any(secret.name in f.parts for f in c.candidates.values()))
        self.assertEqual(len(c.items(largest=True)["rows"]), len(files))

    def test_verified_paths_and_group_members(self):
        put(self.home, RECORD)
        put(self.home, ".codex/archived_sessions/" + Path(RECORD).name)
        put(self.home, RECORD + ".zst")
        put(self.home, RECORD.replace("01/02", "99/99"))
        put(self.home, ".codex/unknown/" + Path(RECORD).name)
        put(self.home, CLAUDE_RECORD)
        put(self.home, f".claude/projects/-demo/{CLAUDE_ID}/subagents/agent-abc124.jsonl")
        put(self.home, f".claude/projects/-demo/{CLAUDE_ID}/subagents/other.txt")
        put(self.home, CLAUDE_RECORD.replace("-demo", "-different"))
        c = self.catalog().scan()
        sessions = c.sessions(set(), {})
        self.assertEqual(sessions["count"], 3)
        group = c.sessions(set(), {}, query=CODEX_ID)["rows"][0]
        self.assertEqual(group["files"], 3)
        children = c.items(group=group["id"])["rows"]
        self.assertEqual(sum(x["amount"] for x in children), group["amount"])
        self.assertEqual({x["kind"] for x in children}, {"会话记录", "归档记录"})
        self.assertEqual(c.sessions(set(), {}, query="-demo")["rows"][0]["files"], 2)
        self.assertEqual(sum(g.files for g in c.groups.values() if not g.uuid), 3)

    def test_links_special_files_nested_scope_and_mount_policy(self):
        path = put(self.home, RECORD)
        dest = self.home / ".claude" / "copy"
        dest.parent.mkdir()
        os.link(path, dest)
        outside = put(self.home, "unrelated/not-in-scope.bin")
        (self.home / ".codex/foreign").symlink_to(outside.parent, target_is_directory=True)
        os.mkfifo(self.home / ".codex/pipe")
        c = self.catalog(self.home / ".codex/sessions").scan()
        self.assertEqual(c.files, 1)
        self.assertEqual(c.sizes["shared"], path.stat().st_blocks * 512)
        self.assertEqual(c.sessions(set(), {})["count"], 0)
        self.assertEqual(c.skips["重复硬链接"], 1)
        self.assertEqual(c.skips["符号链接"], 1)
        self.assertEqual(c.skips["特殊文件"], 1)
        self.assertEqual(c.skips["重复目录"], 1)
        other = self.catalog()
        other.device = -1
        other.scan()
        self.assertEqual(other.files, 0)
        self.assertTrue(other.skips["其他卷"])

    def test_missing_and_blocked_roots_are_not_empty_successes(self):
        put(self.home, ".codex/file")
        (self.home / ".claude").symlink_to(self.home / ".codex")
        with self.assertRaises(Unavailable), open_directory(self.home / ".claude"):
            pass
        with self.assertRaises(Unavailable), open_directory(self.home / ".."):
            pass
        with patch("App.catalog.directory_entries", side_effect=PermissionError):
            c = self.catalog().scan()
        self.assertFalse(c.complete)
        self.assertEqual(c.skips["没有读取权限"], 1)
        self.assertTrue(any(x["state"] == "未发现" for x in c.root_info))
        self.assertTrue(offline(SimpleNamespace(st_flags=DATALESS)))
        with patch("App.catalog.offline", return_value=True):
            c = self.catalog().scan()
        self.assertEqual(c.skips["云端占位"], 1)
        self.assertFalse(c.complete)
        self.assertEqual(c.files, 0)

    def test_folder_already_in_scope_can_be_opened_without_double_counting(self):
        populate(self.home)
        first = self.catalog().scan()
        target = self.home / ".codex/sessions"
        second = self.catalog(target).scan()
        self.assertEqual(first.sizes, second.sizes)
        self.assertEqual(first.scope, second.scope)
        row = second.root_info[-1]
        self.assertTrue(row["duplicate"])
        self.assertEqual(second.reveal(row["id"]), target)
        self.assertEqual(row["amount"], 0)

    @unittest.skipUnless(BULK, "requires Darwin getattrlistbulk")
    def test_darwin_batch_results_match_stat_and_fallback(self):
        base = self.home / ".codex"
        put(base, "data.bin", b"a" * 100001)
        put(base, "中文 目录/log.txt")
        os.link(base / "data.bin", base / "linked")
        (base / "symbolic").symlink_to(base / "linked")
        with open_directory(base) as fd, entries(fd) as items:
            for entry in items:
                info = entry.stat(follow_symlinks=False)
                regular = os.stat(entry.name, dir_fd=fd, follow_symlinks=False)
                self.assertEqual(stat.S_IFMT(info.st_mode), stat.S_IFMT(regular.st_mode))
                for key in ("st_dev", "st_ino", "st_uid", "st_flags", "st_mtime_ns", "st_ctime_ns"):
                    self.assertEqual(getattr(info, key), getattr(regular, key))
                if stat.S_ISREG(info.st_mode):
                    for key in ("st_blocks", "st_size", "st_nlink"):
                        self.assertEqual(getattr(info, key), getattr(regular, key))
        batch = self.catalog().scan()
        with patch("App.entries.BULK", return_value=-1):
            fallback = self.catalog().scan()
        self.assertEqual(batch.sizes, fallback.sizes)
        self.assertEqual(batch.skips, fallback.skips)
        self.assertEqual(batch.logical, fallback.logical)

    def test_limit_and_cancellation(self):
        for i in range(20):
            put(self.home, f".codex/branch/{i}")
        c = self.catalog(max_entries=7).scan()
        self.assertFalse(c.complete)
        self.assertEqual(c.skips["达到扫描上限"], 1)
        self.assertEqual(c.files, 6)
        self.assertEqual(sum(r["amount"] for r in c.root_info), sum(c.sizes.values()))
        with self.assertRaises(Cancelled):
            self.catalog(progress=lambda _: self.cancel.set()).scan()

    def test_sessions_default_to_allocated_space_then_recent_activity(self):
        put(self.home, RECORD, days=1)
        put(self.home, CLAUDE_RECORD, b"x" * 65536, days=30)
        older = "99999999-1234-1234-1234-aaaa99999999"
        put(self.home, RECORD.replace(CODEX_ID, older), days=5)
        c = self.catalog().scan()
        rows = c.sessions(set(), {})["rows"]
        self.assertGreater(rows[0]["amount"], rows[1]["amount"])
        self.assertEqual(rows[1]["amount"], rows[2]["amount"])
        self.assertEqual([row["uuid"] for row in rows], [CLAUDE_ID, CODEX_ID, older])
        recent = c.sessions(set(), {}, order="recent")["rows"]
        self.assertEqual([row["uuid"] for row in recent], [CODEX_ID, older, CLAUDE_ID])

    def test_pages_roots_and_stale_finder_items(self):
        for index in range(60):
            put(self.home, RECORD.replace("aaaa12345678", f"{index:012x}"), days=index)
        c = self.catalog().scan()
        first = c.sessions(set(), {})
        self.assertEqual(len(first["rows"]), 50)
        last = c.sessions(set(), {}, offset=50)
        self.assertFalse(last["more"])
        self.assertEqual(len(last["rows"]), 10)
        end = last["rows"][-1]
        self.assertEqual(c.sessions(set(), {}, anchor=end["id"])["offset"], 50)
        entry = c.items(group=end["id"])["rows"][0]
        path = c.reveal(entry["id"])
        self.assertTrue(stat.S_ISREG(path.stat().st_mode))
        path.rename(path.with_suffix(".moved"))
        path.symlink_to(path.with_suffix(".moved"))
        with self.assertRaises(Unavailable):
            c.reveal(entry["id"])
        for value in ("../file", "n1.bad", end["id"], self.catalog().token(1)):
            with self.assertRaises(Unavailable):
                c.reveal(value)
        self.assertTrue(c.items(largest=True)["more"])
        root = next(r for r in c.root_info if r["key"] == "codex")
        folders = c.items(parent=root["id"])
        self.assertEqual(folders["rows"][0]["name"], "sessions")
        self.assertEqual(folders["crumbs"][0]["id"], root["id"])
