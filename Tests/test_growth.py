"""Aggregate-only change detection and the optional Darwin metadata walker."""

import ctypes
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from App import measure
from App.changes import Location, WEEK
from App.library import Library
from App.storage import Unavailable, open_directory
from sample_data import old_task, put


class GrowthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name).resolve()
        (self.home / "Library/Application Support").mkdir(parents=True)
        self.lib = Library(self.home)
        self.addCleanup(self.lib.close)
        self.changes = self.lib.changes

    def scan(self):
        self.lib.scan(threading.Event(), lambda _: None, None)
        return self.lib.request("changes", {})

    def test_per_location_and_task_no_private_names_at_rest(self):
        folder = old_task(self.home, "Private-job")
        self.assertEqual(self.scan()["rows"], [])
        file = put(folder, "work/growth.dat", b"z" * 50000)
        rows = self.scan()["rows"]
        self.assertEqual({v["kind"] for v in rows}, {"task", "root"})
        self.assertTrue(all(v["delta"] == file.stat().st_blocks * 512 for v in rows))
        key = next(r["key"] for r in rows if r["kind"] == "task")
        page = self.lib.request("timeline", dict(snapshot=self.lib.catalog.snapshot, offset=0, focus=key))
        self.assertEqual(page["count"], 1)
        self.assertEqual(page["location"], page["rows"][0]["id"])
        self.assertNotIn("Private-job", str([tuple(r) for r in self.lib.journal.db.execute("SELECT * FROM growth")]))
        file.unlink()
        self.assertEqual(self.scan()["rows"], [])

    def test_goal_task_review_excludes_every_task_with_a_frame_group(self):
        from sample_data import age_tree, frame_run
        other = old_task(self.home, "plain")
        frames = old_task(self.home, "render")
        frame_run(frames)
        age_tree(frames, 21)
        self.scan()
        report = self.lib.request("tasks", dict(snapshot=self.lib.catalog.snapshot, offset=0,
                                                delivered=True, withoutFrames=True))
        self.assertEqual([r["name"] for r in report["rows"]], [other.name])
        info = self.lib.eligible()["insights"]
        self.assertEqual(report["amount"], info["tasks"]["withoutFrames"])
        self.assertGreater(info["pictures"]["frames"]["reviewable"], 0)
        self.assertLess(report["amount"], info["tasks"]["deliveredAmount"])
        rows = self.lib.request("timeline", dict(snapshot=self.lib.catalog.snapshot, offset=0))["rows"]
        task = next(r for r in rows if r["name"] == frames.name)
        self.assertEqual(task["frames"], info["pictures"]["frames"]["reviewable"])
        self.assertEqual(task["temporary"], 0)
        self.assertEqual(info["tasks"]["temporary"], report["rows"][0]["temporary"])
        page = self.lib.request("tasks", dict(snapshot=self.lib.catalog.snapshot, offset=0,
                                               delivered=True, temporaryOnly=True))
        self.assertEqual(page["amount"], info["tasks"]["temporary"])
        self.assertEqual(len(page["rows"]), 1)
        row = page["rows"][0]
        self.assertEqual(row["name"], other.name)
        self.assertEqual(row["files"], 1)
        self.assertEqual(set(row["composition"]), {"image"})
        self.assertLess(row["amount"], report["amount"])
        review = self.lib.request("inspectTask", dict(snapshot=self.lib.catalog.snapshot,
                                                       id=row["id"], temporaryOnly=True))
        self.assertEqual([r["name"] for r in review["rows"]], ["tmp"])
        self.assertEqual(review["rows"][0]["amount"], page["amount"])
        with self.assertRaises(Unavailable):
            self.lib.request("inspectTask", dict(snapshot=self.lib.catalog.snapshot,
                                                  id=task["id"], temporaryOnly=True))

    def test_scope_age_missing_and_spike(self):
        loc = Location(self.home, "sample", "root", "1")
        other = Location(self.home, "other", "root", "2")
        with self.changes.db:
            self.changes.record(loc, 10, now=100)
            self.changes.record(other, 200, now=101)
            self.changes.record(loc, 1024**3 + 10, now=102)
            self.assertTrue(self.changes.summary()["rows"][0]["spike"])
            self.changes.record(loc, None, now=103)
            self.assertFalse(self.changes.summary()["rows"])
            self.changes.record(loc, 200, now=104)
            self.assertEqual(self.changes.summary()["rows"][0]["delta"], 190)
            self.changes.record(loc, 123, now=WEEK + 105)
            self.assertFalse(self.changes.summary()["rows"])

    def test_monitor_disabled_until_enabled_and_only_dirty_root(self):
        folder = self.home / "Downloads"
        folder.mkdir()
        self.assertFalse(self.changes.watch_paths())
        self.lib.request("setMonitoring", {"enabled": True})
        keys = list(self.changes.watch_paths())
        self.assertEqual(len(keys), 1)
        self.changes.refresh(keys)
        p = put(folder, "local.dat", b"f" * 32)
        self.changes.refresh(["unknown"])
        self.assertEqual(self.changes.summary()["rows"], [])
        self.changes.refresh(keys)
        live, = self.changes.summary()["rows"]
        self.assertEqual(live["delta"], p.stat().st_blocks * 512)
        self.assertEqual(live["key"], "Downloads")
        self.assertTrue(live["live"])
        with patch("App.changes.measure", return_value=None):
            self.changes.refresh(keys)
        self.assertEqual(self.changes.summary()["rows"], [])
        self.lib.request("setMonitoring", {"enabled": False})
        self.assertFalse(self.changes.watch_paths())

    def test_discarded_reports_cannot_point_to_a_stale_action(self):
        for kind in ("project", "build", "app", "volume", "root", "task"):
            place = Location(self.home / kind, "sample", kind)
            self.changes.register(place)
            self.changes.record(place, 10)
            self.changes.record(place, 25)
        self.assertEqual(len(self.changes.summary()["rows"]), 6)
        self.lib.drop_disk()
        self.assertEqual(len(self.changes.summary()["rows"]), 5)
        self.lib.invalidate()
        self.assertFalse(self.changes.targets)
        self.assertFalse(self.changes.summary()["rows"])
        self.changes.record(place, 20)
        self.assertEqual(self.changes.summary()["rows"][0]["delta"], 10)

    def test_bounded_totals_darwin_and_portable_agree(self):
        folder = self.home / "root"
        a = put(folder, "dir/sample.dat", b"a" * 9000)
        b = put(folder, "目录/文件名.txt", b"b" * 1024)
        os.link(a, folder / "shared")
        (folder / "link").symlink_to(self.home)
        (self.home / "alias").symlink_to(folder)
        expected = (sum(p.stat().st_blocks * 512 for p in (a,b)), 2)
        if measure.native():
            with open_directory(folder) as fd:
                out = (ctypes.c_uint64 * 2)()
                self.assertTrue(measure.native()(fd, os.fstat(fd).st_dev, 10000, 2000, out))
                self.assertEqual(tuple(out), expected)
        self.assertEqual(measure.measure(folder), expected)
        self.assertIsNone(measure.measure(folder, limit=2))
        self.assertIsNone(measure.measure(self.home / "alias"))
        with patch("App.measure.native", return_value=None):
            self.assertEqual(measure.measure(folder), expected)
            self.assertIsNone(measure.measure(folder, timeout=0))
            self.assertIsNone(measure.measure(folder, device=-123))

    @unittest.skipUnless(os.uname().sysname == "Darwin", "requires Darwin")
    def test_event_coalescing_and_loss(self):
        from App.watch import dirty, normalized
        keys = {"a": normalized("/test/Demo"), "b": normalized("/test/DemoCopy")}
        self.assertEqual(dirty(keys, [("/test/demo/sub", 0), ("/test/demo/", 0)]), {"a"})
        self.assertEqual(dirty(keys, [("/test", 0)]), {"a", "b"})
        self.assertEqual(dirty(keys, [("/different", 2)]), {"a", "b"})
        self.assertEqual(dirty(keys, [("/different", 0)]), set())
