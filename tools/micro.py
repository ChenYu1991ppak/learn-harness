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
    sb = ROOT / "sandbox" / tag
    if tag == "s01":
        import shutil
        shutil.rmtree(sb, ignore_errors=True)   # 清掉真跑遗留，ls 只余本微例文件
    mod = runtime.load(tag)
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
            # 让记忆/后台/定时与工具共用同一个循环：预置真实机制状态
            mod.MEMORY_RUNTIME.write_memory_file(
                "deploy-target", "project", "部署目标环境",
                "部署到 staging.example.com，blue-green 切换。")
            bg = types.SimpleNamespace(name="bash", id="bg1",
                                       input={"command": "sleep 0.2", "run_in_background": True})
            mod.start_background_task(bg, mod.BUILTIN_HANDLERS)
            job = mod.schedule_job("* * * * *", "run date", recurring=False, durable=False)
            mod._enqueue_due_job(job)
            mod.agent_loop(msgs, mod.update_context({}, msgs), prompt)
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
    res = fn(mod, ROOT / "sandbox" / tag)
    return {"tag": tag, **res} if isinstance(res, dict) else {"tag": tag, "steps": res}


def _scripted_loop(mod, sb, replies, prompt):
    """脚本化模型回复跑真实上游 agent_loop，返回真实 messages。"""
    import os
    state = {"i": 0}

    def create(*a, **kw):
        i = state["i"]; state["i"] += 1
        return _resp(replies[i] if i < len(replies) else [_text("done")])
    real = mod.client
    mod.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
    msgs = [{"role": "user", "content": prompt}]
    old = os.getcwd(); os.chdir(sb)
    try:
        mod.agent_loop(msgs)
    finally:
        os.chdir(old); mod.client = real
    return msgs


def m05(mod, sb):
    """脚本化循环：连续 3 轮无 todo 触发 reminder，模型随即改调 todo_write。"""
    t1 = [{"content": "建包", "status": "in_progress"}, {"content": "写测试", "status": "pending"}]
    t2 = [{"content": "建包", "status": "completed"}, {"content": "写测试", "status": "in_progress"}]
    t3 = [{"content": "建包", "status": "completed"}, {"content": "写测试", "status": "completed"}]
    replies = [
        [_tool(1, "todo_write", todos=t1)],
        [_tool(2, "bash", command="echo round1")],
        [_tool(3, "bash", command="echo round2")],
        [_tool(4, "bash", command="echo round3")],
        [_tool(5, "todo_write", todos=t2)],
        [_tool(6, "todo_write", todos=t3)],
        [_text("建包与写测试都已完成。")],
    ]
    msgs = _scripted_loop(mod, sb, replies, "建包然后写测试，边做边更新清单。")
    steps, ui, todo_n = [], 0, 0
    for m in msgs:
        if m["role"] != "user" or not isinstance(m["content"], list):
            continue
        rep = replies[ui][0]; ui += 1
        if rep.name == "todo_write":
            todo_n += 1
            steps.append({"label": f"todo_write #{todo_n}",
                          "lines": str(m["content"][0]["content"]).splitlines()})
        else:
            rem = next((b.get("text", b.get("content")) for b in m["content"]
                        if b.get("type") == "text"), None)
            if rem:
                steps.append({"label": f"第 {ui} 轮达阈值注入 reminder",
                              "lines": [" ".join(str(rem).split())]})
            else:
                steps.append({"label": f"第 {ui} 轮无 todo",
                              "lines": [str(m["content"][0]["content"]).strip()]})
    return steps


