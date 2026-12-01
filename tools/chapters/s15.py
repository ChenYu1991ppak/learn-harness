"""s15 机制代码格 + 真调用它的 demo/消融。

SOURCE 为可执行精简版（底：vendor/learn-claude-code/s15_integrated_harness/code.py）。
增量：本章只定义"一个 while True 上的挂载点"——工具池并集、提示装配、
update_context/prepare_context/remember_after_turn/call_llm，以及把它们全部串起来的 agent_loop v15。
各子系统沿用前面各章同一命名空间里的符号：hooks（s04）、todo（s05）、子 agent（s06）、
技能目录（s07）、压缩管线（s08）、记忆（s09）、后台（s11）、cron（s12）、动态工具池（s14）。
client/MODEL 由 runtime 提供。
"""

SOURCE = '''\
# vendor/learn-claude-code/s15_integrated_harness/code.py:3092-3279（增量：集成循环的挂载点；子系统沿用 s04-s14，不重复实现）
WORKDIR = ROOT / "sandbox" / "s15"

# 集成层新增：把前面各章新增的工具并进 s14 的动态池（s14 的池只有 s02 的五个 + connect_mcp）。
BUILTIN_TOOLS = BUILTIN_TOOLS + [
    {"name": "todo_write", "description": "Create and manage a task list for your current coding session.",
     "input_schema": {"type": "object", "properties": {"todos": {"type": "array"}}, "required": ["todos"]}},
    TASK_TOOL,
    {"name": "load_skill", "description": "Load the full SKILL.md content by skill name.",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "schedule_cron", "description": "Schedule a prompt on a 5-field cron expression.",
     "input_schema": {"type": "object", "properties": {"cron": {"type": "string"},
                                                       "prompt": {"type": "string"},
                                                       "recurring": {"type": "boolean"}},
                      "required": ["cron", "prompt"]}},
]
BUILTIN_HANDLERS = BUILTIN_HANDLERS | {
    "todo_write": run_todo_write, "task": run_subagent,
    "load_skill": SKILL_LOADER.load, "schedule_cron": schedule_job,
}
# 当前工具池的 handler 表；每轮 assemble_tool_pool() 再并入已连接的 MCP 工具
TOOL_HANDLERS = BUILTIN_HANDLERS
TOOLS = assemble_tool_pool()[0]

# -- Prompt assembly: skills + memory all enter the model here --
def assemble_system_prompt(context: dict) -> str:
    sections = [build_system_prompt()]          # s07：工作目录 + 技能目录
    if context.get("memory_catalog"):
        sections.append(f"Memory catalog:\\n{context['memory_catalog']}")
    if context.get("memories"):
        sections.append(f"Relevant memory records:\\n{context['memories']}")
    return "\\n\\n".join(sections)


# -- Context: refresh recalled memory every turn --
def update_context(context: dict, messages: list) -> dict:
    return {"memory_catalog": MEMORY_INDEX.read_text(encoding="utf-8").strip()
            if MEMORY_INDEX.exists() else "",
            "memories": load_memories(messages)}


def remember_after_turn(messages: list):
    extract_memories(messages)


# -- Every LLM turn goes through the same context budget pipeline (s08) --
def prepare_context(messages: list, active_request: str) -> list:
    return COMPACTOR.prepare(messages, active_request)


rounds_since_todo = 0


def call_llm(messages: list, context: dict, tools: list, state: dict, max_tokens: int):
    return client.messages.create(
        model=state["model"], system=assemble_system_prompt(context),
        messages=messages, tools=tools, max_tokens=max_tokens)


# -- Agent loop v15: every earlier subsystem hangs off this one while True --
def agent_loop(messages: list, context: dict, active_request: str):
    for m in messages:
        show_message(m["role"], m["content"])
    global rounds_since_todo
    state = {"model": MODEL}
    while True:
        for job in consume_cron_queue():                       # s12: cron 到点注入
            messages.append({"role": "user", "content": f"[Scheduled] {job.prompt}"})
            show_message("user", f"[Scheduled] {job.prompt}")
        notes = collect_background_results()                   # s11: 后台完成通知
        if notes:
            messages.append({"role": "user",
                             "content": [{"type": "text", "text": n} for n in notes]})
            show_message("user", messages[-1]["content"])
        if rounds_since_todo >= 3:                             # s05: 计划提醒
            messages.append({"role": "user", "content": "<reminder>Update your todos.</reminder>"})
            show_message("user", messages[-1]["content"])
            rounds_since_todo = 0

        messages[:] = prepare_context(messages, active_request)  # s08: 压缩管线
        context = update_context(context, messages)             # s09: 记忆 -> system prompt
        tools, handlers = assemble_tool_pool()                  # s14: 工具池每轮现组
        try:
            response = call_llm(messages, context, tools, state, 8000)
        except Exception as error:
            if ("context_length_exceeded" in str(error).lower()
                    or "prompt too long" in str(error).lower()):
                messages[:] = prepare_context(messages, active_request)
                continue
            messages.append({"role": "assistant", "content": [{"type": "text",
                            "text": f"[Error] {type(error).__name__}: {error}"}]})
            show_message("assistant", messages[-1]["content"])
            return

        messages.append({"role": "assistant", "content": response.content})
        show_message("assistant", response.content)
        if not any(getattr(b, "type", None) == "tool_use" for b in response.content):
            force = trigger_hooks("Stop", messages)             # s04: Stop hook 可把循环拉回来
            if force:
                messages.append({"role": "user", "content": force})
                show_message("user", messages[-1]["content"])
                continue
            remember_after_turn(messages)                       # s09: 回合结束才提取记忆
            return

        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            blocked = trigger_hooks("PreToolUse", block)        # s03/s04: 权限/日志闸门
            if blocked:
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": str(blocked)})
                continue
            if should_run_background(block.name, block.input):  # s11: 显式后台
                output = f"[Background task {start_background_task(block)} started]"
            else:
                handler = handlers.get(block.name)
                output = str(handler(**block.input)) if handler else f"Unknown: {block.name}"
                trigger_hooks("PostToolUse", block, output)
                rounds_since_todo = 0 if block.name == "todo_write" else rounds_since_todo + 1
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": output})

        messages.append({"role": "user", "content": results + [   # s11: 同轮后台结果一起回填
            {"type": "text", "text": n} for n in collect_background_results()]})
        show_message("user", messages[-1]["content"])
'''

