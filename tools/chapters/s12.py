"""s12 机制代码格 + 真调用它的 demo/消融。

SOURCE 为可执行增量版（底：vendor/learn-claude-code/s12_cron_scheduler/code.py）。
本章只定义新增/变更的符号：CronJob、cron 匹配/校验、durable 落盘/加载、
schedule/cancel/poll/consume/ack、cron 工具与 handler、循环里的到点交付；
WORKDIR 重绑到 sandbox/s12。权限/工具/分发表/hooks 沿用前章。
DEMO/ABLATION 直接调用本 cell 定义的入口（workdir 指到沙箱）。
"""

SOURCE = '''\
# vendor/learn-claude-code/s12_cron_scheduler/code.py:269-532,566-615,649-700（增量：CronJob + 匹配/校验/入队/交付/落盘 + 定时线程下的审批；工具/分发沿用前章）
import secrets
from dataclasses import asdict, dataclass
from datetime import datetime

WORKDIR = (ROOT / "sandbox" / "s12").resolve()
DURABLE_PATH = WORKDIR / ".scheduled_tasks.json"

@dataclass
class CronJob:
    id: str; cron: str; prompt: str; recurring: bool; durable: bool
    pending_delivery: bool = False; last_fired: str | None = None

scheduled_jobs: dict[str, CronJob] = {}
cron_queue: list[CronJob] = []
cron_lock = threading.RLock()

def _cron_field_matches(field: str, value: int) -> bool:
    if field == "*":
        return True
    if field.startswith("*/"):
        return value % int(field[2:]) == 0
    if "," in field:
        return any(_cron_field_matches(p.strip(), value) for p in field.split(","))
    if "-" in field:
        start, end = field.split("-", 1)
        return int(start) <= value <= int(end)
    return value == int(field)

def cron_matches(cron_expr: str, moment: datetime) -> bool:
    fields = cron_expr.strip().split()
    if len(fields) != 5:
        return False
    minute, hour, day, month, weekday = fields
    if not (_cron_field_matches(minute, moment.minute)
            and _cron_field_matches(hour, moment.hour)
            and _cron_field_matches(month, moment.month)):
        return False
    day_matches = _cron_field_matches(day, moment.day)
    weekday_matches = _cron_field_matches(weekday, (moment.weekday() + 1) % 7)
    if day == "*" and weekday == "*":
        return True
    if day == "*":
        return weekday_matches
    if weekday == "*":
        return day_matches
    return day_matches or weekday_matches

def _validate_cron_field(field: str, minimum: int, maximum: int) -> str | None:
    if field == "*":
        return None
    if field.startswith("*/"):
        step = field[2:]
        return None if step.isdigit() and int(step) > 0 else f"Invalid step: {field}"
    for part in field.split(","):
        if "-" in part:
            start, end = part.split("-", 1)
            if not (start.isdigit() and end.isdigit()
                    and minimum <= int(start) <= int(end) <= maximum):
                return f"Invalid range: {part}"
        elif not (part.isdigit() and minimum <= int(part) <= maximum):
            return f"Invalid field: {part}"
    return None

def validate_cron(cron_expr: str) -> str | None:
    """五段：分 时 日 月 周；每段支持 *、*/n、a-b、a,b。"""
    fields = cron_expr.strip().split()
    if len(fields) != 5:
        return f"Expected 5 fields, got {len(fields)}"
    rules = [("minute", 0, 59), ("hour", 0, 23), ("day-of-month", 1, 31),
             ("month", 1, 12), ("day-of-week", 0, 6)]
    for field, (name, minimum, maximum) in zip(fields, rules):
        if error := _validate_cron_field(field, minimum, maximum):
            return f"{name}: {error}"
    return None

def save_durable_jobs():
    with cron_lock:
        payload = [asdict(job) for job in scheduled_jobs.values() if job.durable]
        tmp = DURABLE_PATH.with_name(f"{DURABLE_PATH.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, DURABLE_PATH)

def load_durable_jobs():
    if not DURABLE_PATH.exists():
        return
    with cron_lock:
        for item in json.loads(DURABLE_PATH.read_text(encoding="utf-8")):
            job = CronJob(**item)
            if validate_cron(job.cron) or not job.prompt.strip():
                print(f"  [cron] skipped invalid saved job: {job.id}")
            else:
                scheduled_jobs[job.id] = job
                if job.pending_delivery:
                    cron_queue.append(job)

def schedule_job(cron: str, prompt: str, recurring: bool = True,
                 durable: bool = True) -> CronJob | str:
    error = validate_cron(cron) or (not prompt.strip() and "Prompt cannot be empty")
    if error:
        return error
    with cron_lock:
        job = CronJob(id=f"cron_{secrets.token_hex(4)}", cron=cron, prompt=prompt,
                      recurring=recurring, durable=durable)
        scheduled_jobs[job.id] = job
        if durable:
            save_durable_jobs()
    print(f"  [cron] scheduled {job.id}: {cron} -> {prompt[:60]}")
    return job

def cancel_job(job_id: str) -> str:
    with cron_lock:
        job = scheduled_jobs.pop(job_id, None)
        cron_queue[:] = [queued for queued in cron_queue if queued.id != job_id]
        if job is None:
            return f"Job {job_id} not found"
        if job.durable:
            save_durable_jobs()
    print(f"  [cron] cancelled {job_id}")
    return f"Cancelled {job_id}"

def poll_due_jobs(moment: datetime):
    minute_marker = moment.strftime("%Y-%m-%d %H:%M")
    with cron_lock:
        for job in list(scheduled_jobs.values()):
            if job.pending_delivery or job.last_fired == minute_marker:
                continue
            if cron_matches(job.cron, moment):
                job.pending_delivery = True
                job.last_fired = minute_marker
                cron_queue.append(job)
                if job.durable:
                    save_durable_jobs()
                print(f"  [cron] due {job.id}: {job.prompt[:60]}")

def consume_cron_queue() -> list[CronJob]:
    with cron_lock:
        jobs, cron_queue[:] = list(cron_queue), []
    return jobs

def acknowledge_cron_jobs(jobs: list[CronJob]):
    with cron_lock:
        for delivered in jobs:
            current = scheduled_jobs.get(delivered.id)
            if current is None:
                continue
            if current.recurring:
                current.pending_delivery = False
            else:
                scheduled_jobs.pop(current.id)
        if any(job.durable for job in jobs):
            save_durable_jobs()

# -- New in s12: cron tools --

def run_schedule_cron(cron: str, prompt: str, recurring: bool = True,
                      durable: bool = True) -> str:
    result = schedule_job(cron, prompt, recurring, durable)
    if isinstance(result, str):
        return f"Error: {result}"
    return f"Scheduled {result.id}: {cron} -> {prompt}"

def run_list_crons() -> str:
    with cron_lock:
        jobs = list(scheduled_jobs.values())
    if not jobs:
        return "No cron jobs."
    return "\\n".join(f"{job.id}: {job.cron} -> {job.prompt[:60]} "
                     f"[{'recurring' if job.recurring else 'one-shot'}, "
                     f"{'durable' if job.durable else 'session'}]" for job in jobs)

def run_cancel_cron(job_id: str) -> str:
    return cancel_job(job_id)

TOOLS.extend([
    {"name": "schedule_cron", "description": "Schedule a prompt with a 5-field cron expression.",
     "input_schema": {"type": "object", "properties": {"cron": {"type": "string"}, "prompt": {"type": "string"},
                                                       "recurring": {"type": "boolean"}, "durable": {"type": "boolean"}},
                      "required": ["cron", "prompt"]}},
    {"name": "list_crons", "description": "List scheduled cron jobs.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "cancel_cron", "description": "Cancel a cron job by ID.",
     "input_schema": {"type": "object", "properties": {"job_id": {"type": "string"}}, "required": ["job_id"]}},
])
TOOL_HANDLERS.update({"schedule_cron": run_schedule_cron, "list_crons": run_list_crons,
                      "cancel_cron": run_cancel_cron})

# s12 变更：在 s11 循环上多一步"到点任务入对话"
def agent_loop(messages: list):
    for m in messages:
        show_message(m["role"], m["content"])
    context = update_context({}, messages)
    while True:
        inject_background_results(messages)
        for job in consume_cron_queue():
            messages.append({"role": "user", "content": f"[Scheduled] {job.prompt}"})
            show_message("user", messages[-1]["content"])
            print(f"  [cron] delivered {job.id}: {job.prompt[:60]}")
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
with contextlib.chdir(ROOT / "sandbox" / "s12"):
    DURABLE_PATH.unlink(missing_ok=True)
    scheduled_jobs.clear()
    cron_queue.clear()
    job = schedule_job("* * * * *", "运行 date 命令", recurring=True, durable=False)
    now = datetime.now()
    matched = cron_matches("* * * * *", now)
    poll_due_jobs(now)                 # 注入时刻，不必真的等到下一分钟
    delivered = consume_cron_queue()
    acknowledge_cron_jobs(delivered)
R = {"matched": matched, "delivered": len(delivered),
     "prompts": [j.prompt for j in delivered],
     "trace": [{"kind": "step", "n": 1, "tools": ["schedule_job"], "text": "注册每分钟任务"},
               {"kind": "step", "name": "poll_due_jobs", "args": str(now)[:19],
                "out": f"交付 {len(delivered)} 条"}]}
print(R)
'''

