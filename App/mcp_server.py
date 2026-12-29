"""Minimal local MCP stdio server. No arbitrary root, shell, scan, read, or delete tool."""

import json
from pathlib import Path
import sys

if __package__:
    from .journal import Journal
    from .storage import Unavailable
    from .workspaces import Workspaces
else:
    from journal import Journal
    from storage import Unavailable
    from workspaces import Workspaces


def tool(name, description, **properties):
    return dict(name=name, description=description,
                inputSchema=dict(type="object", properties=properties, required=list(properties), additionalProperties=False))


TASK = dict(type="string", pattern="^[0-9a-f]{32}$")
TOOLS = [
    tool("begin_task", "Create a private workspace. Use work for intermediate files and outputs for deliveries.",
         title=dict(type="string", minLength=1, maxLength=80)),
    tool("register_artifacts", "Record existing files by relative path, e.g. work/preview.png or outputs/final.pdf. "
         "Up to 100 per task. Never register secrets or unique source files as temporary.", task=TASK,
         paths=dict(type="array", items=dict(type="string", maxLength=512), minItems=1, maxItems=50)),
    tool("finish_task", "Close registration for local review in DiskMori. No file is deleted.", task=TASK),
]
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_LINE = 65536


class Server:
    def __init__(self, home):
        self.home = home
        self.journal = None
        self.phase = "new"

    def close(self):
        if self.journal:
            self.journal.db.close()

    def handle(self, request):
        def error(code, message):
            return dict(jsonrpc="2.0", id=number, error=dict(code=code, message=message))

        number = None
        if not isinstance(request, dict) or request.get("jsonrpc") != "2.0" or type(request.get("method")) is not str:
            return error(-32600, "Invalid request")
        method, args = request["method"], request.get("params", {})
        if "id" not in request:
            if method == "notifications/initialized" and self.phase == "handshake":
                self.phase = "ready"
            return
        if type(request["id"]) not in (int, str):
            return error(-32600, "Invalid request id")
        number = request["id"]
        if not isinstance(args, dict):
            return error(-32602, "Invalid params")
        if method == "ping":
            result = {}
        elif method == "initialize" and self.phase == "new":
            version = args.get("protocolVersion")
            if not isinstance(version, str):
                return error(-32602, "Missing protocol version")
            result = dict(protocolVersion=version if version in VERSIONS else VERSIONS[0],
                          serverInfo=dict(name="diskmori", version="1.0.0"), capabilities={"tools": {}})
            self.phase = "handshake"
        elif self.phase != "ready":
            return error(-32600, "Initialize first")
        elif method == "tools/list":
            result = dict(tools=TOOLS)
        elif method == "tools/call":
            name, params = args.get("name"), args.get("arguments", {})
            spec = next((s for s in TOOLS if s["name"] == name), None)
            if not spec or not isinstance(params, dict) or params.keys() != spec["inputSchema"]["properties"].keys():
                return error(-32602, "Unknown tool or invalid arguments")
            try:
                if not self.journal:
                    self.journal = Journal(self.home, maintain=False)
                    self.jobs = Workspaces(self.journal.directory, self.journal.db)
                action = {"begin_task": self.jobs.begin, "register_artifacts": self.jobs.register,
                          "finish_task": self.jobs.finish}[name]
                value = action(**params)
                result = dict(content=[dict(type="text", text=json.dumps(value, ensure_ascii=False))])
            except (ValueError, TypeError, OSError, Unavailable):
                result = dict(content=[dict(type="text", text="Check task and workspace-relative paths.")], isError=True)
        else:
            return error(-32601, "Method not found")
        return dict(jsonrpc="2.0", id=number, result=result)


def serve(home=None, *, reader=None, writer=None):
    reader, writer = reader or sys.stdin.buffer, writer or sys.stdout.buffer
    server = Server(home or Path.home())
    try:
        while line := reader.readline(MAX_LINE + 1):
            if len(line) > MAX_LINE:
                while line and not line.endswith(b"\n"):
                    line = reader.readline(MAX_LINE + 1)
                continue
            try:
                value = server.handle(json.loads(line))
            except (ValueError, RecursionError):
                value = dict(jsonrpc="2.0", id=None, error=dict(code=-32700, message="Parse error"))
            except Exception:
                value = dict(jsonrpc="2.0", id=None, error=dict(code=-32603, message="Internal error"))
            if value is not None:
                writer.write(json.dumps(value).encode() + b"\n")
                writer.flush()
    finally:
        server.close()
