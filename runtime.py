"""教程运行时脚手架：环境、加载 vendored 上游、记录轨迹、真跑/预跑切换。

这里的东西都不是 harness 原理，所以不放进 notebook 的代码格。
notebook 只 `from runtime import *`，其余代码格一律是 harness 本身。
"""

import ast, builtins, contextlib, difflib, html, importlib.util, inspect, io, json, os, warnings
import pathlib, shutil, sys, threading, time, types
from datetime import datetime

ROOT = pathlib.Path.cwd()
while ROOT.name != "learn_harness" and ROOT != ROOT.parent:
    ROOT = ROOT.parent
VENDOR = ROOT / "vendor" / "learn-claude-code"
PRERUN = False            # 真跑版 False；预跑版 True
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
    """
    import html as _html
    import re as _re
    from IPython.display import HTML
    p = ROOT / "images" / "od" / f"{tag}.svg"
    if not p.exists():
        raise FileNotFoundError(f"缺少机制图 {p}")
    svg = p.read_text()
    vb = _re.search(r'viewBox="([^"]+)"', svg).group(1).split()
    w, h = float(vb[2]), float(vb[3]) + 40      # +40 是控件条
    # srcdoc 是 HTML 文档：必须包一层 html/body，否则 SVG 被当成内联元素，
    # 脚本里的 documentElement 会是 <html>，拿不到 SMIL 时钟。
    doc = ('<!doctype html><html><head><meta charset="utf-8">'
           '<style>html,body{margin:0;padding:0;background:#fff}'
           'svg{display:block;width:100%;height:auto}</style></head><body>'
           + svg + '</body></html>')
    return HTML(
        f'<iframe srcdoc="{_html.escape(doc, quote=True)}" '
        f'style="width:100%;max-width:{int(w*scale)}px;height:{int(h*scale)}px;'
        f'border:1px solid #e2e8f0;border-radius:8px;background:#fff"></iframe>')
