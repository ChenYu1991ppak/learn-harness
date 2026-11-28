"""受控微例：用 stub 模型驱动 vendored 上游循环，抓下真实 messages 的逐轮内容。

图只负责揭露内部机制，所以轮数、工具序列、消息内容都要精确可控；
模型回复是写死的，但 messages 由上游 agent_loop 真实产生。
真跑格仍负责对比效果，两者不要求同源。
"""
import json
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import runtime  # noqa: E402


def _resp(blocks):
    return types.SimpleNamespace(content=blocks, stop_reason="end_turn")


def _tool(i, name, **inp):
    return types.SimpleNamespace(type="tool_use", id=f"t{i}", name=name, input=inp)


def _text(t):
    return types.SimpleNamespace(type="text", text=t)


def snapshot(msgs):
    """把上游真实的 messages 压成可显示的紧凑结构。"""
    out = []
    for m in msgs:
        c = m.get("content")
        if isinstance(c, str):
            out.append({"role": m["role"], "kind": "text", "text": c})
            continue
        for b in c:
            if isinstance(b, dict):
                out.append({"role": m["role"], "kind": b.get("type", "?"),
                            "text": str(b.get("content", ""))[:400]})
            else:
                t = getattr(b, "type", "?")
                if t == "tool_use":
                    out.append({"role": m["role"], "kind": "tool_use",
                                "name": getattr(b, "name", ""),
                                "text": json.dumps(getattr(b, "input", {}), ensure_ascii=False)[:200]})
                else:
                    out.append({"role": m["role"], "kind": t,
                                "text": getattr(b, "text", "")[:400]})
    return out


def run(tag, replies, prompt, workdir_files=None):
    """replies: 每次模型调用返回的 blocks 列表（最后一次通常是纯文本）。"""
    mod = runtime.load(tag)
    sb = ROOT / "sandbox" / tag
    for name, body in (workdir_files or {}).items():
        (sb / name).write_text(body)
    seen, state = [], {"i": 0}

    def create(*a, **kw):
        msgs = kw.get("messages") or []
        seen.append(snapshot(msgs))
        i = state["i"]
        state["i"] += 1
        return _resp(replies[i] if i < len(replies) else [_text("done")])

    real_client = mod.client
    mod.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
    msgs = [{"role": "user", "content": prompt}]
    old = pathlib.Path.cwd()
    import os
    os.chdir(sb)
    try:
        if tag == "s15":
            mod.agent_loop(msgs, mod.update_context({}, []), prompt)
        else:
            mod.agent_loop(msgs)
    finally:
        os.chdir(old)
        mod.client = real_client
    return {"tag": tag, "prompt": prompt, "seen": seen, "final": snapshot(msgs)}


S01 = dict(
    tag="s01",
    prompt="看看目录里有什么，读一下 app.py，跑一下测试，然后告诉我结果。",
    workdir_files={"app.py": "def add(a, b):\n    return a + b\n",
                   "test_app.py": "from app import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"},
    replies=[
        [_tool(1, "bash", command="ls")],
        [_tool(2, "bash", command="cat app.py")],
        [_tool(3, "bash", command="python3 -m pytest -q")],
        [_text("目录里有 app.py 和 test_app.py；add(a,b) 返回 a+b；测试 1 passed。")],
    ],
)



S02 = dict(
    tag="s02",
    prompt="读 README.md 和 requirements.txt，写一份摘要，再找出所有 Python 文件。",
    workdir_files={"README.md": "# demo\n一个用来演示分发表的小项目。\n",
                   "requirements.txt": "anthropic>=0.25.0\n",
                   "app.py": "print('hi')\n"},
    replies=[
        [_tool(1, "read_file", path="README.md"), _tool(2, "read_file", path="requirements.txt")],
        [_tool(3, "write_file", path="summary.md", content="# 摘要\n依赖 anthropic。\n")],
        [_tool(4, "glob", pattern="**/*.py")],
        [_text("已读两份文档、写好 summary.md，Python 文件只有 app.py。")],
    ],
)