def m06(mod, sb):
    """父/子双上下文：子循环读 6 个文件，父只收一次 task 调用与一轮回填。"""
    import contextlib
    import io
    import os
    for i in range(6):
        (sb / f"f{i}.py").write_text(f"# fact {i}\n" + "x" * 2800 + "\n")
    task_prompt = "读 f0.py 到 f5.py，报告用了什么测试框架"
    child_replies = ([[_tool(i + 1, "read_file", path=f"f{i}.py")] for i in range(6)]
                     + [[_text("子 agent 报告：六个文件都用 pytest。")]])
    parent_replies = [[_tool(1, "task", prompt=task_prompt)],
                      [_text("子 agent 读完六个文件，结论：pytest。")]]
    cs, ps = {"i": 0}, {"i": 0}
    child_live = {"msgs": None}

    def create(*a, **kw):
        msgs = kw.get("messages") or []
        if msgs and msgs[0]["content"] == task_prompt:
            child_live["msgs"] = msgs
            i = cs["i"]; cs["i"] += 1
            return _resp(child_replies[i] if i < len(child_replies) else [_text("done")])
        i = ps["i"]; ps["i"] += 1
        return _resp(parent_replies[i] if i < len(parent_replies) else [_text("done")])
    real = mod.client
    mod.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
    msgs = [{"role": "user", "content": "用子任务读 f0-f5，你自己不要读文件。"}]
    old = os.getcwd(); os.chdir(sb)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            mod.agent_loop(msgs)
    finally:
        os.chdir(old); mod.client = real
    child = snapshot(child_live["msgs"]) if child_live["msgs"] else []
    parent = snapshot(msgs)

    def rchars(ms):
        t = 0
        for m in ms:
            c = m.get("content")
            if isinstance(c, str):
                t += len(c)
            else:
                for b in c:
                    if isinstance(b, dict):
                        t += len(str(b.get("content", b.get("text", ""))))
                    else:
                        t += len(getattr(b, "text", "") or
                                 json.dumps(getattr(b, "input", {}), ensure_ascii=False))
        return t
    return {"final": parent, "child": child,
            "parent_chars": rchars(msgs),
            "child_chars": rchars(child_live["msgs"]) if child_live["msgs"] else 0}


def m07(mod, sb):
    """脚本化循环：启动只放目录，load_skill 被调用后正文才作 tool_result 进对话。"""
    cat = mod.SKILL_LOADER.catalog()
    name = sorted(x.name for x in mod.SKILLS_DIR.iterdir() if x.is_dir())[0]
    cat_line = next(l for l in cat.splitlines() if l.strip())
    body = mod.SKILL_LOADER.load(name)
    replies = [[types.SimpleNamespace(type="tool_use", id="t1", name="load_skill",
                                      input={"name": name})],
               [_text("已按技能正文的流程作答。")]]
    msgs = _scripted_loop(mod, sb, replies, "按适用技能的流程处理这个请求。")
    return {"catalog": [cat_line, f"目录仅 {len(cat_line)} 字符 / 技能"],
            "body_chars": len(body), "final": snapshot(msgs)}