DEMO = '''\
import sys
import contextlib
sb = ROOT / "sandbox" / "s15"
sb.mkdir(parents=True, exist_ok=True)
globals().update({
    "SKILLS_DIR": sb / "skills",
    "MEMORY_DIR": sb / ".memory", "MEMORY_INDEX": sb / ".memory" / "MEMORY.md",
    "TRANSCRIPT_DIR": sb / ".transcripts",
    "TOOL_RESULTS_DIR": sb / ".task_outputs" / "tool-results",
    "DURABLE_PATH": sb / ".scheduled_tasks.json"})
SKILL_LOADER.skills_dir = sb / "skills"
SKILL_LOADER.scan()
COMPACTOR.transcript_dir, COMPACTOR.tool_results_dir = TRANSCRIPT_DIR, TOOL_RESULTS_DIR
COMPACTOR.client = client
(sb / "note.txt").unlink(missing_ok=True)
context = update_context({}, [])
query = ("创建 note.txt，内容包含单词 integrated，然后把它读回来。"
         "另外请记住：这个项目部署到 staging.example.com。")
msgs = [{"role": "user", "content": query}]
with contextlib.chdir(ROOT / "sandbox" / "s15"), record(sys.modules["__main__"]):
    agent_loop(msgs, context, query)
'''

DEMO_NOTE = "所有子系统挂在同一个循环上，一次运行就能完成工具调用并在回合结束后落盘记忆。"

AB_NOTE = "挂上压缩管线后送入模型的上下文从 24 万字符降到 6 千——长历史被截断，循环才装得下。"

ABLATION = '''\
import contextlib
real_prepare, real_call, real_client = prepare_context, call_llm, client
captured = {}
def spy_call(messages, context, tools, state, max_tokens):
    captured["chars"] = sum(len(str(x)) for x in messages)
    return types.SimpleNamespace(stop_reason="end_turn",
                                 content=[types.SimpleNamespace(type="text", text="ok")])
def long_history():
    msgs = [{"role": "user", "content": "整理输出"}]
    for i in range(6):
        msgs.append({"role": "assistant", "content": [
            {"type": "tool_use", "id": f"t{i}", "name": "bash",
             "input": {"command": f"cat f{i}"}}]})
        msgs.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": f"t{i}", "content": "x" * 40000}]})
    return msgs
# 记忆/提取不该在本消融里发请求：client 指向空结果桩，只留压缩这一个变量。
globals()["client"] = types.SimpleNamespace(messages=types.SimpleNamespace(
    create=lambda *a, **kw: types.SimpleNamespace(
        content=[types.SimpleNamespace(type="text", text="[]")])))
globals()["call_llm"] = spy_call
empty_mem = ROOT / "sandbox" / "s15" / ".memory_ablation"
shutil.rmtree(empty_mem, ignore_errors=True)
saved = (MEMORY_DIR, MEMORY_INDEX)
globals()["MEMORY_DIR"], globals()["MEMORY_INDEX"] = empty_mem, empty_mem / "MEMORY.md"
out = {}
try:
    with contextlib.chdir(ROOT / "sandbox" / "s15"):
        for label, prep in (("压缩挂载点关", lambda msgs, req: msgs),
                            ("压缩挂载点开", real_prepare)):
            globals()["prepare_context"] = prep
            msgs = long_history()
            agent_loop(msgs, {}, "整理输出")
            out[label] = {"送入 call_llm 的字符数": captured["chars"]}
finally:
    globals()["prepare_context"], globals()["call_llm"] = real_prepare, real_call
    globals()["client"] = real_client
    globals()["MEMORY_DIR"], globals()["MEMORY_INDEX"] = saved
A = out
print(A)
'''
