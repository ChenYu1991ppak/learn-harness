"""s06 机制代码格 + 真调用它的 demo/消融。

SOURCE 为可执行精简版（底：vendor/learn-claude-code/s06_subagent/code.py），
本章增量：execute_tool（父/子共用一套 hooks 的执行封装）、run_subagent + extract_text、
TASK_TOOL；工具表在 s05 的基础上加一条 task，循环里多一层"委派"。
其余沿用前几章同一命名空间里的符号：WORKDIR/run_bash/run_read/run_write/run_edit、TOOLS/TOOL_HANDLERS、
HOOKS/trigger_hooks。
client/MODEL 由 runtime 提供；WORKDIR 固定到本单元沙箱（省去 load() 的 chdir）。
"""

SOURCE = '''\
# vendor/learn-claude-code/s06_subagent/code.py:245-361（增量：execute_tool/run_subagent/extract_text/TASK_TOOL，复用 s04 的 hooks 与 s05 的工具表；client/MODEL 由 runtime 提供；WORKDIR 固定到沙箱）
WORKDIR = ROOT / "sandbox" / "s06"
SYSTEM = (
    f"You are a coding agent at {WORKDIR}. "
    "Use task for focused exploration or a self-contained subtask. "
    "始终用中文文本回复。"
)
SUB_SYSTEM = (
    f"You are a coding agent at {WORKDIR}. "
    "Complete the given task, then return a concise final answer. "
    "始终用中文文本回复。"
)

# s05 精简掉了 read_file 的 schema；子 agent 的探索仍用它，这里只补回 handler
# （执行体复用 s03 的 run_read；TOOLS 仍只多一条 task）。
TOOL_HANDLERS = {**TOOL_HANDLERS, "read_file": run_read}

# -- New in s06: one execution path for both loops --
# s04 在父循环里内联了 PreToolUse → 执行 → PostToolUse；s06 抽成函数，
# 因为父循环和子循环必须共用同一套 hooks。
def execute_tool(block, handlers: dict) -> str:
    blocked = trigger_hooks("PreToolUse", block)
    if blocked:
        return str(blocked)
    handler = handlers.get(block.name)
    try:
        output = handler(**block.input) if handler else f"Unknown: {block.name}"
    except Exception as e:
        output = f"Error: {e}"
    trigger_hooks("PostToolUse", block, output)
    return str(output)


# -- New in s06: a nested agent loop with fresh messages --
# 子 agent 只拿基础工具（没有 task），所以不能无限套娃。
SUB_TOOLS = [t for t in TOOLS if t["name"] != "todo_write"]
SUB_HANDLERS = {k: v for k, v in TOOL_HANDLERS.items() if k != "todo_write"}

def extract_text(content) -> str:
    if not isinstance(content, list):
        return str(content)
    return "\\n".join(getattr(b, "text", "") for b in content
                     if getattr(b, "type", None) == "text")

def run_subagent(prompt: str) -> str:
    messages = [{"role": "user", "content": prompt}]
    for _ in range(30):
        response = client.messages.create(
            model=MODEL, system=SUB_SYSTEM, messages=messages,
            tools=SUB_TOOLS, max_tokens=8000,
        )
        messages.append({"role": "assistant", "content": response.content})
        tool_calls = [b for b in response.content if b.type == "tool_use"]
        if not tool_calls:
            return extract_text(response.content) or "(no summary)"
        results = [{"type": "tool_result", "tool_use_id": b.id,
                    "content": execute_tool(b, SUB_HANDLERS)} for b in tool_calls]
        messages.append({"role": "user", "content": results})
    return "Subagent stopped after 30 turns without a final answer."

TASK_TOOL = {
    "name": "task",
    "description": "Run a subagent with fresh conversation context and return its final text.",
    "input_schema": {
        "type": "object",
        "properties": {"prompt": {"type": "string", "minLength": 1}},
        "required": ["prompt"],
    },
}

# s05 的工具表上只多一条 task；handler 指向 run_subagent
TOOLS = [*TOOLS, TASK_TOOL]
TOOL_HANDLERS = {**TOOL_HANDLERS, "task": run_subagent}

# -- 循环沿用 s04/s05 的结构；唯一改动是工具执行改走 execute_tool --
# 与当前 agent_loop 的唯一差异：原本内联的 PreToolUse/handler/PostToolUse
# 变成一次 execute_tool(block, TOOL_HANDLERS) 调用。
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
        tool_calls = [b for b in response.content if b.type == "tool_use"]
        if not tool_calls:
            force = trigger_hooks("Stop", messages)
            if force:
                messages.append({"role": "user", "content": force})
                show_message("user", force)
                continue
            return
        results = [{"type": "tool_result", "tool_use_id": b.id,
                    "content": execute_tool(b, TOOL_HANDLERS)} for b in tool_calls]
        messages.append({"role": "user", "content": results})
        show_message("user", results)
'''

