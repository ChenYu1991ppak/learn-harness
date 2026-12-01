"""s05 机制代码格 + 真调用它的 demo/消融。

SOURCE 为可执行精简版（底：vendor/learn-claude-code/s05_todo_write/code.py），
增量：只定义本章新增/变更的符号（TodoManager、TODO、run_todo_write、todo_write 工具+handler、
带 reminder 计数的 agent_loop v5）；hooks 与工具分发沿用 s04/s02 cell，不重复定义。
client/MODEL 由 runtime 提供；WORKDIR 固定到本单元沙箱。
"""

SOURCE = '''\
# vendor/learn-claude-code/s05_todo_write/code.py:119-210,296-346（增量：TodoManager + todo 工具/handler + reminder 计数；hook/工具/分发沿用 s04）
import json

WORKDIR = (ROOT / "sandbox" / "s05").resolve()
SYSTEM = (
    f"You are a coding agent at {WORKDIR}. "
    "Before starting any multi-step task, use todo_write to plan your steps. "
    "Update status as you go. "
    "始终用中文文本回复。"
)


# -- New in s05: structured state the model updates --

class TodoManager:
    def __init__(self):
        self.items: list[dict] = []

    def update(self, todos: list | str) -> str:
        todos = json.loads(todos) if isinstance(todos, str) else todos
        if not isinstance(todos, list) or len(todos) > 20:
            raise ValueError("todos must be a list of at most 20 items")
        self.items = [{"content": str(t.get("content", "")).strip(),
                       "status": str(t.get("status", "pending")).lower()}
                      for t in todos]
        valid = ("pending", "in_progress", "completed")
        if any(not t["content"] or t["status"] not in valid for t in self.items):
            raise ValueError("each todo needs content and a valid status")
        if sum(t["status"] == "in_progress" for t in self.items) > 1:
            raise ValueError("Only one todo can be in_progress at a time")
        return self.render()

    def render(self) -> str:
        if not self.items:
            return "No todos."
        markers = {"pending": "[ ]", "in_progress": "[>]", "completed": "[x]"}
        lines = [f"{markers[t['status']]} {t['content']}" for t in self.items]
        done = sum(t["status"] == "completed" for t in self.items)
        return "\\n".join(lines + [f"\\n({done}/{len(self.items)} completed)"])

TODO = TodoManager()

def run_todo_write(todos: list | str) -> str:
    try:
        output = TODO.update(todos)
    except ValueError as e:
        return f"Error: {e}"
    print(f"\\n\\033[33m## Current Tasks\\033[0m\\n{output}")
    return output


# s05: register the new tool and its handler
TOOLS = TOOLS + [{
    "name": "todo_write", "description": "Create and manage a task list for your current coding session.",
    "input_schema": {"type": "object", "properties": {"todos": {"type": "array", "maxItems": 20, "items": {"type": "object", "properties": {"content": {"type": "string", "minLength": 1}, "status": {"type": "string", "enum": ["pending", "in_progress", "completed"]}}, "required": ["content", "status"]}}}, "required": ["todos"]},
}]
TOOL_HANDLERS = TOOL_HANDLERS | {"todo_write": run_todo_write}


# -- Agent loop with the reminder counter --

def agent_loop(messages: list):
    for m in messages:
        show_message(m["role"], m["content"])
    rounds_since_todo = 0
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
            force = trigger_hooks("Stop", messages)
            if force:
                messages.append({"role": "user", "content": force})
                show_message("user", force)
                continue
            return

        results = []
        used_todo = any(block.name == "todo_write" for block in tool_calls)
        for block in tool_calls:
            blocked = trigger_hooks("PreToolUse", block)
            if blocked:
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": str(blocked)})
                continue

            handler = TOOL_HANDLERS.get(block.name)
            output = handler(**block.input) if handler else f"Unknown: {block.name}"
            trigger_hooks("PostToolUse", block, output)

            results.append({"type": "tool_result", "tool_use_id": block.id,
                            "content": str(output)})

        rounds_since_todo = 0 if used_todo else rounds_since_todo + 1
        if rounds_since_todo >= 3:
            results.append({"type": "text",
                            "text": "<reminder>Update your todos.</reminder>"})
            rounds_since_todo = 0
        messages.append({"role": "user", "content": results})
        show_message("user", results)
'''

DEMO = '''\
import sys
import shutil
import contextlib
sb = ROOT / "sandbox" / "s05"
shutil.rmtree(sb / "demo_pkg", ignore_errors=True)
with record(sys.modules["__main__"]), contextlib.chdir(ROOT / "sandbox" / "s05"):
    agent_loop([{"role": "user", "content":
                 "创建一个名为 demo_pkg 的包，里面包含 __init__.py 和 utils.py，然后验证它能正常导入。"
                 "先用 todo_write 规划步骤，并在过程中持续更新进度。"}])
'''

DEMO_NOTE = '''清单本身不执行任何一条，它的作用是在每轮把结构化计划重新送回模型眼前。'''
