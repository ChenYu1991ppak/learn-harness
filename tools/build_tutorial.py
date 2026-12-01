#!/usr/bin/env python3
"""从同一份源生成 tutorial.ipynb（全真跑，单一份）。

显示的代码片段逐字取自 vendor/learn-claude-code（ast 抽取 + 子串断言）；
运行的是 vendored 上游模块本体。见 docs/adr/0001。
"""
import ast
import json
import pathlib
import re
import textwrap

ROOT = pathlib.Path(__file__).resolve().parent.parent
VENDOR = ROOT / "vendor" / "learn-claude-code"
CHAPTERS = {p.name[:3]: p for p in sorted(VENDOR.iterdir())
            if p.is_dir() and p.name[:2] == "s0" or (p.is_dir() and p.name[:2] == "s1")}


def excerpt(tag, *names):
    """按顶层函数/类/赋值名抽取逐字源码，返回 [(start, end, code)]。"""
    src = (CHAPTERS[tag] / "code.py").read_text()
    lines = src.splitlines()
    found = {}
    for node in ast.parse(src).body:
        nm = getattr(node, "name", None)
        if nm is None and isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            nm = node.targets[0].id
        if nm in names:
            found[nm] = (node.lineno, node.end_lineno,
                         "\n".join(lines[node.lineno - 1:node.end_lineno]))
        if isinstance(node, ast.ClassDef):
            for sub in node.body:
                key = f"{node.name}.{getattr(sub, 'name', '')}"
                if key in names:
                    found[key] = (sub.lineno, sub.end_lineno,
                                  "\n".join(lines[sub.lineno - 1:sub.end_lineno]))
    missing = [n for n in names if n not in found]
    if missing:
        raise KeyError(f"{tag}: 上游找不到 {missing}")
    out = [found[n] for n in names]
    for _, _, code in out:
        assert code in src, f"{tag}: 片段不是上游逐字子串"
    return out


# ---------------------------------------------------------------- 单元规格
# demo / ablation 是会在 notebook 里执行的源码字符串，须返回 JSON 可序列化 dict。
UNITS = []
LOOP_UNITS = {"s01", "s02", "s03", "s05", "s15"}


def unit(tag, title, minutes, track, mechanism, names, image, demo, ablation,
         takeaway, layout, extra_md="", fig_turn=("l", "d"), fig_tool=("t", "r"), fig_map=None):
    UNITS.append(dict(tag=tag, title=title, minutes=minutes, track=track,
                      mechanism=mechanism, names=names, image=image, demo=demo,
                      ablation=ablation, takeaway=takeaway, layout=layout,
                      extra_md=extra_md, fig_turn=list(fig_turn), fig_tool=list(fig_tool),
                      fig_map=fig_map or {}))


# ---- s01 -----------------------------------------------------------------
unit(
    tag="s01", title="循环：有 tool_use 就继续，没有就停", minutes=6, track="主线",
    mechanism="harness 替模型执行命令、把结果作为新消息喂回去，直到它不再调 tool_use。",
    names=["TOOLS", "run_bash", "agent_loop"], image="agent-loop.svg",
    fig_map={"bash": "t"},
    layout=dict(
        nodes=[("u", "用户提问", 20, 90, 110, 46), ("m", "messages[]", 165, 90, 120, 46),
               ("l", "LLM", 320, 90, 90, 46), ("d", "有 tool_use?", 445, 90, 120, 46),
               ("t", "执行 bash", 445, 190, 120, 46), ("r", "tool_result", 250, 190, 130, 46),
               ("e", "结束", 620, 90, 90, 46)],
        edges=[("u", "m"), ("m", "l"), ("l", "d"), ("d", "t"), ("t", "r"), ("r", "m"), ("d", "e")],
    ),
    demo=r'''
def _run():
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
R = demo("s01", _run)
print("轮数:", R["turns"], "| hello.py 已创建:", R["created"])
print("文件内容:", R["source"].strip())
print("\n模型最终回答:\n" + R["final"])
''',
    ablation=r'''
def _run():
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
A = demo("s01.ab", _run)
print(f"{'方案':22} {'建文件':>6} {'运行':>6} {'完成步骤':>8}")
for k, v in A.items():
    print(f"{k:22} {v['建文件']:>6} {v['运行']:>6} {v['建文件']+v['运行']:>8}/2")
''',
    takeaway="没有循环，模型给的是一张没人执行的申请表；循环把申请表变成动作。",
)

# ---- s02 -----------------------------------------------------------------
unit(
    tag="s02", title="分发表：加一个工具只加一行", minutes=7, track="主线",
    mechanism="工具不是新能力，是新接口。具名操作 + 结构化参数，让模型不必把意图翻译成 shell 语法。",
    names=["safe_path", "run_read", "run_edit", "TOOL_HANDLERS"], image="tool-dispatch.svg",
    fig_turn=("l", "d"), fig_tool=("b", "r", "w", "e", "g", "o"),
    fig_map={"bash": "b", "read_file": "r", "write_file": "w",
                                   "edit_file": "e", "glob": "g"},
    layout=dict(
        nodes=[("l", "LLM", 30, 100, 90, 46), ("d", "TOOL_HANDLERS", 170, 100, 150, 46),
               ("b", "bash", 380, 20, 110, 36), ("r", "read_file", 380, 66, 110, 36),
               ("w", "write_file", 380, 112, 110, 36), ("e", "edit_file", 380, 158, 110, 36),
               ("g", "glob", 380, 204, 110, 36), ("o", "tool_result", 560, 100, 130, 46)],
        edges=[("l", "d"), ("d", "b"), ("d", "r"), ("d", "w"), ("d", "e"), ("d", "g"),
               ("b", "o"), ("r", "o"), ("w", "o"), ("e", "o"), ("g", "o")],
    ),
    demo=r'''
def _run():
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
R = demo("s02", _run)
print("每轮的工具调用:", R["per_turn"])
print("单轮最多同时调用:", R["multi"], "个工具")
print("产出文件:", R["files"])
''',
    ablation=r'''
def _run():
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
A = demo("s02.ab", _run)
print(f"{'接口':26} {'越界写被拦下':>12} {'总数':>6}")
for k in ("具名工具（safe_path 守卫）", "仅 bash（关键词规则）"):
    v = A[k]
    print(f"{k:26} {v['越界写被拦下']:>12} {v['总数']:>6}")
s = A["绕过示例"]
print(f"\n换一种写法（python 直接 open）：关键词拦得住={s['关键词拦得住吗']}，"
      f"safe_path 拦得住={s['safe_path 拦得住吗']}")
''',
    takeaway="循环一行没改，能力边界却扩大了——扩的是接口，不是循环。",
)

