"""s10 机制代码格 + 真调用它的 demo/消融。

SOURCE 为可执行增量版（底：vendor/learn-claude-code/s10_task_system/code.py）。
本章只定义新增/变更的符号：Task/TaskStore、依赖闸门（can_start）、认领/完成、任务工具与 handler；
WORKDIR 重绑到 sandbox/s10（这是本章的变更）。基础工具、TOOLS/TOOL_HANDLERS、hooks、
execute_tool 与 s09 的 agent_loop 都沿用前章，不重复定义。
DEMO/ABLATION 直接调用本 cell 定义的入口（workdir 指到沙箱）。
"""

SOURCE = '''\
# vendor/learn-claude-code/s10_task_system/code.py:74-279,347-428（增量：Task/TaskStore + 依赖闸门、认领/完成 + 任务工具；工具/分发/hooks/循环沿用前章）
import secrets
from dataclasses import asdict, dataclass

WORKDIR = (ROOT / "sandbox" / "s10").resolve()
TASKS_DIR = WORKDIR / ".tasks"

@dataclass
class Task:
    id: str
    subject: str
    description: str
    status: str
    owner: str | None
    blockedBy: list[str]

class TaskStore:
    def __init__(self, directory: Path):
        self.directory = directory

    def _path(self, task_id: str) -> Path:
        return self.directory / f"{task_id}.json"

    def exists(self, task_id: str) -> bool:
        return self._path(task_id).is_file()

    def create(self, subject: str, description: str = "") -> Task:
        self.directory.mkdir(parents=True, exist_ok=True)
        task = Task(id=f"task_{secrets.token_hex(4)}", subject=subject.strip(),
                    description=description, status="pending", owner=None, blockedBy=[])
        self.save(task)
        return task

    def update_dependencies(self, task_id: str, add_blocked_by: list[str]) -> Task:
        task = self.load(task_id)
        dependencies = list(dict.fromkeys(add_blocked_by))
        for dependency in dependencies:
            if not self.exists(dependency):
                raise ValueError(f"Dependency not found: {dependency}")
        task.blockedBy.extend(d for d in dependencies if d not in task.blockedBy)
        self.save(task)
        return task

    def save(self, task: Task) -> None:
        self._path(task.id).write_text(json.dumps(asdict(task), indent=2), encoding="utf-8")

    def load(self, task_id: str) -> Task:
        return Task(**json.loads(self._path(task_id).read_text(encoding="utf-8")))

    def list(self) -> list[Task]:
        """用于解锁判定；目录不存在时没有任务。"""
        return ([self.load(p.stem) for p in sorted(self.directory.glob("task_*.json"))]
                if self.directory.exists() else [])

TASKS = TaskStore(TASKS_DIR)

def create_task(subject: str, description: str = "") -> Task:
    return TASKS.create(subject, description)

def update_task(task_id: str, addBlockedBy: list[str]) -> Task:
    return TASKS.update_dependencies(task_id, addBlockedBy)

def load_task(task_id: str) -> Task:
    return TASKS.load(task_id)

def list_tasks() -> list[Task]:
    return TASKS.list()

def get_task(task_id: str) -> str:
    return json.dumps(asdict(load_task(task_id)), indent=2)

def incomplete_dependencies(task: Task) -> list[str]:
    incomplete = []
    for dependency in task.blockedBy:
        try:
            if load_task(dependency).status != "completed":
                incomplete.append(dependency)
        except (FileNotFoundError, ValueError):
            incomplete.append(dependency)
    return incomplete

def can_start(task_id: str) -> bool:
    return not incomplete_dependencies(load_task(task_id))

def claim_task(task_id: str, owner: str = "agent") -> str:
    task = load_task(task_id)
    if task.status != "pending":
        return f"Task {task_id} is {task.status}, cannot claim"
    dependencies = incomplete_dependencies(task)
    if dependencies:
        return f"Blocked by: {dependencies}"
    task.owner, task.status = owner, "in_progress"
    TASKS.save(task)
    print(f"  [claim] {task.subject} -> in_progress (owner: {owner})")
    return f"Claimed {task.id} ({task.subject})"

def complete_task(task_id: str, owner: str = "agent") -> str:
    task = load_task(task_id)
    if task.status != "in_progress":
        return f"Task {task_id} is {task.status}, cannot complete"
    if task.owner != owner:
        return f"Task {task_id} is owned by {task.owner}, not {owner}"
    waiting = {c.id for c in list_tasks() if c.status == "pending" and c.blockedBy}
    ready_before = {c.id for c in list_tasks() if c.id in waiting and can_start(c.id)}
    task.status = "completed"
    TASKS.save(task)
    unblocked = [c.subject for c in list_tasks()
                 if c.id in waiting and c.id not in ready_before and can_start(c.id)]
    print(f"  [complete] {task.subject}")
    message = f"Completed {task.id} ({task.subject})"
    if unblocked:
        message += f"\\nUnblocked: {', '.join(unblocked)}"
        print(f"  [unblocked] {', '.join(unblocked)}")
    return message

# -- New in s10: task tools（只往 s09 的工具表/分发表追加） --

def run_create_task(subject: str, description: str = "") -> str:
    task = create_task(subject, description)
    print(f"  [create] {task.subject}")
    return f"Created {task.id}: {task.subject}"

def run_update_task(task_id: str, addBlockedBy: list[str]) -> str:
    task = update_task(task_id, addBlockedBy)
    dependencies = ", ".join(task.blockedBy) or "(none)"
    print(f"  [update] {task.subject} blockedBy: {dependencies}")
    return f"Updated {task.id} blockedBy: {dependencies}"

def run_list_tasks() -> str:
    tasks = list_tasks()
    if not tasks:
        return "No tasks. Use create_task to add some."
    lines = []
    for task in tasks:
        marker = {"pending": "[ ]", "in_progress": "[>]", "completed": "[x]"}.get(task.status, "[?]")
        dependencies = f" (blockedBy: {', '.join(task.blockedBy)})" if task.blockedBy else ""
        owner = f" [{task.owner}]" if task.owner else ""
        lines.append(f"{marker} {task.id}: {task.subject} [{task.status}]{owner}{dependencies}")
    return "\\n".join(lines)

def run_get_task(task_id: str) -> str:
    return get_task(task_id)

def run_claim_task(task_id: str) -> str:
    return claim_task(task_id, owner="agent")

def run_complete_task(task_id: str) -> str:
    return complete_task(task_id, owner="agent")

TOOLS = [*TOOLS,
    {"name": "create_task", "description": "Create a task and return its runtime-generated ID.",
     "input_schema": {"type": "object", "properties": {"subject": {"type": "string"}, "description": {"type": "string"}}, "required": ["subject"]}},
    {"name": "update_task", "description": "Add dependencies using IDs returned by create_task.",
     "input_schema": {"type": "object", "properties": {"task_id": {"type": "string"}, "addBlockedBy": {"type": "array", "items": {"type": "string"}}}, "required": ["task_id", "addBlockedBy"]}},
    {"name": "list_tasks", "description": "List tasks with status, owner, and dependencies.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_task", "description": "Get a task by ID.",
     "input_schema": {"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]}},
    {"name": "claim_task", "description": "Claim a pending task whose dependencies are complete.",
     "input_schema": {"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]}},
    {"name": "complete_task", "description": "Complete the task claimed by this agent.",
     "input_schema": {"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]}},
]

TOOL_HANDLERS = {**TOOL_HANDLERS,
    "create_task": run_create_task, "update_task": run_update_task,
    "list_tasks": run_list_tasks, "get_task": run_get_task,
    "claim_task": run_claim_task, "complete_task": run_complete_task,
}
'''

