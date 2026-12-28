"""MCP exchange and desktop handoff are exercised with two independent connections."""

import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest

from App.library import Library
from App.mcp_server import Server, serve
from App.storage import Unavailable
from App.targets import execute_targets
from sample_data import put


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        (self.home / "Library/Application Support").mkdir(parents=True)

        def move(path, info):
            self.assertTrue(path.is_relative_to(self.home))
            destination = self.home / "fake-trash"
            path.rename(destination)
            return "moved", "模拟", str(destination)

        def manage(review, selected, record):
            execute_targets(review, selected, record, check_idle=lambda _: True, move=move)
        self.lib = Library(self.home, confirm=lambda *_: True, target_mover=manage)
        self.addCleanup(self.lib.close)
        self.lib.scan(threading.Event(), lambda _: None, None)
        self.server = Server(self.home)
        self.addCleanup(self.server.close)

    def rpc(self, method, **params):
        return self.server.handle(dict(jsonrpc="2.0", id=1, method=method, params=params))

    def start(self):
        result = self.rpc("initialize", protocolVersion="2025-06-18")["result"]
        self.assertEqual(result["protocolVersion"], "2025-06-18")
        self.assertIsNone(self.server.handle(dict(jsonrpc="2.0", method="notifications/initialized")))
        initial = self.tool("begin_task", title="测试稿")
        self.key = initial["task"]
        self.path = Path(initial["work"]).parent
        self.draft = put(self.path, "work/preview/frame.png", days=1)
        self.final = put(self.path, "outputs/final.pdf")

    def tool(self, name, **arguments):
        value = self.rpc("tools/call", name=name, arguments=arguments)["result"]
        self.assertFalse(value.get("isError"))
        return json.loads(value["content"][0]["text"])

    def register(self):
        self.start()
        self.tool("register_artifacts", task=self.key, paths=["work/preview/frame.png", "outputs/final.pdf"])
        self.assertEqual(self.tool("finish_task", task=self.key)["deleted"], 0)
        self.assertTrue(self.final.is_file() and self.draft.is_file())

    def desktop(self, op, **params):
        return self.lib.request(op, dict(snapshot=self.lib.catalog.snapshot, **params))

    def plan(self):
        listed = self.desktop("jobs")
        self.assertEqual(listed["rows"][0]["files"], 2)
        self.assertTrue(listed["rows"][0]["kept"])
        self.assertIn("--mcp", listed["server"]["args"])
        review = self.desktop("inspectJob", id=self.key)
        self.assertEqual([r["name"] for r in review["rows"]], ["work/preview/frame.png"])
        self.assertTrue(review["protected"])
        return self.desktop("previewTargets", inspection=review["token"], ids=[review["rows"][0]["id"]])["token"]

    def test_manual_handoff(self):
        self.register()
        token = self.plan()
        self.assertTrue(self.draft.is_file())
        outcome = self.desktop("confirm", token=token)
        self.assertEqual(outcome["moved"], 1)
        self.assertTrue(self.final.is_file())
        self.assertFalse(self.draft.exists())
        self.assertEqual(self.lib.jobs.list()[0]["amount"], 0)

    def test_delivery_changed_after_review(self):
        self.register()
        token = self.plan()
        self.final.write_text("another")
        self.assertEqual(self.desktop("confirm", token=token)["moved"], 0)
        self.assertTrue(self.draft.is_file())

    def test_finished_draft_replaced_or_relinked(self):
        self.register()
        token = self.plan()
        os.link(self.draft, self.path / "copy")
        self.assertEqual(self.desktop("confirm", token=token)["moved"], 0)
        self.assertTrue(self.draft.exists())

    def test_paths_must_be_anchored_and_single_linked(self):
        self.start()
        (self.path / "work/link").symlink_to(self.path / "outputs")
        os.link(self.draft, self.path / "work/linked")
        for bad in ("work/../outputs/final.pdf", "work/link/final.pdf", "work/linked", "work/.env",
                    "work/output/final.pdf", str(self.final), "outputs", "work//test", "work/a.key"):
            with self.assertRaises((Unavailable, OSError)):
                self.lib.jobs.register(self.key, ["outputs/final.pdf", bad])
        self.assertEqual(self.lib.jobs.list()[0]["files"], 0)
        with self.assertRaises(Unavailable):
            self.lib.jobs.register(self.key, ["outputs/final.pdf"] * 2)
        with self.assertRaises(Unavailable):
            self.desktop("inspectJob", id=self.key)

    def test_no_verified_delivery_no_movement(self):
        self.start()
        self.tool("register_artifacts", task=self.key, paths=["work/preview/frame.png"])
        self.tool("finish_task", task=self.key)
        result = self.desktop("inspectJob", id=self.key)
        self.assertTrue(result["blocked"])
        self.assertEqual(result["rows"], [])
        with self.assertRaises(Unavailable):
            self.lib.jobs.register(self.key, ["outputs/final.pdf"])

    def test_protected_names_cannot_be_registered_as_intermediates(self):
        self.start()
        for name in ("auth.json", "ID_RSA", "credentials.json", "state.sqlite3", "state.db-wal",
                     "archive.app/Contents/file", "token.pfx"):
            path = "work/" + name
            put(self.path, path, days=3)
            with self.assertRaises(Unavailable):
                self.lib.jobs.register(self.key, [path])
        self.assertEqual(self.lib.jobs.list()[0]["files"], 0)

    def test_no_remote_file_access_or_cleanup(self):
        self.assertIn("error", self.rpc("tools/list"))
        self.start()
        tools = self.rpc("tools/list")["result"]["tools"]
        self.assertEqual([x["name"] for x in tools], ["begin_task", "register_artifacts", "finish_task"])
        for name in ("delete", "confirm", "list", "read", "scan"):
            self.assertIn("error", self.rpc("tools/call", name=name, arguments={}))
        self.assertIn("error", self.rpc("tools/call", name="begin_task", arguments=dict(title="A", path="/")))
        result = self.rpc("tools/call", name="finish_task", arguments=dict(task="not-a-key"))
        self.assertTrue(result["result"]["isError"])
        self.assertNotIn(str(self.path), str(result))

    def test_stdio_does_not_start_gui_or_require_a_journal_for_discovery(self):
        writer = io.BytesIO()
        msg = b'{"jsonrpc":"2.0","method":"ping","id":42}\n'
        serve(self.home / "unavailable", reader=io.BytesIO(b'bad\n' + b' ' * 66000 + b'\n' + msg), writer=writer)
        responses = list(map(json.loads, writer.getvalue().splitlines()))
        self.assertEqual([r["id"] for r in responses], [None, 42])
