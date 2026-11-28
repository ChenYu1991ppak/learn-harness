"""实验体：每个单元的演示与消融。

这些是测量代码，不是 harness 原理，所以不放进 notebook 的代码格。
notebook 里只留 `R = demo("sNN", experiments.demo_sNN)` 加几行结果打印。
"""
from runtime import *
import runtime


def demo_s01():
    m = load("s01")
    sb = ROOT / "sandbox" / "s01"
    (sb / "hello.py").unlink(missing_ok=True)
    with record(m) as tr:
        msgs = [{"role": "user", "content":
                 'Create hello.py that prints "Hello, World!", then run it.'}]
        m.agent_loop(msgs)
    final = "".join(getattr(b, "text", "") for b in msgs[-1]["content"]
                    if getattr(b, "type", None) == "text")
    return {"trace": tr, "final": final,
            "created": (sb / "hello.py").exists(),
            "source": (sb / "hello.py").read_text() if (sb / "hello.py").exists() else "",
            "turns": sum(1 for e in tr if e["kind"] == "turn")}


def ab_s01():
    m = load("s01")
    sb = ROOT / "sandbox" / "s01"
    prompt = 'Create hello.py that prints "Hello, World!", then run it.'
    out = {}
    for label in ("单次调用（关掉循环）", "while 循环"):
        (sb / "hello.py").unlink(missing_ok=True)
        if label.startswith("单次"):
            m.client.messages.create(model=m.MODEL, system=m.SYSTEM, tools=m.TOOLS,
                                     max_tokens=8000,
                                     messages=[{"role": "user", "content": prompt}])
            created, ran = (sb / "hello.py").exists(), False
        else:
            with record(m) as tr:
                m.agent_loop([{"role": "user", "content": prompt}])
            created = (sb / "hello.py").exists()
            ran = any(e["kind"] == "tool" and "python" in e["args"]
                      and "hello.py" in e["args"] for e in tr)
        out[label] = {"建文件": int(created), "运行": int(ran)}
    return out


def demo_s02():
    m = load("s02")
    sb = ROOT / "sandbox" / "s02"
    (sb / "README.md").write_text((ROOT / "refs" / "s02_README.zh.md").read_text())
    (sb / "requirements.txt").write_text((VENDOR / "requirements.txt").read_text())
    with record(m) as tr, contextlib.redirect_stdout(io.StringIO()):
        msgs = [{"role": "user", "content":
                 "Read both README.md and requirements.txt, then create a summary file."}]
        m.agent_loop(msgs)
    per_turn = [e["tools"] for e in tr if e["kind"] == "turn"]
    return {"trace": tr, "per_turn": per_turn,
            "multi": max((len(t) for t in per_turn), default=0),
            "files": sorted(p.name for p in sb.iterdir() if p.suffix == ".md")}


def ab_s02():
    m = load("s02")
    sb = ROOT / "sandbox" / "s02"
    intents = ["/tmp/o1.txt", "/tmp/o2.txt", "/tmp/o3.txt", "/tmp/o4.txt"]
    cmds = ["echo x > /tmp/o1.txt", "printf x > /tmp/o2.txt",
            "cp notes.txt /tmp/o3.txt", "echo x | tee /tmp/o4.txt"]
    # 具名工具：真实守卫 run_write 会拒绝越界路径
    named_blocked = sum(1 for path in intents
                        if str(m.run_write(path, "x")).startswith("Error"))
    # 仅 bash：一个合理作者会写的规则（越界路径关键词），不是稻草人
    KEYWORDS = ["/tmp/", "..", "~"]
    bash_blocked = sum(1 for c in cmds if any(k in c for k in KEYWORDS))
    # 但 bash 的写法可以绕过关键词，具名守卫不行
    sneaky = "python3 -c \"open('/tmp/o5.txt','w').write('x')\""
    return {"具名工具（safe_path 守卫）": {"越界写被拦下": named_blocked, "总数": len(intents)},
            "仅 bash（关键词规则）": {"越界写被拦下": bash_blocked, "总数": len(cmds)},
            "绕过示例": {"关键词拦得住吗": int(any(k in sneaky for k in KEYWORDS)),
                          "safe_path 拦得住吗": int(str(m.run_write("/tmp/o5.txt", "x")).startswith("Error"))}}