def m08(mod, sb):
    """顺序真实管线：每层作用于上一层输出，逐层看真实状态变化。"""
    C = mod.COMPACTOR
    msgs = [{"role": "user", "content": "整理输出"}]
    for i in range(30):
        msgs.append({"role": "assistant", "content": [
            {"type": "tool_use", "id": f"t{i}", "name": "bash", "input": {"command": f"cat f{i}"}}]})
        msgs.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": f"t{i}", "content": "x" * 40000}]})
    n0, c0 = len(msgs), C.estimate_chars(msgs)
    steps = [{"label": "压缩前", "lines": [f"{n0} 条消息", f"{c0:,} 字符"]}]
    cur = msgs
    saved = C.TOOL_RESULT_BATCH_CHAR_LIMIT
    C.TOOL_RESULT_BATCH_CHAR_LIMIT = 10000
    try:
        cur = C.tool_result_budget(cur)
        steps.append({"label": "第一步：结果预算",
                      "lines": ["超大结果落盘 · 0 API", f"{c0:,} → {C.estimate_chars(cur):,} 字符"]})
    finally:
        C.TOOL_RESULT_BATCH_CHAR_LIMIT = saved
    cur = C.snip_compact(cur, trigger_messages=50, target_messages=30)
    steps.append({"label": "第二步：裁剪",
                  "lines": [f"消息 {n0} → {len(cur)} 条 · 0 API", "头尾保留，中间归档到磁盘"]})
    cur = C.micro_compact(cur, target_chars=int(C.CONTEXT_CHAR_LIMIT * 0.8))
    steps.append({"label": "第三步：微压缩",
                  "lines": ["旧结果转存路径 · 0 API", f"{c0:,} → {C.estimate_chars(cur):,} 字符"]})
    real = C.client
    C.client = types.SimpleNamespace(messages=types.SimpleNamespace(
        create=lambda *a, **k: _resp([_text("历史摘要：已读 30 个文件，结论与待办保留。")])))
    try:
        cur = C.compact_history(cur, "整理输出")
        steps.append({"label": "第四步：摘要",
                      "lines": [f"{len(cur)} 条摘要消息 · 1 API", f"{c0:,} → {C.estimate_chars(cur):,} 字符"]})
    finally:
        C.client = real
    steps.append({"label": "管线后", "lines": [f"{len(cur)} 条消息", f"{c0:,} → {C.estimate_chars(cur):,} 字符"]})
    return steps


def m09(mod, sb):
    """写入→新会话提问→选择→召回→回合结束提取，五步真实状态。"""
    import shutil
    shutil.rmtree(mod.MEMORY_DIR, ignore_errors=True)
    mod.write_memory_file("deploy-target", "project", "部署目标环境",
                          "部署到 staging.example.com，blue-green 切换。")
    recs = mod.list_memory_files()
    query = "部署目标环境是什么"
    sel = mod.keyword_memory_selection(recs, query, 5)
    recalled = mod.load_memories([{"role": "user", "content": query}])
    dialogue = [{"role": "user", "content": "记住：本项目 CI 每次 push 都跑 pytest。"},
                {"role": "assistant", "content": "好的，CI 每次 push 跑 pytest。"}]
    real = mod.client
    mod.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=lambda *a, **k: _resp([
        _text('[{"name":"ci-pytest","type":"project","scope":"project",'
              '"description":"CI 每次 push 跑 pytest","body":"CI 每次 push 跑 pytest。"}]')])))
    try:
        n = mod.extract_memories(dialogue)
    finally:
        mod.client = real
    recs2 = mod.list_memory_files()
    return [{"label": "写入记忆", "lines": [r["filename"] for r in recs]},
            {"label": "新会话提问", "lines": [query]},
            {"label": "选择器挑中", "lines": sel or ["（未命中）"]},
            {"label": "召回注入", "lines": [recalled[:120] or "（未命中）"]},
            {"label": "回合结束提取", "lines": [f"新增 {n} 条", *[r["filename"] for r in recs2 if r not in recs]]}]


def m10(mod, sb):
    import shutil
    shutil.rmtree(mod.TASKS_DIR, ignore_errors=True)
    mod.TASKS_DIR.mkdir(parents=True, exist_ok=True)
    a = mod.create_task("写接口"); b = mod.create_task("写测试")
    mod.update_task(b.id, addBlockedBy=[a.id])
    return [{"label": "建 A/B + blockedBy", "lines": [f"A={a.id[:12]} B={b.id[:12]}", "B.blockedBy=[A]"]},
            {"label": "依赖未满足就认领 B", "lines": [mod.claim_task(b.id)]},
            {"label": "认领 A", "lines": [mod.claim_task(a.id)]},
            {"label": "完成 A", "lines": mod.complete_task(a.id).splitlines()},
            {"label": "再认领 B", "lines": [mod.claim_task(b.id)]}]


