"""Disposable picture runs. No real account, image folder, model, or Trash calls."""

import base64
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from App.library import Library
from App.media import MediaFile
from App.pictures import runs
from App.storage import Cancelled, Unavailable
from App.targets import execute_targets
from App.thumbnails import thumbnail
from sample_data import (CACHE, CLAUDE_ID, CODEX_ID, RECORD, age_tree, frame_run, old_task,
                         picture_samples, populate, put, sample_png)


class RecognitionTests(unittest.TestCase):
    def groups(self, names, signal=None):
        files = [(name, MediaFile(i, ("", 1, 0), 512, "work", ())) for i, name in enumerate(names)]
        return list(runs(files, signal or Event()))

    def test_numeric_field_before_other_digits_padding_and_gaps(self):
        names = [f"shot3.{i:04}_v2-1920x1080.pgm" for i in reversed(range(1, 64)) if i != 32]
        groups = self.groups(names)
        self.assertEqual([r.name for r in groups], ["shot3.0001…0031_v2-1920x1080.pgm",
                                                    "shot3.0033…0063_v2-1920x1080.pgm"])
        self.assertEqual(groups[0].samples, (0, 15, 30))
        self.assertEqual(groups[0].amount, 31 * 512)
        self.assertEqual([names[item.node] for item in groups[0].items], sorted(names)[:31])
        self.assertFalse(self.groups(["x" + str(i) + ".jpeg" for i in range(29)]))
        self.assertFalse(self.groups([f"frame-{i:04}.pgm" for i in range(30)] + ["frame-1.pgm"]))
        signal = Event()
        signal.set()
        with self.assertRaises(Cancelled):
            self.groups(names, signal)

    def test_distinct_formats_and_grid_are_never_double_counted(self):
        names = [f"scene{i}-{j}.png" for i in range(32) for j in range(30)]
        groups = self.groups(names)
        self.assertEqual(len(groups), 30)
        self.assertEqual(sum(g.amount for g in groups), 512 * len(names))
        self.assertEqual(len({x.node for g in groups for x in g.items}), len(names))
        self.assertFalse(self.groups([f"i{i}.{'jpg' if i % 2 else 'png'}" for i in range(60)]))

    def test_local_decoder_redraws_8_and_16_bit_and_strips_source_metadata(self):
        for raw, ext in ((b"P5\n4 3\n255\n" + bytes(range(12)), "pgm"),
                         (b"P5\n4 3\n65535\n" + bytes(range(24)), "pgm"),
                         (b"P2\n4 3\n5\n1 2 3 4 5 1 1 2 3 2 1 0\n", "pgm"),
                         (sample_png(size=520), "png")):
            preview = thumbnail(raw, ext, False)
            self.assertEqual(preview["width"], 4 if ext == "pgm" else 520)
            self.assertTrue(preview["src"].startswith("data:image/jpeg;base64,"))
            jpeg = base64.b64decode(preview["src"].split(",")[1])
            self.assertTrue(jpeg.startswith(b"\xff\xd8"))
            self.assertNotIn(b"sample-private-metadata", jpeg)
            self.assertLessEqual(thumbnail(jpeg, "jpg", False)["width"], 256)
        for raw, ext in ((b"not an image", "png"), (b"<svg></svg>", "jpg"), (sample_png(), "pgm")):
            with self.assertRaises(Unavailable):
                thumbnail(raw, ext, False)


class PictureTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        populate(self.home)
        self.moves = []
        self.confirm = Mock(return_value=True)
        self.idle = Mock(return_value=True)
        self.lib = Library(self.home, confirm=self.confirm, target_mover=self.move)
        self.addCleanup(self.lib.close)

    def fake_move(self, path, _):
        self.assertTrue(path.is_relative_to(self.home))
        self.moves.append(path)
        return "moved", "仅测试", str(self.home / "test-trash" / path.name)

    def move(self, review, selected, record):
        execute_targets(review, selected, record, check_idle=self.idle, move=self.fake_move)

    def scan(self, extra=None):
        result = self.lib.scan(Event(), lambda _: None, extra)
        self.snapshot = result["report"]["snapshot"]
        self.eligible = result["eligible"]
        return self.eligible["insights"]["pictures"]

    def req(self, op, **args):
        return self.lib.request(op, dict(snapshot=self.snapshot, **args))

    def open(self, category="frames", offset=0):
        self.page = self.req("picturePage", category=category, offset=offset)
        return self.page["rows"]

    def preview(self, row, index=0, large=False):
        return self.req("pictureThumbnail", page=self.page["token"], id=row["id"], index=index, large=large)

    def sample(self, row):
        for index in row["samples"]:
            self.assertIn("src", self.preview(row, index))
        return row["id"]

    def prepare(self, *keys):
        return self.req("previewPictures", page=self.page["token"], ids=list(keys))

    def ready(self):
        self.task = old_task(self.home, days=1)
        self.files = frame_run(self.task)
        self.scan()
        self.group = self.open()[0]
        return self.prepare(self.sample(self.group))

    def generated(self, uuid=CLAUDE_ID, name="draft.png", data=None, days=10):
        return put(self.home, f".codex/generated_images/{uuid}/{name}", data or sample_png(), days=days)

    def test_browsing_frames_keeps_only_required_sample_state_and_does_not_select(self):
        picture_samples(self.home)
        self.scan()
        group = self.open()[0]
        for index in range(group["count"]):
            if index not in group["samples"]:
                self.assertIn("src", self.preview(group, index))
        self.assertFalse(self.lib.pictures.seen)
        with self.assertRaises(Unavailable):
            self.prepare(group["id"])
        self.sample(group)
        self.assertEqual(len(self.lib.pictures.seen), 3)
        self.assertFalse(self.moves)
        self.confirm.assert_not_called()

    def test_scan_is_metadata_only_no_double_counting_no_image_inputs_to_agent(self):
        task = picture_samples(self.home)
        with patch("App.picture_review.checked_stream", side_effect=AssertionError), \
                patch("App.picture_review.thumbnail", side_effect=AssertionError):
            summary = self.scan()
            groups = self.open()
            stats = self.req("adviceSummary")
        self.assertEqual([g["count"] for g in groups], [64, 36])
        self.assertEqual([g["recent"] for g in groups], [True, True])
        self.assertFalse(groups[0]["reason"])
        self.assertEqual(self.lib.catalog.reveal(groups[0]["output"]), task / "outputs")
        self.assertIn("停写", groups[1]["reason"])
        self.assertEqual(summary["frames"]["reviewable"], groups[0]["amount"])
        self.assertEqual(summary["frames"]["amount"], sum(g["amount"] for g in groups))
        self.assertEqual(summary["generated"]["count"], 14)
        self.assertEqual(stats["Codex"]["连续图片组数"], 2)
        self.assertEqual(stats["Codex"]["可供预览的生成图片数"], 14)
        self.assertTrue(all(type(n) in (float, int) for group in stats.values() for n in group.values()))
        self.assertNotIn(task.name, json.dumps(stats, ensure_ascii=False))
        self.assertNotIn(CLAUDE_ID, str(stats))
        self.assertNotIn("clip_", str(self.eligible["insights"]))
        self.assertEqual(self.eligible["levels"]["all"]["safe"]["count"], 1)
        self.assertEqual(self.eligible["taskCount"], 0)
        self.assertEqual(sum(v["amount"] for v in self.eligible["levels"]["all"].values()),
                         sum(self.lib.catalog.sizes.values()))
        self.assertEqual(self.req("timeline", offset=0)["rows"][0]["composition"]["image"],
                         summary["frames"]["amount"] + (task / "tmp/preview.png").stat().st_blocks * 512)

    def test_outputs_links_custom_paths_dependencies_and_incomplete_scans_are_guarded(self):
        task = old_task(self.home)
        frame_run(task, 30)
        for part in ("outputs", "work/outputs", "work/.git", "work/.hidden", "tmp/node_modules/lib"):
            frame_run(task, 30, pattern=part + "/clip_{:04}.pgm")
        frame_run(task, 31, pattern="tmp/valid/keep_{:04}.pgm")
        external = self.home / "custom"
        frame_run(external, 30)
        os.symlink(task / "outputs", task / "tmp/export")
        linked = self.generated()
        os.link(linked, task / "outputs/hardlink.png")
        self.generated(name="alias.png").rename(task / "tmp/target.png")
        os.symlink(task / "tmp/target.png", linked.with_name("link.png"))
        self.generated(uuid="not-a-valid-id")
        self.generated(name="nested/unsafe.png")
        stats = self.scan(external)
        self.assertEqual(stats["generated"]["count"], 0)
        self.assertEqual(stats["frames"]["count"], 61)
        rows = self.open()
        self.assertFalse(rows[0]["reason"])
        self.assertTrue(rows[1]["reason"])
        with self.assertRaises(Unavailable):
            self.prepare(self.sample(rows[1]))
        self.lib.codex_home = task / "tmp"
        self.assertEqual(self.scan()["frames"]["count"], 30)
        self.lib.codex_home = None
        self.assertEqual(self.scan(task / "tmp")["frames"]["count"], 30)
        with patch("App.pictures.MAX_IMAGES", 30):
            limited = self.scan()
            self.assertTrue(limited["limited"])
            self.assertEqual(limited["frames"]["reviewable"], 0)

    def test_only_current_page_and_exact_samples_can_be_selected(self):
        task = old_task(self.home, days=1)
        frame_run(task)
        frame_run(task, 31, pattern="tmp/x{:03}.pgm")
        self.generated()
        self.scan()
        first, second = self.open()
        for idx in (0, 32):
            self.preview(first, idx)
        with self.assertRaises(Unavailable):
            self.prepare(first["id"])
        for field in ({"index": True}, {"index": 64}, {"id": first["reveal"]}, {"path": "foo"}, {"page": "stale"}):
            args = dict(page=self.page["token"], id=first["id"], large=False, index=0)
            args.update(field)
            with self.assertRaises(Unavailable):
                self.req("pictureThumbnail", **args)
        a, b = self.sample(first), self.sample(second)
        for keys in ([], [a, b], [a, a], [first["reveal"]], [{}]):
            with self.assertRaises(Unavailable):
                self.prepare(*keys)
        plan = self.prepare(a)
        inspection = self.lib.inspection
        self.assertEqual(list(plan), ["token"])
        with self.assertRaises(Unavailable):
            self.req("previewTargets", inspection=inspection.token, ids=[inspection.targets[0].token])
        plan = self.prepare(a)
        old = self.page["token"]
        generated = self.open("generated")[0]
        self.req("releasePictures", page=old)
        self.sample(generated)
        with self.assertRaises(Unavailable):
            self.prepare(a)
        with self.assertRaises(Unavailable):
            self.req("confirm", **plan)
        self.req("releasePictures", page=self.page["token"])
        with self.assertRaises(Unavailable):
            self.preview(generated)
        self.assertFalse(self.moves)
        self.confirm.assert_not_called()

    def test_quiet_run_in_recent_work_with_shared_siblings_single_confirmation_and_receipts(self):
        task = picture_samples(self.home)
        self.scan()
        row, busy = self.open()
        with self.assertRaises(Unavailable):
            self.prepare(self.sample(busy))
        key = self.sample(row)
        self.confirm.return_value = False
        plan = self.prepare(key)
        self.assertFalse(self.req("confirm", **plan))
        self.assertEqual(self.moves, [])
        with self.assertRaises(Unavailable):
            self.req("confirm", **plan)
        self.confirm.return_value = True
        plan = self.prepare(key)
        # Other activity in the same directory, the task and outputs must not
        # veto a stable, independent sequence or leak into its selection.
        put(task, "work/frames/report.txt")
        put(task, "tmp/unrelated.pgm")
        put(task, "outputs/final.txt")
        updates = []
        result = self.lib.request("confirm", dict(snapshot=self.snapshot, **plan),
                                  picture_progress=lambda done, count: updates.append((done, count)))
        self.assertEqual(updates, [(0, 64), (50, 64), (64, 64)])
        self.assertEqual((result["moved"], result["amount"]), (64, row["amount"]))
        self.assertEqual(self.moves, sorted((task / "work/frames").glob("*.pgm")))
        self.assertTrue((task / "work/shared.png").samefile(task / "outputs/export.png"))
        self.assertEqual(len(self.confirm.call_args.args[0]), 64)
        self.assertTrue(all(x["kind"] == "frame" for x in self.confirm.call_args.args[0]))
        self.assertTrue((self.home / CACHE).exists())
        op, count = self.lib.journal.db.execute("SELECT op, count(*) FROM receipts GROUP BY op").fetchone()
        self.assertEqual(count, 64)
        self.assertEqual(len(self.lib.request("receipts", dict(op=op, offset=50))["rows"]), 14)

    def test_freshly_changed_unsampled_frame_halts_whole_group(self):
        plan = self.ready()
        self.files[10].write_bytes(b"new")
        self.assertEqual(self.req("confirm", **plan)["skipped"], 64)
        self.assertFalse(self.moves)

    def test_new_number_during_confirmation_halts_group(self):
        plan = self.ready()
        frame_run(self.task, start=65, count=1, days=0)
        self.assertEqual(self.req("confirm", **plan)["skipped"], 64)
        self.assertFalse(self.moves)

    def test_new_hardlink_to_outputs_halts_group(self):
        plan = self.ready()
        os.link(self.files[24], self.task / "outputs/final.pgm")
        self.assertEqual(self.req("confirm", **plan)["skipped"], 64)
        self.assertFalse(self.moves)

    def test_replaced_output_directory_halts_group(self):
        plan = self.ready()
        (self.task / "outputs").rename(self.task / "outputs2")
        (self.task / "outputs").mkdir()
        self.assertEqual(self.req("confirm", **plan)["skipped"], 64)
        self.assertFalse(self.moves)

    def test_pin_invalidates_open_review_and_all_unconsumed_plans(self):
        plan = self.ready()
        row = self.req("timeline", offset=0)["rows"][0]
        result = self.req("pinTask", id=row["id"], saved=True)
        self.assertEqual(result["insights"]["pictures"]["frames"]["reviewable"], 0)
        with self.assertRaises(Unavailable):
            self.req("confirm", **plan)
        group = self.open()[0]
        self.assertIn("已保留", group["reason"])
        with self.assertRaises(Unavailable):
            self.prepare(self.sample(group))
        self.confirm.assert_not_called()

    def test_batched_busy_or_incomplete_idle_check_stops_before_first_move(self):
        for busy in ({5}, None):
            plan = self.ready()
            with patch("App.targets.busy_files", return_value=busy) as check:
                self.lib.target_mover = lambda *args: execute_targets(*args, move=self.fake_move)
                self.assertEqual(self.req("confirm", **plan)["skipped"], 64)
            check.assert_called_once_with(self.files)
            self.assertFalse(self.moves)

    @unittest.skipUnless(Path("/usr/sbin/lsof").is_file(), "requires macOS lsof")
    def test_real_open_descriptor_blocks_all_files_in_a_run(self):
        self.lib.target_mover = lambda *args: execute_targets(*args, move=self.fake_move)
        plan = self.ready()
        with self.files[7].open("rb"):
            self.assertEqual(self.req("confirm", **plan)["skipped"], len(self.files))
        self.assertFalse(self.moves)
        self.scan()
        again = self.prepare(self.sample(self.open()[0]))
        self.assertEqual(self.req("confirm", **again)["moved"], len(self.files))

    def test_change_during_move_stops_remaining_items(self):
        plan = self.ready()

        def mutate(path, info):
            self.files[1].write_bytes(b"later")
            return self.fake_move(path, info)

        self.lib.target_mover = lambda *args: execute_targets(*args, move=mutate, check_idle=self.idle)
        result = self.req("confirm", **plan)
        self.assertEqual((result["moved"], result["skipped"]), (1, 63))
        self.assertEqual(self.moves, self.files[:1])

    def test_symlink_substitution_before_preview_and_reuse_after_scan_are_rejected(self):
        task = old_task(self.home, days=1)
        files = frame_run(task)
        self.scan()
        row = self.open()[0]
        files[0].rename(files[0].with_name("moved"))
        files[0].symlink_to(task / "outputs/booklet.pdf")
        with patch("App.picture_review.thumbnail", side_effect=AssertionError):
            self.assertIn("变化", self.preview(row)["reason"])
        with self.assertRaises(Unavailable):
            self.prepare(row["id"])
        self.scan()
        with self.assertRaises(Unavailable):
            self.preview(row)

    def test_generated_pictures_require_individual_previews_and_preserve_pins_and_recent_work(self):
        path = self.generated()
        self.generated(name="second.png")
        self.generated(name="active.png", days=0)
        self.generated(uuid=CODEX_ID, name="pinned.png")
        self.generated(name="invalid.png", data=b"invalid")
        self.scan()
        group = self.req("sessions", scope="codex", order="size", minimum=0, offset=0, query="")["rows"][0]
        self.req("edit", id=group["id"], alias="", saved=True)
        rows = {row["name"]: row for row in self.open("generated")}
        self.assertIn("保留", rows["pinned.png"]["reason"])
        self.assertIn("写入", rows["active.png"]["reason"])
        for name in ("active.png", "pinned.png"):
            with self.assertRaises(Unavailable):
                self.prepare(self.sample(rows[name]))
        self.assertIn("reason", self.preview(rows["invalid.png"]))
        key = self.sample(rows["draft.png"])
        for ids in ([key, rows["second.png"]["id"]], [key, key], [rows["invalid.png"]["id"]]):
            with self.assertRaises(Unavailable):
                self.prepare(*ids)
        plan = self.prepare(key)
        self.assertEqual(self.req("confirm", **plan)["moved"], 1)
        self.assertEqual(self.moves, [path])
        self.assertTrue((self.home / RECORD).exists())

    def test_over_limit_file_is_not_opened(self):
        self.generated()
        self.scan()
        row = self.open("generated")[0]
        with patch("App.picture_review.MAX_INPUT", 1), patch("App.picture_review.checked_stream") as stream:
            self.assertIn("reason", self.preview(row))
            stream.assert_not_called()
        with self.assertRaises(Unavailable):
            self.prepare(row["id"])

    def test_session_and_output_filters_match_their_card_totals(self):
        put(self.home, RECORD, days=40)
        archived = RECORD.replace("sessions/2026/01/02", "archived_sessions")
        put(self.home, archived, days=31)
        put(self.home, archived.replace(CODEX_ID, CLAUDE_ID), days=45)
        put(self.home, RECORD.replace(CODEX_ID, CLAUDE_ID), days=2)
        old_task(self.home, name="has-output")
        empty = old_task(self.home, name="empty", outputs=False)
        (empty / "outputs").mkdir()
        age_tree(empty, 17)
        self.scan()
        stats = self.eligible["insights"]
        page = self.req("sessions", scope="codex", order="size", query="", minimum=0, offset=0, subset="dormant")
        self.assertEqual([r["uuid"] for r in page["rows"]], [CODEX_ID])
        self.assertEqual(stats["sessions"]["codex"]["dormant"], page["rows"][0]["amount"])
        for delivered, name in ((True, "has-output"), (False, "empty")):
            rows = self.req("tasks", offset=0, delivered=delivered)
            self.assertEqual([r["name"] for r in rows["rows"]], [name])
            amount = stats["tasks"]["deliveredAmount"]
            self.assertEqual(rows["amount"], amount if delivered else stats["tasks"]["amount"] - amount)
        for invalid in ("", None, 1):
            with self.assertRaises(Unavailable):
                self.req("tasks", offset=0, delivered=invalid)