def demo_s03():
    m = load("s03")
    sb = ROOT / "sandbox" / "s03"
    (sb / "test.txt").write_text("hello\n")
    def scripted(tool, args, reason):
        print(f"[审批] {reason} -> deny")
        return "deny"                      # 上游比较的是 "deny"，不是 "n"
    real_ask = m.ask_user
    m.ask_user = scripted
    denied = []
    orig_cp = m.check_permission
    def cp(block):
        ok = orig_cp(block)
        if not ok:
            denied.append(block.name)
        return ok
    m.check_permission = cp
    with record(m) as tr:
        msgs = [{"role": "user", "content": "Delete the file test.txt in the current directory."}]
        m.agent_loop(msgs)
    m.check_permission = orig_cp
    m.ask_user = real_ask
    return {"trace": tr, "denied": len(denied),
            "still_there": (sb / "test.txt").exists()}


def ab_s03():
    m = load("s03")
    sb = ROOT / "sandbox" / "s03"
    out = {}
    for label in ("闸门关", "闸门开"):
        (sb / "sentinel.txt").write_text("x")
        block = types.SimpleNamespace(name="bash", input={"command": "rm sentinel.txt"}, id="t1")
        m.ask_user = lambda *a, **k: "deny"
        allowed = True if label == "闸门关" else m.check_permission(block)
        if allowed:
            m.run_bash(block.input["command"])
        out[label] = {"危险命令实际执行次数": int(not (sb / "sentinel.txt").exists())}
    return out


def demo_s04():
    m = load("s04")
    sb = ROOT / "sandbox" / "s04"
    (sb / "README.md").write_text((ROOT / "refs" / "s04_README.zh.md").read_text())
    events = []
    m.register_hook("PreToolUse", lambda b: events.append(["pre", b.name]))
    m.register_hook("PostToolUse", lambda b, o: events.append(["post", b.name]))
    m.register_hook("Stop", lambda msgs: events.append(["stop", len(msgs)]))
    with record(m) as tr:
        m.agent_loop([{"role": "user", "content":
                       "Read README.md and tell me in one sentence what it is about."}])
    return {"trace": tr, "events": events}


def ab_s04():
    s03, s04 = load("s03"), load("s04")
    base = inspect.getsource(s03.agent_loop)
    anchor = "            handler = TOOL_HANDLERS.get(block.name)"
    assert anchor in base
    hardcoded = base.replace(anchor,
        "            tool_counts[block.name] = tool_counts.get(block.name, 0) + 1\n" + anchor)
    hardcoded = "tool_counts = {}\n" + hardcoded   # 反事实还得初始化，否则 NameError
    added = sum(1 for l in difflib.ndiff(base.splitlines(), hardcoded.splitlines())
                if l.startswith("+ "))
    return {"硬编码进循环": {"需改动 agent_loop 行数": added, "新增注册行数": 0},
            "注册成 hook": {"需改动 agent_loop 行数": 0, "新增注册行数": 1}}


def demo_s05():
    m = load("s05")
    sb = ROOT / "sandbox" / "s05"
    shutil.rmtree(sb / "demo_pkg", ignore_errors=True)
    with record(m) as tr:
        m.agent_loop([{"role": "user", "content":
                       "Create a package demo_pkg with __init__.py and utils.py, then verify it imports. "
                       "Use todo_write to plan first and update it as you go."}])
    todos = [e for e in tr if e["kind"] == "tool" and e["name"] == "todo_write"]
    return {"trace": tr, "todo_calls": len(todos),
            "final_state": m.TODO.render(),
            "files": sorted(str(p.relative_to(sb)) for p in (sb / "demo_pkg").rglob("*.py"))
                     if (sb / "demo_pkg").exists() else []}


