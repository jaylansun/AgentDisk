"""Never point project detection or retirement tests at real project folders."""

from pathlib import Path
import os
import tempfile
import threading
import unittest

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