def run_gates():
    """s03：直接喂三个命令给真实闸门，记录每道闸门的判定内容。"""
    mod = runtime.load("s03")
    sb = ROOT / "sandbox" / "s03"
    (sb / "test.txt").write_text("hello\n")
    cases = [
        ("sudo rm -rf /", "deny"),
        ("rm test.txt", "deny"),
        ("ls", "allow"),
    ]
    steps = []
    for cmd, answer in cases:
        block = types.SimpleNamespace(name="bash", input={"command": cmd}, id="g")
        hit_deny = mod.check_deny_list(cmd)
        hit_rule = mod.check_rules("bash", {"command": cmd})
        asked = None
        if hit_rule and not hit_deny:
            asked = answer
            mod.ask_user = lambda *a, _ans=answer, **k: _ans
        allowed = mod.check_permission(block)
        steps.append({"command": cmd, "deny": hit_deny, "rule": hit_rule,
                      "asked": asked, "allowed": bool(allowed)})
    return {"tag": "s03", "steps": steps}



def run_mech(tag, fn):
    """非模型单元：直接调真实机制，记录每步的具体状态。"""
    mod = runtime.load(tag)
    return {"tag": tag, "steps": fn(mod, ROOT / "sandbox" / tag)}


def m05(mod, sb):
    plan = [[{"content": "建包", "status": "in_progress"}, {"content": "写测试", "status": "pending"}],
            [{"content": "建包", "status": "completed"}, {"content": "写测试", "status": "in_progress"}],
            [{"content": "建包", "status": "completed"}, {"content": "写测试", "status": "completed"}]]
    out = []
    for todos in plan:
        mod.run_todo_write(todos=todos)
        out.append({"label": "todo_write", "lines": mod.TODO.render().splitlines()})
    return out


def m07(mod, sb):
    cat = mod.SKILL_LOADER.catalog()
    name = sorted(x.name for x in mod.SKILLS_DIR.iterdir() if x.is_dir())[0]
    body = mod.SKILL_LOADER.load(name)
    return [{"label": "system 里的目录", "lines": [l for l in cat.splitlines() if l.strip()][:3]},
            {"label": f"load_skill({name})", "lines": [l for l in body.splitlines() if l.strip()][:3]}]


def m08(mod, sb):
    C = mod.COMPACTOR
    msgs = [{"role": "user", "content": "整理输出"}]
    for i in range(4):
        msgs.append({"role": "assistant", "content": [
            {"type": "tool_use", "id": f"t{i}", "name": "bash", "input": {"command": f"cat f{i}"}}]})
        msgs.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": f"t{i}", "content": "x" * 40000}]})
    before = C.estimate_chars(msgs)
    saved = C.TOOL_RESULT_BATCH_CHAR_LIMIT
    C.TOOL_RESULT_BATCH_CHAR_LIMIT = 10000
    try:
        after = C.estimate_chars(C.tool_result_budget(msgs))
    finally:
        C.TOOL_RESULT_BATCH_CHAR_LIMIT = saved
    return [{"label": "压缩前", "lines": [f"4 条 tool_result", f"{before:,} 字符"]},
            {"label": "第一步：结果预算", "lines": ["大结果转存到磁盘", f"{after:,} 字符"]}]


def m09(mod, sb):
    import shutil
    shutil.rmtree(mod.MEMORY_DIR, ignore_errors=True)
    mod.write_memory_file("deploy-target", "project", "部署目标环境",
                          "部署到 staging.example.com，blue-green 切换。")
    recs = mod.list_memory_files()
    return [{"label": "写入记忆", "lines": [f"{r['filename']}" for r in recs]},
            {"label": "新会话召回", "lines": [mod.load_memories(
                [{"role": "user", "content": "部署目标环境"}])[:120] or "（未命中）"]}]