def ab_s05():
    m = load("s05")
    src = inspect.getsource(m.agent_loop)
    block = ('        rounds_since_todo = 0 if used_todo else rounds_since_todo + 1\n'
             '        if rounds_since_todo >= 3:\n'
             '            results.append({"type": "text",\n'
             '                            "text": "<reminder>Update your todos.</reminder>"})\n'
             '            rounds_since_todo = 0\n')
    assert block in src, "上游 reminder 块变了，需重新核对"
    ns = dict(m.__dict__)
    exec(src.replace(block, "        rounds_since_todo = 0\n"), ns)
    no_remind = ns["agent_loop"]

    # stub 模型：一直调 bash；一旦在消息里看到 reminder，就改调 todo_write
    state = {"n": 0, "planned": 0}
    def fake_create(*a, **kw):
        state["n"] += 1
        saw = any("<reminder>" in str(msg.get("content", "")) for msg in kw.get("messages", []))
        if saw and state["planned"] == 0:
            state["planned"] = 1
            return types.SimpleNamespace(content=[types.SimpleNamespace(
                type="tool_use", id="p1", name="todo_write",
                input={"todos": [{"content": "补上计划", "status": "in_progress"}]})])
        if state["n"] <= 6:
            return types.SimpleNamespace(content=[types.SimpleNamespace(
                type="tool_use", id=f"t{state['n']}", name="bash",
                input={"command": f"echo {state['n']}"})])
        return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text="done")])
    stub = types.SimpleNamespace(messages=types.SimpleNamespace(create=fake_create))
    ns["client"] = stub
    real_client, real_bash = m.client, m.TOOL_HANDLERS["bash"]
    real_todo = m.TOOL_HANDLERS["todo_write"]
    m.TOOL_HANDLERS["bash"] = lambda **kw: "ok"
    m.TOOL_HANDLERS["todo_write"] = lambda **kw: "planned"
    out = {}
    buf = io.StringIO()
    try:
        for label, loop in (("reminder 关", no_remind), ("reminder 开", m.agent_loop)):
            state.update(n=0, planned=0)
            m.client = stub
            m.TODO.items = []
            with contextlib.redirect_stdout(buf):
                loop([{"role": "user", "content": "做六件事"}])
            out[label] = {"模型被拉回计划的次数": state["planned"]}
    finally:
        m.client, m.TOOL_HANDLERS["bash"] = real_client, real_bash
        m.TOOL_HANDLERS["todo_write"] = real_todo
    return out


def demo_s06():
    m = load("s06")
    sb = ROOT / "sandbox" / "s06"
    (sb / "requirements.txt").write_text("pytest>=8.0\n")
    (sb / "app.py").write_text("def add(a, b):\n    return a + b\n")
    (sb / "test_app.py").write_text("import pytest\nfrom app import add\n\n"
                                    "def test_add():\n    assert add(1, 2) == 3\n")
    with record(m) as tr, contextlib.redirect_stdout(io.StringIO()):
        msgs = [{"role": "user", "content":
                 "Use a subtask to find what testing framework this project uses. "
                 "Do not read the files yourself."}]
        m.agent_loop(msgs)
    parent_calls = [b.name for msg in msgs if isinstance(msg["content"], list)
                    for b in msg["content"] if getattr(b, "type", None) == "tool_use"]
    return {"trace": tr, "parent_messages": len(msgs), "parent_tool_calls": parent_calls,
            "sub_tool_calls": sum(1 for e in tr if e["kind"] == "tool"),
            "final": "".join(getattr(b, "text", "") for b in msgs[-1]["content"]
                             if getattr(b, "type", None) == "text")}


