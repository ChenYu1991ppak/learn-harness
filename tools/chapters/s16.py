"""s16 机制代码格 + 真调用它的 demo/消融。

SOURCE 为可执行精简版（底：vendor/learn-claude-code/s16_workflow_runtime/code.py）。
增量：本章新增的正是"编排运行时"——WorkflowJournal（append-only 记录 + 语义 key）、
ExecutionState.agent（缓存短路 + 单步执行）、WorkflowTool.call/run_workflow（快照 + 续跑）、
Workflow 工具定义与 handler，以及上游自带的确定性 MockAgentRunner。
主循环沿用 s15（本章不重新定义 agent_loop）；demo 直接调用 workflow 入口。
删除：lifecycle 事件流、schema 校验分支、Anthropic runner、parallel/pipeline 的其余机制与 CLI。
"""

SOURCE = '''\
# vendor/learn-claude-code/s16_workflow_runtime/code.py:41-88,225-266,329-453,463-515,553-650,660-752,766-788（增量：journal + agent() + run/resume + 工具/handler；循环沿用 s15）
import asyncio
import hashlib
import json
import secrets
from dataclasses import dataclass
from pathlib import Path

STORE = Path.cwd() / ".runtime"        # snapshots + journals live here
MISS = object()                        # journal cache miss sentinel


class WorkflowInputError(Exception):
    """Bad workflow or metadata input."""


def _stable_hash(s: str) -> int:
    """Process-stable hash (Python's hash() is salted, which would break resume)."""
    return int(hashlib.sha256(s.encode()).hexdigest(), 16)


def create_run_id(meta) -> str:
    return f"wf_{meta['name']}_{secrets.token_hex(8)}"


# -- Agent Runner --
@dataclass(frozen=True)
class RunnerOutput:
    value: object
    tokens: int


class MockAgentRunner:
    """Deterministic runner used by demo mode and unit tests."""

    def run(self, prompt, schema=None, label=None):
        props = (schema or {}).get("properties", {})
        if "findings" in props:
            n = 1 + (_stable_hash(prompt) % 2)
            value = {"findings": [
                {"title": f"{label or 'audit'} #{i + 1}",
                 "severity": ["high", "medium", "low"][_stable_hash(prompt + str(i)) % 3]}
                for i in range(n)]}
        elif "isReal" in props:
            real = _stable_hash(prompt) % 4 != 0
            value = {"isReal": real,
                     "reason": "reproduced" if real else "could not reproduce"}
        else:
            value = f"[mock] {(label or prompt)[:60]}"
        return RunnerOutput(value, len(prompt) // 4
                            + len(json.dumps(value, default=str)) // 4)


RUNNER_FACTORY = MockAgentRunner


# -- Journal --
class WorkflowJournal:
    """Append-only <runId>.journal.jsonl. On resume, agent() calls whose
    semantic key is already present are replayed from cache instead of re-run."""

    def __init__(self, run_id, resume, store=None):
        store = STORE if store is None else store
        store.mkdir(parents=True, exist_ok=True)
        self.path = store / f"{run_id}.journal.jsonl"
        self.cache = {}
        if resume:
            if not self.path.exists():
                raise WorkflowInputError(f"resume journal not found for {run_id}")
            for line in self.path.read_text(encoding="utf-8").splitlines():
                rec = json.loads(line)
                self.cache[rec["key"]] = rec["value"]
            self._f = self.path.open("a", encoding="utf-8")
        else:
            self._f = self.path.open("w", encoding="utf-8")   # fresh run truncates

    def key(self, kind, label, prompt, schema):
        # Semantic key: independent of concurrency order, so resume finds it.
        basis = f"{kind}|{label}|{prompt}|{json.dumps(schema, sort_keys=True)}"
        return f"{kind}-{_stable_hash(basis) % 10**10:010d}"

    def cached(self, key):
        return self.cache.get(key, MISS)

    def record(self, key, value):
        self._f.write(json.dumps({"key": key, "value": value}) + "\\n")
        self._f.flush()
        self.cache[key] = value

    def close(self):
        self._f.close()


# -- Workflow State --
class LocalWorkflowTask:
    """Hold workflow status and usage."""

    def __init__(self, run_id, meta):
        self.run_id, self.meta = run_id, meta
        self.status = "running"
        self.usage = {"agents": 0, "tokens": 0}


class ExecutionState:
    """Injected into the workflow script with the orchestration primitive."""

    def __init__(self, task, journal, runner, args):
        self.task, self.journal, self.runner, self.args = task, journal, runner, args

    async def agent(self, prompt, schema=None, label=None):
        """Spawn one subagent. On resume, a cached key short-circuits the run."""
        label = label or (prompt[:24] + "...")
        key = self.journal.key("agent", label, prompt, schema)
        cached = self.journal.cached(key)
        if cached is not MISS:
            return cached
        run = await asyncio.to_thread(self.runner.run, prompt, schema, label)
        self.task.usage["agents"] += 1
        self.task.usage["tokens"] += run.tokens
        self.journal.record(key, run.value)
        return run.value


# -- Workflow Tool --
class WorkflowTool:
    """Run a saved workflow script; persist args/snapshot so resume can continue."""

    async def call(self, meta, script_fn, args=None, resume_from_run_id=None):
        if resume_from_run_id is not None:
            run_id = resume_from_run_id
            snapshot = _read_snapshot(run_id)
            if snapshot.get("workflowName") != meta["name"]:
                raise WorkflowInputError("resume runId does not match workflow meta")
            args = snapshot.get("args", {}) if args is None else args
            if args != snapshot.get("args", {}):
                raise WorkflowInputError("resume args do not match the original run")
            journal = WorkflowJournal(run_id, resume=True)
        else:
            run_id = create_run_id(meta)
            args = args or {}
            journal = WorkflowJournal(run_id, resume=False)
        task = LocalWorkflowTask(run_id, meta)

        try:
            ctx = ExecutionState(task, journal, RUNNER_FACTORY(), args)
            result = await script_fn(ctx, args)
            task.status = "completed"
        except Exception as e:                # failed / stopped close the loop too
            task.status = "failed"
            result = {"error": str(e)}
        finally:
            journal.close()

        task_state = {"runId": run_id, "workflowName": meta["name"],
                      "status": task.status, "usage": dict(task.usage)}
        (STORE / f"{run_id}.json").write_text(
            json.dumps({"args": args, **task_state}), encoding="utf-8")
        _save_last_run(run_id)
        return {"result": result, "task": task_state}


def _read_snapshot(run_id):
    path = STORE / f"{run_id}.json"
    if not path.exists():
        raise WorkflowInputError(f"resume snapshot not found for {run_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def _save_last_run(run_id):
    (STORE / "last_run.txt").write_text(run_id, encoding="utf-8")


# -- Sample Workflow --
FINDINGS_SCHEMA = {"type": "object", "required": ["findings"],
    "properties": {"findings": {"type": "array", "items": {
        "type": "object", "required": ["title", "severity"],
        "properties": {"title": {"type": "string"},
                       "severity": {"type": "string",
                                    "enum": ["high", "medium", "low"]}}}}}}
VERDICT_SCHEMA = {"type": "object", "required": ["isReal", "reason"],
    "properties": {"isReal": {"type": "boolean"}, "reason": {"type": "string"}}}
SAMPLE_META = {"name": "review-changes",
    "description": "Review changed files across dimensions, verify each finding",
    "phases": ["Review", "Verify"]}
DIMENSIONS = ["correctness", "security", "performance", "style"]
DEMO_CHANGES = (
    "def load_user(user_id):\\n"
    "    query = f\\"SELECT * FROM users WHERE id = {user_id}\\"\\n"
    "    return db.execute(query).fetchone()\\n"
)


async def sample_workflow(ctx, args):
    """Audit each dimension, verify each finding, keep the confirmed ones.
    The plan is code, not a chat turn."""
    changes = args.get("changes", "")
    if not isinstance(changes, str):
        raise WorkflowInputError("args.changes must be a string")
    review_input = changes.strip() or "No change context was supplied."

    confirmed = []
    for dimension in DIMENSIONS:
        out = await ctx.agent(
            f"Review this change context for {dimension} issues. "
            "Report only issues supported by the supplied text.\\n\\n"
            f"{review_input}",
            schema=FINDINGS_SCHEMA, label=f"audit:{dimension}")
        for finding in out["findings"]:
            verdict = await ctx.agent(
                f"Adversarially verify this {dimension} finding against the "
                "supplied change context.\\n\\n"
                f"Change context:\\n{review_input}\\n\\n"
                f"Finding:\\n{json.dumps(finding, ensure_ascii=True)}",
                schema=VERDICT_SCHEMA,
                label=f"verify:{dimension}:{finding['title']}")
            if verdict and verdict.get("isReal"):
                confirmed.append({"dimension": dimension, **finding})
    confirmed.sort(key=lambda f: {"high": 0, "medium": 1, "low": 2}.get(f["severity"], 3))
    return {"confirmed": confirmed}


WORKFLOWS = {SAMPLE_META["name"]: (SAMPLE_META, sample_workflow)}


async def run_workflow(name, args=None, resume_from_run_id=None):
    """Model-facing adapter: resolve trusted code from the host registry."""
    if name not in WORKFLOWS:
        raise WorkflowInputError(f"unknown workflow '{name}'")
    meta, script_fn = WORKFLOWS[name]
    return await WorkflowTool().call(
        meta, script_fn, args=args, resume_from_run_id=resume_from_run_id)


# 工具定义 + 同步 handler：s15 的循环是同步的，handler 负责把 async 运行时桥接进去
WORKFLOW_TOOL = {
    "name": "Workflow",
    "description": ("Run a saved workflow by name. Pass input in args. "
                    "Set resume_from_run_id to replay an interrupted run."),
    "input_schema": {
        "type": "object",
        "properties": {"name": {"type": "string", "enum": list(WORKFLOWS)},
                       "args": {"type": "object"},
                       "resume_from_run_id": {"type": "string"}},
        "required": ["name"],
    },
}


def run_workflow_sync(**tool_input):
    return json.dumps(run_async(lambda: run_workflow(**tool_input)), default=str)


WORKFLOW_HANDLERS = {"Workflow": run_workflow_sync}
'''