DEMO = '''\
import sys
import contextlib
import shutil
sb = ROOT / "sandbox" / "s06"
# 清掉历次消融/微例遗留（mod*/f*/skills/缓存），demo 只看见本故事的三个文件，
# 否则子 agent 的探索报告会被残留文件污染、输出随运行顺序变化。
for p in sb.iterdir():
    if p.name == ".env":
        continue
    shutil.rmtree(p) if p.is_dir() else p.unlink()
(sb / "requirements.txt").write_text("pytest>=8.0\\n")
(sb / "app.py").write_text("def add(a, b):\\n    return a + b\\n")
(sb / "test_app.py").write_text("import pytest\\nfrom app import add\\n\\n"
                                "def test_add():\\n    assert add(1, 2) == 3\\n")
with record(sys.modules["__main__"]), contextlib.chdir(ROOT / "sandbox" / "s06"):
    msgs = [{"role": "user", "content":
             "用一个子任务查清这个项目用的是哪套测试框架，不要自己直接读文件。"}]
    agent_loop(msgs)
'''

DEMO_NOTE = '''子 agent 读文件、跑测试的动作都留在它自己的上下文里，父循环只收到一次 task 调用、一轮回填和最终结论。'''

ABLATION = '''\
import sys, types
import contextlib
sb = ROOT / "sandbox" / "s06"
for i in range(6):
    (sb / f"mod{i}.py").write_text(f"# FACT: value{i}\\n" + "padding = 'x'\\n" * 200)
def ctx_chars(msgs):
    n = 0
    for msg in msgs:
        c = msg["content"]
        if isinstance(c, str):
            n += len(c); continue
        for b in c:
            if isinstance(b, dict):
                n += len(str(b.get("content", "")))
            else:
                n += len(getattr(b, "text", "") or "") + len(str(getattr(b, "input", "") or ""))
    return n
# 子 agent 的 client 即共享 client；把它换成一个"直接给结论"的桩，
# 只让父循环走真实逻辑。桩只看 system 区分父子。
real_client = client
def fake_create(*a, **kw):
    if "return a concise final answer" in str(kw.get("system", "")):
        return types.SimpleNamespace(content=[types.SimpleNamespace(
            type="text", text="FACT: value0,value1,value2,value3,value4,value5")])
    n = fake_create.n = fake_create.n + 1
    if "父" in fake_create.label and n <= 6:   # 同一批读文件，只是搬进子循环
        return types.SimpleNamespace(content=[types.SimpleNamespace(
            type="tool_use", id=f"r{n}", name="read_file", input={"path": f"mod{n-1}.py"})])
    if "子" in fake_create.label and n == 1:
        return types.SimpleNamespace(content=[types.SimpleNamespace(
            type="tool_use", id="k1", name="task", input={"prompt": "汇报 FACT 值"})])
    return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text="done")])
out = {}
try:
    with contextlib.chdir(ROOT / "sandbox" / "s06"):
        for label in ("探索发生在父上下文", "探索发生在子上下文"):
            fake_create.n, fake_create.label = 0, label
            globals()["client"] = types.SimpleNamespace(
                messages=types.SimpleNamespace(create=fake_create))
            msgs = [{"role": "user", "content": "汇报 FACT 值"}]
            agent_loop(msgs)
            out[label] = {"父上下文字符数": ctx_chars(msgs), "父消息条数": len(msgs)}
finally:
    globals()["client"] = real_client
A = out
print(A)
'''

AB_NOTE = '''同样 6 次读文件，放进子循环后父上下文字符数从 17011 降到 83、消息条数从 14 降到 4。'''