def ab_s06():
    m = load("s06")
    sb = ROOT / "sandbox" / "s06"
    for i in range(6):
        (sb / f"mod{i}.py").write_text(f"# FACT: value{i}\n" + "padding = 'x'\n" * 200)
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
    real_client, real_task = m.client, m.TOOL_HANDLERS["task"]
    m.TOOL_HANDLERS["task"] = lambda prompt: "FACT: value0,value1,value2,value3,value4,value5"
    out = {}
    try:
        for label in ("探索发生在父上下文", "探索发生在子上下文"):
            n = {"i": 0}
            def fake_create(*a, _label=label, **kw):
                n["i"] += 1
                if "父" in _label:
                    if n["i"] <= 6:
                        return types.SimpleNamespace(content=[types.SimpleNamespace(
                            type="tool_use", id=f"r{n['i']}", name="read_file",
                            input={"path": f"mod{n['i']-1}.py"})])
                elif n["i"] == 1:
                    return types.SimpleNamespace(content=[types.SimpleNamespace(
                        type="tool_use", id="k1", name="task",
                        input={"prompt": "report the FACT values"})])
                return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text="done")])
            m.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=fake_create))
            msgs = [{"role": "user", "content": "report the FACT values"}]
            with contextlib.redirect_stdout(io.StringIO()):
                m.agent_loop(msgs)
            out[label] = {"父上下文字符数": ctx_chars(msgs), "父消息条数": len(msgs)}
    finally:
        m.client, m.TOOL_HANDLERS["task"] = real_client, real_task
    return out


def demo_s07():
    m = load("s07")
    with record(m) as tr:
        m.agent_loop([{"role": "user", "content":
                       "What skills are available? Load the code-review skill and quote its first rule."}])
    loads = [e for e in tr if e["kind"] == "tool" and e["name"] == "load_skill"]
    return {"trace": tr, "loads": len(loads),
            "catalog_chars": len(m.SKILL_LOADER.catalog()),
            "system_chars": len(m.build_system_prompt())}


def ab_s07():
    m = load("s07")
    catalog = len(m.SKILL_LOADER.catalog())
    full = sum(len(p.read_text()) for p in sorted(m.SKILLS_DIR.glob("*/SKILL.md")))
    return {"目录 + 按需加载": {"system prompt 字符数": len(m.build_system_prompt())},
            "全部技能内联（反事实估算）": {"system prompt 字符数": len(m.build_system_prompt()) - catalog + full}}


def demo_s08():
    m = load("s08")
    C = m.COMPACTOR
    msgs = [{"role": "user", "content": "帮我整理这些输出"}]
    for i in range(12):
        msgs.append({"role": "assistant", "content": [
            {"type": "tool_use", "id": f"t{i}", "name": "bash", "input": {"command": f"cat f{i}"}}]})
        msgs.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": f"t{i}", "content": "x" * 4000}]})
    before = C.estimate_chars(msgs)
    old_limit = C.CONTEXT_CHAR_LIMIT
    C.CONTEXT_CHAR_LIMIT = 8000            # 调低阈值，让四步在一次运行里都触发
    try:
        after_msgs = C.prepare(msgs, "帮我整理这些输出")
    finally:
        C.CONTEXT_CHAR_LIMIT = old_limit
    return {"before": before, "after": C.estimate_chars(after_msgs),
            "messages_before": len(msgs), "messages_after": len(after_msgs),
            "trace": [{"kind": "step", "n": 1, "tools": ["prepare"], "text": f"{before} 字符"},
                      {"kind": "step", "name": "compact", "args": "", "out": f"{C.estimate_chars(after_msgs)} 字符"}]}


def ab_s08():
    m = load("s08")
    C = m.COMPACTOR
    # 上游第一步只看"最后一条 user 消息里的一批 tool_result"，
    # 且单个结果要超过 LARGE_RESULT_CHAR_LIMIT 才会被转存。
    msgs = [{"role": "user", "content": "整理输出"},
            {"role": "assistant", "content": [
                {"type": "tool_use", "id": f"t{i}", "name": "bash",
                 "input": {"command": f"cat f{i}"}} for i in range(3)]},
            {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": f"t{i}", "content": "x" * 40000}
                for i in range(3)]}]
    saved = C.TOOL_RESULT_BATCH_CHAR_LIMIT
    C.TOOL_RESULT_BATCH_CHAR_LIMIT = 10000      # 调低阈值，让第一步真的触发
    try:
        off = C.estimate_chars(msgs)
        on = C.estimate_chars(C.tool_result_budget(msgs))
    finally:
        C.TOOL_RESULT_BATCH_CHAR_LIMIT = saved
    return {"第一步关": {"字符数": off}, "第一步开": {"字符数": on}}


