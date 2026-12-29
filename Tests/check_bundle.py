"""Check the actual mounted DMG, including every native dependency and packaged MCP."""

import ctypes
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile


def check_architecture(contents, arch):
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
    exe = contents / "MacOS/AgentDisk"
    core = contents / "Frameworks/libagentdisk.dylib"
    has_python = any(p.name == "Python" or p.match("libpython3*.dylib") for p in native)
    if not {exe, core}.issubset(native) or not has_python:
        raise ValueError("Missing executable, scanner, or Python runtime")
    print(f"Verified {len(native)} native binaries for {arch}", flush=True)
    return exe, core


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
        env={"HOME": str(home), "PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8", "TMPDIR": str(home)},
        input="".join(json.dumps(dict(jsonrpc="2.0", **msg)) + "\n" for msg in messages),
    )
    results = [json.loads(line)["result"] for line in proc.stdout.splitlines()]
    assert len(results) == len(operations) + 2 and not any(r.get("isError") for r in results)
    assert [tool["name"] for tool in results[1]["tools"]] == ["begin_task", "register_artifacts", "finish_task"]
    return [json.loads(r["content"][0]["text"]) for r in results[2:]]


def check_runtime(exe, core, home):
    ctypes.CDLL(str(core)).agentdisk_measure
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


if __name__ == "__main__":
    app, arch = sys.argv[1:]
    binary, scanner = check_architecture(Path(app).resolve() / "Contents", arch)
    if arch == platform.machine():
        with tempfile.TemporaryDirectory() as tmp:
            check_runtime(binary, scanner, Path(tmp).resolve())
    else:
        print(f"Static checks only on {platform.machine()}. Test on a native {arch} host before publishing.")