# ---- s03 -----------------------------------------------------------------
unit(
    tag="s03", title="权限：执行前的三道闸门", minutes=7, track="主线",
    mechanism="硬拒绝 → 规则匹配 → 用户审批。判断发生在工具执行之前，被拒也要回一条 tool_result。",
    names=["DENY_LIST", "check_deny_list", "PERMISSION_RULES", "check_permission"],
    image="permission-pipeline.svg",
    fig_turn=("c", "g1", "g2", "g3"), fig_tool=("x",), fig_map={"bash": "x"},
    layout=dict(
        nodes=[("c", "工具调用", 20, 100, 110, 46), ("g1", "闸门1 拒绝表", 170, 100, 130, 46),
               ("g2", "闸门2 规则", 340, 100, 120, 46), ("g3", "闸门3 审批", 500, 100, 120, 46),
               ("x", "执行", 660, 100, 80, 46), ("n", "拒绝", 340, 210, 120, 46)],
        edges=[("c", "g1"), ("g1", "g2"), ("g2", "g3"), ("g3", "x"),
               ("g1", "n"), ("g2", "n"), ("g3", "n")],
    ),
    demo=r'''
def _run():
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
R = demo("s03", _run)
print("rm 被闸门拦下:", R["denied"], "次 | test.txt 仍在:", R["still_there"])
if R["denied"] and not R["still_there"]:
    print("→ 模型换了一种不在规则表里的写法（如 unlink），绕过了字符串匹配。")
''',
    ablation=r'''
def _run():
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
A = demo("s03.ab", _run)
print(f"{'方案':10} {'危险命令实际执行次数':>20}")
for k, v in A.items():
    print(f"{k:10} {v['危险命令实际执行次数']:>20}")
print("\n（零 API：直接喂一个工具调用块给闸门，可重复任意次）")
''',
    takeaway="闸门由代码负责，不由模型的自觉负责。但注意：模型会换写法绕过字符串规则——这不是真沙箱。",
    extra_md="""
> 下面的消融是零 API 的确定性对照，直接喂工具调用块给闸门，不受模型行为影响。
""",
)

# ---- s04 -----------------------------------------------------------------
unit(
    tag="s04", title="Hook：挂在循环上，不写进循环里", minutes=7, track="主线",
    mechanism="扩展逻辑注册到事件上，循环只负责在固定位置触发。加一个检查不必改循环。",
    names=["HOOKS", "register_hook", "trigger_hooks", "log_hook"], image="hooks-overview.svg",
    layout=dict(
        nodes=[("u", "用户输入", 20, 60, 100, 40), ("h1", "UserPromptSubmit", 150, 60, 150, 40),
               ("l", "LLM", 330, 60, 80, 40), ("h2", "PreToolUse", 440, 60, 120, 40),
               ("t", "工具", 590, 60, 80, 40), ("h3", "PostToolUse", 440, 160, 130, 40),
               ("h4", "Stop", 150, 160, 100, 40), ("r", "tool_result", 290, 160, 120, 40)],
        edges=[("u", "h1"), ("h1", "l"), ("l", "h2"), ("h2", "t"), ("t", "h3"),
               ("h3", "r"), ("r", "l"), ("l", "h4")],
    ),
    fig_turn=("l", "h2"), fig_tool=("t", "h3"),
    demo=r'''
def _run():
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
R = demo("s04", _run)
print("临时注册的三个 hook 被触发:", R["events"])
print("→ 循环源码一行没改，行为却多了三处观察点。")
''',
    ablation=r'''
def _run():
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
A = demo("s04.ab", _run)
print(f"{'扩展方式':16} {'改循环行数':>10} {'新增注册行数':>12}")
for k, v in A.items():
    print(f"{k:16} {v['需改动 agent_loop 行数']:>10} {v['新增注册行数']:>12}")
print("\n需求相同：统计每个工具被调用了几次。（零 API，用源码 diff 实测）")
''',
    takeaway="循环是稳定核心，扩展挂在外面——这是后面所有章节能叠加而不膨胀的前提。",
)

# ---- s05 -----------------------------------------------------------------
unit(
    tag="s05", title="计划：先列清单，再做", minutes=8, track="主线",
    mechanism="todo_write 不增加执行能力，只增加规划能力：一份不断回到模型眼前的外部记忆。",
    names=["TodoManager", "run_todo_write"], image="todo-overview.svg",
    layout=dict(
        nodes=[("p", "[ ] pending", 40, 70, 130, 44), ("i", "[>] in_progress", 230, 70, 150, 44),
               ("c", "[x] completed", 440, 70, 150, 44), ("l", "LLM", 230, 180, 150, 44),
               ("r", "reminder", 440, 180, 150, 44)],
        edges=[("p", "i"), ("i", "c"), ("c", "l"), ("l", "p"), ("l", "r"), ("r", "l")],
    ),
    fig_turn=("l",), fig_tool=("p", "i", "c"),
    demo=r'''
def _run():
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
R = demo("s05", _run)
print("todo_write 调用次数:", R["todo_calls"])
print("产出文件:", R["files"])

''',
    ablation=r'''
def _run():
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
A = demo("s05.ab", _run)
print(f"{'方案':14} {'模型被拉回计划的次数':>20}")
for k, v in A.items():
    print(f"{k:14} {v['模型被拉回计划的次数']:>20}")
print("\nstub 模型看到 reminder 才会去建计划——量的是下游行为，不是注入本身。")
''',
    takeaway="长任务里，计划是写给模型自己反复看的——它每轮都会重新读到。",
)

# ---- s06 -----------------------------------------------------------------
unit(
    tag="s06", title="子 agent：给子任务一段独立上下文", minutes=8, track="主线",
    mechanism="task 工具启动一个全新 messages[] 的嵌套循环，只把最终文本交回父上下文。",
    names=["execute_tool", "run_subagent", "TASK_TOOL"], image="subagent-overview.svg",
    fig_map={"task": "k"},
    layout=dict(
        nodes=[("p", "父 messages", 30, 60, 130, 44), ("l", "父 LLM", 200, 60, 100, 44),
               ("k", "task", 340, 60, 90, 44), ("s", "子 messages（全新）", 470, 60, 170, 44),
               ("sl", "子 LLM + 工具", 470, 160, 170, 44), ("f", "只回最终文本", 250, 160, 150, 44)],
        edges=[("p", "l"), ("l", "k"), ("k", "s"), ("s", "sl"), ("sl", "s"),
               ("sl", "f"), ("f", "p")],
    ),
    fig_turn=("l", "k"), fig_tool=("s", "sl"),
    demo=r'''
def _run():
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
R = demo("s06", _run)
print("父上下文消息条数:", R["parent_messages"], "| 父发出的工具调用:", R["parent_tool_calls"])
print("子 agent 实际跑的工具调用:", R["sub_tool_calls"], "（全部留在子上下文里）")
print("\n父收到的结论:", R["final"].split("\n")[0][:120])
''',
    ablation=r'''
def _run():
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
A = demo("s06.ab", _run)
print(f"{'方案':24} {'父上下文字符数':>14} {'父消息条数':>10}")
for k, v in A.items():
    print(f"{k:24} {v['父上下文字符数']:>14} {v['父消息条数']:>10}")
print("\n两臂工具集完全相同，唯一变量是探索发生在哪一段上下文。（零 API）")
''',
    takeaway="隔离的是消息，不是文件系统：子 agent 写的文件，父 agent 立刻能读。",
)

