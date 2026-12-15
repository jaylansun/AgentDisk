"""Run the real library against disposable data for each Playwright test."""

import json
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
from sample_data import CLAUDE_RECORD, app_bundle, app_data, install_peers, old_task, populate, put


class Preferences:
    mode = "codex"

    def stringForKey_(self, key):
        return self.mode

    def setObject_forKey_(self, value, key):
        self.mode = value


def main(home):
    def move(path, _):
        # This test has no macOS Trash capability.
        assert path.is_relative_to(home)
        target = home / "test-trash" / path.name
        target.parent.mkdir(exist_ok=True)
        path.rename(target)
        return "moved", "已核对", str(target)

    def mover(catalog, selected, record):
        execute(catalog, selected, record, checker=lambda _: set(), move=move)

    def manage(review, selected, record):
        execute_targets(review, selected, record, check_idle=lambda _: True, move=move)

    populate(home)
    install_peers(home)
    agent = planner.Planner(home, Preferences(), lambda *args: "auto")
    old_task(home)
    old_task(home, "最近的任务", days=1)
    app_bundle(home)
    app_data(home)
    put(home, ".codex/log/codex-tui.log.1", days=3)
    put(home, CLAUDE_RECORD.replace("87654321", "99999999"), days=2)
    put(home, "Documents/Codex/demo/test.txt")
    library = Library(home, confirm=lambda rows, deadline: True, reveal=lambda _: None, mover=mover, target_mover=manage)
    library.applications.is_running = lambda _: False
    try:
        library.scan(Event(), lambda _: None, None)
        put(home, ".codex/files/more.bin", b"x" * (1024 * 1024))
        for line in sys.stdin:
            request = json.loads(line)
            op = request["op"]
            response = {"request": request["request"]}
            try:
                if op in ("scan", "choose", "forget"):
                    extra = home / "chosen" if op == "choose" else None
                    if extra:
                        put(home, "chosen/extra.txt")
                    result = library.scan(Event(), lambda _: None, extra)
                elif op == "agentStatus":
                    result = agent.status()
                elif op == "agentAnalyze":
                    assert set(request["args"]) == {"snapshot"}
                    summary = library.request("adviceSummary", request["args"])
                    result = agent.analyze(summary, Event())
                elif op == "agentConfigure":
                    result = agent.configure(request["args"]["mode"], Event())
                elif op == "agentCheck":
                    assert request["args"]["provider"] == "codex"
                    command = [sys.executable, "-u", str(Path(__file__).with_name("fake_acp.py").resolve()), "handshake"]
                    result = advisor.invoke(command, {"HOME": str(home)}, None, Event(), timeout=3)
                elif op == "agentCancel":
                    result = True
                else:
                    result = library.request(op, request["args"])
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
