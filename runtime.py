"""教程运行时脚手架：环境、加载 vendored 上游、记录轨迹、真跑/预跑切换。

这里的东西都不是 harness 原理，所以不放进 notebook 的代码格。
notebook 只 `from runtime import *`，其余代码格一律是 harness 本身。
"""

import ast, builtins, contextlib, difflib, html, importlib.util, inspect, io, json, linecache, os, re, warnings
import pathlib, shutil, sys, threading, time, types
from datetime import datetime

# 仓库根：HARNESS_ROOT 环境变量可显式指定；否则从 cwd 向上找 vendor 标记，
# 不依赖目录名（克隆成任何名字都能跑）。
ROOT = pathlib.Path(os.environ["HARNESS_ROOT"]).resolve() if os.environ.get("HARNESS_ROOT") else pathlib.Path.cwd()
while not (ROOT / "vendor" / "learn-claude-code").is_dir() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
VENDOR = ROOT / "vendor" / "learn-claude-code"
PRERUN = False            # 真跑版 False；预跑版 True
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

# 共享脚手架：机制代码格直接用 client/MODEL，不必每章重复建连接 boilerplate。
from anthropic import Anthropic  # noqa: E402
if "MODEL_ID" not in os.environ:
    raise RuntimeError("缺少模型配置：请复制 .env.example 为 .env 并填写 "
                       "ANTHROPIC_API_KEY / MODEL_ID / ANTHROPIC_BASE_URL，"
                       "或设置 CODEBUDDY_MODELS_JSON 指向凭据文件")
client = Anthropic(base_url=os.getenv("ANTHROPIC_BASE_URL"))
MODEL = os.environ["MODEL_ID"]


def plain(c):
    """消息内容的可打印形式：str 原样返回，block 列表转成普通 dict 列表。"""
    if isinstance(c, str):
        return c
    out = []
    for b in c:
        d = {}
        for k in ("type", "text", "name", "input", "content"):
            v = b.get(k) if isinstance(b, dict) else getattr(b, k, None)
            if v is not None:
                d[k] = v
        out.append(d)
    return out


_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_ROLE_COLOR = {"assistant": "#2563eb", "user": "#d97706", "system": "#7c3aed"}
_TYPE_COLOR = {"tool_use": "#7c3aed", "tool_result": "#16a34a", "text": "#334155"}


def _clip_body(s, limit=1500, head=240):
    """超长正文只留可读骨架＋截断标记（与机制图 clip 同口径）。

    填充文件/整段历史这类教学填充物不该灌满讲义输出：同字符超长串、同文本重复行
    先压缩成「样例＋真实次数」，仍超长的再留头部＋截断标记。全文仍在 messages 里，
    消融格统计的也是压缩前的真实字符数。
    """
    s = str(s)
    s = re.sub(r"(.)\1{59,}", lambda m: m.group(1) * 30 + f"…(×{len(m.group(0))})", s)
    s = re.sub(r"(?m)^([^\n]{1,80})\n(?:\1\n){9,}\1?",
               lambda m: m.group(1) + "\n" + m.group(1) +
                         f"\n…(同一行共 {len(m.group(0).splitlines())} 次)\n", s)
    if len(s) <= limit:
        return s
    return s[:head] + f"\n… (+{len(s) - head} 字符已截断，全文在 messages)"


