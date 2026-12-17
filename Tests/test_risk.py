"""Risk partition, startup cache selection and one-click safety on disposable data."""

import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import Mock, patch

from App import safe_cleanup
from App.cleanup import busy_files, execute
from App.library import Library
from App.storage import Unavailable, roots
from sample_data import CACHE, CLAUDE_ID, DEBUG, RECORD, ROTATION, age_tree, old_task, populate, put


BROWSER = "Library/Caches/Codex/Default"
CACHE_2 = BROWSER + "/Cache/Cache_Data/0123456789abcdef_1"
JS = BROWSER + "/Code Cache/js/abcdef1234567890_0"
WASM = BROWSER + "/Code Cache/wasm/abcdef1234567890_s"
NETWORK = "Library/Caches/com.openai.codex/fsCachedData/" + CLAUDE_ID


class RiskTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        populate(self.home)
        self.confirm = Mock(return_value=False)
        self.progress = Mock()
        self.busy = set()
        self.moved = []
        self.library = Library(self.home, confirm=self.confirm, mover=self.mover)
        self.addCleanup(self.library.close)

    def mover(self, plan, selected, record):
        def simulate(path, _):
            assert path.is_relative_to(self.home)
            target = self.home / ("trash-" + str(len(self.moved)))
            path.rename(target)
            self.moved.append(path)
            return "moved", "已核对", str(target)
        execute(plan, selected, record, checker=lambda _: self.busy, move=simulate)

    def boot(self):
        return self.library.request("boot", {})["quick"]

    def scan(self, extra=None):
        return self.library.scan(Event(), lambda _: None, extra)

    def request(self, op, **values):
        return self.library.request(op, dict(snapshot=self.library.catalog.snapshot, **values))

    def files(self):
        rows = self.request("items", parent="", group="", largest=True, descending=True, offset=0)["rows"]
        return {row["path"][2:]: row["risk"] for row in rows}

    def history(self):
        return [row for row in self.library.request("history", {"offset": 0})["rows"] if row["type"] == "move"]

    def assert_partition(self, result):
        report = result["report"]
        levels = result["eligible"]["levels"]
        for scope, tiers in levels.items():
            self.assertEqual(set(tiers), {"safe", "caution", "danger", "protected"})
            self.assertTrue(all(min(row.values()) >= 0 for row in tiers.values()))
            size = sum(report["sizes"].values()) if scope == "all" else report["sizes"][scope]
            self.assertEqual(sum(t["amount"] for t in tiers.values()), size)
            retained = [r for r in result["eligible"]["retained"] if scope == "all" or scope == r["source"]]
            for key in ("count", "amount"):
                self.assertEqual(tiers["protected"][key], sum(r[key] for r in retained))
        self.assertEqual(sum(t["count"] for t in levels["all"].values()), report["files"])

    def test_startup_and_index_agree_without_reading_content(self):
        names = (CACHE, CACHE_2, JS, WASM, NETWORK)
        for name in names[1:]:
            put(self.home, name, days=2)
        put(self.home, BROWSER + "/Cache/Cache_Data/index", days=120)
        with patch("builtins.open", side_effect=AssertionError("file content read")):
            early = self.boot()
            self.assertIsNone(self.library.catalog)
            result = self.scan()
        self.assert_partition(result)
        eligible = result["eligible"]
        self.assertEqual(early, eligible["quick"])
        self.assertEqual(set(early), {"all", "codex"})
        self.assertEqual(early["all"]["count"], len(names))
        self.assertEqual(early["all"]["amount"], sum((self.home / name).stat().st_blocks * 512 for name in names))
        self.assertEqual(set(early["all"]), {"count", "amount", "token"})
        self.assertEqual({name for name, level in self.files().items() if level == "safe"}, set(names))
        # The same click is valid across completion of an identical first scan.
        self.library.clean_safe(early["all"]["token"], self.progress)
        self.assertEqual(set(self.moved), {self.home / n for n in names})
        self.confirm.assert_not_called()
        self.assertTrue((self.home / ROTATION).exists())

    def test_common_cache_leaves_are_explicit_and_separate_from_agent_advice(self):
        self.scan()
        before = self.request("adviceSummary")
        self.library.invalidate()
        leaves = [
            "Library/Caches/Google/Chrome/Default/Cache/Cache_Data",
            "Library/Caches/Microsoft Edge/Default/Cache/Cache_Data",
            "Library/Caches/BraveSoftware/Brave-Browser/Default/Cache/Cache_Data",
            "Library/Application Support/Code/Cache/Cache_Data",
            "Library/Application Support/Code/Code Cache/js",
            "Library/Application Support/Cursor/Code Cache/wasm",
        ]
        good = [put(self.home, leaf + "/123456789abcdef0_0", days=2) for leaf in leaves]
        others = [put(self.home, leaves[0] + "/index", days=2),
                  put(self.home, leaves[0] + "/child/123456789abcdef0_0", days=2),
                  put(self.home, leaves[0] + "/123456789abcdef0_s"),
                  put(self.home, leaves[0] + "/notes.pdf", days=30),
                  put(self.home, "Downloads/123456789abcdef0_0", days=2),
                  put(self.home, "Library/Application Support/Code/User/123456789abcdef0_0", days=30)]
        link = put(self.home, leaves[1] + "/0123456789abcdef_s", days=5)
        os.link(link, self.home / "backup")
        others.append(link)
        (self.home / leaves[1] / "9999999999999999_0").symlink_to(others[0])
        early = self.boot()
        result = self.scan()
        self.assert_partition(result)
        self.assertEqual(early, result["eligible"]["quick"])
        self.assertEqual(early["all"]["count"], 1 + len(good))
        self.assertEqual(early["shared"]["count"], len(good))
        self.assertEqual(self.request("adviceSummary"), before)
        self.assertFalse(self.request("sessions", scope="search", order="size", query="Chrome",
                                      minimum=0, offset=0)["rows"])
        eligible = self.request("candidates", source="shared", offset=0, level="safe")
        self.assertEqual({Path(t["path"]) for t in eligible["rows"]}, set(good))
        self.assertNotIn("~/" + str(others[1].relative_to(self.home)), {r["path"] for r in self.request(
            "items", parent="", group="", largest=True, descending=True, offset=0)["rows"]})
        result = self.library.clean_safe(early["shared"]["token"], self.progress)
        self.assertEqual(result["moved"], len(good))
        self.assertEqual(set(self.moved), set(good))
        self.assertTrue(all(path.exists() for path in others))
        self.assertTrue((self.home / CACHE).exists())

    def test_regular_desktop_without_agents_has_a_real_safe_action(self):
        for name in (".codex", ".claude", "Library/Application Support/Codex"):
            (self.home / name).rename(self.home / ("disabled-" + Path(name).name))
        app = put(self.home, "Library/Application Support/Cursor/Code Cache/js/1122334455667788_1", days=2)
        kept = put(self.home, "Library/Caches/App/Cache/Cache_Data/1122334455667788_1", days=3)
        early = self.boot()
        result = self.scan()
        self.assert_partition(result)
        self.assertEqual(early["all"]["count"], 1)
        self.assertEqual(early, result["eligible"]["quick"])
        self.library.clean_safe(early["all"]["token"], self.progress)
        self.assertEqual(self.moved, [app])
        self.assertTrue(kept.exists())

    def test_early_action_single_use_and_no_path_or_id_api(self):
        early = self.boot()
        token = early["all"]["token"]
        with self.assertRaises(Unavailable):
            self.library.request("cleanSafe", dict(ticket=token, paths=[ROTATION]))
        with self.assertRaises(Unavailable):
            self.library.clean_safe("not-issued", self.progress)
        self.assertEqual(self.history(), [])
        result = self.library.clean_safe(token, self.progress)
        self.assertEqual((result["moved"], result["skipped"]), (1, 0))
        for scope in ("all", "codex"):
            with self.assertRaises(Unavailable):
                self.library.clean_safe(early[scope]["token"], self.progress)
        self.assertEqual(self.boot(), {})
        self.assertEqual(self.moved, [self.home / CACHE])
        self.assertEqual(len(self.history()), 1)
        self.assertTrue(all((self.home / p).is_file() for p in [DEBUG, RECORD, ROTATION, ".codex/config.toml"]))

    def test_changed_list_rejects_stale_tickets_even_for_same_size(self):
        early = self.boot()
        (self.home / CACHE).unlink()
        put(self.home, JS, days=3)
        result = self.scan()
        with self.assertRaises(Unavailable):
            self.library.clean_safe(early["all"]["token"], self.progress)
        token = result["eligible"]["quick"]["all"]["token"]
        self.scan()
        with self.assertRaises(Unavailable):
            self.library.clean_safe(token, self.progress)
        self.assertEqual(self.moved, [])
        self.assertEqual(self.history(), [])

    def test_misleading_names_recent_files_links_and_empty_files_are_protected(self):
        for name in (".codex/cache/abcdef1234567890_0", ".codex/auth.json", ".claude/cache/session.json",
                     "Library/Caches/Codex/Code Cache/js/abcdef1234567890_0",
                     BROWSER + "/Cache/Cache_Data/notes.md", JS + ".json", NETWORK + ".txt",
                     BROWSER + "/Code Cache/other/abcdef1234567890_0"):
            put(self.home, name, days=365)
        os.link(put(self.home, CACHE_2, days=8), self.home / ".codex/linked")
        put(self.home, WASM, b"", days=8)
        put(self.home, JS, days=0)
        (self.home / CACHE).unlink()
        (self.home / CACHE).symlink_to(self.home / RECORD)
        self.assertEqual(self.boot(), {})
        result = self.scan()
        self.assert_partition(result)
        self.assertEqual(result["eligible"]["levels"]["all"]["safe"], {"count": 0, "amount": 0})
        self.assertNotIn("safe", self.files().values())
        self.assertEqual(self.request("candidates", level="safe", offset=0)["rows"], [])
        self.assertEqual(self.request("candidates", level="caution", offset=0)["count"], 2)
        with self.assertRaises(Unavailable):
            self.request("candidates", level="protected", offset=0)

    def test_every_measured_file_has_one_level_including_custom_and_held_work(self):
        task = old_task(self.home)
        recent = old_task(self.home, "recent", days=2)
        held = old_task(self.home, "repository")
        put(held, "work/.git/config")
        age_tree(held, 21)
        shared = old_task(self.home, "shared")
        os.link(shared / "work/notes.md", shared / "work/copy")
        age_tree(shared, 21)
        extra = self.home / "other"
        put(extra, CACHE, days=30)
        put(self.home, ".codex/skills/README.md", days=100)
        result = self.scan(extra)
        self.assert_partition(result)
        levels = result["eligible"]["levels"]
        self.assertEqual(levels["all"]["danger"]["count"], 5)
        self.assertEqual(levels["claude"]["danger"]["count"], 0)
        self.assertEqual(levels["claude"]["caution"]["count"], 1)
        self.assertEqual(levels["codex"]["safe"]["count"], 1)
        self.assertEqual(levels["codex"]["caution"]["count"], 1)
        labels = self.files()
        self.assertEqual(len(labels), result["report"]["files"])
        for path in (task / "outputs/booklet.pdf", held / "work/notes.md", recent / "tmp/preview.png",
                     shared / "work/drafts/layout.py", extra / CACHE, self.home / ".codex/skills/README.md"):
            self.assertEqual(labels[str(path.relative_to(self.home))], "protected")
        self.assertEqual(labels[str((task / "work/notes.md").relative_to(self.home))], "danger")
        self.assertEqual(labels[ROTATION], "caution")
        self.assertEqual(labels[CACHE], "safe")
        self.assertEqual(labels[RECORD], "protected")
        rows = {r["key"]: r for r in result["report"]["roots"]}
        self.assertEqual(rows["codex"]["risk"], "mixed")
        self.assertEqual(rows["work"]["risk"], "mixed")
        self.assertEqual(rows["extra"]["risk"], "protected")
        self.assertEqual(rows["desktop"]["risk"], "safe")
        folders = self.request("items", parent=rows["codex"]["id"], group="", largest=False,
                               descending=True, offset=0)["rows"]
        folders = {r["name"]: r["risk"] for r in folders}
        self.assertEqual(folders["log"], "caution")
        self.assertEqual(folders["sessions"], "protected")
        self.assert_partition(self.scan(self.home / ".codex"))

    def test_preserved_sessions_update_levels_and_member_labels(self):
        result = self.scan()
        self.assertEqual(self.files()[DEBUG], "caution")
        session = self.request("sessions", scope="claude", order="recent", query="", minimum=0, offset=0)["rows"][0]
        after = self.request("edit", id=session["id"], saved=True, alias="")
        self.assert_partition(dict(report=result["report"], eligible=after))
        self.assertEqual(after["levels"]["claude"]["caution"]["count"], 0)
        members = self.request("items", parent="", group=session["id"], largest=False, descending=True, offset=0)
        self.assertEqual({r["risk"] for r in members["rows"]}, {"protected"})
        self.assertEqual(self.files()[DEBUG], "protected")
        self.assertEqual(self.request("candidates", level="caution", source="claude", offset=0)["rows"], [])

    def test_external_home_overlap_and_custom_cache_never_grant_permission(self):
        self.library.codex_home = (self.home / CACHE).parent
        self.assertEqual(self.boot(), {})
        self.assertEqual(self.scan()["eligible"]["quick"], {})
        task = old_task(self.home)
        self.library.codex_home = task / "WORK" / "drafts"
        result = self.scan()
        self.assert_partition(result)
        self.assertEqual(result["eligible"]["levels"]["all"]["danger"]["count"], 1)
        row = self.request("tasks", offset=0)["rows"][0]
        inspection = self.request("inspectTask", id=row["id"])
        self.assertEqual([r["name"] for r in inspection["rows"]], ["tmp"])

    def test_bounds_and_unsafe_ancestors_suppress_partial_startup_offers(self):
        locations = {r.key: r for r in roots(self.home)}
        self.assertIsNone(safe_cleanup.discover(self.home, locations, limit=0))
        self.assertIsNone(safe_cleanup.discover(self.home, locations, timeout=0))
        desktop = self.home / "Library/Application Support/Codex"
        other = self.home / "other"
        desktop.rename(other)
        desktop.symlink_to(other, target_is_directory=True)
        self.assertIsNone(self.boot())
        self.assertEqual(self.scan()["eligible"]["quick"], {})

    def test_revalidation_skips_changed_parent_changed_file_and_busy(self):
        for name in (CACHE_2, JS, WASM):
            put(self.home, name, days=2)
        token = self.boot()["all"]["token"]
        directory = (self.home / CACHE).parent
        directory.rename(directory.with_name("original"))
        put(self.home, CACHE, days=4)
        put(self.home, JS, b"changed", days=2)
        self.busy.add((self.home / WASM).stat().st_ino)
        result = self.library.clean_safe(token, self.progress)
        self.assertEqual((result["moved"], result["skipped"]), (1, 3))
        self.assertEqual(self.moved, [self.home / CACHE_2])
        self.assertEqual(self.history()[0]["outcome"], result)
        self.assertEqual(self.history()[0]["kind"], "safe")
        self.assertTrue(all((self.home / n).exists() for n in [JS, WASM, CACHE]))

    def test_unknown_busy_state_leaves_everything_in_place(self):
        self.busy = None
        result = self.library.clean_safe(self.boot()["codex"]["token"], self.progress)
        self.assertEqual((result["skipped"], result["moved"], result["amount"]), (1, 0, 0))
        self.assertEqual(self.moved, [])
        self.assertIn("空闲", self.history()[0]["items"][0]["reason"])
        self.assertIsNone(self.boot())
        after = self.scan()
        self.assert_partition(after)
        self.assertEqual(after["eligible"]["quick"], {})
        self.assertEqual(self.files()[CACHE], "protected")
        self.assertEqual(self.request("candidates", level="safe", offset=0)["count"], 0)
        self.assertEqual(self.scan()["eligible"]["quick"]["all"]["count"], 1)

    def test_multiple_batches_one_journal_and_paged_receipts(self):
        for i in range(519):
            put(self.home, f"{BROWSER}/Code Cache/js/{i:016x}_0", days=4)
        offer = self.scan()["eligible"]["quick"]["all"]
        result = self.library.clean_safe(offer["token"], self.progress)
        self.assertEqual(result["moved"], 520)
        self.assertEqual(result["amount"], offer["amount"])
        self.assertGreaterEqual(self.progress.call_count, 2)
        self.progress.assert_called_with(520, 520)
        operation, = self.history()
        self.assertEqual(operation["outcome"], result)
        self.assertTrue(operation["more"])
        self.assertEqual(len(operation["items"]), 50)
        originals = set()
        for start in range(0, 520, 50):
            page = self.library.request("receipts", dict(op=operation["op"], offset=start))
            self.assertEqual(page["more"], start < 500)
            originals.update(row["original"] for row in page["rows"])
        self.assertEqual(len(originals), 520)
        self.assertNotIn(str(self.home / ROTATION), originals)

    def test_interruption_leaves_pending_receipts_and_no_replay(self):
        offer = self.boot()["all"]
        self.library.mover = Mock(side_effect=RuntimeError("interrupted"))
        with self.assertRaises(RuntimeError):
            self.library.clean_safe(offer["token"], self.progress)
        self.assertEqual(self.history()[0]["outcome"]["pending"], 1)
        with self.assertRaises(Unavailable):
            self.library.clean_safe(offer["token"], self.progress)
        self.assertTrue((self.home / CACHE).exists())

    @unittest.skipUnless(Path("/usr/sbin/lsof").is_file(), "requires macOS lsof")
    def test_macos_only_one_file_open_in_a_batch(self):
        paths = [self.home / CACHE, self.home / ROTATION]
        with paths[0].open("rb"):
            self.assertEqual(busy_files(paths), {paths[0].stat().st_ino})

    def test_unconfirmed_partial_occupancy_does_not_allow_moves(self):
        paths = [self.home / CACHE, self.home / ROTATION]
        report = Mock(returncode=1, stderr=b"", stdout=b"p1\nf3\ni%d\n" % paths[0].stat().st_ino)
        with patch("App.cleanup.subprocess.run", side_effect=[report, OSError()]):
            self.assertIsNone(busy_files(paths))
        with patch("App.cleanup.subprocess.run", return_value=Mock(returncode=1, stderr=b"", stdout=b"p1\nf3\n")):
            self.assertIsNone(busy_files(paths))