DEMO_NOTE = "表达式到点匹配后，任务从队列原样送达对话，用户不必再重说一遍。"

AB_NOTE = "只有走到点的 poll_due_jobs 才会交付任务，durable 任务落盘后重启仍会被调度。"

ABLATION = '''\
import contextlib
A = {}
with contextlib.chdir(ROOT / "sandbox" / "s12"):
    DURABLE_PATH.unlink(missing_ok=True)
    scheduled_jobs.clear()
    cron_queue.clear()
    for label in ("不投递", "到点投递"):
        job = schedule_job("* * * * *", "运行 date 命令", recurring=True, durable=False)
        now = datetime.now()
        if label == "到点投递":
            poll_due_jobs(now)
        got = consume_cron_queue()
        acknowledge_cron_jobs(got)
        A[label] = {"无需用户重述而送达的 prompt 数": len(got)}
        cancel_job(job.id)
    # 持久化：落盘后清空内存再加载，模拟进程重启
    j = schedule_job("*/5 * * * *", "持久化任务", recurring=True, durable=True)
    save_durable_jobs()
    scheduled_jobs.clear()
    load_durable_jobs()
    A["重启后仍在（durable=True）"] = {"无需用户重述而送达的 prompt 数": len(scheduled_jobs)}
    cancel_job(j.id)
print(A)
'''
