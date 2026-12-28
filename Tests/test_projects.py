"""Never point project detection or retirement tests at real project folders."""

from pathlib import Path
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from App.library import Library
from App.storage import Unavailable
from App.targets import execute_targets
from sample_data import age_tree, put


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name).resolve()
        (self.home / "Library/Application Support").mkdir(parents=True)
        self.path = self.home / "Projects/App"
        self.allow = True
        self.calls = []

        def confirm(rows, _):
            self.calls.append(rows)
            return self.allow

        def move(path, info):
            self.assertTrue(path.is_relative_to(self.home))
            destination = self.home / ("trash-" + path.name)
            path.rename(destination)
            return "moved", "模拟", str(destination)

        def manage(review, selected, record):
            execute_targets(review, selected, record, check_idle=lambda _: True, move=move)
        self.lib = Library(self.home, confirm=confirm, target_mover=manage)
        self.addCleanup(self.lib.close)
        self.scan()

    def scan(self, custom=None):
        self.lib.scan(threading.Event(), lambda _: None, custom)

    def call(self, op, **kwargs):
        return self.lib.request(op, dict(snapshot=self.lib.catalog.snapshot, **kwargs))

    def sample(self, path=None):
        folder = path or self.path
        put(folder, "package.json", b"{}")
        put(folder, "package-lock.json", b"{}")
        put(folder, "src/page.ts")
        put(folder, "node_modules/example/index.js")
        put(folder, "node_modules/.package-lock.json")
        age_tree(folder, 3)

    def project(self):
        rows = self.call("projects")["rows"]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def select(self):
        p = self.project()
        review = self.call("inspectProject", id=p["id"])
        ids = [r["id"] for r in review["rows"]]
        self.assertTrue(ids)
        return self.call("previewTargets", inspection=review["token"], ids=ids)["token"]

    def test_manual_suspension_and_recovery_hint(self):
        self.sample()
        self.allow = False
        self.assertFalse(self.call("confirm", token=self.select()))
        self.assertTrue((self.path/"node_modules").is_dir())
        self.allow = True
        result = self.call("confirm", token=self.select())
        self.assertEqual(result["moved"], 1)
        self.assertEqual(len(self.calls), 2)
        self.assertFalse((self.path/"node_modules").exists())
        self.assertTrue((self.path/"src/page.ts").exists())
        self.assertTrue((self.path/"package-lock.json").exists())
        self.scan()
        node = self.project()["folders"][0]
        self.assertEqual(node["command"], "npm ci")
        self.assertTrue(node["asleep"])

    def test_missing_lock_or_tool_marker_stays_protected(self):
        for name in ("package-lock.json", "node_modules/.package-lock.json"):
            self.sample()
            (self.path / name).unlink()
            age_tree(self.path, 2)
            p = self.project()
            self.assertTrue(p["folders"][0]["reason"])
            with self.assertRaises(Unavailable):
                self.call("inspectProject", id=p["id"])

    def test_project_that_changed_after_preview_is_never_moved(self):
        for name in ("src-update", "lock", "shared"):
            self.sample()
            self.scan()
            token = self.select()
            if name == "src-update":
                put(self.path, "node_modules/new-file")
            elif name == "lock":
                put(self.path, "package-lock.json", b"different")
            else:
                os.link(self.path/"node_modules/example/index.js", self.home / "shared")
            self.assertEqual(self.call("confirm", token=token)["skipped"], 1)
            self.assertTrue((self.path/"node_modules").exists())

    def test_conflicting_node_managers_are_not_offered(self):
        self.sample()
        for conflict in ("pnpm-lock.yaml", "node_modules/.modules.yaml"):
            marker = put(self.path, conflict)
            age_tree(self.path, 3)
            row = self.project()["folders"][0]
            self.assertTrue(row["reason"])
            self.assertFalse(row["command"])
            marker.unlink()
        (self.path / "package-lock.json").unlink()
        put(self.path, "pnpm-lock.yaml")
        age_tree(self.path, 3)
        self.assertTrue(self.project()["folders"][0]["reason"])
        (self.path / "node_modules/.package-lock.json").rename(self.path / "node_modules/.modules.yaml")
        age_tree(self.path, 3)
        self.assertEqual(self.project()["folders"][0]["command"], "pnpm install --frozen-lockfile")
        token = self.select()
        put(self.path, "yarn.lock")
        self.assertEqual(self.call("confirm", token=token)["skipped"], 1)
        self.assertTrue((self.path / "node_modules").is_dir())

    def test_preserve_output_repository_credential_and_hardlink(self):
        self.sample()
        for filename in ("outputs", ".git", "auth.json", "id_ed25519", "state.sqlite3", "shared"):
            f = self.path / "node_modules" / filename
            if filename == "shared":
                os.link(self.path / "src/page.ts", f)
            else:
                f.touch()
            age_tree(self.path, 2)
            check = self.call("inspectProject", id=self.project()["id"])
            self.assertTrue(check["protected"])
            self.assertFalse(check["rows"])
            f.unlink()

    def test_pinning_and_forged_selection(self):
        self.sample()
        p = self.project()
        self.call("pinProject", id=p["id"], saved=True)
        self.assertTrue(self.project()["pinned"])
        with self.assertRaises(Unavailable):
            self.call("inspectProject", id=p["id"])
        with self.assertRaises(Unavailable):
            self.call("inspectProject", id=str(self.path))
        with self.assertRaises(Unavailable):
            self.call("chooseProject", path=str(self.path))

    def test_project_picker_ignores_custom_scans_and_links(self):
        p = self.home / "Sandbox/app"
        self.sample(p)
        (self.home / "Code").symlink_to(p)
        self.scan(p)
        self.assertFalse(self.call("projects")["rows"])
        for folder in (p, self.home / "Code", self.home / ".codex", self.home.parent):
            with self.assertRaises((Unavailable,OSError)):
                self.lib.register_project(folder)
        self.scan()
        self.lib.register_project(p)
        self.assertEqual(self.project()["name"], "app")

    def test_common_locations_multi_module_and_read_only_repositories(self):
        repo = self.home / "Documents/示例仓库"
        (repo / ".git").mkdir(parents=True)
        self.sample(repo / "UI")
        put(repo, "App/requirements.txt")
        put(self.home, "Desktop/工具/go.mod")
        (self.home / "GitHub/只读项目/.git").mkdir(parents=True)
        put(self.home, "Documents/演示/Sample.xcodeproj/project.pbxproj")
        rows = self.call("projects")["rows"]
        self.assertEqual({p["name"] for p in rows},
                         {"示例仓库 / UI", "示例仓库 / App", "工具", "只读项目", "演示"})
        self.assertEqual(rows[0]["name"], "示例仓库 / UI")
        self.assertGreater(rows[0]["amount"], 0)
        for row in rows[1:]:
            with self.assertRaises(Unavailable):
                self.call("inspectProject", id=row["id"])
        again = self.lib.register_project(repo)
        self.assertEqual(len(again["matches"]), 2)
        self.assertEqual(len(again["rows"]), 5)

    def test_direct_source_folder_only_appears_when_chosen_and_stays_read_only(self):
        folder = self.home / "Documents/Analysis"
        put(folder, "report.py")
        self.assertFalse(self.call("projects")["rows"])
        added = self.lib.register_project(folder)
        self.assertEqual(len(added["matches"]), 1)
        self.assertFalse(self.project()["folders"])
        with self.assertRaises(Unavailable):
            self.call("inspectProject", id=added["matches"][0])

    def test_parent_selection_survives_reopen_deduplicates_and_can_be_forgotten(self):
        parent = self.home / "Sandbox/Clients"
        self.sample(parent / "演示/前端")
        put(parent, "演示/后端/go.mod")
        self.assertFalse(self.call("projects")["rows"])
        added = self.lib.register_project(parent)
        self.assertEqual(len(added["matches"]), 2)
        self.assertEqual({p["id"] for p in added["rows"]}, set(added["matches"]))
        self.assertEqual(self.lib.register_project(parent)["locations"], added["locations"])
        self.assertEqual(len(added["locations"]), 1)
        other = Library(self.home)
        self.addCleanup(other.close)
        other.scan(threading.Event(), lambda _: None, None)
        self.assertEqual(len(other.discover_projects()["rows"]), 2)
        with self.assertRaises(Unavailable):
            self.call("forgetProjectLocation", id=str(parent))
        result = self.call("forgetProjectLocation", id=added["locations"][0]["id"])
        self.assertFalse(result["rows"] or result["locations"])
        self.assertFalse(other.discover_projects()["locations"])
        self.assertTrue((parent / "演示/前端/package.json").exists())

    def test_empty_or_replaced_locations_do_not_corrupt_the_current_inventory(self):
        path = self.home / "Sandbox/test"
        self.sample(path)
        before = self.lib.register_project(path)
        empty = self.home / "Sandbox/empty"
        empty.mkdir()
        with self.assertRaisesRegex(Unavailable, "未发现项目"):
            self.lib.register_project(empty)
        self.assertEqual(self.lib.projects.lookup(before["matches"][0]), path)
        path.rename(path.with_name("original"))
        self.sample(path)
        result = self.call("projects")
        self.assertFalse(result["rows"])
        self.assertEqual(len(result["locations"]), 1)
        self.assertFalse(result["locations"][0]["available"])
        self.assertNotEqual(before["matches"], self.lib.register_project(path)["matches"])

    def test_project_search_skips_protected_and_generated_subtrees(self):
        for name in ("Documents/Codex", "Documents/OneDrive - Team", "Documents/Example.app",
                     "Documents/node_modules/cache", "Documents/output", "Desktop/.hidden",
                     "Desktop/Dropbox", "Library/Example", "Projects/Example/build"):
            put(self.home / name, "secret/package.json")
            with self.assertRaises(Unavailable):
                self.lib.register_project(self.home / name)
        self.sample(self.home / "Other/app")
        (self.home / "Documents/Link").symlink_to(self.home / "Other/app")
        self.assertEqual(self.call("projects")["rows"], [])

    def test_reuses_volume_locations_without_treating_old_index_as_authority(self):
        outside = self.home / "NotCommon/dev/site"
        self.sample(outside)
        (self.home / "Unusual/docs/.git").mkdir(parents=True)
        self.assertFalse(self.call("projects")["rows"])
        self.lib.install_disk(self.lib.build_disk(threading.Event(), lambda _: None))
        self.assertEqual({r["name"] for r in self.call("projects")["rows"]}, {"site", "docs"})
        outside.rename(outside.with_name("previous"))
        self.sample(outside)
        self.assertEqual(self.project()["name"], "docs")
        self.lib.drop_disk()
        self.assertFalse(self.call("projects")["rows"])

    def test_prioritizes_picked_folder_and_limits_automatic_discovery(self):
        for i in range(4):
            put(self.home, f"Projects/Test{i}/go.mod")
        chosen = self.home / "Sandbox/Work"
        put(chosen, "Package.swift")
        with patch("App.project_search.MAX_PROJECTS", 2):
            result = self.lib.register_project(chosen)
            self.assertTrue(result["limited"])
            self.assertEqual(len(result["rows"]), 2)
            self.assertEqual(len(result["matches"]), 1)
            self.assertEqual(self.lib.projects.lookup(result["matches"][0]), chosen)

    def test_sliced_discovery_resumes_from_the_queue_and_publishes_only_when_done(self):
        self.sample()
        picked = self.home / "Sandbox/Clients"
        put(picked, "Service/go.mod")
        before = self.lib.register_project(picked)
        old = before["rows"][0]["id"]
        put(self.home, "Documents/Group/Repo/UI/package.json")
        put(self.home, "Documents/Group/Repo/App/requirements.txt")
        put(self.home, "Projects/App/node_modules/hidden/go.mod")
        put(self.home, "Unusual/Elsewhere/Cargo.toml")
        self.lib.install_disk(self.lib.build_disk(threading.Event(), lambda _: None))
        with patch("App.projects.DISCOVERY_SLICE", 0):
            data = self.call("projects", cursor="")
            self.assertIn("cursor", data)
            checked = []
            tokens = set()
            while "cursor" in data:
                self.assertNotIn("rows", data)
                self.assertIn(old, self.lib.projects.index)
                self.assertEqual(len(self.lib.projects.index), len(before["rows"]))
                checked.append(data["checked"])
                token = data["cursor"]
                self.assertNotIn(token, tokens)
                tokens.add(token)
                self.assertLess(len(tokens), 120)
                data = self.call("projects", cursor=token)
                with self.assertRaises(Unavailable):
                    self.call("projects", cursor=token)
        self.assertEqual(checked, sorted(checked))
        self.assertGreater(checked[-1], 3)
        self.assertIsNone(self.lib.projects.pending)
        self.assertEqual(data, self.call("projects"))
        self.assertEqual({r["name"] for r in data["rows"]},
                         {"App", "Service", "Repo / UI", "Repo / App", "Elsewhere"})
        self.assertFalse(data["limited"])
        self.assertFalse(self.calls)

    def test_new_search_or_changed_inputs_invalidate_old_progress(self):
        self.sample()
        with patch("App.projects.DISCOVERY_SLICE", 0):
            for change in (lambda: self.call("projects"), self.scan,
                           lambda: self.lib.install_disk(self.lib.build_disk(threading.Event(), lambda _: None)),
                           self.lib.drop_disk):
                cursor = self.call("projects", cursor="")["cursor"]
                change()
                with self.assertRaises(Unavailable):
                    self.call("projects", cursor=cursor)
            for args in ({"cursor": None}, {"cursor": []}, {"cursor": "missing"}, {"path": str(self.path)}):
                with self.assertRaises(Unavailable):
                    self.call("projects", **args)
        self.assertEqual(self.project()["name"], "App")

    def test_slow_size_measurements_do_not_hide_projects_or_allow_unverified_actions(self):
        self.sample()
        self.sample(self.home / "Code/Another")
        with patch("App.projects.measure", return_value=None):
            data = self.call("projects")
        self.assertFalse(data["limited"])
        self.assertEqual({r["name"] for r in data["rows"]}, {"Another", "App"})
        for row in data["rows"]:
            self.assertIsNone(row["folders"][0]["amount"])
            self.assertEqual(row["folders"][0]["reason"], "未能完整统计，已保留")
            with self.assertRaises(Unavailable):
                self.call("inspectProject", id=row["id"])

    def test_directory_and_entry_limits_apply_across_batches(self):
        for n in range(6):
            put(self.home, f"Projects/Service{n}/go.mod")
        for limit in ("MAX_DIRS", "MAX_ENTRIES", "MAX_PROJECTS"):
            with self.subTest(limit=limit), patch("App.projects.DISCOVERY_SLICE", 0), \
                    patch("App.project_search." + limit, 3):
                data = self.call("projects", cursor="")
                for _ in range(40):
                    if "cursor" not in data:
                        break
                    data = self.call("projects", cursor=data["cursor"])
                self.assertTrue(data["limited"])
                self.assertLessEqual(len(data["rows"]), 3)
                self.assertIsNone(self.lib.projects.pending)

    def test_language_detection(self):
        for language, root, leaf in (
                ("Python", "requirements.txt", ".venv/pyvenv.cfg"),
                ("Maven", "pom.xml", "target/maven-status/compile"),
                ("Gradle", "build.gradle.kts", "build/generated/test"),
                ("Rust", "Cargo.toml", "target/.rustc_info.json")):
            path = self.home / "Code" / language
            put(path, root)
            if language == "Rust":
                put(path, "Cargo.lock")
            put(path, leaf)
            age_tree(path, 1)
        rows = self.call("projects")["rows"]
        self.assertEqual(len(rows), 4)
        for p in rows:
            item = p["folders"][0]
            self.assertEqual(item["tool"], p["name"])
            self.assertFalse(item["reason"])
            self.assertTrue(self.call("inspectProject", id=p["id"])["rows"])