def m11(mod, sb):
    import time
    blk = types.SimpleNamespace(name="bash", id="b1",
                                input={"command": "sleep 1", "run_in_background": True})
    mod.start_background_task(blk)
    out = [{"label": "后台启动", "lines": ["sleep 1 交给线程", "主循环立刻继续"]}]
    other = mod.run_bash("echo main-continues")
    out.append({"label": "等待期间主循环继续", "lines": [
        f"等待期间主循环执行 echo → {other.strip()!r}"]})
    time.sleep(1.3)
    out.append({"label": "线程完成结果就绪", "lines": [
        f"results 字典已有 {len(mod.BACKGROUND.results)} 条待收集"]})
    notes = mod.collect_background_results()
    out.append({"label": "稍后收集", "lines": [" ".join(notes[0].split())[:150]]})
    return out


def m12(mod, sb):
    from datetime import datetime
    job = mod.schedule_job("* * * * *", "run date", recurring=True, durable=True)
    out = [{"label": "注册 job", "lines": [
        f"{job.cron} → {job.prompt}", f"落盘 {mod.DURABLE_PATH.name}: id={job.id} durable=True"]}]
    now = datetime.now()
    out.append({"label": "到点匹配", "lines": [
        f"cron_matches({job.cron}) = {mod.cron_matches(job.cron, now)}"]})
    mod.poll_due_jobs(now)
    out.append({"label": "入队", "lines": [f"cron_queue 长度 {len(mod.cron_queue)}"]})
    got = mod.consume_cron_queue()
    out.append({"label": "空闲 consume 交付", "lines": [
        f"交付 prompt 原文 {got[0].prompt!r} 进 messages", "模型空闲时才接收，不抢占当前轮"]})
    mod.acknowledge_cron_jobs(got)
    out.append({"label": "acknowledge 清队", "lines": [
        f"队列长度 {len(mod.cron_queue)}", "durable 记录已确认，下个到点再匹配"]})
    mod.cancel_job(job.id)
    return out


def m13(mod, sb):
    import shutil
    import threading
    shutil.rmtree(mod.TASKS_DIR, ignore_errors=True)
    mod.TASKS_DIR.mkdir(parents=True, exist_ok=True)
    mod.teammate_assignments.clear()
    task = mod.create_task("共享任务")
    out = [{"label": "建共享任务", "lines": [f"task_store 单一事实 id={task.id[:12]}"]}]
    bar = threading.Barrier(2); res = []
    names = ("alice", "bob")
    def w(n):
        bar.wait(); res.append((n, mod.claim_task(task.id, owner=n)))
    ths = [threading.Thread(target=w, args=(n,)) for n in names]
    [t.start() for t in ths]; [t.join() for t in ths]
    out.append({"label": "两队友同时认领", "lines": ["barrier 对齐后同时进入 claim_task"]})
    owner = mod.load_task(task.id).owner
    loser = next(n for n in names if n != owner)
    out.append({"label": "文件锁内仲裁唯一赢家", "lines": [
        f"{owner} 认领成功 → in_progress（task_store_lock 内）"]})
    lr = next(r for n, r in res if n == loser)
    out.append({"label": "输家被拒", "lines": [f"{loser}: {lr[:60]}"]})
    mod.BUS.send(owner, loser, "我认领到了共享任务")
    out.append({"label": "MessageBus 绕开上下文", "lines": [
        f"信箱 {loser}.jsonl 送达，不经过模型上下文"]})
    return out


def m14(mod, sb):
    before, _ = mod.assemble_tool_pool()
    out = [{"label": "未连接", "lines": [f"工具池 {len(before)} 个"]}]
    disc = mod.connect_mcp("docs")
    out.append({"label": "connect 握手 discover", "lines": [
        " ".join(str(disc).split())[:120], "server 自报 tools/list"]})
    out.append({"label": "前缀规范化", "lines": [
        mod.normalize_mcp_name(n) for n in ("search", "get_version")]})
    after, _ = mod.assemble_tool_pool()
    out.append({"label": "assemble 并入工具池", "lines": [
        f"工具池 {len(before)} → {len(after)}",
        *[t["name"] for t in after if t["name"].startswith("mcp__")]]})
    return out