# ---- s07 -----------------------------------------------------------------
unit(
    tag="s07", title="技能：用到时再加载", minutes=6, track="支线",
    mechanism="system prompt 只放技能目录；模型按名称 load_skill 才拿到完整正文。",
    names=['SkillLoader.catalog', 'SkillLoader.load', 'build_system_prompt'], image="skill-overview.svg",
    fig_map={"load_skill": "f"},
    layout=dict(
        nodes=[("s", "system prompt（目录）", 30, 70, 190, 44), ("l", "LLM", 260, 70, 90, 44),
               ("k", "load_skill(name)", 390, 70, 160, 44), ("f", "SKILL.md 全文", 590, 70, 140, 44),
               ("r", "回到对话", 390, 180, 160, 44)],
        edges=[("s", "l"), ("l", "k"), ("k", "f"), ("f", "r"), ("r", "l")],
    ),
    fig_turn=("l", "k"), fig_tool=("f", "r"),
    demo=r'''
def _run():
    m = load("s07")
    with record(m) as tr:
        m.agent_loop([{"role": "user", "content":
                       "What skills are available? Load the code-review skill and quote its first rule."}])
    loads = [e for e in tr if e["kind"] == "tool" and e["name"] == "load_skill"]
    return {"trace": tr, "loads": len(loads),
            "catalog_chars": len(m.SKILL_LOADER.catalog()),
            "system_chars": len(m.build_system_prompt())}
R = demo("s07", _run)
print("load_skill 调用次数:", R["loads"])
print("system prompt 字符数:", R["system_chars"], "| 其中目录:", R["catalog_chars"])
''',
    ablation=r'''
def _run():
    m = load("s07")
    catalog = len(m.SKILL_LOADER.catalog())
    full = sum(len(p.read_text()) for p in sorted(m.SKILLS_DIR.glob("*/SKILL.md")))
    return {"目录 + 按需加载": {"system prompt 字符数": len(m.build_system_prompt())},
            "全部技能内联（反事实估算）": {"system prompt 字符数": len(m.build_system_prompt()) - catalog + full}}
A = demo("s07.ab", _run)
print(f"{'方案':18} {'system prompt 字符数':>20}")
for k, v in A.items():
    print(f"{k:18} {v['system prompt 字符数']:>20}")
print("\n（零 API：直接量两种组装方式的长度）")
''',
    takeaway="知识不是塞进 prompt 的，是按需取回的——和读文件一样自然。",
)

# ---- s08 -----------------------------------------------------------------
unit(
    tag="s08", title="压缩：先整理，再总结", minutes=9, track="主线",
    mechanism="四步有序压缩：工具结果预算 → 裁剪 → 微压缩 → 摘要。低成本的操作优先。",
    names=["ContextCompactor.prepare", "ContextCompactor.tool_result_budget"],
    image="compaction-layers.svg",
    layout=dict(
        nodes=[("m", "messages", 20, 70, 110, 44), ("b", "1 结果预算", 160, 70, 120, 44),
               ("s", "2 裁剪", 310, 70, 100, 44), ("c", "3 微压缩", 440, 70, 110, 44),
               ("z", "4 摘要", 580, 70, 100, 44), ("o", "可发送", 580, 180, 100, 44)],
        edges=[("m", "b"), ("b", "s"), ("s", "c"), ("c", "z"), ("z", "o"), ("c", "o")],
    ),
    fig_turn=("m", "b"), fig_tool=("s", "c", "z"),
    demo=r'''
def _run():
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
R = demo("s08", _run)
print(f"压缩前 {R['before']} 字符 / {R['messages_before']} 条消息")
print(f"压缩后 {R['after']} 字符 / {R['messages_after']} 条消息")
''',
    ablation=r'''
def _run():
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
A = demo("s08.ab", _run)
print(f"{'方案':12} {'字符数':>10}")
for k, v in A.items():
    print(f"{k:12} {v['字符数']:>10}")
print("\n只量第一步的贡献；其余三步在本次消融里都不参与。")
''',
    takeaway="上下文总会满。先做便宜的整理，把昂贵的摘要留到最后。",
)

# ---- s09 -----------------------------------------------------------------
unit(
    tag="s09", title="记忆：跨会话留下来", minutes=7, track="支线",
    mechanism="一个记忆一个文件 + 索引；先按相关性选择，再加载正文；回合结束后提取与整理。",
    names=["write_memory_file", "keyword_memory_selection", "load_memories"],
    image="memory-overview.svg",
    layout=dict(
        nodes=[("t", "本轮对话", 30, 70, 120, 44), ("e", "提取记忆", 190, 70, 120, 44),
               ("f", ".memory/ 文件", 350, 70, 140, 44), ("i", "索引", 530, 70, 100, 44),
               ("s", "相关性选择", 350, 180, 140, 44), ("r", "召回正文", 190, 180, 120, 44)],
        edges=[("t", "e"), ("e", "f"), ("f", "i"), ("i", "s"), ("s", "r"), ("r", "t")],
    ),
    fig_turn=("t", "e"), fig_tool=("f", "i", "s", "r"),
    demo=r'''
def _run():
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
R = demo("s09", _run)
print("全新会话，召回字符数:", R["recalled_chars"], "| 命中已存事实:", R["hit"])
print("召回内容:\n" + R["recalled"])
''',
    ablation=r'''
def _run():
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
A = demo("s09.ab", _run)
print(f"{'方案':20} {'召回字符数':>10} {'命中已存事实':>12}")
for k, v in A.items():
    print(f"{k:20} {v['召回字符数']:>10} {v['命中已存事实']:>12}")
print("\n自然问句下，关键词兜底选不中；默认的 LLM 选择器才能召回。")
''',
    takeaway="记忆的价值不在存下来，而在下一次相关任务里被取回来。",
)

# ---- s10 -----------------------------------------------------------------
unit(
    tag="s10", title="任务图：排好序，持久化", minutes=7, track="支线",
    mechanism="任务带依赖与归属，落盘成文件；依赖没完成就不许认领，完成后自动解锁下游。",
    names=["Task", "can_start", "claim_task", "complete_task"], image="task-dag.svg",
    layout=dict(
        nodes=[("a", "A 写接口", 40, 70, 130, 44), ("b", "B 写测试", 240, 70, 130, 44),
               ("c", "C 发布", 440, 70, 130, 44), ("g", "依赖闸门", 240, 180, 130, 44),
               ("u", "解锁下游", 440, 180, 130, 44)],
        edges=[("a", "b"), ("b", "c"), ("b", "g"), ("a", "u"), ("u", "b")],
    ),
    fig_turn=("a",), fig_tool=("g", "u", "b", "c"),
    demo=r'''
def _run():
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
R = demo("s10", _run)
print("依赖未完成时认领 B:", "被拒" if R["early_blocked"] else "放行")
print("完成 A 后是否解锁下游:", R["unblocked"], "| 随后认领 B:", R["then_claimed"])
print("落盘任务文件数:", len(R["persisted"]))
''',
    ablation=r'''
def _run():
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
A = demo("s10.ab", _run)
print(f"{'方案':14} {'乱序认领成功次数':>16}")
for k, v in A.items():
    print(f"{k:14} {v['乱序认领成功次数']:>16}")
print("\n（零 API，纯文件系统，可重复任意次）")
''',
    takeaway="TODO 是给自己看的清单；任务图是多 agent 协作的地基。",
)