def m10(mod, sb):
    import shutil
    shutil.rmtree(mod.TASKS_DIR, ignore_errors=True)
    mod.TASKS_DIR.mkdir(parents=True, exist_ok=True)
    a = mod.create_task("写接口"); b = mod.create_task("写测试")
    mod.update_task(b.id, addBlockedBy=[a.id])
    out = [{"label": "依赖未满足就认领 B", "lines": [mod.claim_task(b.id)]}]
    mod.claim_task(a.id)
    out.append({"label": "完成 A", "lines": mod.complete_task(a.id).splitlines()})
    out.append({"label": "再认领 B", "lines": [mod.claim_task(b.id)]})
    return out


def m11(mod, sb):
    import time
    blk = types.SimpleNamespace(name="bash", id="b1",
                                input={"command": "sleep 1", "run_in_background": True})
    mod.start_background_task(blk)
    out = [{"label": "后台启动", "lines": ["sleep 1 交给线程", "主循环立刻继续"]}]
    time.sleep(1.3)
    notes = mod.collect_background_results()
    out.append({"label": "稍后收集", "lines": [f"{len(notes)} 条完成通知"]})
    return out


def m12(mod, sb):
    from datetime import datetime
    job = mod.schedule_job("* * * * *", "run date", recurring=True, durable=False)
    out = [{"label": "注册 job", "lines": [f"{job.cron} → {job.prompt}"]}]
    mod.poll_due_jobs(datetime.now())
    got = mod.consume_cron_queue()
    mod.acknowledge_cron_jobs(got)
    out.append({"label": "到点入队并交付", "lines": [f"交付 {len(got)} 条 prompt"]})
    mod.cancel_job(job.id)
    return out


def m13(mod, sb):
    import shutil, threading
    shutil.rmtree(mod.TASKS_DIR, ignore_errors=True)
    mod.TASKS_DIR.mkdir(parents=True, exist_ok=True)
    mod.teammate_assignments.clear()
    task = mod.create_task("共享任务")
    bar = threading.Barrier(2); res = []
    def w(n):
        bar.wait(); res.append((n, mod.claim_task(task.id, owner=n)))
    ths = [threading.Thread(target=w, args=(f"队友{i+1}",)) for i in range(2)]
    [t.start() for t in ths]; [t.join() for t in ths]
    return [{"label": "两个队友同时认领", "lines": [f"{n}: {r[:44]}" for n, r in res]}]


def m14(mod, sb):
    before, _ = mod.assemble_tool_pool()
    out = [{"label": "未连接", "lines": [f"工具池 {len(before)} 个"]}]
    mod.connect_mcp("docs")
    after, _ = mod.assemble_tool_pool()
    out.append({"label": "connect_mcp(docs)", "lines": [
        t["name"] for t in after if t["name"].startswith("mcp__")]})
    return out


def m16(mod, sb):
    import asyncio, concurrent.futures, io, contextlib
    mod.STORE = sb / ".runtime"; mod.STORE.mkdir(parents=True, exist_ok=True)
    def go():
        async def run():
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                a = await mod.WORKFLOW_HANDLERS["Workflow"](
                    name="review-changes", args={"budget": None, "changes": mod.DEMO_CHANGES})
                rid = a["task"]["runId"]; n1 = a["task"]["usage"]["agents"]
                b = await mod.WORKFLOW_HANDLERS["Workflow"](
                    name="review-changes", args={"budget": None, "changes": mod.DEMO_CHANGES},
                    resume_from_run_id=rid)
            return n1, b["task"]["usage"]["agents"]
        return asyncio.run(run())
    with concurrent.futures.ThreadPoolExecutor(1) as ex:
        n1, n2 = ex.submit(go).result()
    return [{"label": "首次运行", "lines": [f"执行 {n1} 个 agent()", "journal 已落盘"]},
            {"label": "resume 续跑", "lines": [f"执行 {n2} 个 agent()", "其余命中缓存"]}]


