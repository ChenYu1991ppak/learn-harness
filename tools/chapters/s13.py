"""s13 机制代码格 + 真调用它的 demo/消融。

SOURCE 为可执行增量版（底：vendor/learn-claude-code/s13_agent_teams/code.py）。
本章的变更就是**覆盖** s10 的任务符号：文件锁（task_store_lock）包住每次改动、
claim/complete 在锁内原子执行、owner 同时只持一个任务（teammate_assignments）；
另新增文件 MessageBus。Task 形状（带 blockedBy）与 create/update/load/list、任务工具
都沿用 s10；只把任务库目录重绑到 sandbox/s13（WORKDIR 的变更）。
DEMO/ABLATION 直接调用本 cell 定义的入口（workdir 指到沙箱）。
"""

SOURCE = '''\
# vendor/learn-claude-code/s13_agent_teams/code.py:55-340,846-912（增量：覆盖 s10 的 claim_task/complete_task 为加锁原子版 + MessageBus；Task/create/update/工具沿用 s10）
import fcntl
import time
from contextlib import contextmanager

WORKDIR = (ROOT / "sandbox" / "s13").resolve()
TASKS_DIR = WORKDIR / ".tasks"
TASK_LOCK_PATH = TASKS_DIR / ".lock"
task_lock = threading.RLock()
_task_store_state = threading.local()

# owner -> {"task_id": str, "cwd": Path}：一个队友同时只持有一个任务
teammate_assignments: dict[str, dict[str, object]] = {}

# -- s13 变更：落盘改成临时文件 + 原子替换；读者永远看不到写了一半的 JSON --

class LockedTaskStore(TaskStore):
    def save(self, task: Task) -> None:
        path = self._path(task.id)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(asdict(task), indent=2), encoding="utf-8")
        os.replace(tmp, path)

TASKS = LockedTaskStore(TASKS_DIR)    # 任务库整体搬到本单元沙箱

# -- New in s13: task-store lock（线程 + 进程内都串行） --

@contextmanager
def task_store_lock():
    """Serialize task mutations across threads and host processes."""
    with task_lock:
        depth = getattr(_task_store_state, "depth", 0)
        if depth == 0:
            TASKS_DIR.mkdir(parents=True, exist_ok=True)
            handle = TASK_LOCK_PATH.open("a+", encoding="utf-8")
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            _task_store_state.handle = handle
        _task_store_state.depth = depth + 1
        try:
            yield
        finally:
            _task_store_state.depth -= 1
            if _task_store_state.depth == 0:
                handle = _task_store_state.handle
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                handle.close()
                del _task_store_state.handle

# -- 覆盖 s10：认领/完成整个读-改-写都在锁内（依赖闸门沿用 s10 的 can_start） --

def claim_task(task_id: str, owner: str = "agent") -> str:
    """Atomically claim one task and bind the owner's filesystem cwd."""
    with task_store_lock():
        task = load_task(task_id)
        if task.status != "pending":
            return f"Task {task_id} is {task.status}, cannot claim"
        if task.owner:
            return f"Task {task_id} is already owned by {task.owner}"
        assignment = teammate_assignments.get(owner)
        if assignment:
            return (f"Owner {owner} must finish the current work turn for "
                    f"{assignment['task_id']} before claiming another task")
        dependencies = incomplete_dependencies(task)      # 锁内判定：下游不会同时放行
        if dependencies:
            return f"Blocked by: {dependencies}"
        task.owner, task.status = owner, "in_progress"
        TASKS.save(task)
        teammate_assignments[owner] = {"task_id": task.id, "cwd": WORKDIR}
    print(f"  [claim] {task.subject} -> in_progress (owner: {owner})")
    return f"Claimed {task.id} ({task.subject})"

def complete_task(task_id: str, owner: str = "agent") -> str:
    """Complete an assignment only when the caller owns it."""
    with task_store_lock():
        task = load_task(task_id)
        if task.status != "in_progress":
            return f"Task {task_id} is {task.status}, cannot complete"
        if task.owner != owner:
            return f"Task {task_id} is owned by {task.owner}, not {owner}; cannot complete"
        waiting = {c.id for c in list_tasks() if c.status == "pending" and c.blockedBy}
        ready_before = {c.id for c in list_tasks() if c.id in waiting and can_start(c.id)}
        task.status = "completed"
        TASKS.save(task)
        unblocked = [c.subject for c in list_tasks()
                     if c.id in waiting and c.id not in ready_before and can_start(c.id)]
        teammate_assignments.pop(owner, None)
    print(f"  [complete] {task.subject}")
    message = f"Completed {task.id} ({task.subject})"
    if unblocked:
        message += f"\\nUnblocked: {', '.join(unblocked)}"
        print(f"  [unblocked] {', '.join(unblocked)}")
    return message

# -- Message bus: 文件信箱，绕开模型上下文 --

MAILBOX_DIR = WORKDIR / ".mailboxes"
VALID_AGENT_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

class MessageBus:
    """Thread-safe file mailboxes with destructive reads."""

    def __init__(self):
        self._lock = threading.RLock()

    def _path(self, agent: str) -> Path:
        if not VALID_AGENT_NAME.fullmatch(agent):
            raise ValueError(f"Invalid mailbox recipient: {agent!r}")
        return (MAILBOX_DIR / f"{agent}.jsonl").resolve()

    def send(self, from_agent: str, to_agent: str, content: str,
             msg_type: str = "message", metadata: dict | None = None):
        msg = {"from": from_agent, "to": to_agent, "content": content,
               "type": msg_type, "ts": time.time(), "metadata": metadata or {}}
        with self._lock:
            MAILBOX_DIR.mkdir(parents=True, exist_ok=True)
            with self._path(to_agent).open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(msg, ensure_ascii=True) + "\\n")
        print(f"  [bus] {from_agent} -> {to_agent}: ({msg_type}) {content[:50]}")

    def read_inbox(self, agent: str) -> list[dict]:
        with self._lock:
            inbox = self._path(agent)
            if not inbox.exists():
                return []
            msgs = [json.loads(line) for line in inbox.read_text(encoding="utf-8").splitlines()
                    if line.strip()]
            inbox.unlink()
            return msgs

BUS = MessageBus()
'''