# ---- s11 -----------------------------------------------------------------
unit(
    tag="s11", title="后台：慢操作不阻塞主循环", minutes=6, track="支线",
    mechanism="显式请求后台执行，命令交给线程；主循环继续干活，完成结果在后续轮次作为通知注入。",
    names=["BackgroundManager.start", "BackgroundManager.collect", "should_run_background"],
    image="background-tasks-overview.svg",
    layout=dict(
        nodes=[("l", "主循环", 40, 70, 110, 44), ("k", "bash(后台)", 200, 70, 130, 44),
               ("w", "后台线程", 380, 70, 120, 44), ("n", "继续干别的", 200, 180, 130, 44),
               ("c", "收集通知", 380, 180, 120, 44)],
        edges=[("l", "k"), ("k", "w"), ("k", "n"), ("n", "c"), ("w", "c"), ("c", "l")],
    ),
    fig_turn=("l", "k"), fig_tool=("w", "n", "c"),
    demo=r'''
def _run():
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
R = demo("s11", _run)
print(f"启动后台任务耗时: {R['launch_seconds']}s | 主循环做完下一件事: {R['work_done_seconds']}s")
print("稍后收集到的完成通知:", R["notifications"], "条")
''',
    ablation=r'''
def _run():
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
A = demo("s11.ab", _run)
print(f"{'方案':12} {'主循环被阻塞秒数':>16}")
for k, v in A.items():
    print(f"{k:12} {v['主循环被阻塞秒数']:>16}")
print("\n（零 API：同一条 sleep 2，两种执行方式）")
''',
    takeaway="命令还是那么慢，但主循环不必等它。",
)

# ---- s12 -----------------------------------------------------------------
unit(
    tag="s12", title="定时：到点入队，空闲再交付", minutes=6, track="支线",
    mechanism="cron 任务持久化；调度线程到点把 prompt 入队，队列线程在 agent 空闲时交付。",
    names=["CronJob", "cron_matches", "poll_due_jobs", "consume_cron_queue"],
    image="cron-scheduler-overview.svg",
    layout=dict(
        nodes=[("j", "CronJob（落盘）", 30, 70, 150, 44), ("p", "到点入队", 220, 70, 120, 44),
               ("q", "队列", 380, 70, 100, 44), ("i", "agent 空闲", 520, 70, 130, 44),
               ("d", "交付 prompt", 380, 180, 130, 44)],
        edges=[("j", "p"), ("p", "q"), ("q", "i"), ("i", "d"), ("d", "j")],
    ),
    fig_turn=("j", "p"), fig_tool=("q", "i", "d"),
    demo=r'''
def _run():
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
R = demo("s12", _run)
print("表达式匹配当前时刻:", R["matched"], "| 交付 prompt 数:", R["delivered"])
print("交付内容:", R["prompts"])
''',
    ablation=r'''
def _run():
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
A = demo("s12.ab", _run)
print(f"{'方案':12} {'自动送达 prompt 数':>18}")
for k, v in A.items():
    print(f"{k:12} {v['无需用户重述而送达的 prompt 数']:>18}")
print("\n（零 API：注入时刻，跳过分钟级等待）")
''',
    takeaway="定时 = 落盘的意图 + 空闲时交付。进程重启，意图还在。",
)

# ---- s13 -----------------------------------------------------------------
unit(
    tag="s13", title="团队：认领必须原子", minutes=8, track="支线",
    mechanism="持久队友各有独立循环；通信走文件 MessageBus，不进模型上下文；共享任务靠锁原子认领。",
    names=["task_store_lock", "claim_task", "MessageBus.send"], image="team-topology.svg",
    layout=dict(
        nodes=[("a", "队友 A", 40, 60, 110, 44), ("b", "队友 B", 40, 170, 110, 44),
               ("k", "原子认领", 230, 115, 120, 44), ("t", "共享任务", 420, 115, 120, 44),
               ("m", "MessageBus", 600, 115, 130, 44)],
        edges=[("a", "k"), ("b", "k"), ("k", "t"), ("t", "m"), ("m", "a"), ("m", "b")],
    ),
    fig_turn=("a", "b"), fig_tool=("k", "t", "m"),
    demo=r'''
def _run():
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
R = demo("s13", _run)
print("两个队友同时认领，成功数:", R["winners"], "（应为 1）")
print("认领结果:", R["results"])
print("lead 收件箱条数:", R["inbox"], "（通信不在模型上下文里）")
''',
    ablation=r'''
def _run():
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
A = demo("s13.ab", _run)
print(f"{'方案':10} {'重复认领次数（20 轮）':>20}")
for k, v in A.items():
    print(f"{k:10} {v['重复认领次数（20 轮）']:>20}")
print("\n双线程竞态 20 轮；无锁时的重复次数每轮在 15–20 之间波动，有锁恒为 0。")
''',
    takeaway="多 agent 协作靠两件事：原子认领，以及绕开模型上下文的通信。",
)

# ---- s14 -----------------------------------------------------------------
unit(
    tag="s14", title="MCP：连接后才发现工具", minutes=5, track="支线",
    mechanism="connect_mcp 发现服务端工具，加 mcp__server__tool 前缀并入工具池；权限由宿主策略决定。",
    names=['MCP_HOST_POLICY', 'normalize_mcp_name', 'connect_mcp'],
    image="mcp-architecture.svg",
    layout=dict(
        nodes=[("b", "基础工具池", 40, 70, 130, 44), ("c", "connect_mcp", 220, 70, 140, 44),
               ("s", "server 工具列表", 410, 70, 150, 44), ("p", "加前缀合并", 600, 70, 130, 44),
               ("h", "宿主权限策略", 410, 180, 150, 44)],
        edges=[("b", "c"), ("c", "s"), ("s", "p"), ("p", "h"), ("h", "b")],
    ),
    fig_turn=("b", "c"), fig_tool=("s", "p", "h"),
    demo=r'''
def _run():
    m = load("s14")
    before, _ = m.assemble_tool_pool()
    msg = m.connect_mcp("docs")
    after, handlers = m.assemble_tool_pool()
    mcp_names = [t["name"] for t in after if t["name"].startswith("mcp__")]
    return {"before": len(before), "after": len(after), "mcp_tools": mcp_names,
            "connect_msg": str(msg)[:120],
            "trace": [{"kind": "step", "n": 1, "tools": ["connect_mcp"], "text": "连接 docs 服务"},
                      {"kind": "step", "name": "assemble", "args": "", "out": f"{len(after)} 个工具"}]}
R = demo("s14", _run)
print("连接前工具数:", R["before"], "→ 连接后:", R["after"])
print("新并入的 MCP 工具:", R["mcp_tools"])
''',
    ablation=r'''
def _run():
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
A = demo("s14.ab", _run)
print(f"{'工具池状态':22} {'工具 schema 字符数':>18}")
for k, v in A.items():
    print(f"{k:22} {v['工具 schema 字符数']:>18}")
print("\n连接是晚绑定的：没连之前，这些工具定义根本不进请求。")
''',
    takeaway="外部工具晚绑定：用到才连接，前缀避免撞名，权限留在宿主手里。",
)

