"""Run the real library against disposable data for each Playwright test."""

import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from App import advisor, planner
from App.cleanup import execute
from App.library import Library
from App.storage import Unavailable
from App.targets import execute_targets
from sample_data import project_samples, registered_job
from sample_data import (CLAUDE_RECORD, RECORD, age_tree, app_bundle, app_data, install_peers, old_task,
                         disk_samples, populate, put, native_sessions, picture_samples, sessions, title_index)


class Preferences:
    mode = "codex"

    def stringForKey_(self, key):
        return self.mode

    def setObject_forKey_(self, value, key):
        self.mode = value


def main(home):
    scenario = os.environ.get("AGENTDISK_TEST_SCENARIO", "")

    def move(path, _):
        # This test has no macOS Trash capability.
        assert path.is_relative_to(home)
        if scenario == "uninstall-partial" and path == home / ".codex" and not (home / "failed-once").exists():
            (home / "failed-once").touch()
            return "failed", "临时目录拒绝移动", ""
        if scenario == "safe-partial" and path.name == "abcdef1234567890_0":
            return "failed", "临时目录拒绝移动", ""
        if scenario == "partial" and path.name == "codex-tui.log.1":
            return "failed", "临时目录拒绝移动", ""
        target = home / (".Trash" if scenario in ("disk", "plain") else "test-trash") / path.name
        target.parent.mkdir(exist_ok=True)
        if target.exists():
            target = target.with_name(f"{len(list(target.parent.iterdir()))}-{target.name}")
        path.rename(target)
        return "moved", "已核对", str(target)

    def mover(catalog, selected, record):
        def busy(paths):
            return {p.stat().st_ino for p in paths if scenario == "safe-partial" and p.name == "0000000000000000_0"}
        execute(catalog, selected, record, checker=busy, move=move)

    def manage(review, selected, record):
        execute_targets(review, selected, record, check_idle=lambda _: True, move=move)

    populate(home)
    install_peers(home)
    preferences = Preferences()
    if scenario == "disk":
        disk_samples(home)
        preferences.mode = "local"
    if scenario == "project-sync":
        project_samples(home)
        put(home, "Unusual/整盘项目/go.mod")
        preferences.mode = "local"
    if scenario == "workspace":
        disk_samples(home)
        project_samples(home)
        preferences.mode = "local"
    if scenario == "first-use":
        preferences.mode = "ask"
    agent = planner.Planner(home, preferences, lambda *args: "auto")
    earlier = old_task(home)
    old_task(home, "最近的任务", days=1)
    if scenario == "pictures":
        preferences.mode = "local"
        picture_samples(home)
        empty = old_task(home, "待整理草稿", outputs=False)
        (empty / "outputs").mkdir()
        age_tree(empty, 15)
    if scenario == "discovery":
        sample = b"v" * (1024 * 1024)
        put(earlier, "work/render.mp4", sample)
        put(earlier, "outputs/final.mp4", sample)
        put(earlier, "tmp/other.mp4", sample[:-1] + b"b")
        put(home, ".codex/generated_images/12345678-1234-1234-1234-aaaa12345678/extra.png", sample)
        age_tree(earlier, 19)
        put(home, RECORD.replace("sessions/2026/01/02", "archived_sessions").replace("12345678", "98765432"), days=40)
        put(home, ".claude/projects/test/id/tool-results/data.txt")
        put(home, ".codex/thread_history_1.sqlite-wal")
    app_bundle(home)
    chatgpt = app_bundle(home, "ChatGPT", "com.openai.codex")
    put(home, "Library/Preferences/com.openai.codex.plist")
    if scenario == "many":
        for n in range(16):
            app_bundle(home, f"Demo {n}", f"org.example.demo{n}")
    if scenario in ("many", "safe-partial"):
        for i in range(62 if scenario == "many" else 2):
            put(home, f"Library/Application Support/Codex/Cache/Cache_Data/{i:016x}_0", days=4)
    app_data(home)
    put(home, ".codex/log/codex-tui.log.1", days=3)
    put(home, CLAUDE_RECORD.replace("87654321", "99999999"), days=20000 if scenario == "sessions" else 2)
    put(home, "Documents/Codex/demo/test.txt")
    if scenario == "sessions":
        sessions(home)
        title_index(home)
        native_sessions(home)
    if scenario == "session-pages":
        # The newest Codex record belongs on page two by allocated size.
        for i in range(1, 52):
            path = RECORD.replace("aaaa12345678", f"aaaa700000{i:02d}")
            put(home, path, b"x" * (131072 if i == 51 else 65536), days=i)
    if scenario == "plain":
        home = home / "no-agents"
        (home / "Library/Application Support").mkdir(parents=True)
        disk_samples(home)
        install_peers(home, commands=())
        agent = planner.Planner(home, preferences, lambda *args: "auto")
    library = Library(home, confirm=lambda rows, deadline: True, reveal=lambda _: None, mover=mover, target_mover=manage)
    running = scenario == "running"

    def is_running(key):
        nonlocal running
        if running and key == "com.openai.codex":
            running = False
            return True
        return False

    library.applications.is_running = is_running
    library.applications.verify_codex = lambda path: path == chatgpt
    try:
        if scenario == "workspace":
            put(home, "Applications/Paper Garden.app/Contents/Resources/fixture", b"x" * 262144)
            put(home, "Projects/本地文档检索/.venv/.env", b"fixture")
            age_tree(home / "Projects/本地文档检索", 4)
            registered_job(library.jobs)
            gone = app_bundle(home, "Past", "test.past")
            put(home, "Library/Caches/test.past/temp")
            library.applications.list()
            library.footprints.note()
            gone.rename(home / "out-of-scope.app")
            library.install_disk(library.build_disk(Event(), lambda _: None))
            library.drop_disk()
            put(home, "Downloads/新增示例.txt", days=3)
        library.scan(Event(), lambda _: None, None)
        if scenario != "plain":
            put(home, ".codex/files/more.bin", b"x" * (1024 * 1024))
        choices = 0
        project_loads = 0
        for line in sys.stdin:
            request = json.loads(line)
            op = request["op"]
            response = {"request": request["request"]}
            try:
                if op == "scanDisk":
                    assert request["args"] == {}
                    result = library.install_disk(library.build_disk(Event(), lambda _: None))
                elif op == "projects" and scenario == "project-sync":
                    result = library.request(op, request["args"])
                    if "rows" in result:
                        project_loads += 1
                        if project_loads == 1:
                            put(home, "Projects/新增服务/go.mod")
                        if project_loads == 2:
                            (home / "Projects/新增服务").rename(home / "Projects/改名后的服务")
                elif op == "chooseProject":
                    assert request["args"] == {} and scenario == "workspace"
                    choices += 1
                    folder = home / "Sandbox/Clients"
                    put(folder, "示例套件/UI/package.json", b"{}")
                    put(folder, "示例套件/App/go.mod")
                    (folder / "示例套件/.git").mkdir(exist_ok=True)
                    (home / "Empty").mkdir(exist_ok=True)
                    result = library.register_project(folder if choices <= 2 else home / "Empty")
                elif op in ("scan", "choose", "forget"):
                    extra = home / "chosen" if op == "choose" else None
                    if extra:
                        put(home, "chosen/extra.txt")
                    result = library.scan(Event(), lambda _: None, extra)
                elif op == "compareMedia":
                    assert scenario == "discovery" and set(request["args"]) == {"snapshot", "scope"}
                    result = library.compare_media(request["args"]["snapshot"], Event(), lambda _: None,
                                                   lambda _: True, scope=request["args"]["scope"])
                elif op == "cleanSafe":
                    args = request["args"]
                    assert set(args) == {"ticket", "grant"} and args["grant"] == ""
                    result = library.clean_safe(args["ticket"], lambda *_: None)
                elif op == "agentStatus":
                    result = agent.status()
                elif op == "agentAnalyze":
                    prompt = request["args"].pop("prompt", False)
                    assert type(prompt) is bool and set(request["args"]) == {"snapshot"}
                    summary = library.request("adviceSummary", request["args"])
                    result = agent.analyze(summary, Event(), prompt=prompt)
                elif op == "agentConfigure":
                    result = agent.configure(request["args"]["mode"], Event())
                elif op == "agentCheck":
                    assert request["args"]["provider"] == "codex"
                    command = [sys.executable, "-u", str(Path(__file__).with_name("fake_acp.py").resolve()), "handshake"]
                    result = advisor.invoke(command, {"HOME": str(home)}, None, Event(), timeout=3)
                elif op in ("agentCancel", "cancel"):
                    result = True
                else:
                    result = library.request(op, request["args"])
                if op in ("scan", "choose", "forget", "projects", "chooseProject", "forgetProjectLocation",
                          "appSizes", "scanDisk", "setMonitoring",
                          "releaseDisk", "confirmDisk", "cleanSafe", "confirm"):
                    response["changes"] = library.changes.summary()
                response["result"] = result
            except Unavailable as exc:
                response["error"] = str(exc)
            print(json.dumps(response), flush=True)
    finally:
        library.close()


if __name__ == "__main__":
    with TemporaryDirectory() as directory, patch("App.library.volume", return_value={
        "free": 128 * 1024**3, "total": 512 * 1024**3,
    }):
        main(Path(directory).resolve())
