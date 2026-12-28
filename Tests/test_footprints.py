from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from App.library import Library
from App.measure import measure
from App.storage import Unavailable
from sample_data import APP_ID, app_bundle, app_data, put


class FootprintTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.app = app_bundle(self.home)
        app_data(self.home)
        self.revealed = []
        self.start()

    def start(self):
        self.lib = Library(self.home, reveal=self.revealed.append)
        self.addCleanup(self.lib.close)
        self.lib.scan(threading.Event(), lambda _: None, None)

    def call(self, op, **params):
        return self.lib.request(op, dict(snapshot=self.lib.catalog.snapshot, **params))

    def test_bundle_sizes_only_read_installed_apps_and_reuse_the_current_scan(self):
        row = self.call("applications")[0]
        self.assertNotIn("body", row)
        expected = sum(p.stat().st_blocks * 512 for p in self.app.rglob("*") if p.is_file())
        with patch("App.footprints.measure", wraps=measure) as read, \
                patch("App.footprints.library_locations", side_effect=AssertionError), \
                patch.object(self.lib.footprints, "leftovers", side_effect=AssertionError):
            sizes = self.call("appBundleSizes", ids=[row["id"]])
            self.assertEqual(sizes, [{"id": row["id"], "body": expected}])
            reopened = self.call("applications")[0]
            self.assertNotEqual(row["id"], reopened["id"])
            self.assertEqual(reopened["body"], expected)
            self.call("appBundleSizes", ids=[reopened["id"]])
            read.assert_called_once()
            self.assertEqual(read.call_args.args, (self.app,))
        self.assertFalse([r for r in self.lib.changes.rows.values() if r["kind"] == "app"])
        self.assertEqual(self.call("appSizes")["rows"][0]["body"], expected)
        put(self.app, "Contents/Resources/extra", b"x" * 16384)
        refreshed = self.call("applications", refresh=True)[0]
        self.assertNotIn("body", refreshed)
        self.assertGreater(self.call("appBundleSizes", ids=[refreshed["id"]])[0]["body"], expected)
        self.lib.scan(threading.Event(), lambda _: None, None)
        with self.assertRaises(Unavailable):
            self.call("appBundleSizes", ids=[refreshed["id"]])
        self.assertNotIn("body", self.call("applications")[0])

    def test_automatic_size_requests_are_bounded_and_use_only_live_ids(self):
        for n in range(8):
            app_bundle(self.home, f"App{n}", f"test.app{n}")
        expired = self.call("applications")[0]["id"]
        keys = [row["id"] for row in self.call("applications")]
        for ids in ([], [str(self.app)], [expired], keys, keys[:1] * 2, [True], [[]]):
            with self.subTest(ids=ids), self.assertRaises(Unavailable):
                self.call("appBundleSizes", ids=ids)
        with self.assertRaises(Unavailable):
            self.call("applications", refresh=1)
        first = self.lib.footprints.bundle_sizes(keys[:8], seconds=0)
        self.assertEqual([row["id"] for row in first], keys[:1])
        self.assertTrue(first[0]["body"])

    def test_unreadable_changed_and_zero_byte_sizes_are_distinct(self):
        app_bundle(self.home, "Another", "test.another")
        keys = [row["id"] for row in self.call("applications")]
        with patch("App.footprints.measure", side_effect=[None, (0, 0)]):
            rows = self.call("appBundleSizes", ids=keys)
        self.assertEqual([row["body"] for row in rows], [None, 0])
        another, paper = self.call("applications")
        self.assertNotIn("body", another)
        self.assertEqual(paper["body"], 0)
        self.app.rename(self.home / "outside.app")
        changed = self.call("appBundleSizes", ids=[paper["id"]])
        self.assertIsNone(changed[0]["body"])

    def test_exact_associations_only(self):
        self.call("applications")
        row = self.call("appSizes")["rows"][0]
        self.assertTrue(row["complete"] and row["body"])
        self.assertEqual(len(row["parts"]), 3)
        self.assertEqual(row["related"], sum(p["amount"] for p in row["parts"]))
        put(self.home, "Library/Caches/" + APP_ID + "/more", b"a" * 8192)
        revised = self.call("appSizes")["rows"][0]
        change = self.lib.changes.summary()["rows"][0]
        self.assertEqual(change["kind"], "app")
        self.assertEqual(revised["related"] - row["related"], change["delta"])

    def test_missing_bundle_discovery_survives_reopen_and_never_enables_removal(self):
        self.call("applications")
        self.app.rename(self.home / "elsewhere.app")
        self.start()
        self.assertFalse(self.call("applications"))
        result = self.call("appSizes")
        self.assertEqual(len(result["leftovers"]), 3)
        key = result["leftovers"][0]["id"]
        with self.assertRaises(Unavailable):
            self.call("inspectApp", id=key)
        self.call("revealLeftover", id=key)
        self.assertTrue(self.revealed[0].is_relative_to(self.home))
        self.revealed[0].rename(self.home / "changed")
        self.revealed[0].symlink_to(self.home / "changed")
        with self.assertRaises(Unavailable):
            self.call("revealLeftover", id=key)
        app_bundle(self.home)
        self.call("applications")
        self.assertFalse(self.call("appSizes")["leftovers"])

    def test_ambiguous_and_unknown_locations_are_not_attributed(self):
        other = app_bundle(self.home, name="Copy")
        put(self.home, "Library/Caches/other.app/stuff")
        self.call("applications")
        rows = self.call("appSizes")["rows"]
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(not row["complete"] and not row["related"] for row in rows))
        self.app.rename(self.home / "one")
        other.rename(self.home / "two")
        self.call("applications")
        self.assertFalse(self.call("appSizes")["leftovers"])

    def test_limited_stats_never_become_baselines(self):
        self.call("applications")
        self.assertTrue(self.lib.footprints.collect(seconds=0)["limited"])
        cache = self.home / "Library/Caches" / APP_ID
        cache.rename(self.home / "outside")
        cache.symlink_to(self.home / "outside")
        self.assertFalse(self.call("appSizes")["rows"][0]["complete"])
        self.assertFalse([r for r in self.lib.changes.rows.values() if r["kind"] == "app"])

    def test_size_batches_resume_without_repeating_or_accepting_old_tokens(self):
        app_bundle(self.home, "Another", "org.example.another")
        self.call("applications")
        first = self.lib.footprints.collect(batch=1)
        self.assertTrue(first["cursor"])
        self.assertEqual(first["scanned"], 1)
        done = self.call("appSizes", cursor=first["cursor"])
        self.assertEqual(done["scanned"], 2)
        self.assertFalse(done["cursor"])
        self.assertNotEqual(first["rows"][0]["id"], done["rows"][0]["id"])
        with self.assertRaises(Unavailable):
            self.call("appSizes", cursor=first["cursor"])
        old = self.lib.footprints.collect(batch=1)
        self.call("applications")
        with self.assertRaises(Unavailable):
            self.call("appSizes", cursor=old["cursor"])

    def test_codex_requires_signature_even_for_special_profile_association(self):
        app_bundle(self.home, "Codex", "com.openai.codex")
        put(self.home, ".codex/anonymous")
        self.lib.applications.verify_codex = lambda _: False
        self.call("applications")
        before = self.call("appSizes")["rows"][0]
        self.assertFalse(before["complete"])
        self.assertFalse(before["related"])
        self.lib.applications.verify_codex = lambda _: True
        self.assertGreater(self.call("appSizes")["rows"][0]["related"], 0)
