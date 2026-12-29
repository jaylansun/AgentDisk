"""Check the actual mounted DMG, including every native dependency and packaged MCP."""

from contextlib import closing
import ctypes
import json
from pathlib import Path
import platform
import plistlib
import sqlite3
import subprocess
import sys
import tempfile
import time


def check_architecture(contents, arch):
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    for key in ("CFBundleDisplayName", "CFBundleName", "CFBundleExecutable"):
        assert info[key] == "DiskMori", (key, info[key])
    assert info["CFBundleIdentifier"] == "app.agentdisk.preview"
    # Match Mach-O and fat headers, including the extensionless Python framework.
    magic = {0xFEEDFACE, 0xFEEDFACF, 0xCAFEBABE, 0xCAFEBABF}
    native = set()
    for path in contents.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as stream:
            header = stream.read(4)
        if not any(int.from_bytes(header, order) in magic for order in ("big", "little")):
            continue
        found = subprocess.check_output(["lipo", "-archs", path], text=True).split()
        if found != [arch]:
            raise ValueError(f"{path.relative_to(contents)} has {found}, expected {arch}")
        native.add(path)
    exe = contents / "MacOS/DiskMori"
    core = contents / "Frameworks/libdiskmori.dylib"
    has_python = any(p.name == "Python" or p.match("libpython3*.dylib") for p in native)
    if not {exe, core}.issubset(native) or not has_python:
        raise ValueError("Missing executable, scanner, or Python runtime")
    print(f"Verified {len(native)} native binaries for {arch}", flush=True)
    return exe, core


def environment(home):
    # Do not inherit the developer's preferences, CLI credentials or scan overrides.
    return {"HOME": str(home), "CFFIXED_USER_HOME": str(home), "TMPDIR": f"{home}/tmp/",
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8"}


def call(exe, home, *operations):
    messages = [
        dict(id=1, method="initialize", params={"protocolVersion": "2025-11-25",
             "clientInfo": {"name": "package-test", "version": "1"}, "capabilities": {}}),
        dict(method="notifications/initialized"),
        dict(id=2, method="tools/list"),
    ]
    for number, (op, args) in enumerate(operations, start=3):
        messages.append(dict(id=number, method="tools/call", params=dict(name=op, arguments=args)))
    proc = subprocess.run(
        [exe, "--mcp"], cwd=home, timeout=30, check=True, stdout=subprocess.PIPE, text=True,
        env=environment(home),
        input="".join(json.dumps(dict(jsonrpc="2.0", **msg)) + "\n" for msg in messages),
    )
    results = [json.loads(line)["result"] for line in proc.stdout.splitlines()]
    assert results[0]["serverInfo"]["name"] == "diskmori"
    assert len(results) == len(operations) + 2 and not any(r.get("isError") for r in results)
    assert [tool["name"] for tool in results[1]["tools"]] == ["begin_task", "register_artifacts", "finish_task"]
    return [json.loads(r["content"][0]["text"]) for r in results[2:]]


def check_runtime(exe, core, home):
    ctypes.CDLL(str(core)).diskmori_measure
    (home / "tmp").mkdir()
    (home / "Library/Application Support").mkdir(parents=True)
    task, = call(exe, home, ("begin_task", {"title": "Package verification"}))
    paths = []
    for key in ("work", "outputs"):
        path = Path(task[key]).resolve() / "sample.png"
        assert path.is_relative_to(home)
        path.write_bytes(b"sample")
        paths.append(f"{key}/sample.png")
    # Reopen the app with the same synthetic home to verify persistence and output protection.
    result = call(exe, home,
                  ("register_artifacts", {"task": task["task"], "paths": paths}),
                  ("finish_task", {"task": task["task"]}))
    assert result == [{"registered": 2}, {"status": "ready_for_local_review", "deleted": 0}]
    assert all((Path(task[key]) / "sample.png").read_bytes() == b"sample" for key in ("work", "outputs"))
    print("Native scanner loaded and packaged MCP passed across two launches")


def check_first_launch(app, home):
    """Start the copied GUI. A completed scan proves the frozen WebKit bridge responded."""
    installed = home / "Applications/DiskMori.app"
    for path in ("Applications", "Library/Application Support", "Library/Preferences", "tmp"):
        (home / path).mkdir(parents=True)
    subprocess.run(["ditto", app, installed], check=True)
    sample = home / ".codex/log/codex-tui.log.2"
    sample.parent.mkdir(parents=True)
    sample.write_bytes(b"sample")
    state = home / "Library/Application Support/DiskMori/state.sqlite3"
    with subprocess.Popen([installed / "Contents/MacOS/DiskMori"], cwd=home, env=environment(home)) as proc:
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"GUI exited during startup ({proc.returncode})")
                if state.is_file():
                    with closing(sqlite3.connect(state.as_uri() + "?mode=ro", uri=True)) as db:
                        if db.execute("SELECT 1 FROM sqlite_master WHERE name='scans'").fetchone():
                            row = db.execute("SELECT summary FROM scans LIMIT 1").fetchone()
                            if row:
                                assert json.loads(row[0])["files"] == 1
                                assert db.execute("SELECT count(*) FROM operations").fetchone() == (0,)
                                assert sample.read_bytes() == b"sample"
                                print("Installed GUI completed its first scan without moving files")
                                return
                time.sleep(.2)
            raise TimeoutError("GUI did not finish the first scan")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    app, arch = sys.argv[1:]
    binary, scanner = check_architecture(Path(app).resolve() / "Contents", arch)
    if arch == platform.machine():
        with tempfile.TemporaryDirectory() as tmp:
            check_runtime(binary, scanner, Path(tmp).resolve())
        with tempfile.TemporaryDirectory() as tmp:
            check_first_launch(Path(app).resolve(), Path(tmp).resolve())
    else:
        print(f"Static checks only on {platform.machine()}. Test on a native {arch} host before publishing.")
