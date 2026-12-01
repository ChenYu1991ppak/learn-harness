"""s04 机制代码格 + 真调用它的 demo/消融。

SOURCE 为可执行精简版（底：vendor/learn-claude-code/s04_hooks/code.py），
增量：只定义本章新增/变更的符号（HOOKS/register_hook/trigger_hooks、permission/log/large_output hook
及其注册、带 Pre/Post/Stop 触发点的 agent_loop v4）；s03 的闸门改为 hook，工具/分发沿用 s02 cell。
client/MODEL 由 runtime 提供；WORKDIR 固定到本单元沙箱。
"""

SOURCE = '''\
# vendor/learn-claude-code/s04_hooks/code.py:135-258（增量：HOOKS 注册表 + trigger_hooks + 3 个 hook + 循环触发点；s03 闸门改用 hook，工具/分发沿用 s02）
import re

WORKDIR = (ROOT / "sandbox" / "s04").resolve()
SYSTEM = f"You are a coding agent at {WORKDIR}. Use tools to solve tasks. Act, don't explain. 始终用中文文本回复。"


HOOKS = {"UserPromptSubmit": [], "PreToolUse": [], "PostToolUse": [], "Stop": []}

def register_hook(event: str, callback):
    HOOKS[event].append(callback)

def trigger_hooks(event: str, *args):
    for callback in HOOKS[event]:
        result = callback(*args)
        if result is not None:  # A hook result blocks this tool call.
            return result
    return None


# s03 permission check logic, now wrapped as a hook
DENY_LIST = ["rm -rf /", "sudo", "shutdown", "reboot", "mkfs", "dd if="]
DESTRUCTIVE_COMMAND_WORD = re.compile(
    r"(?i)(?:^|[;&|()\\n])\\s*(?:rm|del)(?=\\s|$|[;&|()])"
)
DESTRUCTIVE = ["rm ", "> /etc/", "chmod 777"]


def contains_destructive_command(command: str) -> bool:
    return bool(DESTRUCTIVE_COMMAND_WORD.search(command))


def permission_hook(block):
    """PreToolUse: s03 check_permission() logic moved here."""
    if block.name == "bash":
        command = block.input.get("command", "")
        for pattern in DENY_LIST:
            if pattern in command:
                print(f"\\n\\033[31m[blocked] '{pattern}'\\033[0m")
                return "Permission denied by deny list"
        if contains_destructive_command(command) or any(
            kw in command for kw in DESTRUCTIVE
        ):
            print(f"\\n\\033[33m[permission] Potentially destructive command\\033[0m")
            print(f"   Tool: {block.name}({block.input})")
            choice = input("   Allow? [y/N] ").strip().lower()
            if choice not in ("y", "yes"):
                return "Permission denied by user"
    if block.name in ("read_file", "write_file", "edit_file"):
        path = block.input.get("path", "")
        if not (WORKDIR / path).resolve().is_relative_to(WORKDIR):
            print(f"\\n\\033[33m[permission] Access outside workspace\\033[0m")
            print(f"   Tool: {block.name}({block.input})")
            choice = input("   Allow? [y/N] ").strip().lower()
            if choice not in ("y", "yes"):
                return "Permission denied by user"
    return None

def log_hook(block):
    """PreToolUse: log every tool call."""
    args_preview = str(list(block.input.values())[:2])[:60]
    print(f"\\033[90m[HOOK] {block.name}({args_preview})\\033[0m")
    return None

def large_output_hook(block, output):
    """PostToolUse: warn on large output."""
    if len(str(output)) > 100000:
        print(f"\\033[33m[HOOK] Large output from {block.name}: {len(str(output))} chars\\033[0m")
    return None

register_hook("PreToolUse", permission_hook)
register_hook("PreToolUse", log_hook)
register_hook("PostToolUse", large_output_hook)

# -- web 工具（移植自 tinyharness src/miniagent/tools/web.py，实现见 web_tools.py）--
# s04 起并入工具池；s05–s13 增量沿用，s14 重组池时再并入（见 s14）。
from web_tools import WEB_SEARCH_TOOL, WEB_FETCH_TOOL, run_web_search, run_web_fetch
TOOLS = TOOLS + [WEB_SEARCH_TOOL, WEB_FETCH_TOOL]
TOOL_HANDLERS = TOOL_HANDLERS | {"web_search": run_web_search, "web_fetch": run_web_fetch}


# -- Agent loop: same structure as s03, but no hard-coded check --
# s03: if not check_permission(block): ...
# s04: if trigger_hooks("PreToolUse", block): ...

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
            force = trigger_hooks("Stop", messages)
            if force:
                messages.append({"role": "user", "content": force})
                show_message("user", force)
                continue
            return

        results = []
        for block in tool_calls:
            # s04 change: hook replaces hard-coded check_permission()
            blocked = trigger_hooks("PreToolUse", block)
            if blocked:
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": str(blocked)})
                continue

            handler = TOOL_HANDLERS.get(block.name)
            output = handler(**block.input) if handler else f"Unknown: {block.name}"

            trigger_hooks("PostToolUse", block, output)  # s04: post hook

            results.append({"type": "tool_result", "tool_use_id": block.id, "content": output})

        messages.append({"role": "user", "content": results})
        show_message("user", results)
'''

DEMO = '''\
import sys
import contextlib
sb = ROOT / "sandbox" / "s04"
(sb / "README.md").write_text((ROOT / "refs" / "s04_README.zh.md").read_text())
events = []
register_hook("PreToolUse", lambda b: events.append(["pre", b.name]))
register_hook("PostToolUse", lambda b, o: events.append(["post", b.name]))
register_hook("Stop", lambda msgs: events.append(["stop", len(msgs)]))
with contextlib.chdir(ROOT / "sandbox" / "s04"), record(sys.modules["__main__"]):
    agent_loop([{"role": "user", "content":
                 "阅读 README.md，用一句话告诉我它讲的是什么。"}])
'''

DEMO_NOTE = '''三个 hook 按 `pre → post → stop` 顺序被触发，说明循环只在固定事件点调 `trigger_hooks`，扩展逻辑全在循环之外注册。'''

AB_NOTE = '''同样统计每个工具被调用几次，硬编码要改动 `agent_loop` 两行，注册成 hook 只需循环外多一行 `register_hook(...)`。'''

ABLATION = '''\
import difflib
import inspect
import contextlib
with contextlib.chdir(ROOT / "sandbox" / "s04"):
    base = inspect.getsource(agent_loop)
    anchor = "            handler = TOOL_HANDLERS.get(block.name)"
    assert anchor in base
    hardcoded = base.replace(anchor,
        "            tool_counts[block.name] = tool_counts.get(block.name, 0) + 1\\n" + anchor)
    hardcoded = "tool_counts = {}\\n" + hardcoded   # 反事实还得初始化，否则 NameError
    added = sum(1 for l in difflib.ndiff(base.splitlines(), hardcoded.splitlines())
                if l.startswith("+ "))
    A = {"硬编码进循环": {"需改动 agent_loop 行数": added, "新增注册行数": 0},
         "注册成 hook": {"需改动 agent_loop 行数": 0, "新增注册行数": 1}}
print(A)
'''
