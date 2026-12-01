"""s11 机制代码格 + 真调用它的 demo/消融。

SOURCE 为可执行增量版（底：vendor/learn-claude-code/s11_background_tasks/code.py）。
本章只定义新增/变更的符号：run_bash 增加 run_in_background（后台执行入口）、
BackgroundManager + 四个入口、execute_tool 的后台分支、循环里的 notify 注入；
WORKDIR 重绑到 sandbox/s11。工具表、hooks、记忆上下文装配都沿用前章。
DEMO/ABLATION 直接调用本 cell 定义的入口（workdir 指到沙箱）。
"""

SOURCE = '''\
# vendor/learn-claude-code/s11_background_tasks/code.py:110-168,348-523（增量：后台执行 + 循环里注入通知；工具表/hooks 沿用前章）
import threading

WORKDIR = (ROOT / "sandbox" / "s11").resolve()

# s11 变更：bash 多了 run_in_background；执行体返回 (output, exit_code)
def _run_bash_process(command: str) -> tuple[str, int | None]:
    try:
        process = subprocess.Popen(command, shell=True, cwd=WORKDIR,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, errors="replace")
        stdout, stderr = process.communicate(timeout=120)
        output = (stdout + stderr).strip()
        return (output[:50000] if output else "(no output)"), process.returncode
    except subprocess.TimeoutExpired:
        return "Error: Timeout (120s)", None

def _format_bash_result(output: str, exit_code: int | None) -> str:
    if exit_code in (0, None):
        return output
    return f"Error: command exited with status {exit_code}\\n{output}"

def run_bash(command: str, run_in_background: bool = False) -> str:
    return _format_bash_result(*_run_bash_process(command))

# -- New in s11: background execution --

class BackgroundManager:
    def __init__(self):
        self.tasks: dict[str, dict] = {}
        self.results: dict[str, str] = {}
        self._ready: list[str] = []
        self._counter = 0
        self._lock = threading.Lock()

    def start(self, block) -> str:
        if block.name != "bash":
            raise ValueError("Only Bash commands can run in the background")
        command = block.input["command"]
        with self._lock:
            self._counter += 1
            task_id = f"bg_{self._counter:04d}"
            self.tasks[task_id] = {"tool_use_id": block.id, "command": command,
                                   "status": "running"}
        threading.Thread(target=self._run, args=(task_id, command), daemon=True).start()
        print(f"  [background] started {task_id}: {command[:60]}")
        return task_id

    def _run(self, task_id: str, command: str):
        try:
            result, exit_code = _run_bash_process(command)
            status = "completed" if exit_code == 0 else "failed"
        except Exception as error:
            result, status = f"Error: {type(error).__name__}: {error}", "failed"
        with self._lock:
            task = self.tasks.get(task_id)
            if task is None:
                return
            task["status"] = status
            self.results[task_id] = result
            self._ready.append(task_id)

    def collect(self) -> list[str]:
        """Pop finished tasks and render one notification block each."""
        with self._lock:
            ready = []
            for task_id in self._ready:
                task = self.tasks.pop(task_id, None)
                result = self.results.pop(task_id, "")
                if task is not None:
                    ready.append((task_id, task, result))
            self._ready.clear()
        notifications = []
        for task_id, task, result in ready:
            notifications.append(
                f"<task_notification>\\n"
                f"  <task_id>{task_id}</task_id>\\n"
                f"  <status>{task['status']}</status>\\n"
                f"  <command>{task['command']}</command>\\n"
                f"  <summary>{result[:500]}</summary>\\n"
                f"</task_notification>"
            )
            print(f"  [background] collected {task_id}: {task['status']}")
        return notifications

BACKGROUND = BackgroundManager()

def should_run_background(tool_name: str, tool_input: dict) -> bool:
    return tool_name == "bash" and tool_input.get("run_in_background") is True

def start_background_task(block) -> str:
    return BACKGROUND.start(block)

def collect_background_results() -> list[str]:
    return BACKGROUND.collect()

def inject_background_results(messages: list) -> int:
    notifications = collect_background_results()
    if not notifications:
        return 0
    messages.append({"role": "user",
                     "content": [{"type": "text", "text": item} for item in notifications]})
    show_message("user", messages[-1]["content"])
    return len(notifications)

# s11 变更：工具执行多了后台分支（hooks 与分发沿用 s06 的 execute_tool）
def execute_tool(block, handlers=None) -> str:
    handlers = TOOL_HANDLERS if handlers is None else handlers
    blocked = trigger_hooks("PreToolUse", block)
    if blocked is not None:
        return str(blocked)
    if should_run_background(block.name, block.input):
        try:
            task_id = start_background_task(block)
            output = (f"[Background task {task_id} started] "
                      "The result will be collected on a later turn.")
        except Exception as error:
            output = f"Error: {error}"
    else:
        handler = handlers.get(block.name)
        try:
            output = handler(**block.input) if handler else f"Unknown: {block.name}"
        except Exception as error:
            output = f"Error: {error}"
    trigger_hooks("PostToolUse", block, output)
    return str(output)

# s11 变更：每次调模型前先收集后台通知（其余结构与 s09 的循环一致）
def agent_loop(messages: list):
    for m in messages:
        show_message(m["role"], m["content"])
    context = update_context({}, messages)
    while True:
        inject_background_results(messages)
        response = client.messages.create(
            model=MODEL, system=context["system"], messages=messages,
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
            remember_after_turn(messages)
            return
        results = [{"type": "tool_result", "tool_use_id": b.id,
                    "content": execute_tool(b, TOOL_HANDLERS)} for b in tool_calls]
        messages.append({"role": "user", "content": results})
        show_message("user", results)
'''

DEMO = '''\
import contextlib
with contextlib.chdir(ROOT / "sandbox" / "s11"):
    block = types.SimpleNamespace(name="bash", id="b1",
                                  input={"command": "sleep 2", "run_in_background": True})
    t0 = time.time()
    started = start_background_task(block)
    launch = time.time() - t0
    (WORKDIR / "now.txt").write_text("主循环没等\\n")
    work_done = time.time() - t0
    time.sleep(2.3)
    notes = collect_background_results()
R = {"launch_seconds": round(launch, 3), "work_done_seconds": round(work_done, 3),
     "notifications": len(notes), "started": started[:80],
     "trace": [{"kind": "step", "n": 1, "tools": ["bash"], "text": "请求后台执行 sleep 2"},
               {"kind": "step", "name": "background", "args": "", "out": f"{len(notes)} 条通知"}]}
print(R)
'''

DEMO_NOTE = "后台执行立即返回，主循环不等命令跑完就继续下一步，完成结果稍后由通知收回。"

AB_NOTE = "同一条 2 秒命令，同步执行会阻塞主循环约 2 秒，后台执行几乎立即返回。"

ABLATION = '''\
import contextlib
A = {}
with contextlib.chdir(ROOT / "sandbox" / "s11"):
    for label in ("同步执行", "后台执行"):
        t0 = time.time()
        if label == "同步执行":
            run_bash("sleep 2")
            blocked = time.time() - t0
        else:
            block = types.SimpleNamespace(name="bash", id="b2",
                                          input={"command": "sleep 2", "run_in_background": True})
            start_background_task(block)
            blocked = time.time() - t0
            time.sleep(2.3)
            collect_background_results()
        A[label] = {"主循环被阻塞秒数": round(blocked, 2)}
print(A)
'''