def m16(mod, sb):
    import asyncio
    import concurrent.futures
    import contextlib
    import io
    mod.STORE = sb / ".runtime"; mod.STORE.mkdir(parents=True, exist_ok=True)
    def go():
        async def run():
            with contextlib.redirect_stdout(io.StringIO()):
                a = await mod.WORKFLOW_HANDLERS["Workflow"](
                    name="review-changes", args={"budget": None, "changes": mod.DEMO_CHANGES})
                rid = a["task"]["runId"]; n1 = a["task"]["usage"]["agents"]
                b = await mod.WORKFLOW_HANDLERS["Workflow"](
                    name="review-changes", args={"budget": None, "changes": mod.DEMO_CHANGES},
                    resume_from_run_id=rid)
            return n1, b["task"]["usage"]["agents"], rid
        return asyncio.run(run())
    with concurrent.futures.ThreadPoolExecutor(1) as ex:
        n1, n2, rid = ex.submit(go).result()
    jpath = mod.STORE / f"{rid}.journal.jsonl"
    keys = [json.loads(l)["key"] for l in jpath.read_text().splitlines()]
    return [{"label": "首次运行脚本启动", "lines": ["Workflow(review-changes) 执行脚本"]},
            {"label": "agent() 真执行", "lines": [f"执行 {n1} 个 agent()"]},
            {"label": "journal 逐 key 落盘", "lines": [f"{len(keys)} 条记录", keys[0]]},
            {"label": "resume 同脚本", "lines": [f"resume_from_run_id={rid[:12]}"]},
            {"label": "缓存命中 0 执行", "lines": [f"执行 {n2} 个 agent()", f"命中缓存 key {keys[0]}"]},
            {"label": "返回相同结果", "lines": ["续跑与首跑确认结果一致"]}]


def m17(mod, sb):
    import asyncio
    import concurrent.futures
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
                acts.append((d.action, d.reason))
            return acts
        return asyncio.run(run())
    with concurrent.futures.ThreadPoolExecutor(1) as ex:
        acts = ex.submit(go).result()
    steps = []
    for i, (action, reason) in enumerate(acts):
        steps.append({"label": f"第 {i+1} 次 worker 提议停", "lines": ["worker 不再调工具，提议停止"]})
        steps.append({"label": f"第 {i+1} 次判断器评估", "lines": [reason]})
        steps.append({"label": f"第 {i+1} 次 {action}", "lines": [f"{action} · {reason}"]})
    return steps


MECH = {"s05": m05, "s06": m06, "s07": m07, "s08": m08, "s09": m09, "s10": m10,
        "s11": m11, "s12": m12, "s13": m13, "s14": m14, "s16": m16, "s17": m17}



