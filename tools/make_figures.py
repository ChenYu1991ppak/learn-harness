#!/usr/bin/env python3
"""把每个单元的真实运行轨迹烘成一张会动的 SVG。

动画在构建时生成，notebook 里只用 markdown 引用图片——教程代码格里不出现任何画图代码。
用 SMIL（不是 JS），这样在 <img> 里、在 Jupyter 和导出的 HTML 里都会动。
"""
import html
import importlib.util
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "images" / "anim"
OUT.mkdir(parents=True, exist_ok=True)

spec = importlib.util.spec_from_file_location("bt", ROOT / "tools" / "build_tutorial.py")
bt = importlib.util.module_from_spec(spec)
sys.modules["bt"] = bt
spec.loader.exec_module(bt)

RESULTS = json.loads((ROOT / "prerun" / "results.json").read_text())
STEP_SECONDS = 1.6


def steps_for(unit):
    trace = RESULTS[unit["tag"]]["trace"]
    turn, tool = unit["fig_turn"], unit["fig_tool"]
    steps = []
    for e in trace:
        if e["kind"] == "turn":
            label = ", ".join(e["tools"]) if e["tools"] else "纯文本（无 tool_use）"
            steps.append((turn, f"第 {e['n']} 轮：模型返回 {label}"))
        elif e["kind"] == "tool":
            # 高亮跟着实际执行的工具走，而不是点亮一堆无关节点
            mapped = unit.get("fig_map", {}).get(e["name"])
            ids = [mapped] if mapped else tool
            steps.append((ids, f"执行 {e['name']} → {str(e['out'])[:48]}"))
        else:  # step：确定性演示，没有模型参与，不能谎称"模型返回"
            note = e.get("text") or f"{e.get('name','')} {str(e.get('out',''))[:40]}"
            steps.append((tool, f"步骤 {e.get('n', len(steps)+1)}：{note[:56]}"))
    return steps or [([], "（无轨迹）")]


def smil(active_steps, n, total):
    """calcMode=discrete：第 i 段区间内取 values[i]。"""
    key = ";".join(f"{i / n:.4f}" for i in range(n + 1))
    vals = ";".join("1" if i in active_steps else "0" for i in range(n + 1))
    return (f'<animate attributeName="opacity" calcMode="discrete" dur="{total:.2f}s" '
            f'repeatCount="indefinite" keyTimes="{key}" values="{vals}"/>')


def build(unit):
    steps = steps_for(unit)
    n = len(steps)
    total = n * STEP_SECONDS
    nodes = unit["layout"]["nodes"]
    edges = unit["layout"]["edges"]
    pos = {x[0]: x for x in nodes}
    height = max(y + h for _, _, _, y, _, h in nodes) + 78

    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 {height}" '
           f'font-family="system-ui,\'Noto Sans CJK SC\',\'PingFang SC\',sans-serif">',
           f'<rect width="760" height="{height}" fill="#ffffff"/>',
           '<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" '
           'markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="#94a3b8"/>'
           '</marker><marker id="arb" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" '
           'markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="#2563eb"/>'
           '</marker></defs>',
           f'<text x="20" y="28" font-size="16" font-weight="600" fill="#0f172a">'
           f'{html.escape(unit["tag"])} · {html.escape(unit["title"])}</text>',
           f'<text x="740" y="28" font-size="11" fill="#94a3b8" text-anchor="end">'
           f'帧序来自真实运行 · {n} 步循环</text>']

    def geom(a, b):
        _, _, ax, ay, aw, ah = pos[a]
        _, _, bx, by, bw, bh = pos[b]
        if bx < ax:
            return ax + aw / 2, ay + ah, bx + bw / 2, by + bh
        return ax + aw, ay + ah / 2, bx, by + bh / 2

    for a, b in edges:
        x1, y1, x2, y2 = geom(a, b)
        svg.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#cbd5e1" '
                   f'stroke-width="1.6" marker-end="url(#ar)"/>')
        active = {i for i, (ids, _) in enumerate(steps) if a in ids and b in ids}
        svg.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#2563eb" '
                   f'stroke-width="2.6" marker-end="url(#arb)" opacity="0">'
                   f'{smil(active, n, total)}</line>')

    for nid, label, x, y, w, h in nodes:
        svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="9" fill="#f8fafc" '
                   f'stroke="#cbd5e1" stroke-width="1.6"/>')
        active = {i for i, (ids, _) in enumerate(steps) if nid in ids}
        svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="9" fill="#dbeafe" '
                   f'stroke="#2563eb" stroke-width="2.4" opacity="0">{smil(active, n, total)}</rect>')
        svg.append(f'<text x="{x + w / 2}" y="{y + h / 2 + 5}" text-anchor="middle" '
                   f'font-size="13" fill="#334155">{html.escape(label)}</text>')

    cy = height - 26
    svg.append(f'<line x1="20" y1="{cy - 22}" x2="740" y2="{cy - 22}" stroke="#e2e8f0"/>')
    for i, (_, note) in enumerate(steps):
        txt = note if len(note) <= 62 else note[:61] + "…"
        svg.append(f'<text x="20" y="{cy}" font-size="13" fill="#475569" opacity="0">'
                   f'{html.escape(txt)}{smil({i}, n, total)}</text>')
        svg.append(f'<text x="740" y="{cy}" font-size="12" fill="#94a3b8" text-anchor="end" '
                   f'opacity="0">{i + 1}/{n}{smil({i}, n, total)}</text>')
    svg.append("</svg>")
    return "\n".join(svg)


if __name__ == "__main__":
    for u in bt.UNITS:
        p = OUT / f"{u['tag']}.svg"
        p.write_text(build(u))
        print(f"{p.relative_to(ROOT)}  {len(steps_for(u))} 步")
