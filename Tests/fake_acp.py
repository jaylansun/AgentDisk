"""Strict, disposable ACP v1 peer used by UI and client tests. No model access."""

import json
from pathlib import Path
import sys
import time


def send(**message):
    print(json.dumps(dict(jsonrpc="2.0", **message)), flush=True)


def receive(method):
    message = json.loads(input())
    assert message["jsonrpc"] == "2.0" and message["method"] == method
    return message


def update(text, session="fixture", kind="agent_message_chunk", content="text"):
    send(method="session/update", params=dict(sessionId=session, update={
        "sessionUpdate": kind, "content": {"type": content, "text": text},
    }))


def main(mode):
    hello = receive("initialize")
    assert hello["params"]["clientCapabilities"] == {} and hello["params"]["protocolVersion"] == 1
    if mode == "junk":
        print("PRIVATE unexpected adapter error")
        return
    if mode == "huge":
        print("x" * 1_100_000)
        return
    if mode == "hang":
        time.sleep(10)
        return
    if mode == "error":
        send(id=hello["id"], error=dict(code=500, message="PRIVATE detail"))
        return
    send(id=hello["id"], result={"protocolVersion": 2 if mode == "unsupported" else 1, "agentCapabilities": {}})
    if mode == "handshake":
        assert not sys.stdin.read()
        return
    first = receive("session/new")
    assert first["params"] == {"cwd": str(Path.cwd()), "mcpServers": []}
    assert list(Path.cwd().iterdir()) == []
    modes = dict(currentModeId="default", availableModes=[{"id": "default"}, {"id": "plan"}])
    if mode == "readonly":
        modes["availableModes"].append({"id": "read-only"})
    elif mode == "unrestricted":
        modes["availableModes"] = [{"id": "full-access"}]
    send(id=first["id"], result=dict(sessionId="fixture", modes=modes))
    switch = receive("session/set_mode")
    assert switch["params"] == dict(sessionId="fixture", modeId="read-only" if mode == "readonly" else "plan")
    send(id=switch["id"], result={})
    turn = receive("session/prompt")
    assert turn["params"]["sessionId"] == "fixture"
    data, = turn["params"]["prompt"]
    assert data["type"] == "text" and "AgentDisk" in data["text"]
    stats = json.loads(data["text"].splitlines()[-1])
    assert set(stats) == {"Codex", "Claude Code"} and "/" not in json.dumps(stats)
    if mode == "cancel":
        command = receive("session/cancel")
        assert command["params"] == {"sessionId": "fixture"}
        print("cancelled", flush=True)
        return
    send(method="session/request_permission", id="p", params={"sessionId": "fixture", "options": []})
    permission = json.loads(input())
    assert permission["id"] == "p" and permission["result"] == {"outcome": {"outcome": "cancelled"}}
    for method in ("fs/read_text_file", "fs/write_text_file", "terminal/create", "unknown/request"):
        send(method=method, id=42, params={})
        error = json.loads(input())
        assert error["id"] == 42 and error["error"]["code"] == -32601
    send(id=193, result={})
    update("PRIVATE", session="unrelated")
    update("PRIVATE", kind="agent_thought_chunk")
    update("PRIVATE", content="image")
    if "focus" in data["text"]:
        update(json.dumps(dict(focus="files", reason="可先检查能重建的缓存。")))
    elif mode != "empty":
        update("先核对缓存，")
        update("再检查旧任务。<b>仅建议</b>")
    send(id=turn["id"], result={"stopReason": "cancelled" if mode == "interrupted" else "end_turn"})


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "ok")
