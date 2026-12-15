"""Bounded local ACP communication, using only a disposable stdio peer."""

from io import BytesIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from App import advisor
from App.storage import Cancelled, Unavailable


class AdvisorTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.base = self.home / "Library/Application Support/AgentDisk"
        self.base.mkdir(parents=True, mode=0o700)
        self.event = Event()
        self.summary = {"Codex": {"占用 MiB": 200}, "Claude Code": {"占用 MiB": 10}}
        self.question = advisor.prompt(self.summary, "safe")

    def invoke(self, mode, question=True, timeout=3):
        script = Path(__file__).with_name("fake_acp.py").resolve()
        return advisor.invoke([sys.executable, "-u", str(script), mode], {"HOME": str(self.home)},
                              self.question if question else None, self.event, timeout=timeout)

    def test_initialize_only(self):
        self.assertIn("握手成功", self.invoke("handshake", False)["text"])

    def test_modes_permissions_reply_filtering_and_text_only(self):
        for mode in ("ok", "readonly"):
            self.assertEqual(self.invoke(mode), {"text": "先核对缓存，再检查旧任务。<b>仅建议</b>"})

    def test_unsupported_unrestricted_incomplete_and_private_errors(self):
        for mode in ("unsupported", "unrestricted", "error", "junk", "empty", "interrupted", "huge"):
            with self.subTest(mode=mode):
                with self.assertRaises(Unavailable) as rejected:
                    self.invoke(mode)
                self.assertNotIn("PRIVATE", str(rejected.exception))
                if mode == "unrestricted":
                    self.assertIn("未发送摘要", str(rejected.exception))

    def test_deadline_and_cancel(self):
        with self.assertRaisesRegex(Unavailable, "超时"):
            self.invoke("hang", timeout=.2)
        self.event.set()
        with patch("App.advisor.subprocess.Popen") as start:
            with self.assertRaises(Cancelled):
                self.invoke("ok")
            start.assert_not_called()
        pipe = Mock(stdin=BytesIO())
        client = advisor.Client(pipe, self.event, 10)
        client.session = "id"
        with self.assertRaises(Cancelled):
            client.read(Mock())
        self.assertEqual(json.loads(pipe.stdin.getvalue()), {
            "jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": "id"},
        })

    def test_configured_goals_and_filtered_environment(self):
        for key, instruction in advisor.GOALS.items():
            question = advisor.prompt(self.summary, key)
            self.assertIn(instruction, question)
            self.assertEqual(json.loads(question.splitlines()[-1]), self.summary)
        with self.assertRaises(KeyError):
            advisor.prompt(self.summary, "custom prompt")
        with patch.dict(os.environ, {"OPENAI_API_KEY": "PRIVATE", "ANTHROPIC_API_KEY": "PRIVATE",
                                     "NODE_OPTIONS": "PRIVATE", "OTHER_SECRET": "PRIVATE"}):
            env = advisor.environment(self.home, "/usr/bin")
        self.assertNotIn("PRIVATE", str(env))
        self.assertEqual(env["HOME"], str(self.home))
        self.assertEqual(env["PATH"], "/usr/bin")

    def test_nvm_lookup_flows_without_shell_startup_files(self):
        for version in ("v9.8.1", "v22.1.0", "v24.12.0", "v24.9.0"):
            binary = self.home / ".nvm/versions/node" / version / "bin/codex-acp"
            binary.parent.mkdir(parents=True)
            binary.touch(mode=0o700)
        with patch("App.advisor.subprocess.Popen") as start:
            status = advisor.status(self.home)
            start.assert_not_called()
        self.assertEqual([entry["id"] for entry in status], ["codex", "claude"])
        self.assertTrue(status[0]["adapter"].endswith("/v24.12.0/bin/codex-acp"))
        self.assertNotIn("path", status[0])

    def fake_npm(self, link=False):
        local = self.home / ".local/bin"
        local.mkdir(parents=True, exist_ok=True)
        binary = local / "npm"
        binary.write_text(f"""#!{sys.executable}
from pathlib import Path
import os, sys
args = sys.argv[1:]
assert args[0] == 'install' and '--ignore-scripts' in args and '-g' not in args
assert args[-1] == {advisor.ADAPTERS["codex"][1]!r}
assert not os.environ.get('OPENAI_API_KEY')
root = Path(args[args.index('--prefix')+1])
assert root.is_relative_to(Path.home())
executable = root / 'node_modules/.bin/codex-acp'
executable.parent.mkdir(parents=True)
if {link}:
    executable.symlink_to(sys.executable)
else:
    executable.touch(mode=0o700)
""")
        binary.chmod(0o700)
        return local

    def test_explicit_install_is_private_pinned_and_cannot_overwrite(self):
        local = self.fake_npm()
        with patch("App.advisor.locations", return_value=str(local)), patch("App.advisor.compatible_cli", return_value=False):
            with patch.dict(os.environ, {"OPENAI_API_KEY": "PRIVATE"}):
                status = advisor.install(self.home, "codex", self.event)
            expected = self.base / "adapters/codex/node_modules/.bin/codex-acp"
            self.assertEqual(status[0]["adapter"], str(expected))
            with self.assertRaises(Unavailable):
                advisor.install(self.home, "codex", self.event)
            self.assertTrue(expected.exists())

    def test_install_rejects_escaping_executable_or_folder_and_cancellation(self):
        local = self.fake_npm(link=True)
        with patch("App.advisor.locations", return_value=str(local)), patch("App.advisor.compatible_cli", return_value=False):
            self.event.set()
            with self.assertRaises(Cancelled):
                advisor.install(self.home, "codex", self.event)
            self.event.clear()
            with self.assertRaises(Unavailable):
                advisor.install(self.home, "codex", self.event)
            self.assertFalse((self.base / "adapters/codex").exists())
            (self.base / "adapters").rename(self.home / "elsewhere")
            (self.base / "adapters").symlink_to(self.home / "elsewhere", target_is_directory=True)
            with self.assertRaises(Unavailable):
                advisor.install(self.home, "codex", self.event)
            self.assertEqual(list((self.home / "elsewhere").iterdir()), [])

    def test_local_binary_version_gates_lightweight_install(self):
        for provider, version, expected in (("codex", "codex-cli 0.178.0-alpha.5", True),
                                            ("codex", "codex-cli 0.170.2", False),
                                            ("claude", "2.1.328 (Claude Code)", True),
                                            ("claude", "2.1.14 (Claude Code)", False),
                                            ("claude", "unrecognized", False)):
            with self.subTest(provider=provider, version=version):
                lookup = {"id": provider, "cli": "fixture", "path": "/bin"}
                with patch("App.advisor.subprocess.run", return_value=Mock(returncode=0, stdout=version.encode())):
                    self.assertIs(advisor.compatible_cli(lookup, self.home), expected)

    def test_lightweight_install_marks_and_reuses_the_existing_cli(self):
        local = self.fake_npm()
        cli = local / "codex"
        cli.write_text(f"#!{sys.executable}\nprint('codex-cli 0.178.0')\n")
        cli.chmod(0o700)
        with patch("App.advisor.locations", return_value=str(local)), patch("App.advisor.invoke") as invoke:
            status = advisor.install(self.home, "codex", self.event)
            self.assertTrue(status[0]["usesCli"])
            advisor.run(self.home, "codex", self.question, self.event)
            self.assertEqual(invoke.call_args.args[1]["CODEX_PATH"], str(cli))