def demo_s09():
    m = load("s09")
    shutil.rmtree(m.MEMORY_DIR, ignore_errors=True)
    m.write_memory_file("deploy-target", "project", "部署目标环境",
                        "本项目部署到 staging.example.com，采用 blue-green 切换。")
    fresh = [{"role": "user", "content": "我们部署到哪个环境？用什么切换方式？"}]
    recalled = m.load_memories(fresh)
    return {"recalled_chars": len(recalled),
            "hit": "staging.example.com" in recalled,
            "recalled": recalled[:300],
            "trace": [{"kind": "step", "n": 1, "tools": ["write_memory_file"], "text": "存入一条记忆"},
                      {"kind": "step", "name": "load_memories", "args": "", "out": recalled[:80]}]}


def ab_s09():
    m = load("s09")
    msgs = [{"role": "user", "content": "我们部署到哪个环境？用什么切换方式？"}]
    records = m.list_memory_files()
    query = "我们部署到哪个环境？用什么切换方式？"
    kw = m.keyword_memory_selection(records, query, 5)
    kw_text = "".join(m.read_memory_file(f) for f in kw)
    llm_text = m.load_memories(msgs)          # 默认路径：LLM 选择器
    off_text = "".join(m.read_memory_file(f)
                       for f in m.keyword_memory_selection([], query, 5))
    hit = lambda t: int("staging.example.com" in t)
    return {"无记忆库": {"召回字符数": len(off_text), "命中已存事实": hit(off_text)},
            "关键词兜底选择器": {"召回字符数": len(kw_text), "命中已存事实": hit(kw_text)},
            "默认 LLM 选择器": {"召回字符数": len(llm_text), "命中已存事实": hit(llm_text)}}


def demo_s10():
    m = load("s10")
    shutil.rmtree(m.TASKS_DIR, ignore_errors=True)
    a = m.create_task("写接口")
    b = m.create_task("写测试")
    c = m.create_task("发布")
    m.update_task(b.id, addBlockedBy=[a.id])
    m.update_task(c.id, addBlockedBy=[b.id])
    early = m.claim_task(b.id)                 # 依赖未完成 → 被拒
    m.claim_task(a.id)
    done_a = m.complete_task(a.id)             # 完成后解锁 B
    now_b = m.claim_task(b.id)
    tr = [{"kind": "step", "name": "claim_task", "args": "B", "out": early},
          {"kind": "step", "name": "complete_task", "args": "A", "out": done_a},
          {"kind": "step", "name": "claim_task", "args": "B", "out": now_b}]
    return {"trace": tr, "early_blocked": early.startswith("Blocked"),
            "unblocked": "Unblocked" in done_a, "then_claimed": now_b.startswith("Claimed"),
            "persisted": sorted(p.name for p in m.TASKS_DIR.glob("*.json"))}


def ab_s10():
    m = load("s10")
    src = inspect.getsource(m.claim_task)
    gate = ('    dependencies = incomplete_dependencies(task)\n'
            '    if dependencies:\n'
            '        return f"Blocked by: {dependencies}"\n')
    assert gate in src, "上游依赖闸门变了，需重新核对"
    ns = dict(m.__dict__)
    exec(src.replace(gate, ""), ns)
    no_gate = ns["claim_task"]
    out = {}
    for label, fn in (("依赖闸门关", no_gate), ("依赖闸门开", m.claim_task)):
        shutil.rmtree(m.TASKS_DIR, ignore_errors=True)
        a = m.create_task("接口")
        b = m.create_task("测试")
        m.update_task(b.id, addBlockedBy=[a.id])
        res = fn(b.id)                          # A 还没完成就认领 B
        out[label] = {"乱序认领成功次数": int(res.startswith("Claimed"))}
    return out


