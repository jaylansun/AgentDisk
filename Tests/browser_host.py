"""Run the real library against disposable data for each Playwright test."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from App.cleanup import execute
from App.library import Library
from App.storage import Unavailable
from sample_data import CLAUDE_RECORD, populate, put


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

    populate(home)
    put(home, CLAUDE_RECORD.replace("87654321", "99999999"), days=2)
    put(home, "Documents/Codex/demo/test.txt")
    library = Library(home, confirm=lambda rows, deadline: True, reveal=lambda _: None, mover=mover)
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
