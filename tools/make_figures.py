#!/usr/bin/env python3
"""把每个单元的真实运行轨迹切成**单步帧**，并画出「机制图 + 状态面板」。

一帧只做一件事：模型发一次请求 / 调用一个工具 / 结果写回。
右侧状态面板只显示与该单元机制相关的量（messages 条数、字符数、闸门判定……），
并标出本帧相对上一帧的变化。

产出的 SVG 用 SMIL 驱动，构建时烘好；notebook 里用 <img> 或 iframe 引用。
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "images" / "od"
OUT.mkdir(parents=True, exist_ok=True)
STEP = 1.7
STEP_SECONDS = STEP   # 控件脚本从这里取

# ---------------------------------------------------------------- 设计语言
INK, MUTED, FAINT = "#0f172a", "#64748b", "#94a3b8"
LINE, CARD, PAPER = "#e2e8f0", "#ffffff", "#f8fafc"
ACCENT, ACCENT_SOFT = "#2563eb", "#dbeafe"
WARM, WARM_SOFT = "#d97706", "#fef3c7"
FONT = ("system-ui,'Noto Sans CJK SC','PingFang SC','Microsoft YaHei',"
        "sans-serif")
MONO = "'SF Mono','JetBrains Mono',ui-monospace,monospace"


def cjk_width(text, size=13):
    return sum(size if ord(c) > 0x2E80 else size * 0.55 for c in text)


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


# ---------------------------------------------------------------- 帧构造
PANELS = {
    "s01": ["messages", "chars", "system"],
    "s02": ["tools", "chars"],
    "s03": ["blocks", "chars"],
    "s04": ["hooks", "chars"],
    "s05": ["todo", "chars"],
    "s06": ["ctx", "chars"],
    "s07": ["prompt", "chars"],
    "s08": ["chars", "kept"],
    "s09": ["records", "chars"],
    "s10": ["tasks", "chars"],
    "s11": ["bg", "chars"],
    "s12": ["jobs", "chars"],
    "s13": ["claims", "chars"],
    "s14": ["pool", "chars"],
    "s15": ["mounts", "messages", "chars"],
    "s16": ["agents", "chars"],
    "s17": ["verdict", "chars"],
}


def frames_for(tag, unit, trace, results):
    """把轨迹切成单步帧：每帧 = (active_ids, 标题, 说明, 面板行)。"""
    turn_ids, tool_ids = unit["fig_turn"], unit["fig_tool"]
    fmap = unit.get("fig_map", {})
    frames, prev = [], None

    keep = PANELS.get(tag, ["messages", "chars"])
    LABEL = {"messages": "messages", "chars": "字符数", "system": "system"}

    def panel(msgs=None, chars=None, extra=None):
        rows = []
        if msgs is not None and "messages" in keep:
            d = None if prev is None else msgs - prev[0]
            rows.append((LABEL["messages"], f"{msgs} 条", None if not d else f"+{d}"))
        if chars is not None and "chars" in keep:
            d = None if prev is None else chars - prev[1]
            rows.append((LABEL["chars"], f"{chars:,}", None if not d else f"+{d:,}"))
        for label, value, mark in (extra or []):
            if label == "system" and "system" not in keep:
                continue
            rows.append((label, value, mark))
        return rows

    for e in trace:
        if e["kind"] == "turn":
            seen = e.get("seen") or [None, None]
            m, c = seen[0], seen[1]
            tools = e.get("tools") or []
            frames.append({
                "active": turn_ids,
                "title": f"第 {e['n']} 轮 · 模型读到 {m} 条" if m else f"第 {e['n']} 轮",
                "note": ("不调工具，直接作答" if not tools
                         else "要调用 " + "、".join(tools)),
                "panel": panel(m, c, [("system", f"{e.get('system_chars', 0):,}", None)]),
            })
            if m is not None:
                prev = (m, c)
            # 一次调用多个工具时，每个工具单独一帧；随后一条「结果写回」帧
            if len(tools) > 1:
                for name in tools:
                    node = fmap.get(name)
                    frames.append({
                        "active": [node] if node else tool_ids,
                        "title": f"本轮第 {tools.index(name)+1} 个工具：{name}",
                        "note": f"一次请求里有 {len(tools)} 个 tool_use",
                        "panel": panel(m, c),
                    })
                frames.append({
                    "active": turn_ids,
                    "title": f"结果写回：{len(tools)} 条 tool_result",
                    "note": "合成一条 user 消息，回到循环顶部",
                    "panel": panel(m, c, [("待执行", f"{len(tools)} 个", None)]),
                })
        elif e["kind"] == "tool":
            out = str(e.get("out", ""))
            n_out = e.get("out_len", len(out))
            frames.append({
                "active": tool_ids,
                "title": f"{e['name']} 返回 {n_out:,} 字符",
                "note": out.replace("\n", " ")[:70],
                "panel": panel(None, None, [("结果", f"{n_out:,} 字符", "+1 条")]),
            })
        else:  # step：确定性演示，一次操作一帧
            note = e.get("text") or f"{e.get('name','')} → {str(e.get('out',''))[:50]}"
            frames.append({
                "active": tool_ids,
                "title": f"步骤 {e.get('n', len(frames)+1)}",
                "note": str(note)[:76],
                "panel": [("状态", str(e.get("name") or "变更"), None)],
            })
    if not frames:
        frames = [{"active": [], "title": "（无轨迹）", "note": "", "panel": []}]
    return frames


# ---------------------------------------------------------------- SVG
PW = 980          # 画布宽
CANVAS = 700      # 机制区


def build_svg(tag, unit, frames):
    nodes = unit["layout"]["nodes"]
    edges = unit["layout"]["edges"]
    pos = {n[0]: n for n in nodes}
    ch = max(y + h for _, _, _, y, _, h in nodes)
    ph = max(120, len(max(frames, key=lambda f: len(f["panel"]))["panel"]) * 34 + 96)
    H = max(ch + 150, ph + 150)
    n = len(frames)
    total = n * STEP

    def kt_values(hit, count=n, dur=total):
        key = ";".join(f"{i/count:.4f}" for i in range(count + 1))
        val = ";".join("1" if i in hit else "0" for i in range(count + 1))
        return (f'<animate attributeName="opacity" calcMode="discrete" '
                f'dur="{dur:.2f}s" repeatCount="indefinite" '
                f'keyTimes="{key}" values="{val}"/>')

    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {PW} {H}" '
         f'font-family="{FONT}">',
         '<defs>',
         '<filter id="sh" x="-12%" y="-12%" width="124%" height="130%">'
         '<feDropShadow dx="0" dy="1.5" stdDeviation="2.2" flood-color="#0f172a" '
         'flood-opacity="0.10"/></filter>',
         f'<marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" '
         f'markerHeight="6" orient="auto-start-reverse">'
         f'<path d="M0 0L10 5L0 10z" fill="{FAINT}"/></marker>',
         f'<marker id="arb" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" '
         f'markerHeight="6" orient="auto-start-reverse">'
         f'<path d="M0 0L10 5L0 10z" fill="{ACCENT}"/></marker>',
         '<linearGradient id="bar" x1="0" x2="1">'
         f'<stop offset="0%" stop-color="{ACCENT}"/>'
         f'<stop offset="100%" stop-color="#7c3aed"/></linearGradient>',
         '</defs>',
         f'<rect width="{PW}" height="{H}" fill="{PAPER}"/>',
         # 顶部
         f'<text x="28" y="34" font-size="17" font-weight="650" fill="{INK}">'
         f'{esc(tag)} · {esc(unit["title"])}</text>',
         f'<text x="28" y="55" font-size="11.5" fill="{MUTED}" '
         f'letter-spacing=".3">每帧一步 · 帧序来自真实运行 · 共 {n} 步</text>',
         f'<line x1="28" y1="70" x2="{PW-28}" y2="70" stroke="{LINE}"/>']

    # 右侧状态面板底卡
    px, py, pw = CANVAS + 26, 84, PW - CANVAS - 26 - 28
    s.append(f'<rect x="{px}" y="{py}" width="{pw}" height="{H-py-84}" rx="12" '
             f'fill="{CARD}" stroke="{LINE}" filter="url(#sh)"/>')
    s.append(f'<text x="{px+16}" y="{py+26}" font-size="11" fill="{MUTED}" '
             f'letter-spacing="1.2">状态</text>')
    s.append(f'<line x1="{px+16}" y1="{py+34}" x2="{px+pw-16}" y2="{py+34}" '
             f'stroke="{LINE}"/>')

    # 机制区边线（回环）
    for i, (a, b) in enumerate(edges):
        _, _, ax, ay, aw, ah = pos[a]
        _, _, bx, by, bw, bh = pos[b]
        if bx < ax:
            x1, y1, x2, y2 = ax + aw / 2, ay + ah, bx + bw / 2, by + bh
        else:
            x1, y1, x2, y2 = ax + aw, ay + ah / 2, bx, by + bh / 2
        s.append(f'<path d="M{x1} {y1} L{x2} {y2}" stroke="{LINE}" stroke-width="1.5" '
                 f'fill="none" marker-end="url(#ar)"/>')
        hit = {i2 for i2, f in enumerate(frames) if a in f["active"] and b in f["active"]}
        if hit:
            s.append(f'<path d="M{x1} {y1} L{x2} {y2}" stroke="{ACCENT}" '
                     f'stroke-width="2.2" fill="none" marker-end="url(#arb)" '
                     f'opacity="0">{kt_values(hit)}</path>')

    for nid, label, x, y, w, h in nodes:
        s.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" '
                 f'fill="{CARD}" stroke="{LINE}" stroke-width="1.4" '
                 f'filter="url(#sh)"/>')
        s.append(f'<text x="{x+w/2}" y="{y+h/2+4.5}" text-anchor="middle" '
                 f'font-size="12.5" fill="#334155">{esc(label)}</text>')
        hit = {i for i, f in enumerate(frames) if nid in f["active"]}
        if hit:
            s.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" '
                     f'fill="{ACCENT}" fill-opacity="0.10" stroke="{ACCENT}" '
                     f'stroke-width="2" opacity="0">{kt_values(hit)}</rect>')

    # 面板内容：逐帧切换
    for i, f in enumerate(frames):
        yy = py + 60
        for label, value, mark in f["panel"]:
            s.append(f'<g opacity="0">{kt_values({i})}'
                     f'<text x="{px+16}" y="{yy}" font-size="11" fill="{MUTED}">'
                     f'{esc(label)}</text>'
                     f'<text x="{px+pw-16}" y="{yy}" text-anchor="end" font-size="14" '
                     f'font-family="{MONO}" fill="{INK}">{esc(value)}</text>')
            if mark:
                s.append(f'<text x="{px+pw-16}" y="{yy+14}" text-anchor="end" '
                         f'font-size="10.5" font-family="{MONO}" fill="{WARM}">'
                         f'{esc(mark)}</text>')
            s.append("</g>")
            yy += 34

    # 底部：标题 + 说明 + 进度
    by = H - 74
    s.append(f'<line x1="28" y1="{by-14}" x2="{PW-28}" y2="{by-14}" stroke="{LINE}"/>')
    for i, f in enumerate(frames):
        s.append(f'<g opacity="0">{kt_values({i})}')
        s.append(f'<rect x="28" y="{by-6}" width="3" height="16" rx="1.5" fill="{ACCENT}"/>')
        s.append(f'<text x="42" y="{by+7}" font-size="13.5" font-weight="600" '
                 f'fill="{INK}">{esc(f["title"])}</text>')
        s.append(f'<text x="42" y="{by+30}" font-size="12" fill="{MUTED}">'
                 f'{esc(f["note"])}</text>')
        s.append(f'<text x="{PW-28}" y="{by+7}" text-anchor="end" font-size="11.5" '
                 f'font-family="{MONO}" fill="{FAINT}">{i+1:02d} / {n:02d}</text>')
        s.append("</g>")

    # 进度条
    s.append(f'<rect x="28" y="{H-18}" width="{PW-56}" height="3" rx="1.5" fill="{LINE}"/>')
    for i in range(n):
        w = (PW - 56) / n
        s.append(f'<rect x="{28 + i*w:.1f}" y="{H-18}" width="{max(w-2,1):.1f}" '
                 f'height="3" rx="1.5" fill="url(#bar)" opacity="0">'
                 f'{kt_values({i})}</rect>')
    s.append("</svg>")
    return "\n".join(s)


def main(tags):
    import importlib.util
    spec = importlib.util.spec_from_file_location("bt", ROOT / "tools" / "build_tutorial.py")
    bt = importlib.util.module_from_spec(spec)
    sys.modules["bt"] = bt
    spec.loader.exec_module(bt)
    results = json.loads((ROOT / "prerun" / "results.json").read_text())
    for u in bt.UNITS:
        if tags and u["tag"] not in tags:
            continue
        fr = frames_for(u["tag"], u, results[u["tag"]]["trace"], results)
        (OUT / f"{u['tag']}.svg").write_text(build_svg(u["tag"], u, fr))
        print(f"{u['tag']}: {len(fr)} 帧")

    # 控件必须在这里就注入：show_figure 在执行 notebook 时读文件，
    # 若等到执行后才注入，导出的 HTML 会是没有控件的旧版本。
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import add_figure_controls
    for u in bt.UNITS:
        if tags and u["tag"] not in tags:
            continue
        add_figure_controls.inject(OUT / f"{u['tag']}.svg")


if __name__ == "__main__":
    main(sys.argv[1:])
