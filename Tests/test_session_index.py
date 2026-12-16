"""Native titles and dates are metadata. All roots and DBs here are disposable simulations."""

from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from App import session_index as index
from App.library import Library
from App.session_brief import native_title
from App.storage import Unavailable
from sample_data import CLAUDE_ID, CLAUDE_RECORD, CODEX_ID, RECORD, lines, native_sessions, populate, put, sessions, title_index

CHILD = "11111111-1212-1212-1212-cccc11111111"
BRANCH = "22222222-3434-3434-3434-dddd22222222"


class NativeTitles(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        populate(self.home)
        self.code, self.claude = sessions(self.home)
        self.state = self.home / ".codex/state_5.sqlite"
        self.lib = Library(self.home)
        self.addCleanup(self.lib.close)

    def scan(self):
        self.lib.scan(Event(), lambda _: None, None)
        self.snapshot = self.lib.catalog.snapshot

    def req(self, op, **args):
        return self.lib.request(op, dict(snapshot=self.snapshot, **args))

    def rows(self, scope="all", query="", order="recent", offset=0):
        return self.req("sessions", scope=scope, order=order, query=query, minimum=0, offset=offset)["rows"]

    def connect(self):
        db = sqlite3.connect(self.state)
        self.addCleanup(db.close)
        return db

    def test_native_names_dates_sort_and_search_without_opening_chat(self):
        native_sessions(self.home)
        put(self.home, ".codex/session_index.jsonl", lines(dict(id=CODEX_ID, thread_name="过时索引")))
        with patch("App.session_records.read_record", side_effect=AssertionError), patch.object(
                index, "read_state", wraps=index.read_state) as read:
            self.scan()
            advice = self.req("adviceSummary")
            self.assertFalse(read.called)
            self.assertIsNone(self.lib.catalog.headers)
            row = self.rows("search", "登录故障")[0]
            self.assertEqual(row["name"], "商城登录故障排查")
            self.assertEqual(row["titleKind"], "name")
            self.assertEqual(row["created"], 1788228000)
            self.assertEqual(row["activity"], 1788430222)
            self.assertEqual(row["updated"], 1788430350)
            self.assertNotEqual(row["modified"], row["activity"])
            self.assertNotIn("never", str(row))
            self.assertNotIn("旧标题", str(row))
            self.assertFalse(self.rows(query="过时索引"))
            self.assertEqual(self.rows()[0]["uuid"], CODEX_ID)
            self.assertEqual(self.rows(order="created")[0]["uuid"], CLAUDE_ID)
            self.assertEqual(read.call_count, 1)
            self.assertEqual(self.req("adviceSummary"), advice)
            self.assertNotIn("商城", "".join(self.lib.journal.db.iterdump()))
            self.assertNotIn("商城", "".join(self.lib.catalog.db.iterdump()))
        with self.assertRaises(Unavailable):
            self.rows(order="SELECT *")

    def test_legacy_db_missing_columns_and_file_time_is_not_a_chat_date(self):
        db = self.connect()
        db.execute("CREATE TABLE threads(id TEXT, title TEXT, created_at INTEGER, updated_at INTEGER)")
        db.execute("INSERT INTO threads VALUES(?,?,?,?)", (CODEX_ID.upper(), "#42 修复图标", 1770000000, 1770000123))
        db.commit()
        self.scan()
        row = self.rows("codex")[0]
        self.assertEqual(row["name"], "#42 修复图标")
        self.assertEqual((row["created"], row["activity"]), (1770000000, 1770000123))
        other = self.rows("claude")[0]
        self.assertFalse(other["activity"] or other["created"])
        self.assertEqual(other["modified"], self.claude.stat().st_mtime)
        self.assertFalse(self.state.with_name(self.state.name + "-wal").exists())

    def test_live_wal_uses_committed_display_name_and_does_not_write(self):
        native_sessions(self.home)
        db = self.connect()
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA wal_autocheckpoint=0")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.scan()
        db.execute("UPDATE threads SET name = '实时名称'")
        db.commit()
        db.execute("UPDATE threads SET name = '未提交内容'")
        version = db.execute("PRAGMA data_version").fetchone()
        baseline = {p.name: p.read_bytes() for p in (self.state, Path(str(self.state) + "-wal"))}
        self.assertEqual(self.rows("codex")[0]["name"], "实时名称")
        self.assertEqual(db.execute("PRAGMA data_version").fetchone(), version)
        self.assertEqual({p.name: p.read_bytes() for p in (self.state, Path(str(self.state) + "-wal"))}, baseline)
        db.rollback()
        db.execute("UPDATE threads SET name = '刚刚重命名'")
        db.commit()
        self.scan()
        self.assertEqual(self.rows("codex")[0]["name"], "刚刚重命名")

    def test_name_priority_legacy_title_and_invalid_placeholders(self):
        native_sessions(self.home)
        title_index(self.home)
        db = self.connect()
        db.execute("UPDATE threads SET name='其他名字', history_mode='legacy', title='旧版本界面标题'")
        db.commit()
        self.scan()
        self.assertEqual(self.rows("codex")[0]["name"], "旧版本界面标题")
        db.execute("UPDATE threads SET name=NULL, title='Side conversation boundary. Inherited history'")
        db.commit()
        self.scan()
        self.assertEqual(self.rows("codex")[0]["name"], "商城登录故障排查")
        self.assertFalse(native_title("Side conversation boundary. Example"))
        self.assertFalse(native_title(" **Side conversation boundary. Example"))
        self.assertFalse(native_title("# AGENTS.md instructions for example"))
        self.assertFalse(native_title("a" * 5500))
        self.assertEqual(native_title(" #12  正式标题 + 排查"), "#12 正式标题 + 排查")
        self.assertEqual(native_title("# Files mentioned by the user:\nfile\n## My request:\n整理数据"), "整理数据")

    def test_state_file_replacement_symlink_and_sidecar_symlink_fail_closed(self):
        native_sessions(self.home)
        title_index(self.home)
        self.scan()
        backup = self.state.with_suffix(".backup")
        self.state.rename(backup)
        self.state.write_bytes(backup.read_bytes())
        with patch.object(index.sqlite3, "connect", side_effect=AssertionError):
            self.assertEqual(self.rows("codex")[0]["titleKind"], "index")
        self.state.unlink()
        self.state.symlink_to(backup)
        self.scan()
        self.assertEqual(self.rows("codex")[0]["titleKind"], "index")
        self.state.unlink()
        backup.rename(self.state)
        for suffix in ("-shm", "-wal", "-journal"):
            link = Path(str(self.state) + suffix)
            link.symlink_to(self.code)
            self.scan()
            with patch.object(index.sqlite3, "connect", side_effect=AssertionError):
                self.assertEqual(self.rows("codex")[0]["titleKind"], "index")
            link.unlink()

    def test_bad_db_and_non_table_cannot_supply_titles_or_break_sessions(self):
        title_index(self.home)
        put(self.home, ".codex/state_5.sqlite", b"broken")
        self.scan()
        self.assertEqual(self.rows("codex")[0]["titleKind"], "index")
        self.state.unlink()
        db = self.connect()
        db.execute("CREATE VIEW threads AS SELECT '%s' AS id, '假的标题' AS name" % CODEX_ID)
        db.commit()
        self.scan()
        self.assertEqual(self.rows("codex")[0]["titleKind"], "index")

    def test_claude_names_scoped_to_project_and_timezones(self):
        path = native_sessions(self.home)
        put(self.home, CLAUDE_RECORD.replace("-demo", "-another"), self.claude.read_bytes())
        self.scan()
        row = self.rows("search", "销售汇总")
        self.assertEqual(len(row), 1)
        self.assertEqual(row[0]["project"], "-demo")
        self.assertEqual(row[0]["created"], index.timestamp("2026-09-02T13:00:00+08:00"))
        self.assertEqual(row[0]["activity"], index.timestamp("2026-09-02T08:35:19Z"))
        self.assertNotIn("first prompt", str(row))
        self.assertFalse(self.rows(query="旧的摘要"))
        for data in (b"[", b"[]", b" " * (index.INDEX_BYTES + 1), lines(dict(entries=[
                dict(sessionId=CLAUDE_ID, isSidechain=True, summary="销售汇总")]))):
            path.write_bytes(data)
            self.scan()
            self.assertFalse(self.rows(query="销售汇总"))

    def test_parent_title_is_context_only_and_children_remain_separate(self):
        native_sessions(self.home)
        db = self.connect()
        for uuid, parent, nickname in [(CHILD, CODEX_ID, "Maple"), (BRANCH, CHILD, "Elm")]:
            put(self.home, RECORD.replace(CODEX_ID, uuid), b"simulated", days=5)
            db.execute("INSERT INTO threads(id, agent_nickname) VALUES (?, ?)", (uuid, nickname))
            db.execute("INSERT INTO thread_spawn_edges VALUES(?, ?)", (parent, uuid))
        db.commit()
        self.scan()
        rows = self.rows("search", "商城登录")
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["uuid"], CODEX_ID)
        self.assertEqual(self.rows("search", "商城登录故障排查")[0]["uuid"], CODEX_ID)
        child = self.rows("codex", "Elm")[0]
        self.assertEqual(child["name"], "子智能体 · Elm")
        self.assertEqual(child["parentTitle"], "商城登录故障排查")
        self.assertFalse(child["indexedTitle"])
        self.assertEqual(len(self.req("previewSession", id=child["id"])["rows"]), 1)
        db.execute("UPDATE thread_spawn_edges SET parent_thread_id=? WHERE child_thread_id=?", (BRANCH, CHILD))
        db.commit()
        self.scan()
        self.assertFalse(self.rows("codex", "Maple")[0]["parentTitle"])

    def test_stale_or_unrelated_ids_and_ambiguous_sources_do_not_match(self):
        native_sessions(self.home)
        self.lib.codex_home = self.home / "separate"
        put(self.lib.codex_home, RECORD.removeprefix(".codex/"))
        self.scan()
        self.assertFalse(self.rows(query="商城"))
        self.assertFalse(self.rows("codex")[0]["activity"])
        self.assertFalse(self.rows("codex")[0]["readable"])

    def test_invalid_timestamps(self):
        for bad in (None, True, [], 99, 0, -1, "123", "2026-12-17", "not a date", float("inf"), 10**101):
            self.assertEqual(index.timestamp(bad), 0)