DEMO = '''\
import contextlib
with contextlib.chdir(ROOT / "sandbox" / "s13"):
    shutil.rmtree(TASKS_DIR, ignore_errors=True)
    TASKS_DIR.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(MAILBOX_DIR, ignore_errors=True)
    teammate_assignments.clear()
    task = create_task("共享任务")
    bar = threading.Barrier(2)
    claims = []
    def worker(name):
        bar.wait()
        claims.append(claim_task(task.id, owner=name))
    ths = [threading.Thread(target=worker, args=(f"mate{i}",)) for i in range(2)]
    [t.start() for t in ths]; [t.join() for t in ths]
    winners = [r for r in claims if r.startswith("Claimed")]
    BUS.send("mate0", "lead", "我做完了", msg_type="result")
    inbox = BUS.read_inbox("lead")
R = {"winners": len(winners), "results": claims, "inbox": len(inbox),
     "trace": [{"kind": "step", "n": 1, "tools": ["claim_task"], "text": "两个队友同时认领"},
               {"kind": "step", "name": "claim", "args": "", "out": f"{len(winners)} 个成功"}]}
print(R)
'''

DEMO_NOTE = "两个队友同时抢同一条任务只有一个成功，且消息经文件信箱送达而不经过模型上下文——认领在文件锁内原子完成。"

AB_NOTE = "无锁时 20 轮里 19 轮重复认领（首轮为首认领）、加锁后恒为 0——文件锁是原子认领的必要条件。"

ABLATION = '''\
import contextlib
import io
real_lock = task_store_lock
@contextmanager
def nolock():
    yield
out = {}
with contextlib.chdir(ROOT / "sandbox" / "s13"):
    for label in ("无锁", "有锁"):
        task_store_lock = nolock if label == "无锁" else real_lock
        dup = 0
        for _ in range(20):
            shutil.rmtree(TASKS_DIR, ignore_errors=True)
            TASKS_DIR.mkdir(parents=True, exist_ok=True)
            teammate_assignments.clear()
            task = create_task("共享任务")
            bar = threading.Barrier(2)
            res = []
            def worker(name):
                bar.wait()
                res.append(claim_task(task.id, owner=name))
            ths = [threading.Thread(target=worker, args=(f"m{i}",)) for i in range(2)]
            with contextlib.redirect_stdout(io.StringIO()):
                [t.start() for t in ths]; [t.join() for t in ths]
            if sum(1 for r in res if r.startswith("Claimed")) > 1:
                dup += 1
        out[label] = {"重复认领次数（20 轮）": dup}
    task_store_lock = real_lock
A = out
print(A)
'''