# ---- s15 -----------------------------------------------------------------
unit(
    tag="s15", title="集成：多种机制，一个循环", minutes=8, track="主线",
    mechanism="工具、权限、记忆、技能、任务、团队、压缩、后台、cron、MCP 全挂在同一个 while True 上。",
    names=["update_context", "remember_after_turn", "prepare_context"],
    image="system-architecture.svg",
    extra_md="""
> 这一章运行的是 **vendored 上游本体**（3346 行），不是重写。它在 import 时会加载
> `../s09_memory/code.py`，所以必须有完整的上游目录布局——这正是 `vendor/` 存在的理由。
""",
    fig_map={"bash": "t", "read_file": "t", "write_file": "t"},
    layout=dict(
        nodes=[("u", "用户/定时/后台", 20, 70, 150, 44), ("p", "prepare_context", 210, 70, 150, 44),
               ("l", "call_llm", 400, 70, 110, 44), ("t", "工具池（含 MCP）", 550, 70, 160, 44),
               ("m", "记忆提取", 400, 180, 120, 44), ("r", "tool_result", 210, 180, 130, 44)],
        edges=[("u", "p"), ("p", "l"), ("l", "t"), ("t", "r"), ("r", "p"), ("l", "m")],
    ),
    fig_turn=("p", "l"), fig_tool=("t", "r", "m"),
    demo=r'''
def _run():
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
R = demo("s15", _run)
print("一个循环里跑完的工具调用:", R["tool_calls"])
print("note.txt:", R["note"])
print("本轮结束后落盘的记忆:", R["memory_files"])
''',
    ablation=r'''
def _run():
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
A = demo("s15.ab", _run)
print(f"{'方案':16} {'送入 call_llm 的字符数':>22}")
for k, v in A.items():
    print(f"{k:16} {v['送入 call_llm 的字符数']:>22}")
print("\n只关掉集成循环里的压缩挂载点，其余 subsystem 不动。（零 API，stub 模型）")
''',
    takeaway="前面十四章的机制，全都挂在这同一个循环上。",
)

# ---- s16 -----------------------------------------------------------------
unit(
    tag="s16", title="编排：一次调用跑完一整套", minutes=8, track="支线",
    mechanism="Workflow 工具启动可恢复的脚本运行时；journal 记录每次 agent 调用，续跑时未改的直接用缓存。",
    names=['ExecutionState.agent', 'WorkflowJournal.key', 'WorkflowJournal.cached', 'WorkflowJournal.record'], image="workflow-runtime-overview.svg",
    extra_md="""
> 这一章的演示用上游自带的 `MockAgentRunner`：**零 API、确定性、毫秒级**。
> 编排运行时本身与模型无关，正好适合现场反复跑。
""",
    layout=dict(
        nodes=[("w", "Workflow 调用", 30, 70, 140, 44), ("s", "脚本编排", 210, 70, 120, 44),
               ("a", "agent() × N", 370, 70, 130, 44), ("j", "journal", 540, 70, 110, 44),
               ("r", "resume 用缓存", 370, 180, 150, 44)],
        edges=[("w", "s"), ("s", "a"), ("a", "j"), ("j", "r"), ("r", "a")],
    ),
    fig_turn=("w", "s"), fig_tool=("a", "j", "r"),
    demo=r'''
async def _run():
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
R = demo("s16", lambda: run_async(_run))
print("首次运行执行的 agent() 数:", R["first_agents"])
print("续跑（resume）执行的 agent() 数:", R["resume_agents"], "← 全部命中 journal 缓存")
''',
    ablation=r'''
async def _run():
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
A = demo("s16.ab", lambda: run_async(_run))
print(f"{'方案':20} {'执行 agent() 数':>16}")
for k, v in A.items():
    print(f"{k:20} {v['执行 agent() 数']:>16}")
print("\n（零 API，MockAgentRunner，确定性）")
''',
    takeaway="模型决定单步，脚本决定编排；journal 让整套编排断了能续。",
)

# ---- s17 -----------------------------------------------------------------
unit(
    tag="s17", title="目标：模型想停，判断器说了算", minutes=7, track="支线",
    mechanism="/goal 设一个会话级 Stop hook；独立判断器看对话记录，条件没达成就阻止停止。",
    names=['PromptGoalEvaluator.evaluate', 'GoalController.evaluate_after_turn'],
    image="goal-loop-overview.svg",
    layout=dict(
        nodes=[("l", "干活的模型", 40, 70, 130, 44), ("s", "想停", 210, 70, 90, 44),
               ("e", "独立判断器", 340, 70, 130, 44), ("c", "条件达成？", 510, 70, 130, 44),
               ("b", "阻止停止，继续", 340, 180, 160, 44), ("f", "允许结束", 560, 180, 120, 44)],
        edges=[("l", "s"), ("s", "e"), ("e", "c"), ("c", "b"), ("b", "l"), ("c", "f")],
    ),
    fig_turn=("l", "s", "e"), fig_tool=("c", "b", "f"),
    demo=r'''
async def _run():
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
R = demo("s17", lambda: run_async(_run))
print("三次想停时的判定:", R["actions"])
print("→ 前两次被阻止，第三次条件达成才放行。")
''',
    ablation=r'''
async def _run():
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
A = demo("s17.ab", lambda: run_async(_run))
print(f"{'方案':18} {'提前停止次数':>12} {'达上限后给出出口':>16}")
for k, v in A.items():
    print(f"{k:18} {v['条件未达成却停止的次数']:>12} {v['达上限后给出出口']:>16}")
print("\n（零 API：注入判断器，隔离 Stop hook 本身）")
''',
    takeaway="模型不再调工具只代表这一轮想停；目标是否完成，交给另一个模型判断。",
)


# ---------------------------------------------------------------- 前导单元
CELL_ENV = r'''
import ast, builtins, contextlib, difflib, html, importlib.util, inspect, io, json, os, warnings
import pathlib, shutil, sys, threading, time, types
from datetime import datetime

ROOT = pathlib.Path(os.environ["HARNESS_ROOT"]).resolve() if os.environ.get("HARNESS_ROOT") else pathlib.Path.cwd()
while not (ROOT / "vendor" / "learn-claude-code").is_dir() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
VENDOR = ROOT / "vendor" / "learn-claude-code"
PRERUN = __PRERUN__            # 真跑版 False；预跑版 True
STORE = ROOT / "prerun" / "results.json"

# 凭据：.env 优先；缺失时回落到 CODEBUDDY_MODELS_JSON 指向的 models.json（路径在 .env 配置）
if (ROOT / ".env").exists():
    for line in (ROOT / ".env").read_text().splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())
if "MODEL_ID" not in os.environ and os.environ.get("CODEBUDDY_MODELS_JSON"):
    _m = json.loads(pathlib.Path(os.environ["CODEBUDDY_MODELS_JSON"]).read_text())["models"][0]
    os.environ.setdefault("ANTHROPIC_API_KEY", _m["apiKey"])
    os.environ.setdefault("ANTHROPIC_BASE_URL", _m["url"].removesuffix("/v1"))
    os.environ.setdefault("MODEL_ID", _m["id"])
os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)
warnings.filterwarnings("ignore", message=".*IFrame.*")

# notebook 没有交互终端：权限 hook 的 input() 换成脚本化应答，默认拒绝。
# 需要放行的单元自己往 _ANSWERS 里塞 "y"。
_ANSWERS = []
def _scripted_input(prompt=""):
    ans = _ANSWERS.pop(0) if _ANSWERS else "n"
    print(f"{prompt}{ans}")
    return ans
builtins.input = _scripted_input
input = _scripted_input

print("MODEL:", os.environ["MODEL_ID"], "| PRERUN:", PRERUN,
      "| upstream:", (VENDOR / "PINNED_COMMIT").read_text().strip()[:7])
'''

