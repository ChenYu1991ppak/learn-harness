#!/usr/bin/env python3
"""从真实轨迹渲染「messages 逐条增长」时间线。

每一帧新增一条消息：user 提问 → assistant(tool_use) → tool_result → ... → assistant 最终回答。
内容取自 prerun/results.json 的真实运行，不是手写剧本。
"""
import html
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "images" / "od"
STEP = 1.5

INK, MUTED, FAINT, LINE, PAPER = "#0f172a", "#64748b", "#94a3b8", "#e2e8f0", "#f8fafc"
ROLE = {
    "user": ("user", "#2563eb", "#dbeafe"),
    "tool_use": ("assistant · tool_use", "#7c3aed", "#ede9fe"),
    "tool_result": ("user · tool_result", "#059669", "#d1fae5"),
    "text": ("assistant · text", "#7c3aed", "#ede9fe"),
}
FONT = "system-ui,'Noto Sans CJK SC','PingFang SC','Microsoft YaHei',sans-serif"
MONO = "'SF Mono','JetBrains Mono',ui-monospace,monospace"
MAX_CARDS = 24


def tw(text, size=13):
    return sum(size if ord(c) > 0x2E80 else size * 0.55 for c in text)


def clip(text, limit=470):
    out, cur = "", 0
    for ch in text:
        w = 13 if ord(ch) > 0x2E80 else 7.2
        if cur + w > limit:
            return out.rstrip() + "…"
        out, cur = out + ch, cur + w
    return out


def cmd_of(args):
    """从记录下来的 args 里取出命令原文：优先 literal_eval 解析 kwargs/位置参数。"""
    import ast as _ast
    try:
        v = _ast.literal_eval(str(args))
    except Exception:
        return one_line(args, 100)
    if isinstance(v, dict):
        for k in ("command", "cmd", "path", "prompt"):
            if k in v:
                return str(v[k])
        return str(next(iter(v.values()), ""))
    if isinstance(v, (tuple, list)) and v:
        return str(v[0])
    return str(v)


def one_line(s, n=110):
    s = re.sub(r"\s+", " ", str(s)).strip()
    return s[:n] + ("…" if len(s) > n else "")


def messages_from(trace, prompt):
    """把轨迹翻成 messages 序列，tool_use 卡显示**实际命令**而不是工具名。"""
    msgs = [("user", one_line(prompt, 120))]
    pending = []                      # 本轮 tool 事件的 args，按顺序配给 tool_use

    def flush_tool_use(tools, n):
        """把第 n 个 tool_use 与随后 tool 事件的 args 配对。"""
        for k, name in enumerate(tools):
            arg = pending[k][1] if k < len(pending) else ""
            msgs.append(("tool_use", one_line(f"{name}: {arg}", 110)
                         if arg else f"{name}:"))

    i = 0
    while i < len(trace):
        e = trace[i]
        if e["kind"] == "turn":
            tools = e.get("tools") or []
            if tools:
                # 收集紧跟其后的 tool 事件，作为这一轮的命令与结果
                j, pending = i + 1, []
                while j < len(trace) and trace[j]["kind"] == "tool":
                    pending.append((trace[j]["name"], one_line(cmd_of(trace[j].get("args") or ""), 100)))
                    j += 1
                for k, name in enumerate(tools):
                    arg = pending[k][1] if k < len(pending) else ""
                    msgs.append(("tool_use", one_line(f"{name}: {arg}", 108)
                                 if arg else f"{name}"))
                # 同一条 assistant 消息里 N 个 tool_use，随后一条 user 消息里 N 个 tool_result
                for name, _ in pending:
                    out = next((trace[k].get("out") for k in range(i + 1, j)
                                if trace[k].get("name") == name), "")
                    msgs.append(("tool_result", one_line(out or "(no output)", 110)))
                i = j
                continue
            if (e.get("text") or "").strip():
                msgs.append(("text", one_line(e["text"], 150)))
        elif e["kind"] == "tool":
            msgs.append(("tool_result", one_line(e.get("out", ""), 110) or "(no output)"))
        else:
            note = e.get("text") or f"{e.get('name','')} → {e.get('out','')}"
            msgs.append(("tool_use", one_line(note, 120)))
        i += 1
    return msgs