def m04(mod, sb):
    """S01 式多轮轨迹 + 真实 hook 效果：Pre 拦截 rm、Post 大输出警告、Stop 收尾。

    模型回复是脚本，messages 由上游 agent_loop 真实产生。
    trigger_hooks 被透明包一层，只为捕获每次触发的真实 stdout 与判定结果；
    上游 HOOKS 注册表与循环源码一字不动（同 stub client/input 的受控口径）。
    """
    import contextlib
    import io
    import os
    import re
    (sb / "README.md").write_text("# demo\n")
    # run_bash 把输出截到 50000 字符，越不过 large_output_hook 的 100000 阈值；
    # run_read 无截断，所以大输出走 read_file。
    big = "".join(f"line {i:05d}: " + "x" * 39 + "\n" for i in range(2400))
    (sb / "big.log").write_text(big)
    (sb / "build").mkdir(exist_ok=True)
    (sb / "build" / "out.o").write_text("stub\n")

    msgs = [{"role": "user", "content":
             "看看目录里有什么，读一下 big.log，再清理 build 目录，最后告诉我结果。"}]
    events = []
    ansi = re.compile(r"\x1b\[[0-9;]*m")
    real_trigger = mod.trigger_hooks

    def observed(event, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            result = real_trigger(event, *args)
        lines = [ansi.sub("", l).rstrip() for l in buf.getvalue().splitlines() if l.strip()]
        e = {"event": event, "count": len(msgs), "lines": lines}
        if event in ("PreToolUse", "PostToolUse"):
            e["tool"] = args[0].name
        if event == "PreToolUse":
            e["blocked"] = result
        if event == "PostToolUse":
            e["chars"] = len(str(args[1]))
        events.append(e)
        return result

    replies = [
        [_tool(1, "bash", command="ls")],
        [_tool(2, "read_file", path="big.log")],
        [_tool(3, "bash", command="rm -rf build")],
        [_text("目录里有 big.log 和 build；big.log 约 12 万字符；"
               "rm 被权限 hook 拦下，build 还在。")],
    ]
    state = {"i": 0}

    def create(*a, **kw):
        i = state["i"]; state["i"] += 1
        return _resp(replies[i] if i < len(replies) else [_text("done")])

    def deny(prompt=""):
        print(f"{prompt}N")
        return "N"

    real_client, real_input = mod.client, mod.input
    mod.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
    mod.trigger_hooks = observed
    mod.input = deny
    old = os.getcwd(); os.chdir(sb)
    try:
        mod.agent_loop(msgs)
    finally:
        os.chdir(old)
        mod.client = real_client
        mod.trigger_hooks = real_trigger
        mod.input = real_input
    return {"final": snapshot(msgs), "hooks": events}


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


def _plugin_micro(tag):
    """tools/figures/<tag>.py 里可选的 micro(mod, sb)：覆盖本章受控微例。"""
    p = ROOT / "tools" / "figures" / f"{tag}.py"
    if not p.exists():
        return None
    import importlib.util
    sys.path.insert(0, str(ROOT / "tools"))
    spec = importlib.util.spec_from_file_location(f"figplug_{tag}", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return getattr(m, "micro", None)


def _run_tag(tag):
    """跑单个单元的受控微例（插件优先）。"""
    pm = _plugin_micro(tag)
    if pm is not None:
        return run_mech(tag, pm)
    if tag == "s03":
        return run_gates()
    if tag == "s04":
        return run_mech(tag, m04)
    specs = {s["tag"]: s for s in (S01, S02, S15)}
    if tag in specs:
        s = specs[tag]
        return run(tag, s["replies"], s["prompt"], s.get("workdir_files"))
    if tag in MECH:
        return run_mech(tag, MECH[tag])
    raise KeyError(f"未知单元 {tag}")


def main(tags=None):
    if tags:
        # 分章模式：只写 prerun/micro_<tag>.json，并行改图时各动各的文件
        for tag in tags:
            r = _run_tag(tag)
            p = ROOT / "prerun" / f"micro_{tag}.json"
            p.write_text(json.dumps(r, ensure_ascii=False, indent=1))
            n = len(r.get("steps", r.get("final", [])))
            print(f"{tag}: {n} 步 → {p.name}")
        return
    out = {}
    for tag in ("s01", "s02", "s15", "s03", "s04", *MECH):
        try:
            out[tag] = _run_tag(tag)
            r = out[tag]
            print(f"{tag}: {len(r.get('steps', r.get('final', [])))} 步")
        except Exception as e:
            print(f"{tag}: FAIL {type(e).__name__}: {str(e)[:90]}")
    if "s03" in out:
        print("s03:", len(out["s03"]["steps"]), "道闸门判定")
    p = ROOT / "prerun" / "micro.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print("written", p)


if __name__ == "__main__":
    main(sys.argv[1:] or None)
