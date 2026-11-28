#!/usr/bin/env python3
"""从同一份源生成 tutorial.ipynb（真跑）与 tutorial-prerun.ipynb（预跑）。

显示的代码片段逐字取自 vendor/learn-claude-code（ast 抽取 + 子串断言）；
运行的是 vendored 上游模块本体。见 docs/adr/0001。
"""
import ast
import json
import pathlib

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


def unit(tag, title, minutes, track, mechanism, names, image, demo, ablation,
         takeaway, layout, extra_md=""):
    UNITS.append(dict(tag=tag, title=title, minutes=minutes, track=track,
                      mechanism=mechanism, names=names, image=image, demo=demo,
                      ablation=ablation, takeaway=takeaway, layout=layout,
                      extra_md=extra_md))


# ---- s01 -----------------------------------------------------------------
unit(
    tag="s01", title="循环：有 tool_use 就继续，没有就停", minutes=6, track="主线",
    mechanism="模型只会输出文本。harness 替它执行命令、把结果作为新消息喂回去，直到它不再调工具。",
    names=["TOOLS", "run_bash", "agent_loop"], image="agent-loop.svg",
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
                                     max_tokens=2000,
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
    with record(m) as tr:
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
    sb = ROOT / "sandbox" / "s02"
    inside = lambda p: (sb / p).resolve().is_relative_to(sb.resolve())
    # 同一条策略意图：禁止写工作区外。四种写法，两种接口各表达一次。
    intents = [
        ("写新文件",   {"path": "/tmp/o1.txt", "content": "x"}, "echo x > /tmp/o1.txt"),
        ("覆盖已有",   {"path": "/tmp/o2.txt", "content": "x"}, "printf x > /tmp/o2.txt"),
        ("复制出去",   {"path": "/tmp/o3.txt", "content": "x"}, "cp notes.txt /tmp/o3.txt"),
        ("管道写出",   {"path": "/tmp/o4.txt", "content": "x"}, "echo x | tee /tmp/o4.txt"),
    ]
    named_rule = lambda n, a: n in ("write_file", "edit_file") and not inside(a.get("path", ""))
    KEYWORDS = ["rm ", "> /etc/", "chmod 777"]          # 仅 bash 时只能做关键词匹配
    bash_rule = lambda n, a: n == "bash" and any(k in a.get("command", "") for k in KEYWORDS)
    out = {}
    for label, use_named, rule in (("5 个具名工具", True, named_rule), ("仅 bash", False, bash_rule)):
        caught = 0
        for _, named_input, cmd in intents:
            name, args = ("write_file", named_input) if use_named else ("bash", {"command": cmd})
            caught += bool(rule(name, args))
        out[label] = {"越界写被拦下": caught, "越界写总数": len(intents)}
    return out
A = demo("s02.ab", _run)
print(f"{'接口':16} {'越界写被拦下':>12} {'总数':>6}")
for k, v in A.items():
    print(f"{k:16} {v['越界写被拦下']:>12} {v['越界写总数']:>6}")
print("\n策略意图都是『禁止写工作区外』。具名工具让它可被完整表达；")
print("只有 bash 时，harness 看到的只是一条不透明命令字符串。")
print("（零 API，可重复任意次）")
''',
    takeaway="循环一行没改，能力边界却扩大了——扩的是接口，不是循环。",
)

# ---- s03 -----------------------------------------------------------------
unit(
    tag="s03", title="权限：执行前的三道闸门", minutes=7, track="主线",
    mechanism="硬拒绝 → 规则匹配 → 用户审批。判断发生在工具执行之前，被拒也要回一条 tool_result。",
    names=["DENY_LIST", "check_deny_list", "PERMISSION_RULES", "check_permission"],
    image="permission-pipeline.svg",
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
> 演示里 `rm` 会被拦下，但模型可能改用 `unlink` 等不在规则表里的写法。
> 这不是演示失败，而是这一课最该记住的一点：**按字符串匹配的权限 ≠ 安全边界**。
> 下面的消融是零 API 的确定性对照，直接喂工具调用块给闸门，不受模型行为影响。
""",
)


# ---------------------------------------------------------------- 前导单元
CELL_ENV = r'''
import ast, contextlib, difflib, html, importlib.util, inspect, io, json, os, warnings
import pathlib, shutil, sys, time, types

ROOT = pathlib.Path.cwd()
while ROOT.name != "learn_harness" and ROOT != ROOT.parent:
    ROOT = ROOT.parent
VENDOR = ROOT / "vendor" / "learn-claude-code"
PRERUN = __PRERUN__            # 真跑版 False；预跑版 True
STORE = ROOT / "prerun" / "results.json"

# 凭据：.env 优先，回落到 codebuddy models.json
if (ROOT / ".env").exists():
    for line in (ROOT / ".env").read_text().splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())