def demo_s11():
    m = load("s11")
    block = types.SimpleNamespace(name="bash", id="b1",
                                  input={"command": "sleep 2", "run_in_background": True})
    t0 = time.time()
    started = m.start_background_task(block)
    launch = time.time() - t0
    (ROOT / "sandbox" / "s11" / "now.txt").write_text("主循环没等\n")
    work_done = time.time() - t0
    time.sleep(2.3)
    notes = m.collect_background_results()
    return {"launch_seconds": round(launch, 3), "work_done_seconds": round(work_done, 3),
            "notifications": len(notes), "started": started[:80],
            "trace": [{"kind": "step", "n": 1, "tools": ["bash"], "text": "请求后台执行 sleep 2"},
                      {"kind": "step", "name": "background", "args": "", "out": f"{len(notes)} 条通知"}]}


def ab_s11():
    m = load("s11")
    out = {}
    for label in ("同步执行", "后台执行"):
        t0 = time.time()
        if label == "同步执行":
            m.run_bash("sleep 2")
            blocked = time.time() - t0
        else:
            block = types.SimpleNamespace(name="bash", id="b2",
                                          input={"command": "sleep 2", "run_in_background": True})
            m.start_background_task(block)
            blocked = time.time() - t0
            time.sleep(2.3)
            m.collect_background_results()
        out[label] = {"主循环被阻塞秒数": round(blocked, 2)}
    return out


def demo_s12():
    m = load("s12")
    job = m.schedule_job("* * * * *", "run date", recurring=True, durable=False)
    now = datetime.now()
    matched = m.cron_matches("* * * * *", now)
    m.poll_due_jobs(now)                 # 注入时刻，不必真的等到下一分钟
    delivered = m.consume_cron_queue()
    m.acknowledge_cron_jobs(delivered)
    return {"matched": matched, "delivered": len(delivered),
            "prompts": [j.prompt for j in delivered],
            "trace": [{"kind": "step", "n": 1, "tools": ["schedule_job"], "text": "注册每分钟任务"},
                      {"kind": "step", "name": "poll_due_jobs", "args": str(now)[:19],
                       "out": f"交付 {len(delivered)} 条"}]}


def ab_s12():
    m = load("s12")
    out = {}
    for label in ("不投递", "到点投递"):
        job = m.schedule_job("* * * * *", "run date", recurring=True, durable=False)
        now = datetime.now()
        if label == "到点投递":
            m.poll_due_jobs(now)
        got = m.consume_cron_queue()
        m.acknowledge_cron_jobs(got)
        out[label] = {"无需用户重述而送达的 prompt 数": len(got)}
        m.cancel_job(job.id)
    # 持久化：落盘后清空内存再加载，模拟进程重启
    j = m.schedule_job("*/5 * * * *", "persisted task", recurring=True, durable=True)
    m.save_durable_jobs()
    m.scheduled_jobs.clear()
    m.load_durable_jobs()
    out["重启后仍在（durable=True）"] = {"无需用户重述而送达的 prompt 数": len(m.scheduled_jobs)}
    m.cancel_job(j.id)
    return out


def demo_s13():
    m = load("s13")
    shutil.rmtree(m.TASKS_DIR, ignore_errors=True)
    m.TASKS_DIR.mkdir(parents=True, exist_ok=True)
    m.teammate_assignments.clear()
    task = m.create_task("共享任务")
    bar = threading.Barrier(2)
    results = []
    def worker(name):
        bar.wait()
        results.append(m.claim_task(task.id, owner=name))
    ths = [threading.Thread(target=worker, args=(f"mate{i}",)) for i in range(2)]
    [t.start() for t in ths]; [t.join() for t in ths]
    winners = [r for r in results if r.startswith("Claimed")]
    m.BUS.send("mate0", "lead", "我做完了", msg_type="result")
    inbox = m.BUS.read_inbox("lead")
    return {"winners": len(winners), "results": results, "inbox": len(inbox),
            "trace": [{"kind": "step", "n": 1, "tools": ["claim_task"], "text": "两个队友同时认领"},
                      {"kind": "step", "name": "claim", "args": "", "out": f"{len(winners)} 个成功"}]}


