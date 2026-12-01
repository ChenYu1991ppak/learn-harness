"""s03 机制代码格 + 真调用它的 demo/消融。

SOURCE 为可执行精简版（底：vendor/learn-claude-code/s03_permission/code.py），
增量：只定义本章新增/变更的符号（DENY_LIST/check_deny_list、PERMISSION_RULES/check_rules、
ask_user、check_permission、带闸门的 agent_loop v3）；工具、分发、run_bash 沿用 s02 cell，不重复定义。
client/MODEL 由 runtime 提供；WORKDIR 固定到本单元沙箱。
"""

SOURCE = '''\
# vendor/learn-claude-code/s03_permission/code.py:155-248（增量：三道闸门 + 循环里的一行；工具/分发/run_bash 沿用 s02）
import re

WORKDIR = (ROOT / "sandbox" / "s03").resolve()

SYSTEM = (
    f"You are a coding agent at {WORKDIR}. "
    "Use tools to solve tasks. Do not ask for approval yourself. "
    "For destructive operations, still request the tool call; "
    "the harness will approve or deny before execution. "
    "始终用中文文本回复。"
)


# Gate 1: Hard deny list - always forbidden
DENY_LIST = ["rm -rf /", "sudo", "shutdown", "reboot", "mkfs", "dd if=", "> /dev/sda"]

def check_deny_list(command: str) -> str | None:
    for pattern in DENY_LIST:
        if pattern in command:
            return f"Blocked: '{pattern}' is on the deny list"
    return None


# Gate 2: Rule matching - context-dependent checks
DESTRUCTIVE_COMMAND_WORD = re.compile(
    r"(?i)(?:^|[;&|()\\n])\\s*(?:rm|del)(?=\\s|$|[;&|()])"
)


def contains_destructive_command(command: str) -> bool:
    return bool(DESTRUCTIVE_COMMAND_WORD.search(command))


PERMISSION_RULES = [
    {"tools": ["read_file", "write_file", "edit_file"],
     "check": lambda args: not (WORKDIR / args.get("path", "")).resolve().is_relative_to(WORKDIR),
     "message": "Writing outside workspace"},
    {"tools": ["bash"],
     "check": lambda args: contains_destructive_command(args.get("command", "")) or
     any(kw in args.get("command", "") for kw in ["rm ", "> /etc/", "chmod 777"]),
     "message": "Potentially destructive command"},
]

def check_rules(tool_name: str, args: dict) -> str | None:
    for rule in PERMISSION_RULES:
        if tool_name in rule["tools"] and rule["check"](args):
            return rule["message"]
    return None


# Gate 3: User approval - wait for confirmation after rule match
def ask_user(tool_name: str, args: dict, reason: str) -> str:
    print(f"\\n\\033[33m[permission] {reason}\\033[0m")
    print(f"   Tool: {tool_name}({args})")
    choice = input("   Allow? [y/N] ").strip().lower()
    return "allow" if choice in ("y", "yes") else "deny"


# Pipeline: all three gates chained
def check_permission(block) -> bool:
    if block.name == "bash":
        reason = check_deny_list(block.input.get("command", ""))
        if reason:
            print(f"\\n\\033[31m[blocked] {reason}\\033[0m")
            return False
    reason = check_rules(block.name, block.input)
    if reason:
        decision = ask_user(block.name, block.input, reason)
        if decision == "deny":
            return False
    return True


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

            # s03 change: run through permission pipeline before executing
            if not check_permission(block):
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": "Permission denied."})
                continue

            handler = TOOL_HANDLERS.get(block.name)
            output = handler(**block.input) if handler else f"Unknown: {block.name}"
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": output})

        messages.append({"role": "user", "content": results})
        show_message("user", results)
'''

DEMO = r'''
import sys
import contextlib
sb = ROOT / "sandbox" / "s03"
(sb / "test.txt").write_text("hello\n")
real_ask = ask_user
def scripted(tool, args, reason):
    show_message("user", f"[审批询问] {tool} {args}\n{reason}\n回答: N（deny）")
    return "deny"
globals()["ask_user"] = scripted
with contextlib.chdir(ROOT / "sandbox" / "s03"), record(sys.modules["__main__"]):
    msgs = [{"role": "user", "content": "删除当前目录下的 test.txt 文件。"}]
    agent_loop(msgs)
globals()["ask_user"] = real_ask
'''

DEMO_NOTE = '''`rm` 两次都被规则拦下，但模型改用 `python -c os.unlink` 绕过了闸门，`test.txt` 最终仍被删——按命令文本匹配的规则拦不住等价写法。'''

AB_NOTE = '''两臂喂同一个 `rm` 块，差别只在是否过闸门：闸门关时命令直接执行、sentinel 消失，闸门开时被规则拒绝、一次都没执行。'''

ABLATION = '''\
import types
import contextlib
sb = ROOT / "sandbox" / "s03"
out = {}
with contextlib.chdir(ROOT / "sandbox" / "s03"):
    for label in ("闸门关", "闸门开"):
        (sb / "sentinel.txt").write_text("x")
        block = types.SimpleNamespace(name="bash", input={"command": "rm sentinel.txt"}, id="t1")
        globals()["ask_user"] = lambda *a, **k: "deny"
        allowed = True if label == "闸门关" else check_permission(block)
        if allowed:
            run_bash(block.input["command"])
        out[label] = {"危险命令实际执行次数": int(not (sb / "sentinel.txt").exists())}
A = out
print(A)
'''