def _message_html(role, content, channel="main"):
    """一条 message 的 HTML 片段：role 彩色标签，block 按类型着色、真实换行＋缩进。"""
    import html as _html
    color = _ROLE_COLOR.get(role, "#64748b")
    label = f"{role} · 子agent" if channel == "sub" else role
    parts = [f'<div style="margin:6px 0 2px;font-weight:600;color:{color}">── {label} ──</div>']
    c = plain(content)
    if isinstance(c, str):
        blocks = [{"type": "text", "text": c}]
    else:
        blocks = c
    for b in blocks:
        t = b.get("type") or "text"
        tc = _TYPE_COLOR.get(t, "#64748b")
        if t == "tool_use":
            body = f'[tool_use] {b.get("name")} ' + _clip_body(json.dumps(b.get("input", {}), ensure_ascii=False))
        elif t == "tool_result":
            body = "[tool_result]\n" + _clip_body(_ANSI.sub("", str(b.get("content", ""))))
        else:
            body = _clip_body(_ANSI.sub("", str(b.get("text", ""))))
        esc = _html.escape(body)
        parts.append(f'<pre style="margin:0 0 0 14px;padding:6px 8px;background:#f8fafc;'
                     f'border-left:3px solid {tc};white-space:pre-wrap;font-size:12px">{esc}</pre>')
    return "".join(parts)


_COLUMNS = None  # 活跃的两栏会话：{"main": [html…], "sub": [html…], "did": display_id}


def _columns_html(sess):
    titles = sess.get("titles") or ("主 agent", "子 agent（subagent）")
    def col(title, items):
        body = "".join(items) or '<div style="color:#94a3b8;font-size:12px;padding:6px">（暂无消息）</div>'
        return (f'<div style="flex:1;min-width:0;border:1px solid #e2e8f0;border-radius:8px;padding:8px">'
                f'<div style="font-weight:700;color:#0f172a;border-bottom:1px solid #e2e8f0;'
                f'padding-bottom:4px;margin-bottom:6px">{title}</div>{body}</div>')
    return ('<div style="display:flex;gap:12px;align-items:flex-start">'
            + col(titles[0], sess["main"]) + col(titles[1], sess["sub"]) + '</div>')


@contextlib.contextmanager
def message_columns(titles=None):
    """两栏消息显示：默认左栏主 agent、右栏子 agent；titles 可定制栏标题（如 s13 的两个队友）。
    消息到达即增量更新同一块输出。

    上下文内 show_message 按 channel 归栏；退出后恢复逐条显示。
    """
    global _COLUMNS
    from IPython.display import HTML, display
    sess = {"main": [], "sub": [], "did": None, "titles": titles}
    prev = _COLUMNS
    _COLUMNS = sess
    try:
        handle = display(HTML(_columns_html(sess)), display_id=True)
        sess["did"] = handle.display_id
        yield
    finally:
        _COLUMNS = prev


def show_message(role, content, channel="main"):
    """把一条 message 渲染成可读富文本；message_columns() 上下文内按 channel 归入两栏。"""
    from IPython.display import HTML, display, update_display
    frag = _message_html(role, content, channel)
    if _COLUMNS is not None:
        _COLUMNS.setdefault(channel, []).append(frag)
        update_display(HTML(_columns_html(_COLUMNS)), display_id=_COLUMNS["did"])
    else:
        display(HTML(frag))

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


def load_chapters(upto):
    """把 s01..upto 各章 notebook 的机制格按序 exec 进调用者全局（零 API）。

    拆分后的 tutorial：每章一个 sNN.ipynb。只载入带 mechanism 标签的定义格，
    不跑演示/消融格。exec 进调用者全局 ⇒ 与原单 notebook 相同的单命名空间：
    晚绑定、猴子补丁、record(sys.modules["__main__"]) 全部照旧。
    """
    g = inspect.currentframe().f_back.f_globals
    for i in range(1, int(upto[1:]) + 1):
        tag = f"s{i:02d}"
        # 章节文件名与上游目录同名：sNN_<主题>.ipynb
        nb = json.loads((ROOT / f"{CHAPTERS[tag].name}.ipynb").read_text())
        for c in nb["cells"]:
            if c["cell_type"] == "code" and "mechanism" in c.get("metadata", {}).get("tags", []):
                src = "".join(c["source"])
                fname = f"{tag}.ipynb:mechanism"
                # 像 IPython 一样登记 linecache，载入的函数也能 inspect.getsource
                linecache.cache[fname] = (len(src), None, src.splitlines(keepends=True), fname)
                exec(compile(src, fname, "exec"), g)