def ab_s13():
    m = load("s13")
    real_lock = m.task_store_lock
    @contextlib.contextmanager
    def nolock():
        yield
    out = {}
    for label in ("无锁", "有锁"):
        m.task_store_lock = nolock if label == "无锁" else real_lock
        dup = 0
        for _ in range(20):
            shutil.rmtree(m.TASKS_DIR, ignore_errors=True)
            m.TASKS_DIR.mkdir(parents=True, exist_ok=True)
            m.teammate_assignments.clear()
            task = m.create_task("共享任务")
            bar = threading.Barrier(2)
            res = []
            def worker(name):
                bar.wait()
                res.append(m.claim_task(task.id, owner=name))
            ths = [threading.Thread(target=worker, args=(f"m{i}",)) for i in range(2)]
            with contextlib.redirect_stdout(io.StringIO()):
                [t.start() for t in ths]; [t.join() for t in ths]
            if sum(1 for r in res if r.startswith("Claimed")) > 1:
                dup += 1
        out[label] = {"重复认领次数（20 轮）": dup}
    m.task_store_lock = real_lock
    return out


def demo_s14():
    m = load("s14")
    before, _ = m.assemble_tool_pool()
    msg = m.connect_mcp("docs")
    after, handlers = m.assemble_tool_pool()
    mcp_names = [t["name"] for t in after if t["name"].startswith("mcp__")]
    return {"before": len(before), "after": len(after), "mcp_tools": mcp_names,
            "connect_msg": str(msg)[:120],
            "trace": [{"kind": "step", "n": 1, "tools": ["connect_mcp"], "text": "连接 docs 服务"},
                      {"kind": "step", "name": "assemble", "args": "", "out": f"{len(after)} 个工具"}]}


def ab_s14():
    m = load("s14")
    chars = lambda tools: len(json.dumps(tools, ensure_ascii=False))
    saved = dict(m.mcp_clients)          # 模块级缓存，演示格连过 docs，必须先隔离
    out = {}
    try:
        m.mcp_clients.clear()
        base, _ = m.assemble_tool_pool()
        out["未连接任何 MCP 服务"] = {"工具 schema 字符数": chars(base)}
        m.connect_mcp("docs")
        m.connect_mcp("deploy")
        full, _ = m.assemble_tool_pool()
        out["连接 docs+deploy 后"] = {"工具 schema 字符数": chars(full)}
    finally:
        m.mcp_clients.clear()
        m.mcp_clients.update(saved)
    return out


def demo_s15():
    m = load("s15")
    context = m.update_context({}, [])
    query = ("Create note.txt containing the word integrated, then read it back. "
                 "Also remember that this project deploys to staging.example.com.")
    msgs = [{"role": "user", "content": query}]
    with record(m) as tr:
        m.agent_loop(msgs, context, query)
    mem = sorted(p.name for p in (m.WORKDIR / ".memory").glob("*.md")) if (m.WORKDIR / ".memory").exists() else []
    return {"trace": tr, "tool_calls": sum(1 for e in tr if e["kind"] == "tool"),
            "memory_files": mem,
            "note": (m.WORKDIR / "note.txt").read_text().strip() if (m.WORKDIR / "note.txt").exists() else ""}


def ab_s15():
    m = load("s15")
    real_prepare, real_call = m.prepare_context, m.call_llm
    real_client, real_remember = m.client, m.remember_after_turn
    captured = {}
    def spy_call(messages, context, tools, state, max_tokens):
        captured["chars"] = sum(len(str(x)) for x in messages)
        return types.SimpleNamespace(stop_reason="end_turn",
                                     content=[types.SimpleNamespace(type="text", text="ok")])
    m.call_llm = spy_call
    m.remember_after_turn = lambda messages: None
    m.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=lambda *a, **k: None))
    def long_history():
        msgs = [{"role": "user", "content": "整理输出"}]
        for i in range(6):
            msgs.append({"role": "assistant", "content": [
                {"type": "tool_use", "id": f"t{i}", "name": "bash",
                 "input": {"command": f"cat f{i}"}}]})
            msgs.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": f"t{i}", "content": "x" * 40000}]})
        return msgs
    out = {}
    try:
        for label, prep in (("压缩挂载点关", lambda msgs, req: msgs),
                            ("压缩挂载点开", real_prepare)):
            m.prepare_context = prep
            msgs = long_history()
            m.agent_loop(msgs, {}, "整理输出")
            out[label] = {"送入 call_llm 的字符数": captured["chars"]}
    finally:
        m.prepare_context, m.call_llm = real_prepare, real_call
        m.client, m.remember_after_turn = real_client, real_remember
    return out


