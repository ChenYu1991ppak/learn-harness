"""内容型机制图：左＝机制在循环中的位置，右＝该机制真正改变的具体内容。

与旧的"计数器面板"不同，这里显示真实 messages 的正文（按教学目标裁剪），
逐帧累积，最新一条高亮。数据来自 tools/micro.py 的受控微例——
模型回复是脚本，messages 由 vendored 上游循环真实产生。
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "images" / "od"
STEP = 2.0

INK, MUTED, FAINT = "#0f172a", "#64748b", "#94a3b8"
LINE, CARD, PAPER = "#e2e8f0", "#ffffff", "#f8fafc"
ACCENT, ACCENT_SOFT = "#2563eb", "#dbeafe"
WARM, WARM_SOFT = "#d97706", "#fffbeb"
FONT = "system-ui,'Noto Sans CJK SC','PingFang SC',sans-serif"
MONO = "'SF Mono','JetBrains Mono',ui-monospace,monospace"

W, CANVAS = 1180, 640
PX, PW = CANVAS + 26, 1180 - (CANVAS + 26) - 28


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def width_of(text, size=12.5):
    return sum(size if ord(c) > 0x2E80 else size * 0.56 for c in text)


def clip(text, limit):
    """按显示宽度截断，超出补省略号与剩余量。"""
    text = " ".join(str(text).split())
    if width_of(text) <= limit:
        return text, 0
    used, out = 0, []
    for ch in text:
        w = 12.5 if ord(ch) > 0x2E80 else 7.0
        if used + w > limit - 30:
            break
        out.append(ch)
        used += w
    return "".join(out) + "…", len(text) - len(out)


def rows_s01(micro):
    """教学目标：看循环每轮的产出。前面是工具结果，最后是回复。"""
    rows = []
    for m in micro["final"]:
        if m["kind"] == "tool_result":
            rows.append(("tool", m["text"]))
        elif m["role"] == "assistant" and m["kind"] == "text":
            rows.append(("reply", m["text"]))
    return rows


def _mrow(m):
    """一条真实消息 → 面板一行：类型 + 内容。"""
    k = m["kind"]
    if k == "tool_use":
        return ("tool_use", f'{m.get("name","")} {m["text"]}')
    if k == "tool_result":
        return ("tool_result", m["text"])
    return ("text", m["text"])


def frames_s01(unit, micro):
    """一动一页：左边每到一个节点就是一页，右边 messages 只在真正追加时多一条。"""
    msgs = micro["final"]
    # 按上游循环的真实顺序，把节点访问与消息追加对齐
    plan = [(["u", "m"], 1, "用户提问", "messages 里只有这一条")]
    i = 1
    rnd = 0
    while i < len(msgs):
        m = msgs[i]
        rnd += 1
        if m["kind"] == "tool_use":
            plan.append((["l"], i + 1, f"第 {rnd} 轮 · LLM 生成", "模型提出一次工具调用"))
            plan.append((["d"], i + 1, "判断：有 tool_use？", "有 → 继续循环"))
            plan.append((["t"], i + 1, "执行 bash", m["text"][:60]))
            plan.append((["r"], i + 2, "结果写回 messages", "作为 user 消息追加，回到循环顶部"))
            i += 2
        else:
            plan.append((["l"], i + 1, f"第 {rnd} 轮 · LLM 生成", "这次没有工具调用"))
            plan.append((["d"], i + 1, "判断：有 tool_use？", "没有 → 退出循环"))
            plan.append((["e"], i + 1, "结束", "循环停止，给出回复"))
            i += 1
    fr = []
    for active, upto, title, note in plan:
        fr.append({"active": active, "title": title, "note": note,
                   "count": upto, "rows": [_mrow(m) for m in msgs[:upto]]})
    return fr



def frames_msgs(unit, micro):
    """一动一页的通用版：节点取自该单元配置，消息只在追加那页多一条。"""
    msgs = micro["final"]
    turn, tool = unit["fig_turn"], unit["fig_tool"]
    fmap = unit.get("fig_map", {})
    llm, dec = turn[0], turn[-1]
    res = tool[-1]
    first = ["u", "m"] if "u" in {n[0] for n in unit["layout"]["nodes"]} else [llm]
    plan = [(first, 1, "用户提问", "messages 里只有这一条")]
    i, rnd = 1, 0
    while i < len(msgs):
        m = msgs[i]; rnd += 1
        if m["kind"] == "tool_use":
            node = fmap.get(m.get("name"), tool[0])
            plan.append(([llm], i + 1, f"第 {rnd} 轮 · 模型生成", "提出一次工具调用"))
            plan.append(([dec], i + 1, "判断 / 分发", "有 tool_use → 继续"))
            plan.append(([node], i + 1, f'执行 {m.get("name","")}', m["text"][:56]))
            plan.append(([res], i + 2, "结果写回 messages", "作为 user 消息追加"))
            i += 2
        else:
            plan.append(([llm], i + 1, f"第 {rnd} 轮 · 模型生成", "这次没有工具调用"))
            plan.append(([dec], i + 1, "判断：无 tool_use", "退出循环"))
            i += 1
    return [{"active": a, "title": ti, "note": no, "count": u,
             "rows": [_mrow(m) for m in msgs[:u]]} for a, u, ti, no in plan]


def frames_s02(unit, micro):
    """教学目标：每轮选了哪些工具。只显示名字，参数与结果一律省略。"""
    # 轮次边界只能靠「每次模型调用看到的快照」切，不能靠正文里的文本块
    snaps = micro["seen"] + [micro["final"]]
    rounds = []
    for i in range(len(micro["seen"])):
        before = {(m["role"], m["kind"], m["text"]) for m in snaps[i]}
        added = [m for m in snaps[i + 1]
                 if (m["role"], m["kind"], m["text"]) not in before]
        names = [m["name"] for m in added if m["kind"] == "tool_use"]
        rounds.append(names or ["（作答）"])
    seen = [len(s) for s in micro["seen"]]
    fr = [{"active": ["l"], "title": "用户提问", "note": "工具池里有 5 个具名工具",
           "count": seen[0], "rows": []}]
    for i, names in enumerate(rounds):
        last = names == ["（作答）"]
        fmap = unit.get("fig_map", {})
        picked = [fmap[n] for n in names if n in fmap]
        fr.append({
            "active": (["d"] + picked) if not last else ["o"],
            "title": f"第 {i+1} 轮 · " + ("作答，循环结束" if last else "查表分发"),
            "note": ("没有 tool_use → 退出" if last else
                     ("一次请求里 %d 个 tool_use，按原序逐个执行" % len(names) if len(names) > 1
                      else "TOOL_HANDLERS[name] 取到处理函数")),
            "count": len(micro["final"]) if last else seen[i + 1],
            "rows": [("tool", " · ".join(n)) for n in rounds[:i + 1]],
        })
    return fr


def frames_s03(unit, micro):
    """教学目标：同一个命令依次过三道闸门，看每道闸门的真实判定内容。"""
    steps = micro["steps"]
    fr = []
    rows = []
    for i, st in enumerate(steps):
        if st["deny"]:
            active, verdict = ["g1"], "闸门1 拒绝表命中"
            detail = st["deny"]
        elif st["rule"]:
            active, verdict = ["g2", "g3"], "闸门2 规则命中 → 闸门3 审批"
            detail = f'{st["rule"]} · 回答 {st["asked"]}'
        else:
            active, verdict = ["x"], "三道全过 → 执行"
            detail = "无命中"
        rows = rows + [("tool", f'{st["command"]} → {detail}')]
        fr.append({"active": active, "title": f"命令 {i+1} · {verdict}",
                   "note": st["command"], "count": i + 1, "rows": rows})
    return fr



def frames_steps(unit, micro):
    """通用：每步把该机制真正改变的内容追加一行，最新一步高亮。"""
    steps = micro["steps"]
    tool_ids = unit["fig_tool"]
    fr, rows = [], []
    for i, st in enumerate(steps):
        body = " · ".join(str(x) for x in st["lines"] if str(x).strip())
        rows = rows + [("tool", body)]
        fr.append({"active": tool_ids, "title": f"第 {i+1} 步 · {st['label']}",
                   "note": str(st["lines"][0])[:70] if st["lines"] else "",
                   "count": i + 1, "rows": rows})
    return fr


def build(tag, unit, frames, panel_title, row_label="工具 {}", count_label="messages 实际条数"):
    nodes, edges = unit["layout"]["nodes"], unit["layout"]["edges"]
    maxx = max(x + w for _, _, x, _, w, _ in nodes)
    maxy = max(y + h for _, _, _, y, _, h in nodes)
    k = min((CANVAS - 44) / maxx, 1.0)
    pos = {}
    for nid, label, x, y, w, h in nodes:
        pos[nid] = (nid, label, 22 + x * k, 92 + (y - 60) * k, w * k, h * k)
    diag_h = 92 + (maxy - 60) * k
    rows_max = max(len(f["rows"]) for f in frames)
    panel_h = 96 + rows_max * 34 + 60
    H = int(max(diag_h + 132, panel_h + 132))
    n = len(frames)
    dur = n * STEP

    def anim(hit):
        key = ";".join(f"{i/n:.4f}" for i in range(n + 1))
        val = ";".join("1" if i in hit else "0" for i in range(n + 1))
        return (f'<animate attributeName="opacity" calcMode="discrete" dur="{dur:.2f}s" '
                f'repeatCount="indefinite" keyTimes="{key}" values="{val}"/>')

    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="{FONT}">',
         '<defs>',
         '<filter id="sh" x="-14%" y="-14%" width="128%" height="136%">'
         '<feDropShadow dx="0" dy="1.5" stdDeviation="2.4" flood-color="#0f172a" flood-opacity="0.09"/></filter>',
         f'<marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{FAINT}"/></marker>',
         f'<marker id="ab" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{ACCENT}"/></marker>',
         '<linearGradient id="pg" x1="0" x2="1"><stop offset="0%" stop-color="#2563eb"/><stop offset="100%" stop-color="#7c3aed"/></linearGradient>',
         '</defs>',
         f'<rect width="{W}" height="{H}" fill="{PAPER}"/>',
         f'<text x="28" y="36" font-size="17.5" font-weight="650" fill="{INK}">{esc(tag)} · {esc(unit["title"])}</text>',
         f'<text x="28" y="57" font-size="11.5" fill="{MUTED}">受控模型 · 真实上游循环 · 每帧一步 · 共 {n} 步</text>',
         f'<line x1="28" y1="72" x2="{W-28}" y2="72" stroke="{LINE}"/>']

    # 右侧内容卡
    s.append(f'<rect x="{PX}" y="88" width="{PW}" height="{H-88-96}" rx="12" fill="{CARD}" stroke="{LINE}" filter="url(#sh)"/>')
    s.append(f'<text x="{PX+18}" y="114" font-size="12" font-weight="600" fill="{INK}">{esc(panel_title)}</text>')
    s.append(f'<line x1="{PX+18}" y1="126" x2="{PX+PW-18}" y2="126" stroke="{LINE}"/>')

    # 机制图
    for a, b in edges:
        _, _, ax, ay, aw, ah = pos[a]
        _, _, bx, by, bw, bh = pos[b]
        if bx < ax:
            x1, y1, x2, y2 = ax + aw / 2, ay + ah, bx + bw / 2, by + bh
        else:
            x1, y1, x2, y2 = ax + aw, ay + ah / 2, bx, by + bh / 2
        s.append(f'<path d="M{x1:.1f} {y1:.1f} L{x2:.1f} {y2:.1f}" stroke="{LINE}" stroke-width="1.5" fill="none" marker-end="url(#a)"/>')
        hit = {i for i, f in enumerate(frames) if a in f["active"] and b in f["active"]}
        if hit:
            s.append(f'<path d="M{x1:.1f} {y1:.1f} L{x2:.1f} {y2:.1f}" stroke="{ACCENT}" stroke-width="2.2" fill="none" marker-end="url(#ab)" opacity="0">{anim(hit)}</path>')
    for nid, label, x, y, w, h in pos.values():
        s.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="9" fill="{CARD}" stroke="{LINE}" stroke-width="1.4" filter="url(#sh)"/>')
        s.append(f'<text x="{x+w/2:.1f}" y="{y+h/2+4:.1f}" text-anchor="middle" font-size="12" fill="#334155">{esc(label)}</text>')
        hit = {i for i, f in enumerate(frames) if nid in f["active"]}
        if hit:
            s.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="9" fill="{ACCENT}" fill-opacity="0.10" stroke="{ACCENT}" stroke-width="2" opacity="0">{anim(hit)}</rect>')

    # 内容行：逐帧累积，最新一条高亮
    for i, f in enumerate(frames):
        s.append(f'<g opacity="0">{anim({i})}')
        yy = 150
        for j, (kind, text) in enumerate(f["rows"]):
            newest = j == len(f["rows"]) - 1
            body, rest = clip(text, PW - 92)
            bar = WARM if newest else LINE
            fill = WARM_SOFT if newest else PAPER
            s.append(f'<rect x="{PX+18}" y="{yy-13}" width="{PW-36}" height="28" rx="6" fill="{fill}"/>')
            s.append(f'<rect x="{PX+18}" y="{yy-13}" width="3" height="28" rx="1.5" fill="{bar}"/>')
            tag_txt = (f"message {j+1:02d} · {kind}" if kind in ("tool_use","tool_result","text")
                       else f"{row_label} {j+1:02d}")
            s.append(f'<text x="{PX+30}" y="{yy-1}" font-size="9.5" fill="{WARM if newest else FAINT}">{esc(tag_txt)}</text>')
            s.append(f'<text x="{PX+30}" y="{yy+11}" font-size="11" font-family="{MONO}" fill="{INK if newest else MUTED}">{esc(body)}</text>')
            if rest:
                s.append(f'<text x="{PX+PW-24}" y="{yy-2}" text-anchor="end" font-size="9.5" fill="{FAINT}">+{rest} 字符</text>')
            yy += 34
        # 真实 messages 计数
        cy = H - 96 - 26
        prev = frames[i - 1]["count"] if i else None
        delta = "" if prev is None or f["count"] == prev else f"  +{f['count']-prev}"
        s.append(f'<line x1="{PX+18}" y1="{cy-16}" x2="{PX+PW-18}" y2="{cy-16}" stroke="{LINE}"/>')
        s.append(f'<text x="{PX+18}" y="{cy+4}" font-size="11" fill="{MUTED}">{esc(count_label)}</text>')
        s.append(f'<text x="{PX+PW-18}" y="{cy+4}" text-anchor="end" font-size="14" font-family="{MONO}" fill="{INK}">{f["count"]}<tspan fill="{WARM}" font-size="11">{esc(delta)}</tspan></text>')
        s.append("</g>")

    # 底部字幕
    by = H - 66
    s.append(f'<line x1="28" y1="{by-16}" x2="{W-28}" y2="{by-16}" stroke="{LINE}"/>')
    for i, f in enumerate(frames):
        s.append(f'<g opacity="0">{anim({i})}')
        s.append(f'<rect x="28" y="{by-7}" width="3" height="17" rx="1.5" fill="{ACCENT}"/>')
        s.append(f'<text x="42" y="{by+6}" font-size="13.5" font-weight="600" fill="{INK}">{esc(f["title"])}</text>')
        s.append(f'<text x="42" y="{by+27}" font-size="12" fill="{MUTED}">{esc(f["note"])}</text>')
        s.append(f'<text x="{W-28}" y="{by+6}" text-anchor="end" font-size="11.5" font-family="{MONO}" fill="{FAINT}">{i+1:02d} / {n:02d}</text>')
        s.append("</g>")
    s.append(f'<rect x="28" y="{H-16}" width="{W-56}" height="3" rx="1.5" fill="{LINE}"/>')
    for i in range(n):
        seg = (W - 56) / n
        s.append(f'<rect x="{28+i*seg:.1f}" y="{H-16}" width="{max(seg-2,1):.1f}" height="3" rx="1.5" fill="url(#pg)" opacity="0">{anim({i})}</rect>')
    s.append("</svg>")
    return "\n".join(s)


def main(tags):
    import importlib.util
    spec = importlib.util.spec_from_file_location("bt", ROOT / "tools" / "build_tutorial.py")
    bt = importlib.util.module_from_spec(spec)
    sys.modules["bt"] = bt
    spec.loader.exec_module(bt)
    micro = json.loads((ROOT / "prerun" / "micro.json").read_text())
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import add_figure_controls
    for u in bt.UNITS:
        if u["tag"] not in micro or (tags and u["tag"] not in tags):
            continue
        tag = u["tag"]
        CFG = {
            "s01": (frames_msgs, "每轮输出", "工具 {}", "messages 实际条数"),
            "s02": (frames_msgs, "messages 逐条增长", "第", "messages 实际条数"),
            "s03": (frames_s03, "闸门判定", "命令 {}", "已判定命令数"),
            "s04": (frames_steps, "Hook 触发顺序", "hook", "已触发 hook"),
            "s06": (frames_msgs, "父上下文 messages", "第", "messages 实际条数"),
            "s15": (frames_msgs, "messages 逐条增长", "第", "messages 实际条数"),
            "s05": (frames_steps, "计划清单", "更新", "已更新计划次数"),
            "s07": (frames_steps, "技能加载", "步", "已加载技能数"),
            "s08": (frames_steps, "上下文条目", "步", "压缩步骤"),
            "s09": (frames_steps, "记忆文件", "步", "记忆条数"),
            "s10": (frames_steps, "任务状态", "步", "已处理任务"),
            "s11": (frames_steps, "后台任务", "步", "后台任务数"),
            "s12": (frames_steps, "定时 job", "步", "已交付 prompt"),
            "s13": (frames_steps, "认领结果", "认领", "认领尝试"),
            "s14": (frames_steps, "工具池", "步", "并入工具数"),
            "s16": (frames_steps, "journal 与续跑", "步", "运行次数"),
            "s17": (frames_steps, "判断器判定", "判定", "判定次数"),
        }
        if tag not in CFG:
            continue
        fn, title, rl, cl = CFG[tag]
        fr = fn(u, micro[tag])
        p = OUT / f"{tag}.svg"
        p.write_text(build(tag, u, fr, title, rl, cl))
        add_figure_controls.inject(p)
        print(f"{tag}: {len(fr)} 帧, {len(fr[-1]['rows'])} 行内容")


if __name__ == "__main__":
    main(sys.argv[1:])
