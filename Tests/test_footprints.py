from pathlib import Path
import tempfile
import threading
import unittest

from App.library import Library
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
