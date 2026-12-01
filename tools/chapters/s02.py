"""s02 机制代码格 + 真调用它的 demo/消融。

SOURCE 为可执行精简版（底：vendor/learn-claude-code/s02_tool_use/code.py），
增量：只定义本章新增/变更的符号（safe_path、四个具名工具、具名 TOOLS、TOOL_HANDLERS、agent_loop v2）；
bash 工具与 SYSTEM 不改写：沿用 s01 cell 已定义的 TOOLS/run_bash，本章把 TOOLS 换成五个具名工具。
client/MODEL 由 runtime 提供；WORKDIR 固定到本单元沙箱（省去 load() 的 chdir）。
"""

SOURCE = '''\
# vendor/learn-claude-code/s02_tool_use/code.py:81-185（增量：仅本章新增/变更；run_bash 沿用 s01）
from pathlib import Path

WORKDIR = (ROOT / "sandbox" / "s02").resolve()

SYSTEM = (
    f"You are a coding agent at {WORKDIR}. "
    "Use tools to solve tasks. Act, don't explain. "
    "始终用中文文本回复。"
)


def safe_path(p: str) -> Path:
    path = (WORKDIR / p).resolve()
    if not path.is_relative_to(WORKDIR):
        raise ValueError(f"Path escapes workspace: {p}")
    return path


def run_read(path: str, limit: int | None = None) -> str:
    try:
        lines = safe_path(path).read_text(encoding="utf-8").splitlines()
        if limit and limit < len(lines):
            lines = lines[:limit] + [f"... ({len(lines) - limit} more lines)"]
        return "\\n".join(lines)
    except Exception as e:
        return f"Error: {e}"


def run_write(path: str, content: str) -> str:
    try:
        file_path = safe_path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} bytes to {path}"
    except Exception as e:
        return f"Error: {e}"


def run_edit(path: str, old_text: str, new_text: str) -> str:
    try:
        file_path = safe_path(path)
        text = file_path.read_text(encoding="utf-8")
        if old_text not in text:
            return f"Error: text not found in {path}"
        file_path.write_text(text.replace(old_text, new_text, 1), encoding="utf-8")
        return f"Edited {path}"
    except Exception as e:
        return f"Error: {e}"


def run_glob(pattern: str) -> str:
    import glob as g
    try:
        matches = sorted({
            match for match in g.glob(
                pattern, root_dir=WORKDIR, recursive=True)
            if (WORKDIR / match).resolve().is_relative_to(WORKDIR)
        })
        shown = matches[:200]
        if len(matches) > 200:
            shown.append("... (more matches omitted; narrow the pattern)")
        return "\\n".join(shown) if shown else "(no matches)"
    except Exception as e:
        return f"Error: {e}"


# -- New in s02: tool definitions (one tool in s01, five in s02) --

TOOLS = [
    {"name": "bash", "description": "Run a shell command.",
     "input_schema": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}},
    {"name": "read_file", "description": "Read file contents.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["path"]}},
    {"name": "write_file", "description": "Write content to a file.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}},
    {"name": "edit_file", "description": "Replace exact text in a file once.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "old_text": {"type": "string"}, "new_text": {"type": "string"}}, "required": ["path", "old_text", "new_text"]}},
    {"name": "glob", "description": "Find files matching a glob pattern; ** matches recursively.",
     "input_schema": {"type": "object", "properties": {"pattern": {"type": "string"}}, "required": ["pattern"]}},
]

TOOL_HANDLERS = {
    "bash": run_bash, "read_file": run_read, "write_file": run_write,
    "edit_file": run_edit, "glob": run_glob,
}


# -- New in s02: dispatch through TOOL_HANDLERS instead of a hard-coded run_bash --

def agent_loop(messages: list):
    for m in messages:
        show_message(m["role"], m["content"])
    while True:
        response = client.messages.create(
            model=MODEL, system=SYSTEM, messages=messages,
            tools=TOOLS, max_tokens=8000,
        )
        messages.append({"role": "assistant", "content": response.content})
        show_message("assistant", response.content)

        tool_calls = [
            block for block in response.content if block.type == "tool_use"
        ]
        if not tool_calls:
            return

        results = []
        for block in tool_calls:
            handler = TOOL_HANDLERS.get(block.name)
            output = handler(**block.input) if handler else f"Unknown: {block.name}"
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": output})

        messages.append({"role": "user", "content": results})
        show_message("user", results)
'''

DEMO = '''\
import sys
import contextlib
sb = ROOT / "sandbox" / "s02"
(sb / "README.md").write_text((ROOT / "refs" / "s02_README.zh.md").read_text())
(sb / "requirements.txt").write_text((VENDOR / "requirements.txt").read_text())
with contextlib.chdir(ROOT / "sandbox" / "s02"), record(sys.modules["__main__"]):
    msgs = [{"role": "user", "content":
             "阅读 README.md 和 requirements.txt 这两个文件，然后创建一个总结文件。"}]
    agent_loop(msgs)
'''

DEMO_NOTE = '''`单轮最多同时调用=3` 说明同一轮可以并行发出多个具名工具调用，`SUMMARY.md` 的落盘则证明具名的 `write_file` 真实执行。'''