DEMO = '''\
import contextlib
with contextlib.chdir(ROOT / "sandbox" / "s10"):
    shutil.rmtree(TASKS_DIR, ignore_errors=True)
    a = create_task("写接口")
    b = create_task("写测试")
    c = create_task("发布")
    update_task(b.id, addBlockedBy=[a.id])
    update_task(c.id, addBlockedBy=[b.id])
    early = claim_task(b.id)                 # 依赖未完成 → 被拒
    claim_task(a.id)
    done_a = complete_task(a.id)             # 完成后解锁 B
    now_b = claim_task(b.id)
    persisted = sorted(p.name for p in TASKS_DIR.glob("*.json"))
tr = [{"kind": "step", "name": "claim_task", "args": "B", "out": early},
      {"kind": "step", "name": "complete_task", "args": "A", "out": done_a},
      {"kind": "step", "name": "claim_task", "args": "B", "out": now_b}]
R = {"early_blocked": early.startswith("Blocked"),
     "unblocked": "Unblocked" in done_a, "then_claimed": now_b.startswith("Claimed"),
     "persisted": persisted}
print(R)
'''

DEMO_NOTE = "依赖闸门在认领前检查 blockedBy，所以 A 未完成时 B 被拒；A 完成后 B 被解锁并可正常认领。"

AB_NOTE = "去掉依赖闸门后，A 未完成也能把 B 认领走；保留闸门则乱序认领被拒绝。"

ABLATION = '''\
import contextlib
import inspect
gate = ('    dependencies = incomplete_dependencies(task)\\n'
        '    if dependencies:\\n'
        '        return f"Blocked by: {dependencies}"\\n')
ns = dict(globals())
try:                       # 源码取得到就直接抠掉闸门那三行
    src = inspect.getsource(claim_task)
    assert gate in src
    exec(src.replace(gate, ""), ns)
except (OSError, AssertionError):   # 非文件单元格：等价地让依赖检查恒为空
    def no_gate(task_id, owner="agent"):
        real = globals()["incomplete_dependencies"]
        globals()["incomplete_dependencies"] = lambda task: []
        try:
            return claim_task(task_id, owner)
        finally:
            globals()["incomplete_dependencies"] = real
    ns["claim_task"] = no_gate
A = {}
with contextlib.chdir(ROOT / "sandbox" / "s10"):
    for label, fn in (("依赖闸门关", ns["claim_task"]), ("依赖闸门开", claim_task)):
        shutil.rmtree(TASKS_DIR, ignore_errors=True)
        a = create_task("接口")
        b = create_task("测试")
        update_task(b.id, addBlockedBy=[a.id])
        res = fn(b.id)                          # A 还没完成就认领 B
        A[label] = {"乱序认领成功次数": int(res.startswith("Claimed"))}
print(A)
'''