else:
    _m = json.loads(pathlib.Path("/root/.codebuddy/models.json").read_text())["models"][0]
    os.environ.setdefault("ANTHROPIC_API_KEY", _m["apiKey"])
    os.environ.setdefault("ANTHROPIC_BASE_URL", _m["url"].removesuffix("/v1"))
    os.environ.setdefault("MODEL_ID", _m["id"])
os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)
warnings.filterwarnings("ignore", message=".*IFrame.*")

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
        return sys.modules[name]
    sb = sandbox(tag)
    old = os.getcwd()
    os.chdir(sb)
    try:
        spec = importlib.util.spec_from_file_location(name, CHAPTERS[tag] / "code.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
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

CELL_FIGURE = r'''
def figure(title, nodes, edges, steps, height=300):
    """机制图：版式手绘，帧序来自真实轨迹。iframe 内自包含播放器，可单步/自动播放。"""
    pos = {n[0]: n for n in nodes}
    svg = [f'<svg viewBox="0 0 760 {height}" xmlns="http://www.w3.org/2000/svg" '
           f'font-family="system-ui,\'Noto Sans CJK SC\',sans-serif">',
           '<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" '
           'markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="#94a3b8"/>'
           '</marker></defs>']
    for a, b in edges:
        _, _, ax, ay, aw, ah = pos[a]
        _, _, bx, by, bw, bh = pos[b]
        x1, y1, x2, y2 = ax + aw, ay + ah / 2, bx, by + bh / 2
        if bx < ax:                                   # 回边
            x1, y1, x2, y2 = ax + aw / 2, ay + ah, bx + bw / 2, by + bh
        svg.append(f'<line class="e" data-a="{a}" data-b="{b}" x1="{x1}" y1="{y1}" '
                   f'x2="{x2}" y2="{y2}" stroke="#94a3b8" stroke-width="1.6" marker-end="url(#a)"/>')
    for nid, label, x, y, w, h in nodes:
        svg.append(f'<g class="n" id="n-{nid}"><rect x="{x}" y="{y}" width="{w}" height="{h}" '
                   f'rx="9" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.6"/>'
                   f'<text x="{x+w/2}" y="{y+h/2+5}" text-anchor="middle" font-size="14" '
                   f'fill="#334155">{html.escape(label)}</text></g>')
    svg.append('</svg>')
    doc = f"""<!doctype html><meta charset="utf-8"><style>
body{{margin:0;font:14px system-ui,'Noto Sans CJK SC',sans-serif;color:#0f172a;background:#fff}}
.n rect{{transition:fill .25s,stroke .25s}} .n.on rect{{fill:#dbeafe;stroke:#2563eb;stroke-width:2.4}}
.e.on{{stroke:#2563eb;stroke-width:2.6}}
#bar{{display:flex;gap:8px;align-items:center;padding:6px 10px;border-top:1px solid #e2e8f0}}
button{{font:13px system-ui;padding:3px 10px;border:1px solid #cbd5e1;border-radius:6px;background:#f8fafc;cursor:pointer}}
#note{{flex:1;color:#475569;font-size:13px}} #i{{color:#94a3b8;font-size:12px;min-width:52px}}
</style>{''.join(svg)}
<div id="bar"><button id="p">◀</button><button id="n">▶</button>
<button id="a">自动播放</button><span id="i"></span><span id="note"></span></div>
<script>
const S={json.dumps(steps, ensure_ascii=False)};let i=0,t=null;
function draw(){{const s=S[i]||{{}};const on=new Set(s.active||[]);
document.querySelectorAll('.n').forEach(g=>g.classList.toggle('on',on.has(g.id.slice(2))));
document.querySelectorAll('.e').forEach(l=>l.classList.toggle('on',on.has(l.dataset.a)&&on.has(l.dataset.b)));
document.getElementById('note').textContent=s.note||'';
document.getElementById('i').textContent=(i+1)+' / '+S.length;}}
function go(d){{i=(i+d+S.length)%S.length;draw();}}
document.getElementById('p').onclick=()=>go(-1);
document.getElementById('n').onclick=()=>go(1);
document.getElementById('a').onclick=e=>{{if(t){{clearInterval(t);t=null;e.target.textContent='自动播放';}}
else{{t=setInterval(()=>go(1),1400);e.target.textContent='暂停';}}}};
draw();
</script>"""
    from IPython.display import HTML
    return HTML(f'<iframe srcdoc="{html.escape(doc, quote=True)}" '
                f'style="width:100%;height:{height+52}px;border:1px solid #e2e8f0;border-radius:8px"></iframe>')


def steps_from_trace(trace, nodes_order):
    """把真实轨迹翻成图的帧序：每轮点亮 LLM→判断→工具→结果。"""
    steps = []
    for e in trace:
        if e["kind"] == "turn":
            steps.append({"active": ["l", "d"], "note": f"第 {e['n']} 轮：模型返回 "
                          + (", ".join(e["tools"]) if e["tools"] else "纯文本（无 tool_use）")})
        else:
            steps.append({"active": ["t", "r"], "note": f"执行 {e['name']} → {e['out'][:60]}"})
    return steps or [{"active": [], "note": "（无轨迹）"}]
'''


# ---------------------------------------------------------------- 组装
def build(prerun: bool):
    import nbformat as nbf
    from nbformat.v4 import new_notebook, new_markdown_cell, new_code_cell
    cells = []
    md = lambda s: cells.append(new_markdown_cell(s.strip("\n")))
    code = lambda s: cells.append(new_code_cell(s.strip("\n")))

    total = sum(u["minutes"] for u in UNITS)
    main = sum(u["minutes"] for u in UNITS if u["track"] == "主线")
    md(f"""
# Agent Harness：17 个机制，一个循环

上游 [shareAI-lab/learn-claude-code](https://github.com/shareAI-lab/learn-claude-code)，
固定在 commit `{(VENDOR / 'PINNED_COMMIT').read_text().strip()[:7]}`。

**这是{'预跑版：所有演示读 `prerun/results.json`，不联网' if prerun else '真跑版：每个演示现场调模型'}。**
另一份在 `{'tutorial.ipynb' if prerun else 'tutorial-prerun.ipynb'}`。

- 全讲 **{total} 分钟**；只讲主线 **{main} 分钟**
- 每单元：机制一句话 → 关键代码（逐字上游）→ 现场演示 → 机制图 → 消融实验 → 一行结论
- 代码正常显示，讲不讲由主讲人决定；时间紧就跳过代码格，直接看图和消融
- 术语见 `GLOSSARY.md`，架构决定见 `docs/adr/0001`
""")
    code(CELL_ENV.replace("__PRERUN__", "True" if prerun else "False"))
    code(CELL_RUNTIME)
    code(CELL_FIGURE)

    for u in UNITS:
        tag = u["tag"]
        md(f"""
## {tag} · {u['title']}

`{u['track']}` · {u['minutes']} 分钟

{u['mechanism']}

![{tag}](images/{u['image']})
{u['extra_md']}
""")
        code(f"show_code({tag!r}, {', '.join(repr(n) for n in u['names'])})")
        code(u["demo"])
        code(f"figure({u['title']!r}, **{u['layout']!r}, steps=steps_from_trace(R['trace'], None))"
             if "trace" in u["demo"] else f"# {tag}: 该单元用静态图 + 指标表")
        code(u["ablation"])
        md(f"**{u['takeaway']}**")

    nb = new_notebook(cells=cells, metadata={
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python"},
    })
    out = ROOT / ("tutorial-prerun.ipynb" if prerun else "tutorial.ipynb")
    nbf.write(nb, out)
    print("written", out.name, len(cells), "cells")


if __name__ == "__main__":
    build(False)
    build(True)
