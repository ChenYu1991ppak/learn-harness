"""s01 机制代码格 + 真调用它的 demo/消融。

SOURCE 为可执行精简版（底：vendor/learn-claude-code/s01_agent_loop/code.py），
只留本章机制（bash + 核心循环），删无关 boilerplate。client/MODEL 由 runtime 提供。
DEMO/ABLATION 直接调用本 cell 定义的入口（record 包 __main__ 以录轨迹）。
"""

SOURCE = '''\
# vendor/learn-claude-code/s01_agent_loop/code.py:68-137（精简：仅 bash + 核心循环）
import os
import subprocess




SYSTEM = (f"You are a coding agent at {ROOT / 'sandbox' / 's01'}. "
          "Use bash to solve tasks. Act, don't explain. "
          "始终用中文文本回复。")
TOOLS = [{
    "name": "bash",
    "description": "Run a shell command.",
    "input_schema": {"type": "object",
                     "properties": {"command": {"type": "string"}},
                     "required": ["command"]},
}]


def run_bash(command: str) -> str:
    r = subprocess.run(command, shell=True, cwd=os.getcwd(),
                       capture_output=True, text=True, errors="replace", timeout=120)
    out = (r.stdout + r.stderr).strip()
    return out[:50000] if out else "(no output)"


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
            return
        results = []
        for block in tool_calls:
            output = run_bash(block.input["command"])
            results.append({"type": "tool_result",
                            "tool_use_id": block.id, "content": output})
        messages.append({"role": "user", "content": results})
        show_message("user", results)
'''

DEMO = '''\
import sys
import contextlib
sb = ROOT / "sandbox" / "s01"
(sb / "hello.py").unlink(missing_ok=True)
with contextlib.chdir(ROOT / "sandbox" / "s01"), record(sys.modules["__main__"]):
    msgs = [{"role": "user", "content":
             '读一下 app.py 看看它定义了什么函数，然后写一段调用该函数的测试代码并运行，告诉我结果。'}]
    agent_loop(msgs)
'''

DEMO_NOTE = '''messages 里出现 tool_result 说明命令被真正执行；最后一轮没有 tool_use 时循环才自然停止。'''
