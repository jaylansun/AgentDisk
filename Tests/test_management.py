"""Real local indexing, inspection and receipts, without access to the Mac Trash."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import Mock, patch

from App.cleanup import execute
from App.library import Library
from App.storage import Unavailable
from App.targets import execute_targets, idle, inspect_tree
from sample_data import (APP_ID, CLAUDE_ID, CODEX_ID, DEBUG, RECORD, age_tree, app_bundle, app_data,
                         old_task, populate, put)


class ManagementTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()
        self.user_data = self.home / "Library"
        populate(self.home)
        self.task = old_task(self.home)
        self.app = app_bundle(self.home)
        app_data(self.home)
        self.cache = self.user_data / "Caches" / APP_ID
        self.confirmer = Mock(return_value=True)
        self.moved = []
        self.can_move = True
        self.busy = set()
        self.show = Mock()

        def move(path, info):
            self.assertTrue(path.is_relative_to(self.home))
            if not self.can_move:
                return "failed", "权限不足", ""
            target = self.home / "fixture-trash" / path.name
            target.parent.mkdir(exist_ok=True)
            path.rename(target)
            self.moved.append(path)
            return "moved", "已核对", str(target)

        def move_targets(review, selected, record):
            execute_targets(review, selected, record, check_idle=lambda path: path not in self.busy, move=move)

        def move_files(catalog, selected, record):
            execute(catalog, selected, record, checker=lambda _: set(), move=move)

        self.lib = Library(self.home, confirm=self.confirmer, reveal=self.show, target_mover=move_targets, mover=move_files)
        self.addCleanup(lambda: self.lib.close())
        self.lib.applications.is_running = lambda _: False
        self.scan()

    def scan(self, extra=None):
        return self.lib.scan(Event(), lambda _: None, extra)

    def req(self, op, **args):
        return self.lib.request(op, dict(snapshot=self.lib.catalog.snapshot, **args))

    def last_move(self):
        history = self.lib.request("history", {"offset": 0})
        return next(row for row in history["rows"] if row["type"] == "move")

    def tasks(self, days=7):
        return self.req("tasks", days=days, offset=0)

    def detail(self):
        return self.req("inspectTask", id=self.tasks()["rows"][0]["id"], days=7)

    def inspect_app(self):
        app = next(item for item in self.req("applications") if item["path"] == str(self.app))
        return self.req("inspectApp", id=app["id"])

    def preview(self, review, *names):
        ids = [r["id"] for r in review["rows"] if not names or r["name"] in names]
        return self.req("previewTargets", inspection=review["token"], ids=ids)["token"]

    def test_advice_contains_only_public_categories_and_numbers(self):
        extra = self.home / "private_project"
        put(extra, "secret.log")
        self.scan(extra)
        session = self.req("sessions", scope="claude", query="", order="size", minimum=0, offset=0)["rows"][0]
        self.req("edit", id=session["id"], alias="confidential alias", saved=True)
        stats = self.req("adviceSummary")
        self.assertEqual(set(stats), {"Codex", "Claude Code"})
        self.assertTrue(all(type(v) in (int, float) for obj in stats.values() for v in obj.values()))
        self.assertEqual(stats["Codex"]["待人工核对的旧任务数"], 1)
        self.assertEqual(stats["Claude Code"]["30 天候选文件数"], 0)
        for secret in (str(self.home), self.task.name, self.app.name, CODEX_ID, CLAUDE_ID, "private_project",
                       "alias", "secret.log", "rollout-", "no messages", self.lib.catalog.snapshot):
            self.assertNotIn(secret, json.dumps(stats, ensure_ascii=False))

    def test_age_source_whitelist_and_revalidation(self):
        short = put(self.home, ".codex/log/codex-tui.log.1", days=2)
        put(self.home, ".codex/log/codex-tui.log.3", days=.5)
        put(self.home, ".codex/log/codex-tui.log", days=100)
        put(self.home, ".claude/debug/" + CODEX_ID + ".txt", days=100)
        network = put(self.home, "Library/Caches/com.openai.codex/fsCachedData/" + CODEX_ID, days=10)
        put(self.home, "Library/Caches/com.openai.codex/fsCachedData/other", days=30)
        self.scan()
        files = lambda days, src: self.req("candidates", offset=0, days=days, source=src)
        self.assertEqual(files(30, "all")["count"], 3)
        self.assertEqual(files(7, "codex")["count"], 3)
        self.assertEqual(files(1, "claude")["count"], 1)
        self.assertEqual(files(90, "codex")["shorterCount"], 4)
        self.assertEqual(files(90, "claude")["shorterCount"], 1)
        choices = {Path(r["path"]): r["id"] for r in files(1, "codex")["rows"]}
        self.assertEqual(len(choices), 4)
        for days, source in ((0, "codex"), (7, "codex"), (1, "claude"), (2, "all"), (1, "shared"), (True, "all")):
            with self.assertRaises(Unavailable):
                self.req("preview", ids=[choices[short]], source=source, days=days)
        plan = self.req("preview", ids=[choices[short], choices[network]], days=1, source="codex")
        os.utime(network)
        self.req("confirm", token=plan["token"])
        self.assertEqual(self.moved, [short])
        self.assertTrue(network.exists())
        self.assertTrue((self.home / RECORD).exists())
        self.assertEqual(self.last_move()["kind"], "files")

    def test_only_old_dated_builtin_tasks_with_independent_outputs(self):
        old_task(self.home, "fresh", days=3)
        old_task(self.home, "bad-date", date="2024-02-30")
        old_task(self.home, "future", date="2999-01-01")
        old_task(self.home, "no-deliverable-dir", outputs=False)
        shared = old_task(self.home, "linked", outputs=False)
        (shared / "outputs").symlink_to(self.task / "outputs", target_is_directory=True)
        age_tree(shared, 50)
        extra = self.home / "custom"
        old_task(extra)
        self.scan(extra)
        tasks = self.tasks()
        self.assertEqual([r["name"] for r in tasks["rows"]], [self.task.name])
        self.assertGreater(tasks["amount"], 0)
        self.assertEqual(tasks["recentCount"], 2)
        self.assertGreater(tasks["recent"], 0)
        self.assertEqual(self.tasks(30)["count"], 0)
        self.assertEqual(self.tasks(90)["count"], 0)
        with self.assertRaises(Unavailable):
            self.tasks(1)
        with self.assertRaises(Unavailable):
            self.req("inspectTask", days=30, id=tasks["rows"][0]["id"])

    def test_old_work_must_be_expanded_and_selected_with_current_ids(self):
        row = self.tasks()["rows"][0]
        with self.assertRaises(Unavailable):
            self.req("preview", ids=[row["id"]])
        with self.assertRaises(Unavailable):
            self.req("previewTargets", inspection="", ids=[row["id"]])
        review = self.detail()
        self.assertEqual({item["name"] for item in review["rows"]}, {"tmp", "work"})
        self.assertEqual(review["protected"][0]["path"], str(self.task / "outputs"))
        item = review["rows"][0]["id"]
        for ids in ([str(self.task / "outputs")], [row["id"]], [item, item], [], [{}]):
            with self.assertRaises(Unavailable):
                self.req("previewTargets", inspection=review["token"], ids=ids)
        self.detail()
        with self.assertRaises(Unavailable):
            self.preview(review)
        self.assertFalse(self.moved)

    def test_finder_access_scoped_to_the_inspection(self):
        review = self.detail()
        self.req("revealInspected", inspection=review["token"], index=0, protected=True)
        self.show.assert_called_once_with(self.task / "outputs")
        for index in (-1, 1000, True):
            with self.assertRaises(Unavailable):
                self.req("revealInspected", inspection=review["token"], index=index, protected=True)
        self.inspect_app()
        with self.assertRaises(Unavailable):
            self.req("revealInspected", inspection=review["token"], index=0, protected=True)

    def test_cancel_expiry_and_single_use(self):
        review = self.detail()
        self.confirmer.return_value = False
        token = self.preview(review, "work")
        self.assertFalse(self.req("confirm", token=token))
        with self.assertRaises(Unavailable):
            self.req("confirm", token=token)
        token = self.preview(review, "tmp")
        self.assertFalse(self.req("decline", token=token))
        token = self.preview(review)
        with patch("App.library.time.monotonic", return_value=time.monotonic()+200):
            with self.assertRaises(Unavailable):
                self.req("confirm", token=token)
        self.confirmer.assert_called_once()
        self.assertFalse(self.moved)
        self.assertTrue((self.task / "work").exists())

    def test_preserves_outputs_siblings_and_unselected_tmp(self):
        token = self.preview(self.detail(), "work")
        self.assertTrue(self.req("confirm", token=token))
        self.assertEqual(self.moved, [self.task / "work"])
        self.assertTrue((self.task / "tmp/preview.png").is_file())
        self.assertTrue((self.task / "outputs/booklet.pdf").is_file())
        receipt = self.last_move()
        self.assertEqual(receipt["kind"], "task")
        self.assertEqual(receipt["items"][0]["status"], "moved")
        self.assertEqual(receipt["items"][0]["original"], str(self.task / "work"))

    def test_late_decline_cannot_cancel_the_next_review(self):
        first = self.preview(self.detail(), "work")
        second = self.preview(self.detail(), "tmp")
        self.assertFalse(self.req("decline", token=first))
        self.assertTrue(self.req("confirm", token=second))
        self.assertEqual(self.moved, [self.task / "tmp"])

    def test_untrusted_or_in_use_work_stops_the_whole_selection(self):
        token = self.preview(self.detail())
        self.busy.add(self.task / "tmp")
        self.req("confirm", token=token)
        self.assertFalse(self.moved)
        self.assertEqual([r["status"] for r in self.last_move()["items"]], ["skipped"] * 2)
        self.busy.clear()
        self.scan()
        token = self.preview(self.detail())
        (self.task / "work/notes.md").write_bytes(b"changed")
        self.req("confirm", token=token)
        self.assertFalse(self.moved)

    def test_missing_or_replaced_delivery_directory_aborts(self):
        token = self.preview(self.detail())
        (self.task / "outputs").rename(self.task / "original")
        (self.task / "outputs").mkdir()
        self.req("confirm", token=token)
        self.assertFalse(self.moved)
        self.assertTrue((self.task / "original/booklet.pdf").exists())

    def test_repository_and_nested_deliverables_block_only_their_directories(self):
        put(self.task, "work/sub/.git/config")
        put(self.task, "tmp/Outputs/document")
        age_tree(self.task, 40)
        self.scan()
        review = self.detail()
        self.assertFalse(review["rows"])
        self.assertEqual(len(review["protected"]), 3)

    def test_bundle_inventory_filters_untrusted_metadata_and_self(self):
        app_bundle(self.home, "AgentDisk", "org.fake.renamed")
        app_bundle(self.home, "Self", "app.agentdisk.preview")
        app_bundle(self.home, "System", "COM.APPLE.mail")
        app_bundle(self.home, "Invalid", "../Caches")
        app_bundle(self.home, "Vendor/Valid", "com.example.vendor")
        put(self.home, "Applications/Bad.app/Contents/Info.plist", b"<?xml version='1.0'?><plist>")
        (self.home / "Applications/Link.app").symlink_to(self.app, target_is_directory=True)
        link = self.home / "Applications/Link2.app/Contents/Info.plist"
        link.parent.mkdir(parents=True)
        link.symlink_to(self.app / "Contents/Info.plist")
        self.assertEqual([a["name"] for a in self.req("applications")], ["Paper Garden", "Valid"])
        with self.assertRaises(Unavailable):
            self.req("inspectApp", id=str(self.app))
        with self.assertRaises(Unavailable):
            self.req("revealApp", id=str(self.app))

    def test_running_duplicates_and_uninstaller_are_protected(self):
        self.lib.applications.is_running = lambda _: True
        self.assertFalse(self.inspect_app()["rows"])
        self.lib.applications.is_running = lambda _: False
        other = app_bundle(self.home, "Copy", APP_ID.upper())
        self.assertTrue(all(a["duplicate"] for a in self.req("applications")))
        self.assertFalse(self.inspect_app()["rows"])
        other.rename(self.home / "moved-aside")
        put(self.app, "Contents/Resources/Uninstall.app/Contents/Info.plist")
        result = self.inspect_app()
        self.assertFalse(result["rows"])
        self.assertIn("原厂", result["protected"][0]["reason"])

    def test_only_exact_identifiers_and_app_required(self):
        put(self.user_data, "Caches/" + APP_ID + ".helper/private")
        put(self.user_data, "Group Containers/" + APP_ID + "/shared")
        (self.user_data / "Logs").mkdir(exist_ok=True)
        (self.user_data / "Logs" / APP_ID).symlink_to(self.task / "outputs", target_is_directory=True)
        result = self.inspect_app()
        self.assertEqual([r["name"] for r in result["rows"]], ["Paper Garden.app", "应用缓存", "偏好设置", "应用支持数据"])
        self.assertEqual(len(result["protected"]), 2)
        with self.assertRaises(Unavailable):
            self.preview(result, "应用缓存")
        token = self.preview(result, "Paper Garden.app", "应用缓存")
        self.req("confirm", token=token)
        self.assertEqual(self.moved, [self.app, self.cache])
        self.assertEqual(self.last_move()["kind"], "uninstall")
        self.assertTrue((self.user_data / "Preferences" / (APP_ID + ".plist")).exists())
        self.assertTrue((self.user_data / "Application Support/Paper Garden/personal.txt").exists())
        self.assertTrue((self.user_data / "Caches" / (APP_ID + ".helper/private")).exists())
        self.assertTrue((self.task / "outputs/booklet.pdf").exists())

    def test_failure_to_remove_bundle_never_moves_data(self):
        self.can_move = False
        token = self.preview(self.inspect_app())
        self.req("confirm", token=token)
        self.assertFalse(self.moved)
        self.assertTrue(self.cache.exists())
        self.assertEqual([r["status"] for r in self.last_move()["items"]], ["failed"] + ["skipped"]*3)

    def test_unexpected_folder_in_place_of_a_preference_file_is_protected(self):
        preference = self.user_data / "Preferences" / (APP_ID + ".plist")
        preference.rename(self.home / "old-preferences")
        put(preference, "important.txt")
        review = self.inspect_app()
        self.assertNotIn(str(preference), [r["path"] for r in review["rows"]])
        self.assertIn(str(preference), [r["path"] for r in review["protected"]])

    def test_racing_launch_copy_or_change_rechecked_before_moving(self):
        for race in ("running", "duplicate", "modified"):
            with self.subTest(race=race):
                self.scan()
                token = self.preview(self.inspect_app())
                if race == "running":
                    self.lib.applications.is_running = lambda _: True
                elif race == "duplicate":
                    duplicate = app_bundle(self.home, "Copy")
                else:
                    put(self.cache, "new")
                self.req("confirm", token=token)
                self.assertFalse(self.moved)
                self.lib.applications.is_running = lambda _: False
                if race == "duplicate":
                    duplicate.rename(self.home / "other-location")

    def test_inspection_limits_links_and_hardlink_accounting(self):
        work = self.task / "work"
        external = self.task / "outputs"
        one = inspect_tree(work)
        os.link(work / "notes.md", work / "copy")
        (work / "shortcut").symlink_to(external, target_is_directory=True)
        second = inspect_tree(work, work=True)
        self.assertEqual((one.files, one.amount), (second.files, second.amount))
        self.assertNotEqual(one.stamp, second.stamp)
        with self.assertRaises(Unavailable):
            inspect_tree(work / "shortcut")
        with self.assertRaises(Unavailable):
            inspect_tree(work, limit=1)
        with self.assertRaises(Unavailable):
            inspect_tree(work, timeout=0)

    @unittest.skipUnless(Path("/usr/sbin/lsof").exists(), "macOS lsof")
    def test_open_descendants_are_detected_and_unknown_state_is_busy(self):
        work = self.task / "work"
        self.assertTrue(idle(work))
        with (work / "notes.md").open("rb"):
            self.assertFalse(idle(work))
        with patch("App.targets.subprocess.run", side_effect=OSError):
            self.assertFalse(idle(work))

    def test_existing_journal_migrates_without_losing_receipts(self):
        db = self.lib.journal.db
        with db:
            db.execute("ALTER TABLE operations DROP COLUMN kind")
            db.execute("INSERT INTO operations VALUES(1,?,?,?)", (time.time(), 20, 21))
            db.execute("INSERT INTO receipts(op,node,original,amount) VALUES(1,1,'old',3)")
        self.lib.close()
        self.lib = Library(self.home)
        old = self.last_move()
        self.assertEqual(old["kind"], "files")
        self.assertEqual(old["items"][0]["original"], "old")