CELL_RUNTIME = r'''
CHAPTERS = {p.name[:3]: p for p in sorted(VENDOR.iterdir()) if p.is_dir() and p.name[:2] in ("s0", "s1")}


def sandbox(tag):
    """非破坏性：demo() 会先 chdir 进来，此时再 rmtree 会把脚下的目录删掉。"""
    sb = ROOT / "sandbox" / tag
    sb.mkdir(parents=True, exist_ok=True)
    if (ROOT / ".env").exists() and not (sb / ".env").exists():
        shutil.copy(ROOT / ".env", sb / ".env")
    if tag in ("s07", "s15"):                      # 上游要求 cwd 里有 skills/
        shutil.copytree(VENDOR / "skills", sb / "skills", dirs_exist_ok=True)
    return sb


def load(tag):
    """chdir 到沙箱后 import vendored 模块：上游在 import 时绑定 WORKDIR。"""
    name = "up_" + tag
    if name in sys.modules:
        sys.modules[name].input = _scripted_input
        return sys.modules[name]
    sb = sandbox(tag)
    old = os.getcwd()
    os.chdir(sb)
    try:
        spec = importlib.util.spec_from_file_location(name, CHAPTERS[tag] / "code.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        # vendored 模块有自己的全局命名空间，input() 会落到 builtins，
        # 而 IPython 每个 cell 都会重置 builtins.input —— 必须逐模块注入。
        for m2 in list(sys.modules.values()):
            f = getattr(m2, "__file__", None)
            if f and str(f).startswith(str(VENDOR)):
                m2.input = _scripted_input
        return mod
    finally:
        os.chdir(old)


@contextlib.contextmanager
def record(mod):
    """不改上游源码：包住 messages.create 与 TOOL_HANDLERS，录下真实轨迹。"""
    trace, turn = [], {"n": 0}
    client = getattr(mod, "client", None)
    orig_create = client.messages.create if client else None
    handlers = getattr(mod, "TOOL_HANDLERS", None)
    orig_handlers = dict(handlers) if handlers else {}

    if client:
        def create(*a, **kw):
            turn["n"] += 1
            r = orig_create(*a, **kw)
            blocks = getattr(r, "content", [])
            trace.append({"kind": "turn", "n": turn["n"],
                          "tools": [b.name for b in blocks if getattr(b, "type", None) == "tool_use"],
                          "text": "".join(getattr(b, "text", "") for b in blocks
                                          if getattr(b, "type", None) == "text")})
            return r
        client.messages.create = create

    if handlers:
        for k, fn in orig_handlers.items():
            def wrap(*a, _k=k, _fn=fn, **kw):
                out = _fn(*a, **kw)
                trace.append({"kind": "tool", "name": _k,
                              "args": str(kw), "out": str(out)})
                return out
            handlers[k] = wrap

    # s01 没有分发表，agent_loop 直接调 run_bash —— 也要录
    orig_bash = getattr(mod, "run_bash", None)
    bash_direct = orig_bash if (orig_bash and not (handlers and "bash" in handlers)) else None
    if bash_direct:
        def bash_wrap(*a, **kw):
            out = bash_direct(*a, **kw)
            trace.append({"kind": "tool", "name": "bash",
                          "args": str(kw) if kw else str(a), "out": str(out)})
            return out
        mod.run_bash = bash_wrap
    try:
        yield trace
    finally:
        if client:
            client.messages.create = orig_create
        if handlers:
            handlers.clear()
            handlers.update(orig_handlers)
        if bash_direct:
            mod.run_bash = orig_bash


def run_async(fn):
    """在独立线程里 asyncio.run —— IPython 自己占着事件循环，不能直接 asyncio.run。"""
    import asyncio, concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(1) as ex:
        return ex.submit(lambda: asyncio.run(fn())).result()


def demo(unit_id, fn):
    """真跑版执行并落盘；预跑版直接读盘。两版共用同一份结果数据。"""
    if PRERUN:
        data = json.loads(STORE.read_text())
        if unit_id not in data:
            raise KeyError(f"预跑数据缺少 {unit_id}，请先跑真跑版")
        print(f"[预跑] {unit_id}")
        return data[unit_id]
    tag = unit_id.split(".")[0]
    sb = ROOT / "sandbox" / tag
    sb.mkdir(parents=True, exist_ok=True)
    old_cwd = os.getcwd()
    os.chdir(sb)          # s01 的 run_bash 用 os.getcwd()，必须在沙箱里跑
    try:
        out = fn()
    finally:
        os.chdir(old_cwd)
    data = json.loads(STORE.read_text()) if STORE.exists() else {}
    data[unit_id] = out
    STORE.parent.mkdir(exist_ok=True)
    STORE.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    return out


def excerpt(tag, *names):
    """按顶层名抽取上游逐字源码；断言片段确实是上游子串。"""
    src = (CHAPTERS[tag] / "code.py").read_text()
    lines = src.splitlines()
    found = {}
    for node in ast.parse(src).body:
        nm = getattr(node, "name", None)
        if nm is None and isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            nm = node.targets[0].id
        if nm in names:
            found[nm] = (node.lineno, node.end_lineno,
                         "\n".join(lines[node.lineno - 1:node.end_lineno]))
        if isinstance(node, ast.ClassDef):
            for sub in node.body:
                key = f"{node.name}.{getattr(sub, 'name', '')}"
                if key in names:
                    found[key] = (sub.lineno, sub.end_lineno,
                                  "\n".join(lines[sub.lineno - 1:sub.end_lineno]))
    missing = [n for n in names if n not in found]
    assert not missing, f"{tag}: 上游找不到 {missing}"
    out = [found[n] for n in names]
    for _, _, code in out:
        assert code in src, f"{tag}: 片段不是上游逐字子串"
    return out


def show_code(tag, *names):
    """把上游片段原样打印出来（带文件与行号），供讲义阅读。"""
    rel = f"vendor/learn-claude-code/{CHAPTERS[tag].name}/code.py"
    for start, end, code in excerpt(tag, *names):
        print(f"# {rel}:{start}-{end}")
        print(code)
        print()
'''



# ---------------------------------------------------------------- 组装
# 机制代码格 ↔ 机制图高亮节点 的对应旁注（代码保持逐字，对应关系放代码外）。
CODE_FIG = {
    "s01": "LLM↔agent_loop 的 client.messages.create · 执行 bash↔run_bash · 工具池↔TOOLS",
    "s02": "分发↔TOOL_HANDLERS · read_file↔run_read · write/edit↔run_edit · 守卫↔safe_path",
    "s03": "闸门1↔DENY_LIST+check_deny_list · 闸门2↔PERMISSION_RULES · 闸门3/执行↔check_permission",
    "s04": "Pre/PostToolUse↔trigger_hooks · 挂接↔register_hook+HOOKS · 日志↔log_hook",
    "s05": "TODO 清单↔TodoManager · todo_write↔run_todo_write",
    "s06": "task↔TASK_TOOL+run_subagent · 子循环↔run_subagent · 父回填↔execute_tool",
    "s07": "目录↔SkillLoader.catalog+build_system_prompt · SKILL.md↔SkillLoader.load",
    "s08": "四层管线↔ContextCompactor.prepare · Step1 结果预算↔ContextCompactor.tool_result_budget",
    "s09": ".memory/↔write_memory_file · 选择↔keyword_memory_selection · 召回↔load_memories",
    "s10": "节点↔Task · 依赖闸门↔can_start · 认领↔claim_task · 解锁↔complete_task",
    "s11": "后台线程↔BackgroundManager.start · 收集↔BackgroundManager.collect · 判定↔should_run_background",
    "s12": "CronJob↔CronJob · 到点↔cron_matches+poll_due_jobs · 队列/交付↔consume_cron_queue",
    "s13": "原子认领↔task_store_lock+claim_task · MessageBus↔MessageBus.send",
    "s14": "权限↔MCP_HOST_POLICY · 前缀↔normalize_mcp_name · 连接↔connect_mcp",
    "s15": "LLM 前处理↔prepare_context+update_context · 记忆提取↔remember_after_turn",
    "s16": "agent()↔ExecutionState.agent · journal key↔WorkflowJournal.key · 缓存↔WorkflowJournal.cached+record",
    "s17": "判断器↔PromptGoalEvaluator.evaluate · 想停/闸门↔GoalController.evaluate_after_turn",
}


