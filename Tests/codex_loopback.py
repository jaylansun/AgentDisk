"""Opt-in local wire check using the installed Codex CLI and no account.

The only Responses endpoint is a loopback HTTP fixture. No user's login,
configuration or scan data is passed to the executable.
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from App import advisor, cli_profile, planner


ANSWER = {"focus": "tasks", "reason": "核对工作目录，保留交付物。"}
STATS = {"Codex": {"待人工核对的旧任务数": 2}, "Claude Code": {"占用 MiB": 3}}


class Endpoint(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_CONNECT(self):
        self.send_error(403)

    def do_POST(self):
        if self.path != "/v1/responses" or self.headers.get("Authorization"):
            self.send_error(403)
            return
        length = int(self.headers.get("Content-Length", 0))
        if not 0 < length < 1_000_000:
            self.send_error(400)
            return
        self.server.requests.append(json.loads(self.rfile.read(length)))
        base = dict(id="resp_fixture", object="response", created_at=1735689600, status="in_progress",
                    model="gpt-5.4", output=[])
        text = json.dumps(ANSWER, ensure_ascii=False)
        msg = dict(id="msg_fixture", type="message", role="assistant", status="completed",
                   content=[dict(type="output_text", text=text, annotations=[])])
        events = [
            dict(type="response.created", response=base),
            dict(type="response.output_item.added", output_index=0, item=dict(msg, status="in_progress", content=[])),
            dict(type="response.output_text.delta", item_id=msg["id"], output_index=0, content_index=0, delta=text),
            dict(type="response.output_item.done", output_index=0, item=msg),
            dict(type="response.completed", response=dict(base, status="completed", output=[msg],
                 usage=dict(input_tokens=100, output_tokens=8, total_tokens=108))),
        ]
        body = "".join("event: " + item["type"] + "\ndata: " + json.dumps(dict(item, sequence_number=i)) + "\n\n"
                       for i, item in enumerate(events)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def check(folder, server):
    lookup = advisor.tools(Path.home(), "codex")
    assert lookup["cli"], "Install Codex CLI to run this optional offline check"
    for filename in (".codex/AGENTS.md", ".codex/memories/MEMORY.md", ".agents/skills/test/SKILL.md",
                     ".codex/skills/test/SKILL.md"):
        path = folder / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("---\nname: test\ndescription: PRIVATE-SENTINEL\n---\nPRIVATE-SENTINEL")
    # A dummy profile exercises the real command-line arguments, schema and
    # transport. Don't use the host's provider configuration or proxy.
    url = "http://127.0.0.1:" + str(server.server_port)
    options = [
        'model="gpt-5.4"', 'model_provider="loopback"',
        'model_providers.loopback={name="Local",base_url="' + url + '/v1",wire_api="responses",'
        'supports_websockets=false,requires_openai_auth=false,request_max_retries=0,stream_max_retries=0}',
    ]
    proxy = dict(HTTP_PROXY=url, HTTPS_PROXY=url, ALL_PROXY=url, NO_PROXY="localhost,127.0.0.1,::1")
    question = planner.INSTRUCTION + "\n" + json.dumps(STATS, ensure_ascii=False, separators=(",", ":"))
    with patch.object(cli_profile, "codex_options", return_value=options), \
            patch.object(cli_profile, "local_proxy", return_value=proxy):
        text = planner.run_cli(folder, lookup, question, Event(), timeout=15)
    assert planner.parse_answer(text, {"tasks"}) == ANSWER
    assert len(server.requests) == 1
    payload = server.requests[0]
    encoded = json.dumps(payload, ensure_ascii=False)
    assert all(secret not in encoded for secret in ("PRIVATE-SENTINEL", str(Path.home()), str(folder)))
    assert not any(t.get("name") in {"shell", "exec_command", "apply_patch", "view_image", "spawn_agent"}
                   for t in payload.get("tools", []))
    assert not payload.get("previous_response_id")
    assert not payload.get("store")
    assert payload["text"]["format"]["schema"] == planner.SCHEMA
    assert any(part.get("text") == question for item in payload["input"] for part in item.get("content", []))
    assert not list(folder.rglob("*.jsonl"))


if __name__ == "__main__":
    with TemporaryDirectory() as temp, ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as server:
        server.requests = []
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            check(Path(temp).resolve(), server)
        finally:
            server.shutdown()
            worker.join()
    print("Codex loopback passed. One anonymous request. No profile, skill or conversation data.")