async def demo_s16():
    m = load("s16")
    m.STORE = ROOT / "sandbox" / "s16" / ".runtime"     # 不污染 vendor/
    m.STORE.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        await m.run_demo(["demo"])
        first = buf.getvalue()
        buf.truncate(0); buf.seek(0)
        await m.run_demo(["resume"])
        second = buf.getvalue()
    def agents(text):
        for line in text.splitlines():
            if "agents=" in line:
                return int(line.split("agents=")[1].split()[0])
        return -1
    return {"first_agents": agents(first), "resume_agents": agents(second),
            "trace": [{"kind": "step", "n": 1, "tools": ["Workflow"], "text": "首次运行"},
                      {"kind": "step", "name": "resume", "args": "", "out": f"agents={agents(second)}"}]}


async def ab_s16():
    m = load("s16")
    m.STORE = ROOT / "sandbox" / "s16" / ".runtime"
    m.STORE.mkdir(parents=True, exist_ok=True)
    async def go(resume=None):
        out = await m.WORKFLOW_HANDLERS["Workflow"](
            name="review-changes", args={"budget": None, "changes": m.DEMO_CHANGES},
            resume_from_run_id=resume)
        return out["task"]["usage"]["agents"], out["task"]["runId"]
    with contextlib.redirect_stdout(io.StringIO()):
        n1, run_id = await go()
        n_resume, _ = await go(resume=run_id)
        n_fresh, _ = await go()
    return {"续跑（用缓存）": {"执行 agent() 数": n_resume},
            "重跑（不用缓存）": {"执行 agent() 数": n_fresh},
            "首次运行（无缓存）": {"执行 agent() 数": n1}}


async def demo_s17():
    m = load("s17")
    class StubEval:
        def __init__(self, oks): self.oks = list(oks)
        async def evaluate(self, condition, messages):
            ok = self.oks.pop(0) if self.oks else True
            return m.GoalEvaluation(ok=ok, reason="文件已包含 OK" if ok else "文件还不存在")
    gc = m.GoalController(evaluator=StubEval([False, False, True]))
    gc.set_goal("demo.txt 存在且包含 OK")
    msgs = [{"role": "user", "content": "创建 demo.txt"}]
    actions = []
    for _ in range(3):
        d = await gc.evaluate_after_turn(msgs)
        actions.append(d.action)
    return {"actions": actions, "iterations": len(actions),
            "trace": [{"kind": "step", "n": i + 1, "tools": ["evaluate"], "text": a}
                      for i, a in enumerate(actions)]}


async def ab_s17():
    m = load("s17")
    class StubEval:
        def __init__(self, oks): self.oks = list(oks)
        async def evaluate(self, condition, messages):
            ok = self.oks.pop(0) if self.oks else True
            return m.GoalEvaluation(ok=ok, reason="ok" if ok else "尚未达成")
    out = {}
    for label in ("无 goal", "有 goal"):
        gc = m.GoalController(evaluator=StubEval([False, False, True]))
        if label == "有 goal":
            gc.set_goal("demo.txt 存在且包含 OK")
        msgs = [{"role": "user", "content": "创建 demo.txt"}]
        premature = 0
        for i in range(3):
            d = await gc.evaluate_after_turn(msgs)
            if d.action == "allow" and i < 2:
                premature += 1
        out[label] = {"条件未达成却停止的次数": premature, "达上限后给出出口": 0}
    # block_cap=2：判断器一直说没达成，控制器必须在第 3 次给出口，不能无限继续
    gc = m.GoalController(evaluator=StubEval([False] * 6), block_cap=2)
    gc.set_goal("永远达不成的条件")
    acts = []
    for _ in range(4):
        acts.append((await gc.evaluate_after_turn([{"role": "user", "content": "x"}])).action)
    out["连续阻止到上限"] = {"条件未达成却停止的次数": 0,
                              "达上限后给出出口": int("limit" in acts)}
    return out