DEMO = '''\
import contextlib
import shutil
async def _run():
    globals()["STORE"] = ROOT / "sandbox" / "s16" / ".runtime"   # 不污染仓库根
    with contextlib.chdir(ROOT / "sandbox" / "s16"):
        STORE.mkdir(parents=True, exist_ok=True)
        for old in STORE.iterdir():
            if old.is_dir():
                shutil.rmtree(old)
            else:
                old.unlink()
        first = await run_workflow("review-changes", args={"changes": DEMO_CHANGES})
        run_id = first["task"]["runId"]
        second = await run_workflow("review-changes", resume_from_run_id=run_id)
        result = {"first_agents": first["task"]["usage"]["agents"],
                  "resume_agents": second["task"]["usage"]["agents"],
                  "confirmed": len(second["result"].get("confirmed", [])),
                  "trace": [{"kind": "step", "n": 1, "tools": ["Workflow"], "text": "首次运行"},
                            {"kind": "step", "name": "resume", "args": "",
                             "out": f"agents={second['task']['usage']['agents']}"}]}
    return result
R = run_async(_run)
print(R)
'''

DEMO_NOTE = "续跑时每个 agent() 的语义 key 都命中 journal 缓存，执行数为 0，却拿到与首次相同的确认结果。"

AB_NOTE = "用缓存续跑一步都不重跑，不用缓存则整条工作流全部重来——journal 是续跑免重放的关键。"

ABLATION = '''\
import contextlib
async def _run():
    globals()["STORE"] = ROOT / "sandbox" / "s16" / ".runtime"
    with contextlib.chdir(ROOT / "sandbox" / "s16"):
        STORE.mkdir(parents=True, exist_ok=True)
        async def go(resume=None):
            out = await run_workflow(
                "review-changes", args={"changes": DEMO_CHANGES},
                resume_from_run_id=resume)
            return out["task"]["usage"]["agents"], out["task"]["runId"]
        n1, run_id = await go()
        n_resume, _ = await go(resume=run_id)
        n_fresh, _ = await go()
        result = {"续跑（用缓存）": {"执行 agent() 数": n_resume},
                  "重跑（不用缓存）": {"执行 agent() 数": n_fresh},
                  "首次运行（无缓存）": {"执行 agent() 数": n1}}
    return result
A = run_async(_run)
print(A)
'''