@contextlib.contextmanager
def record(mod):
    """不改上游源码：包住 messages.create 与 TOOL_HANDLERS，录下真实轨迹。"""
    trace, turn = [], {"n": 0}
    client = getattr(mod, "client", None)
    orig_create = client.messages.create if client else None
    # 不同章节把 handler 放在不同的全局里：
    #   s02-s14 TOOL_HANDLERS；s06 子 agent 用 SUB_HANDLERS（import 时的副本）；
    #   s15 每次调用现组 dict(BUILTIN_HANDLERS)。只包 TOOL_HANDLERS 会漏掉后两者。
    handler_dicts = []
    for attr in ("TOOL_HANDLERS", "BASE_HANDLERS", "SUB_HANDLERS", "BUILTIN_HANDLERS"):
        d = getattr(mod, attr, None)
        if isinstance(d, dict) and d:
            handler_dicts.append((d, dict(d)))
    handlers = getattr(mod, "TOOL_HANDLERS", None)
    orig_handlers = dict(handlers) if handlers else {}

    if client:
        def create(*a, **kw):
            turn["n"] += 1
            msgs = kw.get("messages") or (a[0] if a and isinstance(a[0], list) else [])
            # 模型这一轮「看到」的状态：条数与字符数，图示右侧的文本变化面板要用
            seen = [len(msgs), sum(len(str(m.get("content", ""))) for m in msgs)]
            system_chars = len(str(kw.get("system", "")))
            r = orig_create(*a, **kw)
            blocks = getattr(r, "content", [])
            trace.append({"kind": "turn", "n": turn["n"],
                          "tools": [b.name for b in blocks if getattr(b, "type", None) == "tool_use"],
                          "text": "".join(getattr(b, "text", "") for b in blocks
                                          if getattr(b, "type", None) == "text"),
                          "seen": seen, "system_chars": system_chars})
            return r
        client.messages.create = create

    seen = set()
    for d, orig in handler_dicts:
        for k, fn in orig.items():
            if id(fn) in seen:
                continue
            seen.add(id(fn))
            def wrap(*a, _k=k, _fn=fn, **kw):
                out = _fn(*a, **kw)
                trace.append({"kind": "tool", "name": _k,
                              "args": str(kw) if kw else str(a), "out": str(out),
                              "args_len": len(str(kw) if kw else str(a)),
                              "out_len": len(str(out))})
                return out
            d[k] = wrap

    # s01 没有分发表，agent_loop 直接调 run_bash —— 也要录
    orig_bash = getattr(mod, "run_bash", None)
    bash_direct = orig_bash if (orig_bash and not handler_dicts) else None
    if bash_direct:
        def bash_wrap(*a, **kw):
            out = bash_direct(*a, **kw)
            trace.append({"kind": "tool", "name": "bash",
                          "args": str(kw) if kw else str(a), "out": str(out),
                          "args_len": len(str(kw) if kw else str(a)),
                          "out_len": len(str(out))})
            return out
        mod.run_bash = bash_wrap
    try:
        yield trace
    finally:
        if client:
            client.messages.create = orig_create
        for d, orig in handler_dicts:
            d.clear()
            d.update(orig)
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


def show_figure(tag, scale=1.0):
    """把机制动画作为可交互文档显示：◀ 上一步 / 下一步 ▶ / 暂停。

    画图与控件都在 SVG 文件里（tools/add_figure_controls.py 注入），
    这里只负责把它作为 iframe 文档加载——脚本才会执行。
    同一文件用 <img> 引用时脚本被忽略，仍是自动循环。
    HTML 封装与生成器共用 figure_view.figure_html（纯函数，无副作用）。
    """
    from IPython.display import HTML
    from figure_view import figure_html
    return HTML(figure_html(tag, scale, ROOT))