def load_chapter(tag):
    """读 tools/chapters/<tag>.py（SOURCE/DEMO/ABLATION）；缺失返回 None 回退旧路径。"""
    p = ROOT / "tools" / "chapters" / f"{tag}.py"
    if not p.exists():
        return None
    import importlib.util
    spec = importlib.util.spec_from_file_location(f"ch_{tag}", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def mechanism_source(u):
    """机制代码格的源码：逐字选段；类方法去缩进成顶层 def（可安全执行、易读）。"""
    parts = []
    for start, end, code in excerpt(u["tag"], *u["names"]):
        rel = f"vendor/learn-claude-code/{CHAPTERS[u['tag']].name}/code.py"
        parts.append(f"# {rel}:{start}-{end}\n{textwrap.dedent(code)}")
    return "\n\n".join(parts)


def mechanism_note(u):
    classes = sorted({n.split(".")[0] for n in u["names"] if "." in n})
    note = f"**代码↔图**：{CODE_FIG[u['tag']]}"
    if classes:
        note += f"。（方法已去缩进为顶层 def，原属 {'、'.join(classes)}）"
    return note


def build(prerun: bool):
    import nbformat as nbf
    from nbformat.v4 import new_notebook, new_markdown_cell, new_code_cell
    import sys
    sys.path.insert(0, str(ROOT))
    from figure_view import figure_html   # 纯函数：预烘焙动图输出，无需模型连接
    cells = []
    md = lambda s: cells.append(new_markdown_cell(s.strip("\n")))
    code = lambda s: cells.append(new_code_cell(s.strip("\n")))

    total = sum(u["minutes"] for u in UNITS) + 8
    main = sum(u["minutes"] for u in UNITS if u["track"] == "主线") + 8
    md(f"""
# Agent Harness：17 个机制，一个循环

上游 [shareAI-lab/learn-claude-code](https://github.com/shareAI-lab/learn-claude-code)，
固定在 commit `{(VENDOR / 'PINNED_COMMIT').read_text().strip()[:7]}`。

**这是{'预跑版：所有演示读 `prerun/results.json`，不联网' if prerun else '真跑版：每个演示现场调模型'}。**
全部真跑，只此一份 `tutorial.ipynb`。

- 全讲 **{total} 分钟**；只讲主线 **{main} 分钟**
- 每单元：机制一句话 → 机制动画 → 关键代码（逐字上游）→ 现场演示 → 消融实验 → 一行结论
- 代码正常显示，讲不讲由主讲人决定；时间紧就跳过代码格，直接看图和消融
- 消融表下方标注「零 API」的单元不调模型，可现场重复任意次
- 术语见 `GLOSSARY.md`，架构决定见 `docs/adr/0001`
""")
    code("""import importlib
import runtime
importlib.reload(runtime)   # 交互重跑时确保拿到最新脚手架
from runtime import *   # client / MODEL / ROOT / record / plain / show_message""")

    md("""
## 读前须知 · 脚手架与代码来源（讲解时只展示本 notebook）

- `from runtime import *` 只提供**脚手架**，不是 harness 机制：
  `client`/`MODEL`（模型连接）、`ROOT`（仓库根）、`record(...)`（包一层录轨迹）、机制本身都在后面的代码格里。
- 全部**真跑**：示例/消融格在顶层直接调用机制入口（如 `agent_loop(msgs)`），用可见的 `contextlib.chdir(沙箱)` 切换工作目录。
- `vendor/learn-claude-code/` 是**只读参照**（固定 commit，见 `PINNED_COMMIT`）。
  每章机制格是上游的**增量精简可执行版**：只写本章新增/改动的符号，复用前面 cell 已跑过的定义；
  首行注释给出上游文件与行号，可对照原文。
- 章末示例/消融**真正调用前面机制格定义的入口**；`record(sys.modules["__main__"])`
  录的就是本 notebook 全局对象，看到的就是跑到的。
- 不使用 `load(...)` 隐式加载隐藏模块；开场调用直接用可见的 `client`/`MODEL`。

## 开场 · 模型 ≠ Agent

**智能来自模型，工程来自 harness。**

`Harness = 工具 + 知识 + 观察 + 动作接口 + 权限`

模型只会输出文本。下面这次调用**不给任何工具**，看它怎么"假装"在干活。
""")
    opening = new_code_cell(r'''
r = client.messages.create(
    model=MODEL, system="You are a coding agent. 始终用中文文本回复。", max_tokens=600,
    messages=[{"role": "user", "content": "列出当前目录的文件，并读出第一个文件的内容。"}])
text = "".join(getattr(b, "text", "") for b in r.content
               if getattr(b, "type", None) == "text")
show_message("assistant", text)
'''.strip("\n"))
    opening.metadata["tags"] = ["experiment"]
    cells.append(opening)
    md("""模型并没有真读目录——没有工具，它只能产文本，给出的命令没人执行。""")

    for u in UNITS:
        tag = u["tag"]
        md(f"""
## {tag} · {u['title']}

`{u['track']}` · {u['minutes']} 分钟

{u['mechanism']}

**机制动画**（单步帧，右侧状态面板随帧变化；可暂停后单步）
{u['extra_md']}
""")
        # 一张图：左＝机制在循环中的位置，右＝该机制真正改变的内容，同帧同步。
        # show_figure 把 SVG 包进 iframe srcdoc（控件脚本生效，可单步/暂停）；
        # 输出预烘焙：打开即见，无需运行该格（重跑仍得相同输出）。
        fig = new_code_cell(f"show_figure({tag!r})")
        fig.metadata["tags"] = ["hide-input"]
        if (ROOT / "images" / "od" / f"{tag}.svg").exists():
            fig.outputs = [nbf.v4.new_output(
                "execute_result",
                data={"text/html": figure_html(tag, root=ROOT),
                      "text/plain": "<IPython.core.display.HTML object>"},
                execution_count=None)]
        cells.append(fig)
        ch = load_chapter(tag)
        if ch is not None:
            # 机制代码格：可执行精简版，真 code cell；demo/消融真调用它。
            mc = new_code_cell(ch.SOURCE)
            mc.metadata["tags"] = ["mechanism"]
            cells.append(mc)
            md(mechanism_note(u))
            dc = new_code_cell(ch.DEMO)
            dc.metadata["tags"] = ["experiment"]
            cells.append(dc)
            if getattr(ch, "DEMO_NOTE", ""):
                md(ch.DEMO_NOTE)
            if getattr(ch, "ABLATION", ""):
                ac = new_code_cell(ch.ABLATION)
                ac.metadata["tags"] = ["experiment"]
                cells.append(ac)
                if getattr(ch, "AB_NOTE", ""):
                    md(ch.AB_NOTE)
        else:
            code(f"show_code({tag!r}, {', '.join(repr(n) for n in u['names'])})")
            code(cell_call(u["demo"], tag, "demo"))
            code(cell_call(u["ablation"], tag, "ab"))
        md(f"**{u['takeaway']}**")

    md("""
## 收尾 · 十七个挂载点，一个循环

空口说"它们挂在同一个循环上"不算数。下面直接在 s15 的源码里点名每个机制的符号，
打印它出现的行号——这张表是代码算出来的。
""")
    code(r'''
src = (VENDOR / "s15_integrated_harness" / "code.py").read_text().splitlines()
MOUNTS = {
    "s01 循环": "while True", "s02 分发": "def assemble_tool_pool",
    "s03 权限": "def permission_hook", "s04 Hook": "def trigger_hooks",
    "s05 计划": "rounds_since_todo", "s06 子 agent": "def spawn_subagent",
    "s07 技能": "def load_skill", "s08 压缩": "def prepare_context",
    "s09 记忆": "def remember_after_turn", "s10 任务": "def claim_task",
    "s11 后台": "def collect_background_results", "s12 定时": "def consume_cron_queue",
    "s13 团队": "class MessageBus", "s14 MCP": "def connect_mcp",
}
hits = {}
for name, needle in MOUNTS.items():
    lines = [i + 1 for i, l in enumerate(src) if needle in l]
    hits[name] = lines[0] if lines else None
print(f"{'机制':16} {'在 s15 源码中的行号':>20}")
for name, ln in hits.items():
    print(f"{name:16} {str(ln) if ln else '未找到':>20}")
print(f"\n{sum(1 for v in hits.values() if v)}/{len(hits)} 个机制出现在同一个文件里。")
print("注意 s03 的闸门到 s15 已经叫 permission_hook——权限本身也挂到了 s04 的 hook 上。")
''')
    md("""
**十七章不是十七个系统，是同一个 `while True` 上的十七个挂载点。**

完整上游代码在 `vendor/learn-claude-code/`（commit 见 `PINNED_COMMIT`），可逐字对照。
""")

    nb = new_notebook(cells=cells, metadata={
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python"},
    })
    out = ROOT / ("tutorial-prerun.ipynb" if prerun else "tutorial.ipynb")
    nbf.write(nb, out)
    print("written", out.name, len(cells), "cells")


def split_experiment(src, tag, kind):
    """把 `def _run(): ...` 与后面的调用/打印拆开。"""
    fname = f"{kind}_{tag}"
    m = re.search(r"^(R|A) = demo\(", src, re.M)
    assert m, f"{tag}.{kind}: 找不到 demo() 调用行"
    body, tail = src[:m.start()], src[m.start():]
    body = body.replace("def _run():", f"def {fname}():", 1)
    tail = tail.replace(f"demo(\"{tag}\", _run)", f"demo(\"{tag}\", experiments.{fname})")
    tail = tail.replace(f"demo(\"{tag}.ab\", _run)", f"demo(\"{tag}.ab\", experiments.{fname})")
    tail = tail.replace("lambda: run_async(_run)", f"lambda: run_async(experiments.{fname})")
    return body.rstrip() + "\n", tail.strip()


def cell_call(src, tag, kind):
    _, tail = split_experiment(src, tag, kind)
    return tail


def write_experiments():
    parts = ['"""实验体：每个单元的演示与消融。',
             '',
             '这些是测量代码，不是 harness 原理，所以不放进 notebook 的代码格。',
             'notebook 里只留 `R = demo("sNN", experiments.demo_sNN)` 加几行结果打印。',
             '"""',
             'from runtime import *',
             'import runtime',
             '']
    for u in UNITS:
        for kind, key in (("demo", "demo"), ("ab", "ablation")):
            body, _ = split_experiment(u[key], u["tag"], kind)
            parts.append(body)
    (ROOT / "experiments.py").write_text("\n".join(parts))
    print("written experiments.py")


def build_script():
    """（已停用，不再随构建调用）原从 UNITS 生成 SCRIPT.md 讲者稿件。
    现已被 scripts/ 下每章一份的问题驱动讲解提纲取代；整场时间轴见 README.md。"""
    total = sum(u["minutes"] for u in UNITS) + 8
    main = sum(u["minutes"] for u in UNITS if u["track"] == "主线") + 8
    L = [
        "# 讲者稿件", "",
        f"全讲 **{total} 分钟**（含开场/收尾各 4 分钟）；只讲主线 **{main} 分钟**。", "",
        "## 每单元的固定节拍（下面不再重复）", "",
        "1. **[讲 60s]** 念机制一句话。",
        "2. **[图 30s]** 机制动画默认自动循环。要逐步讲就按 ⏸ 暂停，再用 ◀ / ▶ 单步；右下角显示当前步/总步数。",
        "3. **[跑 60–120s]** 执行演示格，让听众看输出，不要念代码。",
        "4. **[消融 60s]** 执行消融格，只念表格里的两个数字，问一句：差别从哪来？",
        "5. **[收 15s]** 念一行结论。", "",
        "代码格正常显示，讲不讲由你决定。全真跑，只此一份。", "",
        "## 时间轴", "",
        "| 单元 | 主题 | 分钟 | 线 | 演示 | 消融 |",
        "|---|---|---|---|---|---|",
        "| 开场 | 模型 ≠ Agent | 4 | 主线 | 无工具时模型假装调用 | — |",
    ]
    for u in UNITS:
        live = "调模型" if u["tag"] in ("s01","s02","s03","s04","s05","s06","s07","s09","s15") else "零 API"
        abl = "调模型" if u["tag"] in ("s01","s02","s09") else "零 API"
        L.append(f"| {u['tag']} | {u['title']} | {u['minutes']} | {u['track']} | {live} | {abl} |")
    L += ["| 收尾 | 挂载点普查 | 4 | 主线 | — | 零 API |", "", "---", "",
          "## 开场（4 分钟，主线）", "",
          "立论：**智能来自模型，工程来自 harness**。`Harness = 工具 + 知识 + 观察 + 动作接口 + 权限`。",
          "演示：不给工具，模型照样\"列出\"目录——但什么都没执行。", "", "---", ""]
    for u in UNITS:
        L += [f"## {u['tag']} · {u['title']}（{u['minutes']} 分钟，{u['track']}）", "",
              f"**[讲]** {u['mechanism']}", "",
              f"**[收]** {u['takeaway']}", "", "---", ""]
    L += ["## 收尾（4 分钟，主线）", "",
          "跑挂载点普查格：14 个机制的符号在 s15 同一个文件里的行号。",
          "收束：**十七章不是十七个系统，是同一个 while True 上的十七个挂载点。**", ""]
    (ROOT / "SCRIPT.md").write_text("\n".join(L))
    print("written SCRIPT.md")


if __name__ == "__main__":
    write_experiments()
    build(False)
