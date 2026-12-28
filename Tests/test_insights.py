"""Purpose, lifecycle and opt-in comparison using disposable fixtures only."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import json
import os
import unittest
from unittest.mock import Mock, patch

from App.library import Library
from App.media import MINIMUM
from App.storage import Cancelled, Unavailable
from App.targets import execute_targets
from sample_data import age_tree, old_task, populate, put, RECORD, CODEX_ID, CLAUDE_ID


class InsightsTests(unittest.TestCase):
    def setUp(self):
        area = TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.home = Path(area.name).resolve()
        populate(self.home)
        self.transfers = []
        self.approve = Mock(return_value=True)

        def fake_move(path, _):
            self.assertTrue(path.is_relative_to(self.home))
            self.transfers.append(path)
            return "moved", "合成文件", str(self.home / "fake-trash" / path.name)

        def move(review, selection, record):
            execute_targets(review, selection, record, check_idle=lambda _: True, move=fake_move)

        self.lib = Library(self.home, confirm=self.approve, target_mover=move)
        self.addCleanup(self.lib.close)

    def scan(self, extra=None):
        self.result = self.lib.scan(Event(), lambda _: None, extra)
        self.id = self.lib.catalog.snapshot
        self.eligible = self.result["eligible"]
        return self.eligible["insights"]

    def req(self, op, **args):
        return self.lib.request(op, dict(snapshot=self.id, **args))

    def items(self, category):
        return self.req("items", parent="", group="", category=category, largest=False, descending=True, offset=0)

    def test_exhaustive_disjoint_purpose_totals_include_shares_and_custom_data(self):
        task = old_task(self.home)
        db = put(self.home, ".codex/state_9.sqlite-wal", days=61)
        put(self.home, ".codex/worktrees/project/.git/refs/branch")
        put(self.home, ".codex/generated_images/thumb.png")
        put(self.home, ".claude/file-history/project/state")
        put(self.home, f".claude/projects/test/{CLAUDE_ID}/tool-results/abc.txt")
        put(self.home, ".claude/plugins/cache/test/a/1.0.2/dist.js")
        put(self.home, ".cache/codex-runtimes/current/bin/runtime")
        extra = self.home / "personal"
        put(extra, "sessions/notes.txt")
        os.link(db, task / "work/link")
        put(self.home, ".codex/thread_history_1.sqlite-shm", days=61)
        stats = self.scan(extra)
        report = self.result["report"]
        for source, amount in report["sizes"].items():
            self.assertEqual(sum(r["amount"] for r in stats["breakdown"] if r["source"] == source), amount)
        self.assertEqual(sum(r["count"] for r in stats["breakdown"]), report["files"])
        expected = {"outputs", "working", "tools", "linked", "databases", "plugins", "history", "runtime",
                    "worktrees", "generated", "sessions", "logs", "cache", "other", "settings"}
        self.assertTrue(expected <= {r["family"] for r in stats["breakdown"]})
        self.assertEqual(self.items("codex/databases")["rows"][0]["risk"], "protected")
        self.assertEqual(self.items("shared/linked")["rows"][0]["risk"], "protected")
        self.assertEqual(len(self.items("claude/tools")["rows"]), 1)
        self.assertTrue(all(self.items(r["source"] + "/" + r["family"])["rows"] for r in stats["breakdown"]))
        for key in ("custom/other", "shared/../../..", "codex/unknown", "claude/working"):
            with self.assertRaises(Unavailable):
                self.items(key)
        with self.assertRaises(Unavailable):
            self.req("items", parent="", group="", category="codex/cache", largest=True, descending=True, offset=0)
        self.assertNotIn("personal", json.dumps(stats))

    def sessions(self, subset):
        return self.req("sessions", scope="codex", order="size", minimum=0, offset=0, query="", subset=subset)

    def test_rollout_identity_and_activity_are_measured_per_thread(self):
        record = RECORD[:-6] + "_" + CLAUDE_ID + ".jsonl.zst"
        put(self.home, record, days=70)
        put(self.home, record.replace("sessions/2026/01/02", "archived_sessions"), days=50)
        put(self.home, RECORD.replace(CODEX_ID, CLAUDE_ID), days=40)
        put(self.home, RECORD[:-6] + "_not-a-uuid.jsonl", days=70)
        stats = self.scan()
        summary = stats["sessions"]["codex"]
        self.assertEqual((summary["count"], summary["archivedCount"], summary["inactiveCount"]), (2, 1, 1))
        self.assertEqual(self.sessions("inactive")["rows"][0]["uuid"], CLAUDE_ID)
        row = self.sessions("archived")["rows"][0]
        self.assertEqual((row["uuid"], row["files"]), (CODEX_ID, 3))
        self.assertEqual(row["archived"], summary["archived"])
        self.assertGreater(row["amount"], row["archived"])
        saved = self.req("edit", id=row["id"], alias="自定义", saved=True)
        self.assertEqual(saved["insights"]["sessions"]["codex"]["archivedCount"], 0)
        self.assertEqual(self.sessions("archived")["count"], 0)
        self.assertEqual(self.req("adviceSummary")["Codex"]["待核对会话数"], 1)
        with self.assertRaises(Unavailable):
            self.sessions("stale")

    def test_reference_folders_match_ids_and_roots_without_double_counting(self):
        put(self.home, f".codex/generated_images/{CODEX_ID}/sample.png")
        put(self.home, f".codex/attachments/{CODEX_ID}/sample.txt")
        put(self.home, f".codex/generated_images/{CLAUDE_ID}/other.png")
        put(self.home, f".claude/projects/-demo/{CLAUDE_ID}/tool-results/a.txt")
        put(self.home, f".claude/file-history/{CLAUDE_ID}/v1")
        other = self.home / "other"
        put(other, f"attachments/{CODEX_ID}/unrelated.txt")
        self.lib.codex_home = other
        self.scan()
        codex = self.sessions("")["rows"][0]
        self.assertEqual({r["family"] for r in codex["related"]}, {"generated", "attachments"})
        self.assertEqual(len(codex["related"]), 2)
        self.assertEqual(codex["files"], 1)
        self.assertEqual(codex["amount"], self.result["report"]["attributed"]["codex"])
        for item in codex["related"]:
            self.assertTrue(self.lib.catalog.reveal(item["id"]).is_dir())
        claude = dict(scope="claude", order="size", minimum=0, offset=0, query="")
        session = self.req("sessions", **claude)["rows"][0]
        self.assertEqual({r["family"] for r in session["related"]}, {"tools", "history"})
        put(self.home, f".claude/projects/-different/{CLAUDE_ID}.jsonl")
        put(other, RECORD.removeprefix(".codex/"))
        self.scan()
        self.assertFalse(self.sessions("")["rows"][0]["related"])
        rows = self.req("sessions", **claude)["rows"]
        self.assertEqual([r["family"] for g in rows for r in g["related"]], ["tools"])

    def test_per_folder_advice_keeps_originals_distinct_from_previews(self):
        folder = old_task(self.home)
        master = put(folder, "work/master.psd", days=20)
        age_tree(folder, 20)
        stats = self.scan()["tasks"]
        task = self.req("timeline", offset=0)["rows"][0]
        self.assertEqual(task["roles"], {"work": "original", "tmp": "media"})
        self.assertEqual(task["temporary"], (folder / "tmp/preview.png").stat().st_blocks * 512)
        self.assertEqual(stats["temporary"], task["temporary"])
        self.assertGreaterEqual(task["composition"]["editable"], master.stat().st_blocks * 512)
        self.assertEqual(stats["originals"], task["composition"]["code"] + task["composition"]["editable"])
        self.assertFalse(self.approve.called)
        self.assertNotIn("master.psd", str(self.req("adviceSummary")))
        review = self.req("inspectTask", id=task["id"])
        reasons = {r["name"]: r["impact"] for r in review["rows"]}
        self.assertIn("建议保留", reasons["work"])
        self.assertIn("临时目录", reasons["tmp"])
        self.assertFalse(self.transfers)

    def test_no_temporary_suggestion_if_unclear_shared_pinned_or_missing_output(self):
        unknown = old_task(self.home, "unknown")
        put(unknown, "tmp/sample.dat")
        editable = old_task(self.home, "editable")
        put(editable, "tmp/movie.blend")
        shared = old_task(self.home, "linked")
        os.link(shared / "tmp/preview.png", self.home / "linked.png")
        empty = old_task(self.home, "empty", outputs=False)
        (empty / "outputs").mkdir()
        for folder in (unknown, editable, shared, empty):
            age_tree(folder, 20)
        old_task(self.home, "recent", days=1)
        stats = self.scan()["tasks"]
        self.assertEqual(stats["temporary"], 0)
        tasks = {row["name"]: row for row in self.req("timeline", offset=0)["rows"]}
        self.assertEqual(len(tasks), 5)
        self.assertEqual(tasks["editable"]["roles"]["tmp"], "original")
        self.assertEqual(tasks["unknown"]["roles"]["tmp"], "unknown")
        self.assertFalse(any(r["temporary"] for r in tasks.values()))
        review = self.req("inspectTask", id=tasks["empty"]["id"])
        self.assertTrue(all("唯一副本" in r["impact"] for r in review["rows"]))
        self.assertFalse(self.approve.called)

    def test_pin_is_persistent_invalidates_preexisting_review_and_survives_rescan(self):
        task = old_task(self.home)
        old_task(self.home, "近期", days=1)
        stats = self.scan()
        self.assertEqual((stats["tasks"]["count"], stats["tasks"]["recentCount"]), (1, 1))
        item = self.req("tasks", offset=0)["rows"][0]
        self.assertGreater(item["composition"]["code"], 0)
        review = self.req("inspectTask", id=item["id"])
        preview = self.req("previewTargets", inspection=review["token"], ids=[review["rows"][0]["id"]])
        saved = self.req("pinTask", id=item["id"], saved=True)
        self.assertEqual(saved["levels"]["all"]["danger"]["amount"], 0)
        self.assertEqual(saved["insights"]["tasks"]["pinned"], 1)
        self.assertEqual(saved["insights"]["tasks"]["temporary"], 0)
        with self.assertRaises(Unavailable):
            self.req("confirm", token=preview["token"])
        with self.assertRaises(Unavailable):
            self.req("inspectTask", id=item["id"])
        self.assertEqual(self.req("tasks", offset=0, days=7)["reviewable"], 0)
        with self.assertRaises(Unavailable):
            self.req("pinTask", id=self.items("codex/outputs")["rows"][0]["id"], saved=True)
        another = Library(self.home)
        try:
            data = another.scan(Event(), lambda _: None, None)
            self.assertEqual(data["eligible"]["taskCount"], 0)
        finally:
            another.close()
        self.scan()
        timeline = self.req("timeline", offset=0)["rows"]
        pinned = next(r for r in timeline if r["pinned"])
        self.assertEqual(pinned["name"], task.name)
        self.assertEqual(self.req("pinTask", id=pinned["id"], saved=False)["taskCount"], 1)
        self.assertFalse(self.transfers)

    def media(self, days=15):
        self.task = old_task(self.home, "合成视频", days=days)
        media = b"a" * MINIMUM
        self.copy = put(self.task, "work/copy.mp4", media)
        self.keep = put(self.task, "outputs/result.mp4", media)
        self.distinct = put(self.task, "tmp/unrelated.mp4", media[:-1] + b"b")
        age_tree(self.task, days)

    def compare(self, allow=True, scope="all"):
        return self.lib.compare_media(self.id, Event(), lambda _: None, lambda _: allow, scope=scope)

    def choose(self, result):
        rows = self.req("mediaMembers", inspection=result["token"], group=0, offset=0)["rows"]
        targets = [file["target"] for file in rows if file["target"]]
        self.assertEqual(len(targets), 1)
        return self.req("previewTargets", inspection=result["token"], ids=targets)

    def test_comparison_requires_native_consent_cancellable_never_enters_quick(self):
        self.media()
        with patch("App.media.fingerprint") as reader:
            report = self.scan()
            self.assertEqual(report["media"]["count"], 3)
            self.assertEqual(self.eligible["levels"]["all"]["safe"]["count"], 1)
            self.assertEqual(self.eligible["quick"]["all"]["count"], 1)
            with self.assertRaises(Unavailable):
                self.req("compareMedia")
            with self.assertRaises(Cancelled):
                self.compare(False)
            with self.assertRaises(Unavailable):
                self.lib.compare_media("invalid", Event(), lambda _: None, lambda _: True, scope="all")
            reader.assert_not_called()
        stop = Event()
        with self.assertRaises(Cancelled):
            self.lib.compare_media(self.id, stop, lambda _: stop.set(), lambda _: True, scope="all")
        self.assertIsNone(self.lib.comparison)
        self.assertFalse(self.transfers)

    def test_focused_compare_skips_unrelated_media_and_requires_a_same_task_pair(self):
        self.media()
        other = old_task(self.home, "另一任务", days=2)
        put(other, "work/test.png", b"a" * MINIMUM)
        put(other, "outputs/test.png", b"a" * MINIMUM)
        put(self.home, f".codex/generated_images/{CODEX_ID}/one.png", b"a" * MINIMUM)
        stats = self.scan()
        self.assertEqual(stats["media"]["count"], 6)
        self.assertEqual((stats["pairs"]["count"], stats["pairs"]["copies"]), (3, 2))
        with self.assertRaises(Unavailable):
            self.compare(scope="custom")
        result = self.compare(scope="pairs")
        self.assertEqual(result["inspected"], 3)
        self.assertEqual(self.compare(scope="all")["inspected"], 6)
        self.req("pinTask", id=self.req("tasks", offset=0)["rows"][0]["id"], saved=True)
        with self.assertRaises(Unavailable):
            self.compare(scope="pairs")

    def test_hash_proves_identical_content_only_explicit_work_copy_can_be_moved(self):
        self.media()
        self.scan()
        result = self.compare()
        self.assertEqual((result["count"], result["copies"], result["inspected"]), (1, 1, 3))
        self.assertGreater(result["selectable"], 0)
        self.assertNotIn("copy.mp4", json.dumps(result))
        self.assertNotIn("target", json.dumps(result))
        with self.assertRaises(Unavailable):
            self.req("mediaMembers", inspection=result["token"], group=1, offset=0)
        rows = self.req("mediaMembers", inspection=result["token"], group=0, offset=0)["rows"]
        keeper = rows[0]
        self.assertEqual((keeper["role"], keeper["target"]), ("outputs", ""))
        self.assertNotIn("unrelated.mp4", json.dumps(rows))
        self.assertNotIn("copy.mp4", json.dumps(self.req("adviceSummary")))
        self.assertNotIn("copy.mp4", json.dumps(self.eligible["insights"]))
        with self.assertRaises(Unavailable):
            self.req("previewTargets", inspection=result["token"], ids=[keeper["id"]])
        with self.assertRaises(Unavailable):
            self.req("preview", ids=[], work=[dict(inspection=result["token"], ids=["invalid"])])
        plan = self.choose(result)
        self.assertEqual(self.transfers, [])
        self.assertEqual(self.req("confirm", token=plan["token"])["moved"], 1)
        self.assertEqual(self.transfers, [self.copy])
        self.approve.assert_called_once()
        self.assertTrue(self.keep.exists())
        self.assertEqual(self.lib.request("history", {"offset": 0})["rows"][0]["kind"], "duplicates")

    def test_members_are_paged_before_paths_or_selection_ids_reach_the_view(self):
        self.media()
        for i in range(53):
            put(self.task, f"work/preview-{i}.mp4", b"a" * MINIMUM)
        age_tree(self.task, 25)
        self.scan()
        result = self.compare(scope="pairs")
        self.assertNotIn("path", json.dumps(result))
        self.assertNotIn("target", json.dumps(result))
        first = self.req("mediaMembers", inspection=result["token"], group=0, offset=0)
        last = self.req("mediaMembers", inspection=result["token"], group=0, offset=50)
        self.assertEqual((len(first["rows"]), first["more"], len(last["rows"]), last["more"]), (50, True, 5, False))
        self.assertEqual(len({r["id"] for r in first["rows"] + last["rows"]}), 55)
        self.assertFalse(self.transfers)

    def test_no_copy_selected_for_recent_pinned_repository_or_unrelated_outputs(self):
        self.media(days=1)
        self.scan()
        self.assertEqual(self.compare()["selectable"], 0)
        age_tree(self.task, 35)
        self.scan()
        task = self.req("tasks", offset=0)["rows"][0]
        self.req("pinTask", id=task["id"], saved=True)
        self.assertEqual(self.compare()["selectable"], 0)
        self.req("pinTask", id=task["id"], saved=False)
        git = put(self.task, "work/.git/config")
        age_tree(self.task, 35)
        self.scan()
        self.assertEqual(self.compare()["selectable"], 0)
        git.unlink()
        git.parent.rmdir()
        other = old_task(self.home, "其他")
        self.keep.rename(other / "outputs/other.mp4")
        age_tree(self.task, 35)
        self.scan()
        self.assertEqual(self.compare()["selectable"], 0)

    def test_revalidate_kept_and_selected_files_and_directory_at_confirmation(self):
        for change in ("keeper", "candidate", "repository", "parent", "new_activity"):
            with self.subTest(change=change):
                self.media()
                self.scan()
                plan = self.choose(self.compare())
                if change == "keeper":
                    self.keep.write_bytes(b"v" * MINIMUM)
                if change == "candidate":
                    self.copy.write_bytes(b"v" * MINIMUM)
                if change == "new_activity":
                    put(self.task, "tmp/active/new.txt")
                if change == "repository":
                    put(self.task, "work/.git/config")
                if change == "parent":
                    self.keep.parent.rename(self.task / "off")
                    self.keep.parent.symlink_to(self.task / "off")
                self.assertEqual(self.req("confirm", token=plan["token"])["skipped"], 1)
                self.assertEqual(self.transfers, [])
                self.task.rename(self.task.parent / change)

    def test_skip_changed_symlinks_custom_roots_and_hidden_files_without_opening(self):
        self.media()
        extra = self.home / "custom"
        media = b"d" * MINIMUM
        for folder in (extra, self.task / "work/.private", self.home / ".codex/attachments",
                       self.home / ".codex/sessions"):
            put(folder, "not-for-comparison.png", media)
        os.link(self.keep, extra / "link.mp4")
        self.assertEqual(self.scan(extra)["media"]["count"], 2)
        self.copy.unlink()
        self.copy.symlink_to(extra / "not-for-comparison.png")
        result = self.compare()
        self.assertEqual((result["inspected"], result["skipped"], result["count"]), (1, 1, 0))
        self.req("releaseMedia", inspection=result["token"])
        with self.assertRaises(Unavailable):
            self.req("mediaPage", inspection=result["token"], offset=0)