def build(tag, title, prompt, trace):
    msgs = messages_from(trace, prompt)[:MAX_CARDS]
    n = len(msgs)
    total = n * STEP
    card_h, gap, top = 46, 10, 92
    H = top + n * (card_h + gap) + 66

    def frames(hit):
        key = ";".join(f"{i/n:.4f}" for i in range(n + 1))
        val = ";".join("1" if i in hit else "0" for i in range(n + 1))
        return (f'<animate attributeName="opacity" calcMode="discrete" dur="{total:.2f}s" '
                f'repeatCount="indefinite" keyTimes="{key}" values="{val}"/>')

    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 {H}" '
         f'font-family="{FONT}">',
         f'<rect width="760" height="{H}" fill="{PAPER}"/>',
         '<defs><filter id="sh" x="-10%" y="-15%" width="120%" height="140%">'
         '<feDropShadow dx="0" dy="1.4" stdDeviation="2" flood-color="#0f172a" '
         'flood-opacity="0.08"/></filter>'
         '<linearGradient id="bar" x1="0" x2="1"><stop offset="0%" stop-color="#2563eb"/>'
         '<stop offset="100%" stop-color="#7c3aed"/></linearGradient></defs>',
         f'<text x="28" y="34" font-size="17" font-weight="650" fill="{INK}">'
         f'{html.escape(tag)} · 循环一次，messages 长一条</text>',
         f'<text x="28" y="55" font-size="11.5" fill="{MUTED}">'
         f'{html.escape(title)} —— 真实运行，{n} 条消息</text>',
         f'<line x1="28" y1="70" x2="732" y2="70" stroke="{LINE}"/>']

    for i, (role, text) in enumerate(msgs):
        y = top + i * (card_h + gap)
        label, fg, bg = ROLE[role]
        s.append('<g opacity="0">')
        s.append(frames(set(range(i, n))))       # 出现后一直保留
        s.append(f'<rect x="28" y="{y}" width="704" height="{card_h}" rx="9" fill="#ffffff" '
                 f'stroke="{LINE}" filter="url(#sh)"/>')
        s.append(f'<rect x="28" y="{y}" width="4" height="{card_h}" rx="2" fill="{fg}"/>')
        s.append(f'<rect x="44" y="{y+13}" width="{int(tw(label, 10.5))+16}" height="19" '
                 f'rx="4" fill="{bg}"/>')
        s.append(f'<text x="{44+8}" y="{y+26.5}" font-size="10.5" font-family="{MONO}" '
                 f'fill="{fg}">{html.escape(label)}</text>')
        s.append(f'<text x="44" y="{y+42}" font-size="12.5" fill="#334155" '
                 f'font-family="{MONO}">{html.escape(clip(text))}</text>')
        s.append(f'<text x="716" y="{y+26}" text-anchor="end" font-size="10" '
                 f'font-family="{MONO}" fill="{FAINT}">#{i+1}</text>')
        s.append('</g>')

    cy = H - 34
    s.append(f'<line x1="28" y1="{cy-16}" x2="732" y2="{cy-16}" stroke="{LINE}"/>')
    for i in range(n):
        s.append(f'<g opacity="0">{frames({i})}'
                 f'<text x="28" y="{cy+4}" font-size="12" fill="{MUTED}">messages = </text>'
                 f'<text x="104" y="{cy+4}" font-size="14" font-family="{MONO}" '
                 f'font-weight="600" fill="{INK}">{i+1} 条</text>'
                 f'<text x="732" y="{cy+4}" text-anchor="end" font-size="11" '
                 f'font-family="{MONO}" fill="{FAINT}">{i+1:02d} / {n:02d}</text></g>')
    s.append(f'<rect x="28" y="{H-16}" width="704" height="3" rx="1.5" fill="{LINE}"/>')
    for i in range(n):
        w = 704 / n
        s.append(f'<rect x="{28+i*w:.1f}" y="{H-16}" width="{max(w-2,1):.1f}" height="3" '
                 f'rx="1.5" fill="url(#bar)" opacity="0">{frames({i})}</rect>')
    s.append("</svg>")
    return "\n".join(s)


def record_s01_loop():
    """用受控模型驱动**真实的** agent_loop，跑出稳定的多轮循环。

    stub 每轮只做一个动作（看目录 → 读文件 → 运行 → 回答），
    零 API、完全确定，且轨迹与真实循环同形。
    """
    sys.path.insert(0, str(ROOT))
    import runtime
    m = runtime.load("s01")
    import types
    steps = [
        "printf 'print(\"Hello, World!\")\\n' > hello.py",
        "cat hello.py",
        "python3 hello.py",
    ]
    state = {"i": 0}

    def fake_create(*a, **kw):
        i = state["i"]
        state["i"] += 1
        if i < len(steps):
            return types.SimpleNamespace(stop_reason="tool_use", content=[
                types.SimpleNamespace(type="tool_use", id=f"t{i}", name="bash",
                                      input={"command": steps[i]})])
        return types.SimpleNamespace(stop_reason="end_turn", content=[
            types.SimpleNamespace(type="text", text="hello.py 打印 Hello, World!")])

    real = m.client
    m.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=fake_create))
    import os
    sb = ROOT / "sandbox" / "s01"
    sb.mkdir(parents=True, exist_ok=True)
    (sb / "hello.py").unlink(missing_ok=True)
    old = os.getcwd()
    os.chdir(sb)          # s01 的 run_bash 用 os.getcwd()
    try:
        with runtime.record(m) as tr:
            m.agent_loop([{"role": "user", "content":
                           "写一个 hello.py 打印 Hello, World!，读一下它，然后运行。"}])
    finally:
        os.chdir(old)
        m.client = real
    return tr


PROMPTS = {
    "s01": "Create hello.py that prints \"Hello, World!\", then run it.",
    "s02": "Read both README.md and requirements.txt, then create a summary file.",
    "s03": "Delete the file test.txt in the current directory.",
    "s05": "Create a package demo_pkg with __init__.py and utils.py, then verify it imports.",
    "s15": "Create note.txt containing the word integrated, then read it back.",
}
TITLES = {
    "s01": "同一个 while True，每轮追加 assistant + tool_result",
    "s02": "工具照常执行 —— 变的是分发，不是循环",
    "s03": "被拒绝也写回一条 tool_result",
    "s05": "todo_write 让计划本身成为消息",
    "s15": "十个子系统共用同一个 messages",
}


def main(tags):
    res = json.loads((ROOT / "prerun" / "results.json").read_text())
    sys.path.insert(0, str(ROOT / "tools"))
    import add_figure_controls
    for tag in tags or list(PROMPTS):
        tr = record_s01_loop() if tag == "s01" else res[tag]["trace"]
        svg = build(tag, TITLES[tag], PROMPTS[tag], tr)
        p = OUT / f"{tag}-messages.svg"
        p.write_text(svg)
        add_figure_controls.inject(p)
        n = min(len(messages_from(tr, PROMPTS[tag])), MAX_CARDS)
        print(f"{tag}: {n} 条消息")


if __name__ == "__main__":
    main(sys.argv[1:])
