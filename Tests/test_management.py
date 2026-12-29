"""Real local indexing, inspection and receipts, without access to the Mac Trash."""

import json
import os
import socket
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import Mock, patch

from App.applications import CODEX_ID as BUNDLE_ID, codex_cli_busy, verified_codex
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
        self.failures = set()
        self.busy = set()
        self.show = Mock()

        def move(path, info):
            self.assertTrue(path.is_relative_to(self.home))
            if not self.can_move or path in self.failures:
                return "failed", "权限不足", ""
            target = self.home / "fixture-trash" / path.name
            target.parent.mkdir(exist_ok=True)
            if target.exists():
                target = target.with_name(f"{len(self.moved)}-{target.name}")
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
        self.assertEqual(self.req("adviceSummary")["Claude Code"]["历史日志数"], 1)
        self.req("edit", id=session["id"], alias="confidential alias", saved=True)
        stats = self.req("adviceSummary")
        self.assertEqual(set(stats), {"Codex", "Claude Code"})
        self.assertTrue(all(type(v) in (int, float) for obj in stats.values() for v in obj.values()))
        self.assertEqual(stats["Codex"]["待人工核对的旧任务数"], 1)
        self.assertEqual(stats["Claude Code"]["可重建缓存数"], 0)
        self.assertEqual(stats["Claude Code"]["历史日志数"], 0)
        self.assertNotIn("天候选", json.dumps(stats, ensure_ascii=False))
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

    @staticmethod
    def group(detail, name="work"):
        return dict(inspection=detail["token"], ids=[r["id"] for r in detail["rows"] if r["name"] == name])

    def test_joint_plan_across_files_and_two_tasks_one_confirmation(self):
        other = old_task(self.home, "another task")
        self.scan()
        tasks = self.tasks()["rows"]
        first, second = [self.req("inspectTask", id=row["id"], days=7) for row in tasks]
        self.req("revealInspected", inspection=first["token"], index=0, protected=True)
        self.show.assert_called_once()
        groups = [self.group(first), self.group(second, "tmp")]
        files = self.req("candidates", offset=0)["rows"]
        plan = self.req("preview", ids=[files[0]["id"]], work=groups)
        self.assertEqual(len(plan["rows"]), 3)
        self.assertFalse(self.moved)
        self.assertTrue(self.req("confirm", token=plan["token"]))
        self.confirmer.assert_called_once()
        expected = [str(path) for path in self.moved]
        self.assertEqual([row["path"] for row in self.confirmer.call_args.args[0]], expected)
        self.assertEqual(len(expected), 3)
        self.assertTrue((self.task / "outputs/booklet.pdf").exists())
        self.assertTrue((other / "outputs/booklet.pdf").exists())
        receipt = self.last_move()
        self.assertEqual(receipt["kind"], "cleanup")
        self.assertEqual([row["original"] for row in receipt["items"]], expected)
        self.assertEqual([row["status"] for row in receipt["items"]], ["moved"] * 3)

    def test_joint_plan_never_accepts_forged_identifiers_or_collapsed_work(self):
        old_task(self.home, "another task")
        self.scan()
        a, b = [self.req("inspectTask", id=row["id"], days=7) for row in self.tasks()["rows"]]
        group = self.group(a)
        for bad in ([group, group], [dict(inspection=b["token"], ids=group["ids"])], [None],
                    [dict(group, ids=[])], [dict(group, path=str(self.task / "outputs"))],
                    [dict(group, ids=[str(self.task / "outputs")])], [dict(group, ids=group["ids"] * 2)]):
            with self.assertRaises(Unavailable):
                self.req("preview", ids=[], work=bad)
        with self.assertRaises(Unavailable):
            self.req("preview", ids=[], source="claude", work=[group])
        plan = self.req("preview", ids=[], work=[group, self.group(b)])
        self.req("releaseTasks", inspections=[a["token"]])
        with self.assertRaises(Unavailable):
            self.req("confirm", token=plan["token"])
        with self.assertRaises(Unavailable):
            self.req("preview", ids=[], work=[group])
        self.assertEqual(len(self.req("preview", ids=[], work=[self.group(b)])["rows"]), 1)
        app = self.inspect_app()
        with self.assertRaises(Unavailable):
            self.req("preview", ids=[], work=[self.group(app, app["rows"][0]["name"])])
        self.assertFalse(self.moved)
        self.confirmer.assert_not_called()

    def test_total_limit_cap_and_cancel_preserve_reviews(self):
        for index in range(51):
            put(self.home, f".codex/log/codex-tui.log.{index + 10}", days=50)
        self.scan()
        files = [row["id"] for row in self.req("candidates", offset=0)["rows"]]
        self.assertEqual(len(files), 50)
        work = [self.group(self.detail())]
        with self.assertRaises(Unavailable):
            self.req("preview", ids=files, work=work)
        self.confirmer.return_value = False
        plan = self.req("preview", ids=files[:-1], work=work)
        self.assertFalse(self.req("confirm", token=plan["token"]))
        self.assertEqual(len(self.confirmer.call_args.args[0]), 50)
        self.assertFalse(self.moved)
        self.assertEqual(len(self.req("preview", ids=[], work=work)["rows"]), 1)
        self.scan()
        with self.assertRaises(Unavailable):
            self.req("preview", ids=[], work=work)

    def test_empty_logs_and_work_stay_indexed_but_are_not_cleanup_targets(self):
        empty = put(self.home, ".codex/log/codex-tui.log.7", b"", days=45)
        (self.task / "tmp/preview.png").write_bytes(b"")
        age_tree(self.task, 14)
        self.scan()
        self.assertFalse(any(row["path"] == str(empty) for row in self.req("candidates", offset=0)["rows"]))
        self.assertIsNotNone(self.lib.catalog.db.execute("SELECT 1 FROM nodes WHERE name=?", (empty.name,)).fetchone())
        self.assertEqual([row["name"] for row in self.detail()["rows"]], ["work"])
        summary = self.req("adviceSummary")["Codex"]
        self.assertEqual((summary["可重建缓存数"], summary["历史日志数"]), (1, 1))

    def test_advice_by_impact_includes_all_eligible_files_but_never_recommends_logs(self):
        for item in self.lib.active.values():
            self.lib.catalog.roots[item.root].path.joinpath(*item.parts).unlink()
        self.assertEqual(self.scan()["eligible"]["count"], 0)
        put(self.home, ".codex/log/codex-tui.log.4", days=1.5)
        self.assertEqual(self.scan()["eligible"]["count"], 1)
        put(self.home, DEBUG, days=9)
        self.assertEqual(self.scan()["eligible"]["count"], 2)
        logs = self.req("candidates", offset=0)
        self.assertEqual(logs["suggestedCount"], 0)
        self.assertEqual(logs["suggestedAmount"], 0)
        self.assertTrue(all(not item["rebuildable"] for item in logs["rows"]))
        self.assertEqual(self.req("candidates", offset=0, source="codex")["count"], 1)
        stats = self.req("adviceSummary")
        self.assertEqual(stats["Claude Code"]["历史日志数"], 1)
        self.assertEqual(stats["Codex"]["历史日志数"], 1)
        self.assertEqual(stats["Codex"]["可重建缓存数"], 0)
        self.assertGreater(stats["Codex"]["历史日志 MiB"], 0)

    def test_only_recognized_cache_types_are_recommended_ahead_of_larger_logs(self):
        put(self.home, ".codex/log/codex-tui.log.5", b"x" * 25000, days=28)
        put(self.home, "Library/Caches/com.openai.codex/fsCachedData/" + CODEX_ID, days=4)
        put(self.home, ".codex/cache/personal.txt", days=70)
        put(self.home, ".codex/logs_2.sqlite", days=120)
        self.scan()
        page = self.req("candidates", offset=0)
        caches = page["rows"][:2]
        self.assertEqual([r["rebuildable"] for r in page["rows"]], [True, True, False, False, False])
        self.assertEqual(page["suggestedCount"], 2)
        self.assertEqual(page["suggestedAmount"], sum(x["amount"] for x in caches))
        self.assertEqual(self.req("candidates", offset=0, source="claude")["suggestedCount"], 0)
        self.assertFalse(any("/.codex/cache/" in r["path"] for r in page["rows"]))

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
        tasks = self.tasks()
        self.assertEqual((tasks["reviewable"], tasks["blocked"], tasks["amount"]), (0, 2, 0))
        self.assertGreater(tasks["held"], 0)
        self.assertEqual(self.req("adviceSummary")["Codex"]["待人工核对的旧任务数"], 0)

    def test_partially_protected_task_reports_only_selectable_size(self):
        put(self.task, "work/sub/.git/config")
        age_tree(self.task, 40)
        eligible = self.scan()["eligible"]
        tasks = self.tasks()
        self.assertEqual((tasks["reviewable"], tasks["blocked"]), (1, 1))
        self.assertGreater(tasks["held"], 0)
        review = self.detail()
        self.assertEqual(len(review["rows"]), 1)
        self.assertEqual(review["rows"][0]["name"], "tmp")
        self.assertEqual(eligible["tasks"], review["rows"][0]["amount"])
        self.assertEqual(eligible["tasks"], tasks["amount"])
        self.assertEqual(eligible["tasks"], tasks["rows"][0]["amount"])

    def test_bundle_inventory_filters_untrusted_metadata_and_self(self):
        app_bundle(self.home, "DiskMori", "org.fake.renamed")
        app_bundle(self.home, "AgentDisk", "org.fake.legacy")
        app_bundle(self.home, "Renamed", "app.diskmori.preview")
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

    def codex_app(self, name="ChatGPT"):
        self.app = app_bundle(self.home, name, BUNDLE_ID)
        self.lib.applications.verify_codex = Mock(return_value=True)
        return self.app

    def test_codex_in_chatgpt_requires_a_separate_profile_and_retains_outputs(self):
        app = self.codex_app()
        profile = self.home / ".codex"
        private = ["state_5.sqlite", "thread_history_1.sqlite-wal", "auth.json", "worktrees/demo/.git",
                   "skills/sample/SKILL.md", "generated_images/image.png", "archived_sessions/demo.jsonl"]
        for name in private:
            put(profile, name)
        (profile / "linked").symlink_to(self.task / "outputs", target_is_directory=True)
        other = {
            ".cache/codex-runtimes", "Library/Caches/Codex", "Library/Application Support/Codex",
            "Library/Caches/com.openai.codex", "Library/Logs/com.openai.codex",
            "Library/Application Support/com.openai.codex", "Library/HTTPStorages/com.openai.codex",
        }
        for path in other:
            put(self.home, path + "/sample")
        for path in ("Library/Preferences/com.openai.codex.plist", "Library/HTTPStorages/com.openai.codex.binarycookies"):
            put(self.home, path)
            other.add(path)
        excluded = ["Library/Caches/com.openai.codex.helper/log", "Library/Application Support/com.openai.chat/db",
                    "Library/Caches/com.openai.sky.CUAService/cache", "Library/Group Containers/" +
                    "2DC432GLL2.com.openai.codex.notifications/data", "Library/Application Support/ChatGPT/shared",
                    "Projects/sample/.codex/settings", ".claude/settings.json", ".local/bin/codex"]
        for path in excluded:
            put(self.home, path)
        result = self.inspect_app()
        self.lib.applications.verify_codex.assert_called_once_with(app)
        selected = [Path(r["path"]) for r in result["rows"]]
        self.assertEqual(selected[:2], [app, profile])
        self.assertEqual(set(selected[2:]), {self.home / path for path in other})
        self.assertEqual(len(selected), len(other) + 2)
        row = result["rows"][1]
        self.assertEqual(row["kind"], "profile")
        self.assertEqual(row["amount"], inspect_tree(profile).amount)
        self.assertFalse(row["examples"])
        self.assertNotIn("auth.json", json.dumps(result))
        self.assertIn(str(self.home / "Documents/Codex"), [row["path"] for row in result["protected"]])
        with self.assertRaises(Unavailable):
            self.preview(result, row["name"])
        outcome = self.req("confirm", token=self.preview(result))
        self.assertEqual(outcome["moved"], len(selected))
        self.assertEqual(self.moved, selected)
        self.assertEqual([r["path"] for r in self.confirmer.call_args.args[0]], [str(p) for p in selected])
        self.assertTrue(all((self.home / "fixture-trash/.codex" / path).is_file() for path in private))
        self.assertTrue(all((self.home / path).is_file() for path in excluded))
        self.assertTrue((self.task / "outputs/booklet.pdf").exists())

    def test_codex_bundle_without_profile_selection_preserves_the_entire_home(self):
        self.codex_app("Codex")
        review = self.inspect_app()
        token = self.preview(review, "Codex.app", "Codex 桌面数据")
        self.req("confirm", token=token)
        self.assertEqual(self.moved, [self.app, self.user_data / "Application Support/Codex"])
        self.assertTrue((self.home / RECORD).exists())

    def test_codex_running_lists_read_only_profile_and_retry_issues_new_tokens(self):
        self.codex_app()
        self.lib.applications.is_running = lambda key: key == BUNDLE_ID
        item = next(app for app in self.req("applications") if app["codex"])
        review = self.req("inspectApp", id=item["id"])
        self.assertFalse(review["rows"])
        self.assertIn("退出", review["blocked"])
        profile = review["protected"][0]
        self.assertEqual(profile["path"], str(self.home / ".codex"))
        self.assertEqual(profile["amount"], inspect_tree(self.home / ".codex").amount)
        self.req("revealInspected", inspection=review["token"], index=0, protected=True)
        self.show.assert_called_once_with(self.home / ".codex")
        with self.assertRaises(Unavailable):
            self.req("previewTargets", inspection=review["token"], ids=[profile["path"]])
        self.lib.applications.is_running = lambda _: False
        self.lib.applications.cli_busy = lambda: True
        self.assertFalse(self.req("inspectApp", id=item["id"])["rows"])
        self.lib.applications.cli_busy = lambda: False
        ready = self.req("inspectApp", id=item["id"])
        self.assertNotEqual(ready["token"], review["token"])
        self.assertTrue(ready["rows"])
        token = self.preview(ready)
        self.lib.applications.cli_busy = lambda: True
        self.req("confirm", token=token)
        self.assertFalse(self.moved)

    def test_codex_never_grants_profile_by_name_or_unverified_identifier(self):
        self.app = app_bundle(self.home, "Codex", "org.example.codex")
        result = self.inspect_app()
        self.assertEqual([row["kind"] for row in result["rows"]], ["app"])
        self.codex_app()
        self.lib.applications.verify_codex.return_value = False
        result = self.inspect_app()
        self.assertFalse(result["rows"])
        self.assertIn("签名", result["protected"][0]["reason"])
        with patch("App.applications.subprocess.run", side_effect=OSError):
            self.assertFalse(verified_codex(self.app))
            self.assertTrue(codex_cli_busy())

    def test_codex_external_location_and_linked_profile_never_selected(self):
        self.codex_app()
        custom = self.home / "elsewhere"
        (self.home / ".codex").rename(custom)
        (self.home / ".codex").symlink_to(custom, target_is_directory=True)
        self.lib.codex_home = custom
        self.scan()
        result = self.inspect_app()
        self.assertNotIn("profile", [r["kind"] for r in result["rows"]])
        self.assertTrue({str(custom), str(self.home / ".codex")} <= {r["path"] for r in result["protected"]})
        self.req("confirm", token=self.preview(result))
        self.assertTrue((custom / "config.toml").exists())
        self.assertTrue((self.home / ".codex").is_symlink())

    def test_custom_home_nested_in_a_known_destination_cannot_be_moved_with_it(self):
        self.codex_app()
        external = self.home / ".codex/custom"
        put(external, "project.txt")
        self.lib.codex_home = external
        self.scan()
        result = self.inspect_app()
        self.assertNotIn("profile", [r["kind"] for r in result["rows"]])
        self.assertTrue(any("重叠" in r["reason"] for r in result["protected"]))
        self.req("confirm", token=self.preview(result))
        self.assertTrue((external / "project.txt").exists())

    def test_codex_changed_or_busy_profile_stops_even_the_bundle_move(self):
        self.codex_app()
        token = self.preview(self.inspect_app())
        put(self.home, ".codex/state.sqlite-wal")
        result = self.req("confirm", token=token)
        self.assertGreater(result["skipped"], 0)
        self.assertFalse(self.moved)
        self.scan()
        token = self.preview(self.inspect_app())
        self.busy.add(self.home / ".codex")
        self.req("confirm", token=token)
        self.assertFalse(self.moved)

    def test_only_verified_codex_can_include_an_abandoned_ipc_socket(self):
        self.codex_app()
        profile = self.home / ".codex"
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(str(profile / "ipc"))
        with self.assertRaises(Unavailable):
            inspect_tree(profile)
        result = self.inspect_app()
        self.assertTrue(any(r["kind"] == "profile" for r in result["rows"]))
        os.mkfifo(profile / "unknown-pipe")
        self.assertFalse(any(r["kind"] == "profile" for r in self.inspect_app()["rows"]))

    def fail_codex_data(self):
        self.codex_app()
        profile = self.home / ".codex"
        self.failures.add(profile)
        put(self.home, ".cache/codex-runtimes/example")
        result = self.inspect_app()
        token = self.preview(result, "ChatGPT.app", "Codex 个人数据（~/.codex）", "Codex 桌面数据")
        outcome = self.req("confirm", token=token)
        self.assertEqual((outcome["moved"], outcome["failed"], outcome["skipped"]), (1, 1, 1))
        self.assertEqual(self.moved, [self.app])
        self.failures.clear()
        self.scan()
        return profile

    def test_failed_codex_data_can_be_reviewed_again_only_after_the_app_moved(self):
        profile = self.fail_codex_data()
        retry = next(a for a in self.req("applications") if a.get("retry"))
        self.assertEqual(retry["name"], "Codex 卸载残留")
        with self.assertRaises(Unavailable):
            self.req("revealApp", id=retry["id"])
        result = self.req("inspectApp", id=retry["id"])
        self.assertEqual(result["kind"], "codexRetry")
        desktop = self.home / "Library/Application Support/Codex"
        self.assertEqual([r["path"] for r in result["rows"]], [str(profile), str(desktop)])
        token = self.preview(result, "Codex 桌面数据")
        self.req("confirm", token=token)
        self.assertTrue(profile.exists())
        self.assertEqual(set(self.lib.journal.codex_leftovers()), {str(profile)})
        self.scan()
        retry = next(a for a in self.req("applications") if a.get("retry"))
        result = self.req("inspectApp", id=retry["id"])
        self.assertEqual([r["path"] for r in result["rows"]], [str(profile)])
        self.assertEqual(self.req("confirm", token=self.preview(result))["moved"], 1)
        self.assertEqual(self.moved, [self.app, desktop, profile])
        self.assertFalse(self.lib.journal.codex_leftovers())
        self.assertTrue((self.home / ".cache/codex-runtimes/example").exists())
        self.assertTrue((self.task / "outputs/booklet.pdf").exists())

    def test_remainder_refuses_changed_data_new_bundles_and_forged_paths(self):
        profile = self.fail_codex_data()
        put(profile, "new-credentials")
        with self.lib.journal.db as db:
            db.execute("UPDATE receipts SET original=? WHERE status='skipped'", (str(self.task / "outputs"),))
        retry = next(a for a in self.req("applications") if a.get("retry"))
        result = self.req("inspectApp", id=retry["id"])
        self.assertFalse(result["rows"])
        self.assertEqual([p["path"] for p in result["protected"]], [str(profile)])
        self.assertIn("卸载时不同", result["protected"][0]["reason"])
        self.codex_app()
        self.assertFalse(any(a.get("retry") for a in self.req("applications")))

    def test_remainder_rechecks_installation_and_ignores_pending_work(self):
        self.fail_codex_data()
        retry = next(a for a in self.req("applications") if a.get("retry"))
        result = self.req("inspectApp", id=retry["id"])
        token = self.preview(result)
        self.codex_app()
        self.assertEqual(self.req("confirm", token=token)["skipped"], 2)
        self.assertEqual(self.moved, [self.app])
        with self.lib.journal.db as db:
            db.execute("UPDATE receipts SET status='pending' WHERE op=(SELECT max(id) FROM operations)")
        self.assertFalse(self.lib.journal.codex_leftovers())

    def test_codex_preflight_failure_never_offers_a_data_only_uninstall(self):
        self.codex_app()
        self.can_move = False
        token = self.preview(self.inspect_app())
        self.req("confirm", token=token)
        self.assertFalse(self.lib.journal.codex_leftovers())
        self.assertFalse(self.moved)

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
            db.execute("ALTER TABLE receipts DROP COLUMN fingerprint")
            db.execute("INSERT INTO operations VALUES(1,?,?,?)", (time.time(), 20, 21))
            db.execute("INSERT INTO receipts(op,node,original,amount) VALUES(1,1,'old',3)")
        self.lib.close()
        self.lib = Library(self.home)
        old = self.last_move()
        self.assertEqual(old["kind"], "files")
        self.assertEqual(old["items"][0]["original"], "old")
