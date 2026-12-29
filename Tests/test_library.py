"""Lifecycle, privacy, protections and receipts for temporary local data."""

import os
import stat
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

from App.cleanup import busy_files, execute
from App.advisor import private_folder
from App.journal import Journal
from App.library import Library
from App.storage import Cancelled, Unavailable
from sample_data import CACHE, CLAUDE_ID, DEBUG, RECORD, ROTATION, populate, put


class RenameTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()
        self.parent = self.home / "Library/Application Support"
        self.parent.mkdir(parents=True)
        self.current = self.parent / "DiskMori"
        self.legacy = self.parent / "AgentDisk"

    def test_upgrade_keeps_the_same_journal_tasks_and_adapters(self):
        # Give a synthetic v0.1.0 install its original directory name.
        previous = Library(self.home)
        try:
            previous.journal.set_auto_preview(False)
            previous.journal.update("sample", True, "测试会话")
            summary = previous.scan(Event(), lambda _: None, None)["report"]
            task = previous.jobs.begin("测试任务")
            (Path(task["outputs"]) / "report.txt").write_bytes(b"sample")
        finally:
            previous.close()
        self.current.rename(self.legacy)
        db = self.legacy / "state.sqlite3"
        inode = db.stat().st_ino
        upgraded = Library(self.home)
        self.addCleanup(upgraded.close)
        self.assertFalse(upgraded.auto_preview)
        self.assertEqual(upgraded.aliases, {"sample": "测试会话"})
        self.assertEqual(upgraded.saved, {"sample"})
        self.assertEqual(upgraded.journal.latest()["when"], summary["when"])
        self.assertEqual(upgraded.jobs.path, self.legacy / "Workspaces")
        self.assertEqual(upgraded.jobs.register(task["task"], ["outputs/report.txt"]), {"registered": 1})
        self.assertEqual(private_folder(self.home, "codex"), self.legacy / "adapters/codex")
        self.assertEqual(db.stat().st_ino, inode)
        self.assertFalse(self.current.exists())

    def test_matching_directory_name_is_not_proof_of_an_installation(self):
        self.legacy.mkdir(mode=0o700)
        other = self.legacy / "state.sqlite3"
        other.write_bytes(b"some other application's data")
        other.chmod(0o600)
        journal = Journal(self.home)
        self.addCleanup(journal.db.close)
        self.assertEqual(journal.directory, self.current)
        self.assertEqual(other.read_bytes(), b"some other application's data")

    def test_a_link_cannot_redirect_the_new_installation(self):
        previous = Journal(self.home)
        previous.db.close()
        other = self.parent / "Elsewhere"
        self.current.rename(other)
        self.legacy.symlink_to(other, target_is_directory=True)
        journal = Journal(self.home)
        self.addCleanup(journal.db.close)
        self.assertEqual(journal.directory, self.current)
        self.assertFalse((self.current / "state.sqlite3").samefile(other / "state.sqlite3"))

    def test_existing_new_installation_takes_precedence(self):
        previous = Journal(self.home)
        previous.update("sample", True, "旧会话")
        previous.db.close()
        self.current.rename(self.legacy)
        self.current.mkdir(mode=0o700)
        journal = Journal(self.home)
        self.addCleanup(journal.db.close)
        self.assertEqual(journal.directory, self.current)
        self.assertEqual(journal.preferences(), (set(), {}))


class LibraryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()
        populate(self.home)
        self.confirm = Mock(return_value=True)
        self.finder = Mock()
        self.moved = []
        self.busy = set()

        def move(path, info):
            self.assertTrue(path.is_relative_to(self.home))
            target = self.home / "fixture" / path.name
            target.parent.mkdir(exist_ok=True)
            path.rename(target)
            self.moved.append(path)
            return "moved", "已核对", str(target)

        def mover(catalog, selected, record):
            execute(catalog, selected, record, move=move, checker=lambda paths: self.busy)

        self.library = Library(self.home, confirm=self.confirm, mover=mover, reveal=self.finder)
        self.addCleanup(lambda: self.library.close())
        self.result = self.scan()

    def scan(self, extra=None):
        return self.library.scan(Event(), lambda _: None, extra)

    def request(self, op, **opts):
        return self.library.request(op, dict(snapshot=self.library.catalog.snapshot, **opts))

    def sessions(self, scope):
        return self.request("sessions", scope=scope, order="recent", query="", minimum=0, offset=0)["rows"]

    def choice(self, name=ROTATION):
        rows = self.request("candidates", offset=0)["rows"]
        return next(r["id"] for r in rows if Path(r["path"]) == self.home / name)

    def preview(self, *names):
        ids = [self.choice(n) for n in names or (ROTATION,)]
        return self.request("preview", ids=ids)["token"]

    def test_boot_history_and_private_storage(self):
        state = self.library.request("boot", {})
        self.assertEqual(state["last"]["files"], self.result["report"]["files"])
        self.assertNotIn("roots", state["last"])
        db = self.home / "Library/Application Support/DiskMori/state.sqlite3"
        self.assertEqual(stat.S_IMODE(db.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(db.parent.stat().st_mode), 0o700)
        for secret in (b"no messages", b"rollout-", b"config.toml", CLAUDE_ID.encode()):
            self.assertNotIn(secret, db.read_bytes())
        self.assertFalse(self.moved)

    def test_same_scope_growth_baseline_incomplete_and_cancel(self):
        self.assertEqual(len(self.result["report"]["samples"]), 1)
        put(self.home, ".codex/growth", b"b" * 65536)
        second = self.scan()["report"]
        self.assertEqual(len(second["samples"]), 2)
        self.assertGreater(second["sizes"]["codex"], self.result["report"]["sizes"]["codex"])
        folder = self.home / "arbitrary"
        put(folder, "file.log", days=50)
        custom = self.scan(folder)
        self.assertEqual(len(custom["report"]["samples"]), 1)
        self.assertEqual(custom["eligible"]["count"], 3)
        flag = Event()
        with self.assertRaises(Cancelled):
            self.library.scan(flag, lambda _: flag.set(), None)
        self.assertEqual(self.library.catalog.snapshot, custom["report"]["snapshot"])
        self.assertEqual(self.library.extra, folder)
        self.assertEqual(len(self.library.request("history", {"offset": 0})["rows"]), 3)
        with patch("App.catalog.directory_entries", side_effect=PermissionError):
            partial = self.scan()["report"]
        self.assertFalse(partial["complete"])
        self.assertEqual(partial["samples"], [])
        self.assertEqual(len(self.scan()["report"]["samples"]), 3)

    def test_alias_protection_and_reopen(self):
        claude = self.sessions("claude")[0]
        old = self.preview(DEBUG)
        data = self.request("edit", id=claude["id"], saved=True, alias="我的会话")
        self.assertEqual(data["count"], 2)
        with self.assertRaises(Unavailable):
            self.request("confirm", token=old)
        self.assertEqual(self.sessions("saved")[0]["name"], "我的会话")
        self.library.close()
        self.library = Library(self.home)
        self.assertEqual(self.scan()["eligible"]["count"], 2)
        saved = self.sessions("saved")[0]
        self.assertEqual(saved["name"], "我的会话")
        self.assertEqual(saved["uuid"], CLAUDE_ID)
        self.assertEqual(self.request("edit", id=saved["id"], saved=False, alias="")["count"], 3)
        self.assertEqual(self.sessions("saved"), [])
        self.assertTrue((self.home / DEBUG).exists())

    def test_allowlist_only(self):
        for name in (".codex/worktrees/tool.log", ".codex/auth.json", ".codex/session_index.jsonl",
                     ".codex/log/codex-tui.log", ".codex/log/codex-tui.log.1.exe", ".codex/old.sqlite-wal",
                     ".codex/archive/abcdef1234567890_0", ".claude/debug/not-a-uuid.txt",
                     "Documents/Codex/Cache/Cache_Data/abcdef1234567890_0",
                     "Library/Application Support/Codex/Cache/Cache_Data/index", RECORD):
            put(self.home, name, days=60)
        put(self.home, ".codex/log/codex-tui.log.3", days=29)
        old = put(self.home, ".codex/log/codex-tui.log.4", days=40)
        os.link(old, self.home / ".codex/alias")
        name = "Library/Logs/com.openai.codex/2026/01/02/codex-desktop-" + CLAUDE_ID + "-123-t1-i0-010203-0.log"
        put(self.home, name, days=40)
        put(self.home, name.replace("/01/02", "/99/99"), days=40)
        self.assertEqual(self.scan()["eligible"]["count"], 5)
        self.assertEqual(self.request("candidates", offset=0, days=30)["count"], 4)
        self.assertTrue(self.choice(name))

    def test_debug_without_a_known_parent_stays_protected(self):
        put(self.home, DEBUG.replace("87654321", "33333333"), days=50)
        result = self.scan()
        self.assertEqual(result["eligible"]["count"], 3)
        self.assertEqual(sum(result["report"]["attributed"].values()), sum(result["report"]["sizes"].values()))

    def test_only_current_ids_and_typed_operations(self):
        files = self.request("items", parent="", group="", largest=True, descending=True, offset=0)
        chat = next(r for r in files["rows"] if r["path"].endswith(RECORD))
        self.request("reveal", id=chat["id"])
        self.finder.assert_called_once_with(self.home / RECORD)
        old = self.choice()
        for invalid in ([], [old, old], [chat["id"]], [str(self.home / ROTATION)], [1], [old] * 51):
            with self.assertRaises(Unavailable):
                self.request("preview", ids=invalid)
        for op, args in (("reveal", {"path": "x"}), ("delete", {}), ("items", {}),
                         ("candidates", {"offset": False}), ("candidates", {"offset": -1})):
            with self.assertRaises(Unavailable):
                self.request(op, **args)
        snapshot = self.library.catalog.snapshot
        token = self.preview()
        self.scan()
        with self.assertRaises(Unavailable):
            self.library.request("confirm", dict(snapshot=snapshot, token=token))
        with self.assertRaises(Unavailable):
            self.request("reveal", id=old)
        self.assertFalse(self.moved)

    def test_decline_expiry_replay_and_native_cancel(self):
        token = self.preview()
        self.assertFalse(self.request("decline", token=token))
        with self.assertRaises(Unavailable):
            self.request("confirm", token=token)
        expired = self.preview()
        with patch("App.library.time.monotonic", return_value=1e18), self.assertRaises(Unavailable):
            self.request("confirm", token=expired)
        first = self.preview()
        self.preview(CACHE)
        with self.assertRaises(Unavailable):
            self.request("confirm", token=first)
        self.confirm.assert_not_called()
        self.confirm.return_value = False
        token = self.preview()
        self.assertFalse(self.request("confirm", token=token))
        with self.assertRaises(Unavailable):
            self.request("confirm", token=token)
        self.assertFalse(self.moved)
        self.assertTrue((self.home / ROTATION).exists())

    def test_mixed_receipts_and_real_volume_delta(self):
        token = self.preview(ROTATION, CACHE, DEBUG)
        self.busy.add((self.home / CACHE).stat().st_ino)
        path = self.home / DEBUG
        path.rename(path.with_suffix(".safe"))
        put(self.home, DEBUG, days=50)
        with patch("App.library.free_space", return_value=12345):
            outcome = self.request("confirm", token=token)
        self.assertEqual(self.moved, [self.home / ROTATION])
        history = self.library.request("history", {"offset": 0})["rows"]
        self.assertEqual(history[0]["before"], history[0]["after"])
        moved = next(row for row in history[0]["items"] if row["status"] == "moved")
        self.assertEqual(outcome, dict(moved=1, skipped=2, failed=0, pending=0, amount=moved["amount"], freeDelta=0))
        self.assertCountEqual([x["status"] for x in history[0]["items"]], ["moved", "skipped", "skipped"])
        self.assertIsNone(self.library.catalog)
        self.assertEqual(self.scan()["eligible"]["count"], 2)

    def test_parent_substitution_and_indeterminate_usage(self):
        token = self.preview(ROTATION, CACHE)
        parent = (self.home / ROTATION).parent
        parent.rename(parent.with_name("renamed"))
        parent.symlink_to(parent.with_name("renamed"))
        self.busy = None
        self.assertEqual(self.request("confirm", token=token),
                         dict(moved=0, skipped=2, failed=0, pending=0, amount=0))
        rows = self.library.request("history", {"offset": 0})["rows"][0]["items"]
        self.assertTrue(all(row["status"] == "skipped" for row in rows))
        self.assertFalse(self.moved)

    def test_ledger_survives_interruption_before_move(self):
        self.library.mover = Mock(side_effect=RuntimeError("simulated interruption"))
        token = self.preview()
        with self.assertRaises(RuntimeError):
            self.request("confirm", token=token)
        self.assertIsNone(self.library.catalog)
        self.library.close()
        self.library = Library(self.home)
        rows = self.library.request("history", {"offset": 0})["rows"]
        self.assertEqual(rows[0]["items"][0]["status"], "pending")
        self.assertIsNone(rows[0]["after"])
        self.assertTrue((self.home / ROTATION).exists())

    @unittest.skipUnless(Path("/usr/sbin/lsof").is_file(), "requires macOS lsof")
    def test_open_files(self):
        path = self.home / ROTATION
        self.assertEqual(busy_files([path]), set())
        with path.open("rb"):
            self.assertIn(path.stat().st_ino, busy_files([path]))
        with patch("App.cleanup.subprocess.run", side_effect=OSError):
            self.assertIsNone(busy_files([path]))
