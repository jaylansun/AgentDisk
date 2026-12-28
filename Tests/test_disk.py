"""Synthetic startup volumes only. No access to the user's actual file tree or Trash."""

import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from App import disk_index
from App.disk_index import DiskIndex, MIB
from App.library import Library
from App.storage import Cancelled, Unavailable
from App.targets import execute_targets
from sample_data import put


class DiskTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / "Users" / "demo"
        (self.home / "Library/Application Support").mkdir(parents=True)
        self.seen = []
        self.moves = []
        self.idle = lambda path: True
        self.lib = Library(self.home, confirm=self.confirm, reveal=self.seen.append, target_mover=self.manage)
        self.addCleanup(self.lib.close)
        self.lib.disk_root = self.root
        self.cancel = Event()
        self.progress = []

    def confirm(self, rows, deadline):
        self.seen.extend(r["path"] for r in rows)
        return True

    def manage(self, review, targets, record):
        def move(path, info):
            self.assertTrue(path.is_relative_to(self.home))
            self.assertTrue(os.path.samestat(path.lstat(), info))
            self.moves.append(path)
            destination = self.home / ".Trash" / (str(len(self.moves)) + "-" + path.name)
            destination.parent.mkdir(exist_ok=True)
            path.rename(destination)
            return "moved", "模拟", str(destination)
        if self.idle is None:
            execute_targets(review, targets, record, move=move)
        else:
            execute_targets(review, targets, record, move=move, check_idle=self.idle)

    def scan(self):
        self.report = self.lib.install_disk(self.lib.build_disk(self.cancel, self.progress.append))["disk"]
        return self.report

    def req(self, op, **args):
        return self.lib.request(op, dict(snapshot=self.report["snapshot"], **args))

    def page(self, **filters):
        args = dict(parent="", topic="", category="", descending=True, folders=False, offset=0,
                    minimum=0, selectable=False)
        args.update(filters)
        return self.req("diskItems", **args)

    def rows(self, **filters):
        return {r["name"]: r for r in self.page(**filters)["rows"]}

    def preview(self, *names):
        rows = self.rows()
        return self.req("previewDisk", ids=[rows[name]["id"] for name in names])

    def test_progress_has_live_categories_and_no_paths_or_candidates(self):
        put(self.root, "System/Library/first", days=2)
        for i in range(1100):
            put(self.home, f"Downloads/private{i}.pkg", days=2)
        report = self.scan()
        first = next(r for r in self.progress if r["phase"] == "scan" and r["files"])
        self.assertEqual(first["categories"][0]["id"], "downloads")
        self.assertGreater(first["speed"], 0)
        self.assertLess(first["files"], report["files"])
        final = self.progress[-1]
        self.assertEqual(final["phase"], "index")
        self.assertEqual(final["bytes"], report["amount"])
        self.assertEqual(final["skipped"], sum(report["skips"].values()))
        self.assertEqual(sum(r["amount"] for r in final["categories"]), final["bytes"])
        self.assertEqual(sum(r["count"] for r in final["categories"]), final["files"])
        for field in ("private", "demo", "selectable", "snapshot", "topics"):
            self.assertNotIn(field, str(self.progress))

    def test_cancel_while_indexing_keeps_the_previous_report(self):
        put(self.home, "Downloads/a.pkg", days=5)
        before = self.scan()
        put(self.home, "Downloads/b.pkg", days=4)

        def stop(update):
            if update["phase"] == "index":
                self.cancel.set()

        with self.assertRaises(Cancelled):
            self.lib.build_disk(self.cancel, stop)
        self.assertEqual(self.lib.disk.snapshot, before["snapshot"])
        self.assertEqual(set(self.rows(selectable=True)), {"a.pkg"})

    def test_generated_projects_and_registered_outputs_cannot_bypass_review_via_disk(self):
        for name in ("target", "node_modules", "build", ".venv", "venv", "outputs"):
            put(self.home, f"Projects/App/{name}/test.pkg", days=3)
        put(self.home, "Library/Application Support/AgentDisk/Workspaces/task/outputs/test.pkg", days=5)
        put(self.home, "Downloads/visible.pkg", days=3)
        self.scan()
        self.assertEqual(set(self.rows(selectable=True)), {"visible.pkg"})

    def test_volume_categories_all_paths_totals_and_links(self):
        items = [
            put(self.home, "Downloads/installer.dmg", b"a" * 180000, days=1),
            put(self.home, "Desktop/demo.pdf", days=1),
            put(self.home, "Projects/file.py", days=1),
            put(self.home, "Movies/sample.mp4", b"a" * 12000, days=1),
            put(self.home, "Documents/notes.txt", days=1),
            put(self.home, "Library/Caches/Example/payload.bin", days=3),
            put(self.home, "Library/Developer/Xcode/DerivedData/Demo/Build/old.o", days=4),
            put(self.home, "Library/Logs/Editor/past.log", days=3),
            put(self.home, ".codex/config.toml", days=1),
            put(self.root, "System/App/bin", days=1),
            put(self.root, "Applications/Demo.app/Contents/main", days=1),
            put(self.root, "Users/someone/private", days=1),
            put(self.root, "Library/Application Support/App/bundle", days=1),
            put(self.home, ".Trash/previous", days=1),
        ]
        shared = put(self.home, "Documents/source.bin", days=7)
        os.link(shared, self.home / "Downloads/also.bin")
        (self.home / "cross").symlink_to(self.root / "Applications")
        (self.home / "Downloads/alias.dmg").symlink_to(items[0])
        put(self.root, "Volumes/Other Drive/ignored", days=1)
        put(self.root, "System/Volumes/Data/Users/demo/double", days=1)
        expected = sum(f.stat().st_blocks * 512 for f in self.root.rglob("*")
                       if f.is_file() and not f.is_symlink() and f.name not in ("ignored", "double", "also.bin"))
        original = os.open

        def directories_only(name, flags, *args, **kwargs):
            self.assertTrue(flags & os.O_DIRECTORY and flags & os.O_NOFOLLOW)
            return original(name, flags, *args, **kwargs)

        with patch("os.open", directories_only), patch("builtins.open", side_effect=AssertionError):
            report = self.scan()
        self.assertTrue(report["complete"])
        self.assertEqual(report["amount"], expected)
        self.assertEqual(sum(row["amount"] for row in self.rows(folders=True).values()), expected)
        self.assertEqual(sum(row["amount"] for row in report["categories"]), expected)
        self.assertEqual(sum(row["count"] for row in report["categories"]), report["files"])
        self.assertEqual(report["skips"]["重复硬链接"], 1)
        self.assertEqual(report["skips"]["符号链接"], 2)
        self.assertEqual({item["id"] for item in report["categories"]},
                         set("downloads desktop documents personal media cache developer logs agent system apps users library trash".split()))
        self.assertEqual(set(self.rows(selectable=True)),
                         {"installer.dmg", "demo.pdf", "file.py", "sample.mp4", "notes.txt", "payload.bin", "old.o", "past.log"})
        self.assertEqual(len(self.rows(category="agent")), 1)
        self.assertTrue(self.progress)
        self.assertNotIn("demo", str(self.progress))
        self.assertEqual(self.lib.request("history", dict(offset=0))["rows"], [])
        self.assertNotIn("installer", str(self.lib.journal.latest()))

    def test_protected_trees_and_age_policy(self):
        blocked = [
            ".ssh/key", ".claude/log.jsonl", "Documents/Codex/2026-10-11/job/outputs/clip.mov",
            "Documents/Other/Outputs/deliverable.pdf", "Applications/Test.app/Contents/data.bin",
            "Library/Application Support/Browser/auth", "Library/CloudStorage/Drive/notes.md",
            "Library/Logs/Demo/user.txt", "Library/Caches/Codex/cache.bin",
            "Library/Caches/com.openai.codex/code.bin", "Documents/Studio.app/source.ts",
            "Documents/Example.xcodeproj/project.pbxproj", "Downloads/Test.photoslibrary/Masters/one.jpg",
            "Downloads/test.icloud", "Downloads/exe.crdownload", "Downloads/passwords.kdbx",
            "Library/Developer/Xcode/DerivedData/Demo/SourcePackages/checkouts/source.swift",
            "Documents/custom-agent/session.txt", "Documents/safe/.git/config", "Desktop/archive.db",
            ".Trash/installer.dmg", "Documents/DropboxFake/name\nnew.pdf", "Documents/odd\nfolder/file",
            "Library/Caches/Editor/store.db-journal", "Library/Caches/Editor/records.ldb",
            "OneDrive - Work/project.mov", "Pictures/unique.keychain", ".config/cli/secrets",
        ]
        self.lib.codex_home = self.home / "Documents/custom-agent"
        for path in blocked:
            put(self.home, path, days=30)
        put(self.home, "Movies/active.mov")
        put(self.home, "Library/Caches/Safari/network", days=.5)
        put(self.home, "Downloads/done.zip", days=1)
        self.scan()
        self.assertEqual(set(self.rows(selectable=True)), {"done.zip"})
        self.assertEqual(self.rows()["active.mov"]["reason"], "最近仍有写入，稍后重新扫描")
        for r in self.page()["rows"]:
            if not r["topic"]:
                with self.assertRaises(Unavailable):
                    self.req("previewDisk", ids=[r["id"]])

    def test_tokens_folders_pagination_filters_and_reveal(self):
        for i in range(62):
            put(self.home, f"Downloads/{i}.pkg", b"d" * 4096 * (i + 1), days=2)
        put(self.home, "Desktop/huge.mp4", b"x" * (2 * MIB), days=3)
        self.scan()
        self.assertEqual(list(self.rows(minimum=1)), ["huge.mp4"])
        self.assertEqual(list(self.rows(topic="installers"))[0], "61.pkg")
        self.assertEqual(list(self.rows(topic="installers", descending=False))[0], "0.pkg")
        self.assertEqual(len(self.rows(offset=50, topic="installers")), 12)
        node = ""
        for name in ("Users", "demo", "Downloads"):
            node = self.rows(folders=True, parent=node)[name]["id"]
        folder = self.page(parent=node, folders=True)
        self.assertEqual([p["name"] for p in folder["crumbs"]], ["Users", "demo", "Downloads"])
        self.assertTrue(folder["more"])
        file = folder["rows"][0]["id"]
        self.req("revealDisk", id=file)
        self.assertEqual(self.seen, [self.home / "Downloads/61.pkg"])
        for ids in ([file, file], [node], [str(self.home / "Downloads/61.pkg")], [],
                    [True], ["bad"], [file] * 51):
            with self.assertRaises(Unavailable):
                self.req("previewDisk", ids=ids)
        for query in (dict(minimum=99), dict(parent=node), dict(category="downloads", topic="build"),
                      dict(group=file, topic="videos"), dict(category="unknown"), dict(offset=-1)):
            with self.assertRaises(Unavailable):
                self.page(**query)
        with self.assertRaises(Unavailable):
            self.req("previewDisk", ids=[file], path=str(self.home))
        self.scan()
        with self.assertRaises(Unavailable):
            self.req("revealDisk", id=file)

    def test_path_substitution_and_shared_files_are_rejected(self):
        for change in ("replace", "link", "swap", "write", "busy"):
            with self.subTest(change=change):
                a = put(self.home, f"Downloads/{change}/ok", days=1)
                b = put(self.home, f"Downloads/{change}/test-{change}.mp4", days=1)
                self.scan()
                rows = self.rows()
                sibling = next(r for r in self.page()["rows"] if r["path"].endswith(f"/{change}/ok"))
                plan = self.req("previewDisk", ids=[sibling["id"], rows[b.name]["id"]])
                if change == "replace":
                    b.rename(b.with_suffix(".tmp"))
                    b.write_bytes(b"sample")
                if change == "link":
                    os.link(b, b.with_suffix(".link"))
                if change == "swap":
                    folder = a.parent
                    other = folder.with_name("new-location")
                    folder.rename(other)
                    folder.symlink_to(other)
                if change == "write":
                    b.write_bytes(b"edited")
                if change == "busy":
                    self.idle = lambda p: p != b
                result = self.req("confirmDisk", **plan)
                self.assertEqual(result["outcome"]["skipped"], 2)
                self.assertEqual(self.moves, [])
                self.assertTrue(a.exists() and b.exists())

    def test_approval_and_incremental_receipts(self):
        clip = put(self.home, "Movies/large.mov", b"b" * 100000, days=1)
        note = put(self.home, "Movies/still.txt", days=1)
        self.scan()
        initial = self.report
        plan = self.preview(clip.name)
        self.assertFalse(self.seen)
        self.lib.confirm = lambda *_: False
        self.assertIs(self.req("confirmDisk", **plan), False)
        self.assertTrue(clip.exists())
        with self.assertRaises(Unavailable):
            self.req("confirmDisk", **plan)
        self.lib.confirm = self.confirm
        result = self.req("confirmDisk", **self.preview(clip.name))
        self.assertEqual(self.seen, [str(clip)])
        self.assertEqual(self.moves, [clip])
        self.assertEqual(result["outcome"]["moved"], 1)
        with self.assertRaises(Unavailable):
            self.page()
        self.report = result["disk"]
        size = result["outcome"]["amount"]
        self.assertEqual(self.report["transferred"], size)
        self.assertEqual(sum(x["amount"] for x in self.report["categories"]) + size, initial["amount"])
        self.assertEqual(sum(x["amount"] for x in self.rows(folders=True).values()) + size, initial["amount"])
        self.assertEqual(set(self.rows(selectable=True)), {note.name})
        history = self.lib.request("history", dict(offset=0))["rows"][0]
        self.assertEqual(history["kind"], "disk")
        self.assertEqual(history["items"][0]["original"], str(clip))
        self.assertEqual(history["items"][0]["status"], "moved")
        self.scan()
        self.assertEqual(self.report["transferred"], 0)
        self.assertEqual(self.rows(category="trash").popitem()[1]["amount"], size)

    def test_only_eligible_group_members_can_move(self):
        for i in range(61):
            put(self.home, f"Library/Caches/Editor/Cache/{i}.bin", days=5)
        protected = [put(self.home, "Library/Caches/Editor/active"), put(self.home, "Library/Caches/Editor/store.sqlite", days=3),
                     put(self.home, "Library/Caches/Browser/entry.dat", days=7), put(self.home, "Downloads/secret.txt", days=7)]
        self.scan()
        groups = self.req("diskGroups", topic="cache", offset=0)
        self.assertEqual([r["files"] for r in groups["rows"]], [61, 1])
        first = groups["rows"][0]
        self.assertEqual(len(self.rows(topic="cache", group=first["group"])), 50)
        for topic in ("personal", "logs", ""):
            with self.assertRaises(Unavailable):
                self.req("previewDisk", ids=[], topic=topic, group=first["group"])
        with patch.object(disk_index, "BATCH", 53):
            plan = self.req("previewDisk", ids=[], topic="cache", group=first["group"])
            result = self.req("confirmDisk", **plan)
        self.assertEqual(result["outcome"]["moved"], 53)
        self.assertTrue(all(p.exists() for p in protected))
        self.report = result["disk"]
        self.assertEqual(len(self.rows(topic="cache", group=first["group"])), 8)
        self.assertTrue((self.home / "Library/Caches/Editor/Cache").is_dir())

    def test_agent_inventory_and_quick_operation_stay_isolated(self):
        put(self.home, "Downloads/unrelated.zip", days=2)
        put(self.home, ".codex/file", days=4)
        agent = self.lib.scan(Event(), lambda _: None, None)
        args = {"snapshot": agent["report"]["snapshot"]}
        before = self.lib.request("adviceSummary", dict(args))
        self.scan()
        self.assertEqual(self.lib.request("adviceSummary", dict(args)), before)
        self.assertFalse(agent["eligible"]["quick"])
        with self.assertRaises(Unavailable):
            self.lib.request("preview", dict(args, ids=[self.rows()["unrelated.zip"]["id"]]))
        with self.assertRaises(Unavailable):
            self.lib.request("confirm", dict(args, **self.preview("unrelated.zip")))
        self.assertFalse(self.moves)

    def test_cancel_and_limits_preserve_state(self):
        for i in range(100):
            put(self.home, f"Downloads/test-{i}.zip", days=3)
        report = self.scan()
        def cancel(_):
            self.cancel.set()
        with self.assertRaises(Cancelled):
            self.lib.build_disk(self.cancel, cancel)
        self.assertEqual(self.lib.disk.snapshot, report["snapshot"])
        self.cancel.clear()
        index = self.lib.build_disk(self.cancel, self.progress.append)
        self.cancel.set()
        with self.assertRaises(Cancelled):
            self.lib.install_disk(index)
        with self.assertRaises(sqlite3.ProgrammingError):
            index.db.execute("SELECT 1")
        self.assertEqual(self.lib.disk.snapshot, report["snapshot"])
        limited = DiskIndex(self.root, self.home, Event(), lambda _: None, limit=14)
        self.addCleanup(limited.close)
        report = limited.scan().summary()
        self.assertFalse(report["complete"])
        self.assertEqual(report["skips"]["达到扫描上限"], 1)
        self.assertEqual(report["amount"], limited.node(limited.root_id)["amount"])

    def test_release_drops_temporary_index_and_any_prepared_move(self):
        doc = put(self.home, "Documents/release.txt", days=2)
        self.scan()
        old = self.lib.disk
        plan = self.preview(doc.name)
        self.assertGreater(self.report["indexBytes"], 0)
        self.req("releaseDisk")
        self.assertIsNone(self.lib.disk)
        with self.assertRaises(sqlite3.ProgrammingError):
            old.db.execute("SELECT 1")
        with self.assertRaises(Unavailable):
            self.req("confirmDisk", **plan)
        self.assertTrue(doc.is_file())

    def test_disk_space_reserve_and_out_of_range_metadata(self):
        from types import SimpleNamespace
        put(self.home, "Downloads/archive.zip", days=3)
        with patch("App.disk_index.shutil.disk_usage", return_value=SimpleNamespace(free=30 * MIB, total=512 * MIB)):
            result = self.scan()
        self.assertFalse(result["complete"])
        self.assertEqual(result["skips"], {"临时空间不足": 1})
        self.assertFalse(result["topics"])
        original = DiskIndex.stream

        def unusual(index, fd, parent):
            for entry in original(index, fd, parent):
                if entry.name == "archive.zip":
                    info = entry.stat(follow_symlinks=False)
                    data = {key: getattr(info, key) for key in dir(info) if key.startswith("st_")}
                    data["st_mtime_ns"] = 2 ** 64
                    yield SimpleNamespace(name="invalid.zip", stat=lambda **kw: SimpleNamespace(**data))
                yield entry

        with patch.object(DiskIndex, "stream", unusual):
            result = self.scan()
        self.assertFalse(result["complete"])
        self.assertEqual(result["skips"]["文件属性超出范围"], 1)
        self.assertEqual(set(self.rows(selectable=True)), {"archive.zip"})

    def test_absolute_root_chain_on_synthetic_branch(self):
        # Enumerate only the fixture. Its fixed ancestors test how / is anchored
        # and how system-side firmlink metadata is reconciled with actual inodes.
        from types import SimpleNamespace
        path = put(self.home, "Downloads/local.pkg", days=1)
        names = iter(self.root.parts[1:])
        original = DiskIndex.stream

        def only_fixture(index, fd, parent):
            name = next(names, None)
            if name is None:
                yield from original(index, fd, parent)
                return
            meta = os.stat(name, dir_fd=fd, follow_symlinks=False)
            # A macOS firmlink can have a different inode in getattrlistbulk.
            item = SimpleNamespace(st_dev=meta.st_dev, st_ino=meta.st_ino + 1, st_mode=meta.st_mode)
            yield SimpleNamespace(name=name, stat=lambda **kw: item)

        self.lib.disk_root = Path("/")
        with patch.object(DiskIndex, "stream", only_fixture), patch.object(DiskIndex, "data_remainder"):
            self.scan()
        self.assertEqual(self.lib.disk.reveal(self.rows()[path.name]["id"]), path)
        self.assertEqual(self.req("confirmDisk", **self.preview(path.name))["outcome"]["moved"], 1)
        self.assertEqual(self.moves, [path])

    def test_permission_denied_and_incomplete_bulk_record(self):
        put(self.home, "Downloads/a", days=2)
        put(self.home, "Documents/b", days=2)
        put(self.home, "Documents/c", days=2)
        real = os.open
        def check(name, flags, *a, **kw):
            if name == "Downloads":
                raise PermissionError
            return real(name, flags, *a, **kw)
        class Partial:
            def __init__(self, fd):
                self.fd = fd
            def __enter__(self):
                return self.partial()
            def __exit__(self, *args):
                pass
            def partial(self):
                with os.scandir(self.fd) as stream:
                    yield next(stream)
                raise OSError
        with patch("os.open", check), patch("App.disk_index.entries", Partial):
            report = self.scan()
        self.assertFalse(report["complete"])
        self.assertIn("没有读取权限", report["skips"])
        self.assertEqual(set(self.rows(selectable=True)), {"b", "c"})
        self.assertEqual(report["topics"][0]["count"], 2)

    @unittest.skipUnless(sys.platform == "darwin", "macOS lsof")
    def test_occupied_file_blocks_whole_selection(self):
        a = put(self.home, "Downloads/busy.zip", days=4)
        b = put(self.home, "Downloads/idle.zip", days=4)
        self.idle = None
        self.scan()
        with a.open("rb"):
            result = self.req("confirmDisk", **self.preview(a.name, b.name))
        self.assertEqual(result["outcome"]["skipped"], 2)
        self.assertTrue(a.exists() and b.exists())
        self.report = result["disk"]
        result = self.req("confirmDisk", **self.preview(a.name, b.name))
        self.assertEqual(result["outcome"]["moved"], 2)


if __name__ == "__main__":
    unittest.main()
