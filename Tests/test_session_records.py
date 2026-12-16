"""Only synthetic records in temporary profiles. No real CLI, Trash or chat history."""

import io
import os
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

try:
    from compression import zstd
except ImportError:
    from backports import zstd

from App import session_index, session_records as records
from App.library import Library
from App.session_brief import Brief, SEED, WINDOW, sample
from App.storage import Cancelled, Unavailable
from App.targets import execute_targets
from sample_data import CLAUDE_ID, CLAUDE_RECORD, CODEX_ID, RECORD, lines, populate, put, sessions, title_index


class SessionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        populate(self.home)
        self.code, self.claude = sessions(self.home)
        self.allow = Mock(return_value=True)
        self.confirm = Mock(return_value=True)
        self.idle = Mock(return_value=True)
        self.moved = []

        def move(path, _):
            self.assertTrue(path.is_relative_to(self.home))
            target = self.home / "test-bin" / path.name
            target.parent.mkdir(exist_ok=True)
            path.rename(target)
            self.moved.append(path)
            return "moved", "测试", str(target)

        def execute(review, items, record):
            execute_targets(review, items, record, check_idle=self.idle, move=move)

        self.lib = Library(self.home, confirm=self.confirm, target_mover=execute)
        self.addCleanup(self.lib.close)
        self.scan()

    def scan(self):
        self.report = self.lib.scan(Event(), lambda _: None, None)
        self.snapshot = self.lib.catalog.snapshot
        self.codex_id = self.rows("codex")[0]["id"]
        self.claude_id = self.rows("claude")[0]["id"]

    def req(self, op, **args):
        return self.lib.request(op, dict(snapshot=self.snapshot, **args))

    def rows(self, scope="all", query=""):
        return self.req("sessions", scope=scope, order="recent", minimum=0, query=query, offset=0)["rows"]

    def briefs(self, *ids, cancel=None, progress=None):
        return self.lib.summarize_sessions(dict(snapshot=self.snapshot, ids=list(ids)),
                                           cancel or Event(), progress or (lambda _: None), self.allow)

    def preview(self, id=None):
        return self.req("previewSession", id=id or self.codex_id)

    def test_names_load_automatically_once_only_in_list_and_search(self):
        title_index(self.home)
        with patch.object(records, "read_record", side_effect=AssertionError), patch.object(
                session_index, "codex_names", wraps=session_index.codex_names) as parse:
            self.lib.scan(Event(), lambda _: None, None)
            self.snapshot = self.lib.catalog.snapshot
            advice = self.req("adviceSummary")
            parse.assert_not_called()
            row = self.rows("search", "商城")[0]
            self.codex_id = row["id"]
            self.assertEqual(row["name"], "商城登录故障排查")
            self.assertEqual(row["titleKind"], "index")
            self.assertFalse(row["brief"])
            self.assertFalse(self.rows(query="旧标题"))
            self.assertFalse(self.rows(query="跨来源"))
            self.assertEqual(advice, self.req("adviceSummary"))
            self.assertNotIn("商城", str(list(self.lib.journal.db.iterdump())))
            self.assertEqual(parse.call_count, 1)
            self.allow.assert_not_called()
        self.briefs(self.codex_id)
        self.assertEqual(self.rows(query="弱网")[0]["name"], "商城登录故障排查")
        self.req("edit", id=self.codex_id, alias="我的名字", saved=True)
        self.assertEqual(self.rows(query="商城")[0]["name"], "我的名字")
        self.req("clearSessionBriefs")
        self.assertEqual(self.rows(query="商城")[0]["indexedTitle"], "商城登录故障排查")
        self.assertFalse(self.rows(query="弱网"))

    def test_no_index_fallback_no_unknown_paths_and_no_substitutions(self):
        self.assertFalse(self.rows("codex")[0]["indexedTitle"])
        index = title_index(self.home)
        self.lib.scan(Event(), lambda _: None, None)
        self.snapshot = self.lib.catalog.snapshot
        index.unlink()
        index.symlink_to(self.code)
        self.assertFalse(self.rows("codex")[0]["indexedTitle"])
        self.scan()
        self.assertFalse(self.rows("codex")[0]["indexedTitle"])
        with self.assertRaises(Unavailable):
            self.req("loadSessionTitles")

    def test_index_tail_is_bounded_and_ignores_garbage_and_cleared_titles(self):
        index = title_index(self.home)
        index.write_bytes(b"x" * (session_index.INDEX_BYTES + 50) + b"\nnot-json\n" + index.read_bytes())
        self.scan()
        self.assertTrue(self.rows(query="商城"))
        with index.open("ab") as out:
            out.write(lines(dict(id=CODEX_ID, thread_name="")))
        self.scan()
        self.assertFalse(self.rows(query="商城"))

    def test_fast_path_reads_only_end_windows_then_widens_on_demand(self):
        class Counter(io.BytesIO):
            total = 0

            def read(self, n=-1):
                chunk = super().read(n)
                self.total += len(chunk)
                return chunk

        parts = self.code.read_bytes().splitlines(keepends=True)
        padding = b"x" * (3 * WINDOW) + b"\n"
        for lead, expected in ((b"", 2 * SEED), (b"x" * (2 * SEED) + b"\n", 2 * WINDOW)):
            blob = lead + b"".join(parts[:3]) + padding + b"".join(parts[3:])
            handle = Counter(blob)
            brief = Brief()
            sample(handle, False, len(blob), brief, "codex", CODEX_ID, lambda: None)
            self.assertEqual(handle.total, expected)
            self.assertIn("真机验证", brief.result()["reply"])

    def test_scan_and_search_never_read_content_consent_is_specific(self):
        with patch.object(records, "read_record", wraps=records.read_record) as reading:
            self.scan()
            self.assertEqual(self.rows(query="登录"), [])
            self.assertTrue(all(not g["brief"] for g in self.rows()))
            self.allow.return_value = False
            with self.assertRaises(Cancelled):
                self.briefs(self.codex_id)
            reading.assert_not_called()
            self.allow.return_value = True
            self.assertEqual(self.briefs(self.codex_id), dict(ready=1, skipped=0))
            self.assertEqual(reading.call_count, 1)
            self.assertIn(CODEX_ID, str(self.allow.call_args))
            self.assertNotIn(CLAUDE_ID, str(self.allow.call_args))
        self.assertFalse(self.confirm.called)
        self.assertEqual(self.rows("claude")[0]["brief"], None)
        row = self.rows(query="弱网")[0]
        self.assertEqual(row["name"], "修复登录超时")
        self.assertIn("页面一直卡住", row["brief"]["start"])
        self.assertIn("弱网测试", row["brief"]["latest"])
        self.assertIn("尚未完成真机验证", row["brief"]["reply"])
        self.assertNotIn("private", str(row))
        self.assertEqual(self.rows(query="private"), [])

    def test_page_consent_search_alias_and_ephemeral_storage(self):
        advice = self.req("adviceSummary")
        self.req("edit", id=self.claude_id, alias="经营月报", saved=False)
        self.assertEqual(self.briefs(self.codex_id, self.claude_id)["ready"], 2)
        row = self.rows("search", "原始数据")[0]
        self.assertEqual(row["name"], "经营月报")
        self.assertEqual(row["brief"]["title"], "汇总季度销售数据")
        self.assertNotIn("thinking", str(row))
        self.assertEqual(self.req("adviceSummary"), advice)
        self.assertNotIn("季度销售", str(self.lib.request("history", dict(offset=0))))
        self.assertNotIn("季度销售", str(list(self.lib.journal.db.iterdump())))
        self.assertNotIn("弱网", str(list(self.lib.catalog.db.iterdump())))
        self.req("clearSessionBriefs")
        self.assertFalse(self.rows("search", "原始数据"))
        self.assertEqual(self.rows("claude")[0]["name"], "经营月报")
        self.briefs(self.codex_id)
        self.scan()
        self.assertFalse(self.rows(query="弱网"))

    def test_bad_arguments_ambiguous_ids_and_custom_roots_are_not_read(self):
        shared = self.rows("shared")[0]["id"]
        for ids in ([], [shared], [self.codex_id] * 2, [1], [["bad"]], ["../../fake"], [self.claude_id]*51):
            with self.assertRaises(Unavailable):
                self.briefs(*ids)
        with self.assertRaises(Unavailable):
            self.req("summarizeSessions", ids=[self.codex_id])
        with self.assertRaises(Unavailable):
            self.lib.summarize_sessions(dict(snapshot=self.snapshot, ids=[self.codex_id], path=RECORD),
                                        Event(), lambda _: None, self.allow)
        stale = self.codex_id
        self.lib.codex_home = self.home / "private"
        put(self.lib.codex_home, RECORD.removeprefix(".codex/"), days=80)
        self.scan()
        for key in (stale, shared, self.codex_id):
            with self.assertRaises(Unavailable):
                self.briefs(key)
            with self.assertRaises(Unavailable):
                self.preview(key)
        self.allow.assert_not_called()

    def test_cancel_after_first_member_discards_the_whole_batch(self):
        cancel = Event()
        with self.assertRaises(Cancelled):
            self.briefs(self.codex_id, self.claude_id, cancel=cancel, progress=lambda _: cancel.set())
        self.assertFalse(self.lib.catalog.briefs)

    def test_link_or_replacement_after_scan_cannot_be_read_or_moved(self):
        original = self.code.rename(self.home / "hidden")
        for action in ("symlink", "link", "copy"):
            if action == "symlink":
                self.code.symlink_to(original)
            elif action == "link":
                os.link(original, self.code)
            else:
                put(self.home, RECORD, original.read_bytes(), days=3)
            self.assertEqual(self.briefs(self.codex_id)["skipped"], 1)
            with self.assertRaises(Unavailable):
                self.preview()
            self.code.unlink()
        self.assertEqual(self.moved, [])

    def test_parent_swap_blocks_reads_and_removal_even_when_file_stamp_is_unchanged(self):
        before = self.code.stat()
        root = self.home / ".codex"
        previous = root.rename(self.home / "previous")
        root.mkdir()
        (previous / "sessions").rename(root / "sessions")
        self.assertEqual(self.code.stat().st_ino, before.st_ino)
        self.assertEqual(self.code.stat().st_ctime_ns, before.st_ctime_ns)
        self.assertEqual(self.briefs(self.codex_id)["skipped"], 1)
        with self.assertRaises(Unavailable):
            self.preview()
        self.assertFalse(self.moved)

    def test_unchanged_name_size_and_mtime_do_not_allow_changed_content(self):
        before = self.code.stat()
        time.sleep(.01)
        self.code.write_bytes(b"x" * before.st_size)
        os.utime(self.code, ns=(before.st_atime_ns, before.st_mtime_ns))
        with self.assertRaises(Unavailable):
            self.preview()
        self.assertEqual(self.briefs(self.codex_id)["skipped"], 1)

    def test_saved_and_recent_are_protected_but_can_be_inspected(self):
        token = self.preview()["token"]
        self.req("edit", id=self.codex_id, alias="", saved=True)
        self.assertEqual(self.briefs(self.codex_id)["ready"], 1)
        with self.assertRaises(Unavailable):
            self.req("confirm", token=token)
        with self.assertRaisesRegex(Unavailable, "保留"):
            self.preview()
        self.claude.touch()
        self.scan()
        with self.assertRaisesRegex(Unavailable, "刚有写入"):
            self.preview(self.claude_id)
        self.assertFalse(self.confirm.called)
        self.assertFalse(self.moved)

    def test_trash_codex_segments_only_never_the_index_related_files_or_work(self):
        archive = put(self.home, RECORD.replace("sessions/2026/01/02", "archived_sessions"), self.code.read_bytes(), days=50)
        segment = put(self.home, RECORD.replace(".jsonl", "_" + CLAUDE_ID + ".jsonl.zst"),
                      zstd.compress(self.code.read_bytes()), days=2)
        keep = [put(self.home, path, days=40) for path in (
            ".codex/thread_history_1.sqlite", ".codex/session_index.jsonl", ".codex/state_5.sqlite",
            f".codex/generated_images/{CODEX_ID}/cover.png", f".codex/attachments/{CODEX_ID}/data.csv",
            "Documents/Codex/project/outputs/report.pdf")]
        self.scan()
        self.briefs(self.codex_id)
        plan = self.preview()
        self.assertEqual(len(plan["rows"]), 3)
        self.assertTrue(all(x["kind"] == "transcript" for x in plan["rows"]))
        self.assertNotIn("previewTargets", str(plan))
        with self.assertRaises(Unavailable):
            self.req("previewTargets", inspection=self.lib.inspection.token, ids=[plan["rows"][0]["id"]])
        plan = self.preview()
        self.confirm.return_value = False
        self.assertFalse(self.req("confirm", token=plan["token"]))
        self.assertFalse(self.moved)
        self.confirm.return_value = True
        with self.assertRaises(Unavailable):
            self.req("confirm", token=plan["token"])
        moved = self.req("confirm", token=self.preview()["token"])
        self.assertEqual(moved["moved"], 3)
        self.assertCountEqual(self.moved, [self.code, archive, segment])
        self.assertTrue(all(item.exists() for item in keep + [self.claude]))
        op = next(x for x in self.lib.request("history", dict(offset=0))["rows"] if x["type"] == "move")
        self.assertEqual(op["kind"], "session")
        self.assertNotIn("登录", str(op))
        self.assertNotIn("弱网", str(op))

    def test_claude_children_move_together_but_only_read_the_main_record(self):
        sub = put(self.home, f".claude/projects/-demo/{CLAUDE_ID}/subagents/agent-abc.jsonl",
                  lines(dict(type="user", message=dict(role="user", content="子会话不应读取"))), days=1)
        other = put(self.home, CLAUDE_RECORD.replace("-demo", "-other"), days=2)
        tool = put(self.home, f".claude/projects/-demo/{CLAUDE_ID}/tool-results/data.txt", days=3)
        self.scan()
        with patch.object(records, "read_record", wraps=records.read_record) as reading:
            self.briefs(self.claude_id)
            self.assertEqual(reading.call_count, 1)
        self.assertFalse(self.rows(query="子会话不应"))
        plan = self.preview(self.claude_id)
        self.assertEqual(self.req("confirm", token=plan["token"])["moved"], 2)
        self.assertCountEqual(self.moved, [self.claude, sub])
        self.assertTrue(tool.exists() and other.exists() and self.code.exists())

    def test_busy_or_changed_member_aborts_whole_session(self):
        put(self.home, f".claude/projects/-demo/{CLAUDE_ID}/subagents/agent-01.jsonl", days=2)
        self.scan()
        self.idle.side_effect = [True, False]
        self.assertEqual(self.req("confirm", token=self.preview(self.claude_id)["token"])["skipped"], 2)
        self.scan()
        self.idle.side_effect = None
        self.idle.return_value = True
        self.confirm.side_effect = lambda *_: (self.claude.touch() or True)
        self.assertEqual(self.req("confirm", token=self.preview(self.claude_id)["token"])["skipped"], 2)
        self.assertEqual(self.moved, [])

    def test_compressed_and_damaged_record_per_session_fallback(self):
        self.code.rename(self.home / "plain")
        put(self.home, RECORD+".zst", zstd.compress((self.home/"plain").read_bytes()), days=9)
        self.claude.write_bytes(b"invalid JSON\n")
        self.scan()
        self.assertEqual(self.briefs(self.codex_id, self.claude_id), dict(ready=1, skipped=1))
        self.assertIn("修复登录超时", self.rows("codex")[0]["name"])
        self.assertTrue(self.rows("claude")[0]["brief"]["reason"])

    def test_large_file_sampling_does_not_include_intermediate_tool_text(self):
        events = self.code.read_bytes().splitlines(keepends=True)
        data = b"".join(events[:3]) + b"x" * (3 * WINDOW) + b"\n" + b"".join(events[3:])
        summary = Brief()
        sample(io.BytesIO(data), False, len(data), summary, "codex", CODEX_ID, lambda: None)
        result = summary.result()
        self.assertTrue(result["partial"])
        self.assertIn("修复登录", result["title"])
        self.assertIn("尚未完成", result["reply"])
        compressed = zstd.compress(data)
        summary = Brief()
        sample(io.BytesIO(compressed), True, len(compressed), summary, "codex", CODEX_ID, lambda: None)
        self.assertTrue(summary.partial)
        self.assertFalse(summary.result()["reply"])

    def test_side_boundary_discards_the_parent_and_never_becomes_a_session_title(self):
        prior = lines(dict(type="event_msg", payload=dict(type="user_message", message="这是父会话里的事。")),
                      dict(type="event_msg", payload=dict(type="agent_message", message="这是之前的回复。")))
        boundary = lines(dict(type="response_item", payload=dict(type="message", role="user",
                         content=[dict(type="input_text", text="Side conversation boundary. Parent transcript follows rules.")])))
        current = lines(dict(type="event_msg", payload=dict(type="user_message", message="解释任务队列的重试逻辑。")),
                        dict(type="event_msg", payload=dict(type="agent_message", message="三次失败后暂停。")))
        for padding in (b"", b"x" * (3 * WINDOW) + b"\n"):
            self.code.write_bytes(prior + padding + boundary + current)
            self.scan()
            result = self.req("sessionExcerpt", id=self.codex_id)
            self.assertEqual(result["name"], "解释任务队列的重试逻辑")
            self.assertNotIn("父会话", str(result))
            self.assertNotIn("boundary", str(result))
            self.assertEqual(result["brief"]["reply"], "三次失败后暂停。")
        self.code.write_bytes(prior + boundary)
        self.scan()
        self.assertIn("reason", self.req("sessionExcerpt", id=self.codex_id)["brief"])

    def test_single_auto_excerpt_uses_verified_id_only_and_switch_survives_restart(self):
        title_index(self.home)
        self.scan()
        before = self.req("adviceSummary")
        with patch.object(records, "read_record", wraps=records.read_record) as opened:
            for args in ({"ids": [self.codex_id]}, {"id": self.codex_id, "path": RECORD},
                         {"id": self.rows("shared")[0]["id"]}, {"id": "../data"}):
                with self.assertRaises(Unavailable):
                    self.req("sessionExcerpt", **args)
            opened.assert_not_called()
            for _ in range(2):
                reply = self.req("sessionExcerpt", id=self.codex_id)
                self.assertEqual(reply["name"], "商城登录故障排查")
                self.assertIn("弱网", reply["brief"]["latest"])
            self.assertEqual(opened.call_count, 1)
            self.assertEqual(self.req("adviceSummary"), before)
            self.assertNotIn("弱网", "".join(self.lib.journal.db.iterdump()))
            self.assertNotIn("弱网", "".join(self.lib.catalog.db.iterdump()))
            with self.assertRaises(Unavailable):
                self.req("setSessionPreviews", enabled=1)
            self.req("setSessionPreviews", enabled=False)
            self.assertFalse(self.lib.catalog.briefs)
            self.assertFalse(self.rows(query="弱网"))
            self.assertEqual(self.rows("search", "商城")[0]["name"], "商城登录故障排查")
            with self.assertRaises(Unavailable):
                self.req("sessionExcerpt", id=self.codex_id)
            with self.assertRaises(Unavailable):
                self.briefs(self.claude_id)
            self.scan()
            another = Library(self.home)
            self.addCleanup(another.close)
            self.assertFalse(another.auto_preview)
            self.req("setSessionPreviews", enabled=True)
            self.assertTrue(self.req("sessionExcerpt", id=self.claude_id)["brief"]["reply"])
            self.assertEqual(opened.call_count, 2)
            self.assertFalse(self.confirm.called)
            self.assertEqual(self.moved, [])

    def test_claude_embedded_title_beats_inferred_content_but_wrong_ids_are_ignored(self):
        with self.claude.open("ab") as out:
            out.write(lines({"type": "ai-title", "aiTitle": "产品概况", "sessionId": CLAUDE_ID},
                            {"type": "custom-title", "customTitle": "准确的会话名", "sessionId": CLAUDE_ID},
                            {"type": "custom-title", "customTitle": "其他会话名", "sessionId": CODEX_ID},
                            {"type": "ai-title", "aiTitle": "最新 AI 标题", "sessionId": CLAUDE_ID}))
        self.scan()
        reply = self.req("sessionExcerpt", id=self.claude_id)
        self.assertEqual(reply["name"], "准确的会话名")
        self.assertEqual(reply["titleKind"], "customTitle")
        self.assertNotIn("其他会话名", str(reply))
        self.assertEqual(self.rows("search", "准确的")[0]["uuid"], CLAUDE_ID)
        self.assertFalse(self.rows("search", "其他会话名"))

    def test_missing_index_can_use_verified_record_dates_without_dating_partial_samples(self):
        self.code.write_bytes(lines(
            dict(type="session_meta", payload=dict(id=CODEX_ID, timestamp="2026-09-02T04:59:00Z")),
            dict(type="event_msg", timestamp="2026-09-02T05:00:00Z", payload=dict(type="user_message", message="核对日期")),
            dict(type="event_msg", timestamp="2026-09-02T05:01:00Z", payload=dict(type="agent_message", message="已核对")),
        ))
        self.scan()
        brief = self.req("sessionExcerpt", id=self.codex_id)["brief"]
        self.assertEqual(brief["created"], session_index.timestamp("2026-09-02T12:59:00+08:00"))
        self.assertEqual(brief["firstAt"], brief["created"] + 60)
        self.assertEqual(brief["lastAt"], brief["firstAt"] + 60)
        self.assertFalse(self.rows("codex")[0]["activity"])
        head, tail = self.code.read_bytes().rsplit(b'{"type":', 1)
        self.code.write_bytes(head + b"z" * (3 * WINDOW) + b'\n{"type":' + tail)
        self.scan()
        brief = self.req("sessionExcerpt", id=self.codex_id)["brief"]
        self.assertTrue(brief["created"])
        self.assertTrue(brief["partial"])
        self.assertNotIn("lastAt", brief)
        self.assertNotIn("firstAt", brief)

    def test_discard_credentials_and_no_spurious_final_response(self):
        events = lines(
            dict(type="user", message=dict(content="帮我排查 API。token=demo-private")),
            dict(type="assistant", message=dict(content="旧的回复")),
            dict(type="user", message=dict(content="现在能复现吗？发到 admin@example.com")),
            dict(type="assistant", message=dict(content=[dict(type="tool_use", input="secret")])),
        )
        summary = Brief()
        summary.add("claude", CLAUDE_ID, events, lambda: None)
        result = summary.result()
        self.assertEqual(result["reply"], "")
        self.assertNotIn("admin@", str(result))
        self.assertNotIn("demo-private", str(result))
