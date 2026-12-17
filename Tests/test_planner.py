"""Offline CLI and consent lifecycle. Never use the logged-in Mac account."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Timer
import time
import unittest
from unittest.mock import Mock, patch

from App import cli_profile, planner
from App.storage import Cancelled, Unavailable
from sample_data import install_peers


class Preferences:
    def __init__(self):
        self.values = {}

    def stringForKey_(self, key):
        return self.values.get(key)

    def setObject_forKey_(self, value, key):
        self.values[key] = value


class PlannerTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()
        self.calls = install_peers(self.home)
        self.prefs = Preferences()
        self.approve = Mock(return_value="once")
        self.agent = planner.Planner(self.home, self.prefs, self.approve)
        self.event = Event()
        self.summary = {
            "Codex": {"可重建缓存数": 2, "历史日志数": 1, "待人工核对的旧任务数": 3},
            "Claude Code": {"可重建缓存数": 0, "历史日志数": 2},
        }

    def analyze(self):
        return self.agent.analyze(self.summary, self.event, prompt=True)

    def test_first_scan_offers_analysis_without_a_sheet_or_model_call(self):
        for _ in range(2):
            self.assertEqual(self.agent.analyze(self.summary, self.event),
                             {"status": "available", "provider": "codex"})
        self.approve.assert_not_called()
        self.assertFalse(self.calls.exists())
        self.assertEqual(self.prefs.values, {})
        result = self.analyze()
        self.assertEqual(result["status"], "done")
        self.assertEqual(self.agent.analyze(self.summary, self.event), result)
        self.assertEqual(self.calls.read_text().splitlines(), ["codex"])
        self.approve.assert_called_once()

    def bind(self, mode):
        self.prefs.setObject_forKey_(mode, planner.PREFERENCE)

    def test_temporary_profile_references_only_login_file_and_never_copies_personal_configuration(self):
        for provider, directory, auth, instruction in (("codex", ".codex", "auth.json", "AGENTS.md"),
                                                       ("claude", ".claude", ".credentials.json", "CLAUDE.md")):
            profile = self.home / directory
            profile.mkdir(mode=0o700)
            login = profile / auth
            login.write_text("PRIVATE-CONTENT")
            (profile / instruction).write_text("PRIVATE-INSTRUCTIONS")
            (profile / "config.toml").write_text('developer_instructions="PRIVATE-INSTRUCTIONS"\n')
            (profile / "sessions").mkdir()
            lookup = self.agent.lookup(provider)
            with TemporaryDirectory() as folder:
                scratch = Path(folder)
                env, options = cli_profile.prepare(self.home, lookup, scratch)
                isolated = Path(env["HOME"]) / directory
                self.assertTrue((isolated / auth).is_symlink())
                self.assertEqual((isolated / auth).resolve(), login)
                self.assertEqual([p.name for p in isolated.iterdir()], [auth])
                self.assertNotIn("PRIVATE", str(env) + str(options))
                self.assertEqual(env["TMPDIR"], folder)
            self.assertFalse(scratch.exists())
            self.assertEqual(login.read_text(), "PRIVATE-CONTENT")

    def test_connection_settings_never_import_prompts_hooks_servers_or_secrets(self):
        path = self.home / "config.toml"
        path.write_text('model="gpt-5.4"\nmodel_provider="custom"\ndeveloper_instructions="PRIVATE"\n'
                        '[model_providers.custom]\nname="OpenAI"\nrequires_openai_auth=true\n'
                        'wire_api="responses"\nsupports_websockets=false\n'
                        '[mcp_servers.example]\ncommand="PRIVATE"\n')
        options = cli_profile.codex_options(self.home)
        self.assertIn('model="gpt-5.4"', options)
        self.assertIn("supports_websockets=false", options[-1])
        self.assertNotIn("PRIVATE", str(options))
        for extra in ('base_url="https://example.invalid"', 'experimental_bearer_token="PRIVATE"', 'env_key="PRIVATE"'):
            path.write_text('model_provider="custom"\n[model_providers.custom]\nrequires_openai_auth=true\n' + extra)
            with self.assertRaises(Unavailable) as failure:
                cli_profile.codex_options(self.home)
            self.assertNotIn("PRIVATE", str(failure.exception))

    def test_private_config_symlinks_rejected(self):
        profile = self.home / ".codex"
        profile.mkdir(mode=0o700)
        (profile / "auth.json").symlink_to(self.home / "other-user")
        with TemporaryDirectory() as work, self.assertRaises(Unavailable):
            cli_profile.prepare(self.home, self.agent.lookup("codex"), Path(work))

    def test_only_explicit_loopback_proxy_without_password_or_query_is_inherited(self):
        with patch.object(cli_profile, "getproxies", return_value={
            "http": "http://127.0.0.1:10000", "https": "http://[::1]:10000", "all": "http://example.invalid",
        }):
            self.assertEqual(cli_profile.local_proxy(), {
                "HTTP_PROXY": "http://127.0.0.1:10000", "HTTPS_PROXY": "http://[::1]:10000",
                "NO_PROXY": "localhost,127.0.0.1,::1",
            })
        for url in ("http://host.invalid:8080", "https://localhost:1234/?secret", "http://user:pwd@127.0.0.1:80",
                    "http://127.0.0.1:invalid", "file:///tmp/proxy", "http://localhost:8080/path"):
            with patch.object(cli_profile, "getproxies", return_value={"https": url}):
                self.assertEqual(cli_profile.local_proxy(), {})

    def test_auto_detect_prefers_cli_no_account_or_path_data(self):
        status = self.agent.status()
        self.assertEqual(status["mode"], "ask")
        self.assertTrue(status["providers"][0]["cli"])
        self.assertNotIn(str(self.home), str(status))
        self.assertFalse(self.calls.exists())
        with patch.dict(os.environ, {"OPENAI_API_KEY": "PRIVATE", "ANTHROPIC_API_KEY": "PRIVATE",
                                     "NODE_OPTIONS": "PRIVATE", "OTHER_SECRET": "PRIVATE"}):
            result = self.analyze()
        self.assertEqual(result["status"], "done")
        self.assertEqual((result["provider"], result["focus"]), ("codex", "tasks"))
        self.approve.assert_called_once_with("codex", self.event, True)
        self.assertEqual(self.prefs.values, {})
        self.assertTrue(self.agent.status()["once"])
        self.assertEqual(result, self.analyze())
        self.summary["Codex"]["待人工核对的旧任务数"] = 0
        self.assertEqual(self.analyze(), {"status": "local"})
        self.assertEqual(self.calls.read_text().splitlines(), ["codex"])
        self.approve.assert_called_once()

    def test_auto_analyze_only_when_summary_changes(self):
        self.approve.return_value = "auto"
        self.assertEqual(self.analyze()["status"], "done")
        self.assertEqual(self.prefs.values, {"cleanupAnalyzer": "codex"})
        self.assertEqual(self.analyze()["status"], "done")
        self.summary["Codex"]["待人工核对的旧任务数"] = 0
        self.assertEqual(self.agent.analyze(self.summary, self.event)["focus"], "files")
        self.approve.assert_called_once()
        self.assertEqual(self.calls.read_text().splitlines(), ["codex", "codex"])
        self.assertEqual(self.prefs.values, {"cleanupAnalyzer": "codex"})

    def test_no_candidates_no_prompts_no_jobs(self):
        for data in self.summary.values():
            for key in data:
                data[key] = 0
        self.assertEqual(self.analyze(), {"status": "local"})
        self.approve.assert_not_called()
        self.assertFalse(self.calls.exists())

    def test_local_is_persistent_and_never_starts_remote_analysis(self):
        self.approve.return_value = "local"
        self.assertEqual(self.analyze(), {"status": "local"})
        self.assertEqual(self.agent.mode(), "local")
        self.approve.reset_mock()
        self.assertEqual(self.analyze(), {"status": "local"})
        self.approve.assert_not_called()
        self.assertFalse(self.calls.exists())

    def test_provider_configuration_requires_specific_consent(self):
        self.bind("local")
        for mode in ("any", "", "claude-acp", "codex --help"):
            with self.assertRaises(Unavailable):
                self.agent.configure(mode, self.event)
        self.approve.return_value = None
        with self.assertRaises(Cancelled):
            self.agent.configure("claude", self.event)
        self.assertEqual(self.agent.mode(), "local")
        self.approve.return_value = "auto"
        self.assertEqual(self.agent.configure("claude", self.event)["mode"], "claude")
        self.approve.assert_called_with("claude", self.event, False)
        self.assertEqual(self.analyze()["provider"], "claude")
        self.assertEqual(self.calls.read_text().splitlines(), ["claude"])
        self.agent.configure("local", self.event)
        self.assertEqual(self.analyze(), {"status": "local"})
        self.assertEqual(self.calls.read_text().splitlines(), ["claude"])

    def test_missing_fixture_executables_never_launch_global_agent(self):
        for binary in (self.home / ".local/bin").iterdir():
            binary.unlink()
        with patch("App.planner.subprocess.Popen") as start:
            self.assertEqual(self.analyze(), {"status": "local"})
            self.approve.assert_not_called()
            self.bind("claude")
            self.assertEqual(self.analyze()["status"], "error")
            start.assert_not_called()

    def test_does_not_fall_back_to_an_unapproved_provider(self):
        self.bind("codex")
        (self.home / ".local/bin/codex").unlink()
        result = self.analyze()
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["provider"], "codex")
        self.assertFalse(self.calls.exists())
        self.approve.assert_not_called()

    def test_acp_opt_in_uses_the_same_strict_result_schema(self):
        self.bind("codex-acp")
        result = self.analyze()
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["focus"], "files")
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.assertFalse(self.calls.exists())

    def test_picture_focus_requires_matching_local_counts(self):
        self.bind("codex")
        self.summary["Codex"]["待人工核对的旧任务数"] = 0
        for key, focus in (("连续图片组数", "frames"), ("可供预览的生成图片数", "generated")):
            answer = json.dumps({"focus": focus, "reason": "先在本机预览图片。"})
            with patch.object(planner, "run_cli", return_value=answer):
                self.assertEqual(self.analyze()["status"], "error")
                self.summary["Codex"][key] = 1
                self.assertEqual(self.analyze()["focus"], focus)
                self.summary["Codex"][key] = 0
        self.assertFalse(self.calls.exists())

    def test_rejects_actions_invalid_advice_and_unavailable_focus(self):
        valid = {"focus": "files", "reason": "核对缓存。"}
        self.assertEqual(planner.parse_answer(json.dumps(valid), {"files"}), valid)
        for value in (dict(valid, command="delete"), dict(valid, ids=["one"]), dict(valid, focus="tasks"),
                      dict(valid, focus=["bad"]), {"focus": "files"}, dict(valid, reason="<b>text</b>"),
                      dict(valid, reason="line\nbreak"), dict(valid, reason="x" * 101), {}, None):
            with self.assertRaises(Unavailable):
                planner.parse_answer(json.dumps(value), {"files"})
        with patch("App.planner.run_cli", return_value="PRIVATE: malformed model reply"):
            result = self.analyze()
            self.assertEqual(result["status"], "error")
            self.assertNotIn("PRIVATE", str(result))

    def test_closed_cancelled_and_timed_out_job_cannot_start_or_store_a_result(self):
        self.event.set()
        with patch("App.planner.subprocess.Popen") as start:
            with self.assertRaises(Cancelled):
                self.analyze()
            start.assert_not_called()
        self.event.clear()
        lookup = self.agent.lookup("codex")
        self.script("import time\ntime.sleep(10)")
        started = time.monotonic()
        with self.assertRaisesRegex(Unavailable, "超时"):
            planner.run_cli(self.home, lookup, "test", self.event, timeout=.2)
        self.assertLess(time.monotonic() - started, 4)
        timer = Timer(.2, self.event.set)
        timer.start()
        try:
            with self.assertRaises(Cancelled):
                self.analyze()
        finally:
            timer.join()
        self.assertIsNone(self.agent.result)
        self.assertFalse(self.calls.exists())

    def script(self, code):
        cli = self.home / ".local/bin/codex"
        cli.write_text(cli.read_text().splitlines()[0] + "\n" + code + "\n")

    def test_caps_output_and_never_surfaces_process_details(self):
        lookup = self.agent.lookup("codex")
        for script in ('print("x" * 17000)', 'raise RuntimeError("PRIVATE")', 'import sys\nsys.stdout.buffer.write(b"\\xff")'):
            self.script(script)
            with self.assertRaises(Unavailable) as exc:
                planner.run_cli(self.home, lookup, "test", self.event)
            self.assertNotIn("PRIVATE", str(exc.exception))
            self.assertNotIn(str(self.home), str(exc.exception))

    def test_timed_out_consent_leaves_no_preference_or_inference(self):
        self.approve.return_value = False
        self.assertEqual(self.analyze(), {"status": "local"})
        self.assertEqual(self.prefs.values, {})
        self.assertFalse(self.calls.exists())