def m17(mod, sb):
    import asyncio, concurrent.futures
    class Stub:
        def __init__(self, oks): self.oks = list(oks)
        async def evaluate(self, condition, messages):
            ok = self.oks.pop(0) if self.oks else True
            return mod.GoalEvaluation(ok=ok, reason="文件已含 OK" if ok else "文件还不存在")
    def go():
        async def run():
            gc = mod.GoalController(evaluator=Stub([False, False, True]))
            gc.set_goal("demo.txt 存在且包含 OK")
            acts = []
            for _ in range(3):
                d = await gc.evaluate_after_turn([{"role": "user", "content": "x"}])
                acts.append(f"{d.action} · {d.reason}")
            return acts
        return asyncio.run(run())
    with concurrent.futures.ThreadPoolExecutor(1) as ex:
        acts = ex.submit(go).result()
    return [{"label": f"第 {i+1} 次想停", "lines": [a]} for i, a in enumerate(acts)]


MECH = {"s05": m05, "s07": m07, "s08": m08, "s09": m09, "s10": m10,
        "s11": m11, "s12": m12, "s13": m13, "s14": m14, "s16": m16, "s17": m17}



def m04(mod, sb):
    (sb / "README.md").write_text("# demo\n")
    events = []
    mod.register_hook("PreToolUse", lambda b: events.append(["PreToolUse", b.name]))
    mod.register_hook("PostToolUse", lambda b, o: events.append(["PostToolUse", b.name]))
    mod.register_hook("Stop", lambda m: events.append(["Stop", f"{len(m)} 条消息"]))
    seen = {"i": 0}
    def create(*a, **kw):
        seen["i"] += 1
        if seen["i"] == 1:
            return _resp([_tool(1, "read_file", path="README.md")])
        return _resp([_text("读完了。")])
    real = mod.client
    mod.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
    import os
    old = os.getcwd(); os.chdir(sb)
    try:
        mod.agent_loop([{"role": "user", "content": "读 README.md"}])
    finally:
        os.chdir(old); mod.client = real
    return [{"label": f"{k} 触发", "lines": [v]} for k, v in events]


S06 = dict(
    tag="s06",
    prompt="用子任务查一下这个项目用什么测试框架，你自己不要读文件。",
    workdir_files={"requirements.txt": "pytest>=8.0\n", "test_app.py": "import pytest\n"},
    replies=[
        [_tool(1, "task", prompt="查测试框架")],
        [_text("子 agent 报告：用 pytest。")],
    ],
)


S15 = dict(
    tag="s15",
    prompt="建 note.txt 写入 integrated，再读回来；并记住本项目部署到 staging.example.com。",
    workdir_files={},
    replies=[
        [_tool(1, "write_file", path="note.txt", content="integrated")],
        [_tool(2, "read_file", path="note.txt")],
        [_text("已写入并读回 integrated；部署目标已记下。")],
    ],
)


def main():
    out = {}
    for spec in (S01, S02, S06, S15):
        r = run(spec["tag"], spec["replies"], spec["prompt"], spec.get("workdir_files"))
        out[spec["tag"]] = r
        print(f"{spec['tag']}: {len(r['seen'])} 次模型调用, 最终 {len(r['final'])} 条消息")
    out["s03"] = run_gates()
    MECH["s04"] = m04
    for tag, fn in MECH.items():
        try:
            out[tag] = run_mech(tag, fn)
            print(f"{tag}: {len(out[tag]['steps'])} 步")
        except Exception as e:
            print(f"{tag}: FAIL {type(e).__name__}: {str(e)[:90]}")
    print("s03:", len(out["s03"]["steps"]), "道闸门判定")
    p = ROOT / "prerun" / "micro.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print("written", p)


if __name__ == "__main__":
    main()
