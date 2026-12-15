"""Disposable offline peer. Install only inside a test's temporary home."""

import json
import os
from pathlib import Path
import sys

home = Path(__file__).resolve().parents[2]
assert Path.home() != home
assert Path.home().parent == Path.cwd().parent
assert not (Path.home() / ".claude/CLAUDE.md").exists()
assert not (Path.home() / ".codex/AGENTS.md").exists()
assert (home / ".test-agent-home").is_file()
assert not Path.cwd().is_relative_to(home)
assert not set(os.environ).intersection({"OPENAI_API_KEY", "ANTHROPIC_API_KEY", "NODE_OPTIONS", "OTHER_SECRET"})
args = sys.argv[1:]
assert "resume" not in args and "--continue" not in args
if Path(sys.argv[0]).name == "codex":
    assert Path(os.environ["CODEX_HOME"]) == Path.home() / ".codex"
    assert "skills.include_instructions=false" in args and "features.view_image=false" in args
    assert args[0] == "exec" and args[-1] == "-"
    assert {"--ephemeral", "--ignore-user-config", "read-only", "project_doc_max_bytes=0",
            "memories.use_memories=false", "memories.generate_memories=false", "features.shell_tool=false",
            "features.multi_agent=false", 'web_search="disabled"', 'approval_policy="never"'} <= set(args)
    schema = Path(args[args.index("--output-schema") + 1])
    assert schema.parent.resolve() == Path.cwd().resolve()
    assert json.loads(schema.read_text())["additionalProperties"] is False
else:
    assert args[0] == "-p" and "--no-session-persistence" in args and "--strict-mcp-config" in args
    assert args[args.index("--tools") + 1] == ""
    assert args[args.index("--setting-sources") + 1] == ""
    assert os.environ["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"
    assert os.environ["CLAUDE_CODE_SKIP_PROMPT_HISTORY"] == "1"
question = sys.stdin.read()
summary = json.loads(question.splitlines()[-1])
assert set(summary) == {"Codex", "Claude Code"}
assert all(type(value) in (int, float) for data in summary.values() for value in data.values())
assert not any(private in question for private in (str(home), "rollout-", "12345678", "notes.md", "旅行手册", "PRIVATE"))
with (home / ".test-agent-calls").open("a") as calls:
    calls.write(Path(sys.argv[0]).name + "\n")
focus = "tasks" if summary["Codex"]["待人工核对的旧任务数"] else "files"
reason = "旧任务占用较多，建议先核对工作目录里的源文件。" if focus == "tasks" else "可先检查能重新生成的缓存。"
print(json.dumps(dict(focus=focus, reason=reason), ensure_ascii=False))
