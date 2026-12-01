"""内容型机制图：左＝机制在循环中的位置，右＝该机制真正改变的具体内容。

与旧的"计数器面板"不同，这里显示真实 messages 的正文（按教学目标裁剪），
逐帧累积，最新一条高亮。数据来自 tools/micro.py 的受控微例——
模型回复是脚本，messages 由 vendored 上游循环真实产生。
"""
import colorsys
import json
import pathlib
import re
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "images" / "od"
STEP = 2.0

INK, MUTED, FAINT = "#0f172a", "#64748b", "#94a3b8"
LINE, CARD, PAPER = "#e2e8f0", "#ffffff", "#f8fafc"
ACCENT, ACCENT_SOFT = "#2563eb", "#dbeafe"
WARM, WARM_SOFT = "#d97706", "#fffbeb"
FONT = "system-ui,'Noto Sans CJK SC','PingFang SC',sans-serif"
MONO = "'SF Mono','JetBrains Mono',ui-monospace,monospace"

# 左＝上游原图（解析 images/<上游>.svg，原样保留几何/配色/文字/曲线），
# 右＝编号内容面板。总宽约 1200：原图区 720 + 面板 452 + 边距。
W = 1240
LEFT_X, LEFT_W, GAP = 24, 720, 20
PX = LEFT_X + LEFT_W + GAP          # 面板左边
PW = W - PX - 24                    # 面板宽
TOP, FOOT = 88, 96                  # 内容区起点 / 底部字幕+进度区高
SVGNS = "{http://www.w3.org/2000/svg}"
# 左图底图统一低饱和中性色；唯一饱和色留给动态高亮
MUTE_FILL, MUTE_STROKE = "#f1f5f9", "#94a3b8"
MUTE_TEXT, MUTE_FAINT = "#334155", "#64748b"


def _mute_hex(m):
    """保亮度降饱和：深色文字仍深、浅色底仍浅，只把彩度压到接近灰。"""
    h = m.group(0)
    if len(h) == 4:
        h = "#" + "".join(c * 2 for c in h[1:])
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    hh, l, s = colorsys.rgb_to_hls(r, g, b)
    r, g, b = colorsys.hls_to_rgb(hh, l, min(s, 0.10))
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def desaturate(inner):
    return re.sub(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b", _mute_hex, inner)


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


def wrap_lines(text, limit):
    """按显示宽度折行（不省略），保留显式换行，返回行列表。"""
    lines = []
    for seg in str(text).split("\n"):
        seg = " ".join(seg.split())
        cur, used = "", 0
        for ch in seg:
            w = 12.5 if ord(ch) > 0x2E80 else 7.0
            if used + w > limit and cur:
                lines.append(cur); cur, used = "", 0
            cur += ch; used += w
        lines.append(cur)
    return lines or [""]


def panel_height(frames, wrap):
    """右栏内容区高：header + 最高一帧的行高合计 + 计数区。"""
    tot = 0
    for f in frames:
        h = 0
        for row in f["rows"]:
            text = row[1]
            meta = row[2] if len(row) > 2 else {}
            n = 1 if meta.get("clip") else (len(wrap_lines(text, PW - 92)) if wrap else 1)
            h += 14 * (n + 1) + 6
        tot = max(tot, h)
    return 62 + tot + 56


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
    nt = NODE_TEXT.get(unit["tag"], {})
    if "u" in nt and "m" in nt:
        first = ["u", "m"]
    elif "p" in nt:
        first = ["p", llm]
    else:
        first = [llm]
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
    """教学目标：同一命令沿真实短路路径逐闸门走，每道闸门的真实判定各占一页。"""
    fr, rows = [], []
    for i, st in enumerate(micro["steps"]):
        cmd = st["command"]
        rows = rows + [("tool_result", f"命令: {cmd}")]
        fr.append({"active": ["c"], "title": f"命令 {i+1} · 进入", "note": cmd,
                   "count": i + 1, "rows": list(rows)})
        g1 = st["deny"] or "未命中"
        rows = rows + [("detail", f"闸门1 拒绝表: {g1}")]
        fr.append({"active": ["g1"], "title": f"命令 {i+1} · 闸门1", "note": g1,
                   "count": i + 1, "rows": list(rows)})
        if st["deny"]:
            rows = rows + [("tool_result", "结果: 拒绝（deny list 命中，短路）")]
            fr.append({"active": ["n"], "title": f"命令 {i+1} · 拒绝",
                       "note": "deny list 命中 → 不执行", "count": i + 1, "rows": list(rows)})
            continue
        g2 = st["rule"] or "未命中"
        rows = rows + [("detail", f"闸门2 规则: {g2}")]
        fr.append({"active": ["g2"], "title": f"命令 {i+1} · 闸门2", "note": g2,
                   "count": i + 1, "rows": list(rows)})
        if st["rule"]:
            ans = {"deny": "N（deny）", "allow": "Y（allow）"}.get(st["asked"], st["asked"])
            rows = rows + [("detail", f"闸门3 审批: 询问用户 → {ans}")]
            fr.append({"active": ["g3"], "title": f"命令 {i+1} · 闸门3",
                       "note": f"审批 → {ans}", "count": i + 1, "rows": list(rows)})
            rows = rows + [("tool_result", "结果: 拒绝（用户 deny）")]
            fr.append({"active": ["n"], "title": f"命令 {i+1} · 拒绝",
                       "note": "用户 deny → 不执行", "count": i + 1, "rows": list(rows)})
        else:
            rows = rows + [("tool_result", "结果: 执行（三道全过）")]
            fr.append({"active": ["x"], "title": f"命令 {i+1} · 执行",
                       "note": "三道全过 → 执行", "count": i + 1, "rows": list(rows)})
    return fr


def frames_s07(unit, micro):
    """启动只放目录；load_skill 被调用后正文才作 tool_result 进对话。"""
    d = micro
    msgs, cat = d["final"], d["catalog"]
    fr = [{"active": ["s"], "title": "启动 · 目录进 system", "note": cat[1],
           "count": 0, "rows": [("tool", cat[0]), ("detail", cat[1])]}]
    fr.append({"active": ["l"], "title": "第 1 轮 · 提议 load_skill",
               "note": "模型按目录决定加载", "count": 2,
               "rows": [_mrow(m) for m in msgs[:2]]})
    fr.append({"active": ["k", "f"], "title": "执行 load_skill 取回 SKILL.md",
               "note": f'正文 {d["body_chars"]} 字符', "count": 2,
               "rows": [_mrow(m) for m in msgs[:2]] +
                       [("detail", f'SKILL.md 正文 {d["body_chars"]} 字符，按需取回')]})
    fr.append({"active": ["r"], "title": "正文作 tool_result 写回",
               "note": "知识此时才进对话", "count": 3,
               "rows": [_mrow(m) for m in msgs[:3]]})
    fr.append({"active": ["l"], "title": "第 2 轮 · 用技能作答",
               "note": "这次没有工具调用", "count": 4,
               "rows": [_mrow(m) for m in msgs[:4]]})
    return fr


def frames_s06(unit, micro):
    """父/子双面板：子循环读 6 文件期间父面板冻结，隔离同屏可见。"""
    P, C = micro["final"], micro["child"]
    fr, pr, cr = [], [], []

    def emit(active, title, note):
        fr.append({"active": active, "title": title, "note": note,
                   "count": len(pr), "rows": list(pr),
                   "child_count": len(cr), "child_rows": list(cr)})

    def addP(n):
        for m in P[len(pr):n]:
            pr.append(_mrow(m))

    def addC(n):
        for m in C[len(cr):n]:
            r = _mrow(m)
            if r[0] == "tool_result":
                body, rest = clip(r[1], PW - 92)
                r = (r[0], body, {"clip": True, "total": len(r[1])})
            cr.append(r)

    addP(1); emit(["p", "m"], "主 · 用户提问", "父上下文只有这一条")
    addP(2); emit(["l"], "主 · 提议 task", "父提出一次子任务调用")
    addC(1); emit(["s", "sl"], "子 · 循环启动", "messages=[task]，独立上下文")
    for k in range(6):
        addC(3 + 2 * k); emit(["sl"], f"子 · 读 f{k}.py 写回", "父上下文冻结不动")
    addC(14); emit(["f"], "子 · 作答", "最终文本将回填父")
    addP(3); emit(["f"], "主 · tool_result 回填", "只收一次结论，不收 6 次读")
    addP(4); emit(["l"], "主 · 作答", "父上下文仍只有 4 条")
    return fr



def frames_s04(unit, micro):
    """S01 式一步一页：messages 逐页增长；hook 触发单独成页，
    右栏按时间序插入 hook 事件行（内容＝上游 hook 的真实 stdout）。"""
    d = micro.get("steps", micro)
    msgs, events = d["final"], d["hooks"]
    ei = 0
    rows = []
    fr = []

    def emit(active, count, title, note):
        fr.append({"active": active, "title": title, "note": note,
                   "count": count, "rows": list(rows)})

    def add_msgs(upto):
        have = sum(1 for r in rows if r[0] in ("tool_use", "tool_result", "text"))
        for m in msgs[have:upto]:
            rows.append(_mrow(m))

    def next_event(expect):
        nonlocal ei
        e = events[ei]; ei += 1
        assert e["event"] == expect, f"hook 事件序错位: {e['event']} != {expect}"
        return e

    def hook_row(e):
        if e["lines"]:
            text = "\n".join(e["lines"])
        elif e["event"] == "PostToolUse":
            text = f'（无 stdout：{e["chars"]} 字符 ≤ 100000，未触发警告）'
        else:
            text = "（无 stdout）"
        return ("hook", text, {"event": e["event"]})

    add_msgs(1)
    emit(["m"], 1, "用户提问", "messages 里只有这一条")
    i, rnd = 1, 0
    while i < len(msgs):
        m = msgs[i]; rnd += 1
        if m["kind"] == "tool_use":
            add_msgs(i + 1)
            emit(["l"], i + 1, f"第 {rnd} 轮 · LLM 生成", "提出一次工具调用")
            e = next_event("PreToolUse")
            rows.append(hook_row(e))
            if e.get("blocked"):
                emit(["h2"], i + 1, "PreToolUse hook · 拦截",
                     f'{e["blocked"]} → 不执行')
                add_msgs(i + 2)
                emit(["r"], i + 2, "拒绝写回 messages",
                     "tool_result 就是拒绝文本，回到循环顶部")
            else:
                emit(["h2"], i + 1, "PreToolUse hook · 放行",
                     (e["lines"][0] if e["lines"] else "permission_hook 未命中")[:60])
                emit(["t"], i + 1, f'执行 {m.get("name", "")}', m["text"][:60])
                e2 = next_event("PostToolUse")
                rows.append(hook_row(e2))
                warn = e2.get("chars", 0) > 100000
                emit(["h3"], i + 1,
                     "PostToolUse hook · 大输出警告" if warn else "PostToolUse hook",
                     (e2["lines"][0] if e2["lines"]
                      else f'{e2["chars"]} 字符，未过阈值')[:60])
                add_msgs(i + 2)
                if warn:
                    kind, text = rows[-1][0], rows[-1][1]
                    rows[-1] = (kind, text, {"clip": True, "total": e2["chars"]})
                emit(["r"], i + 2, "结果写回 messages", "作为 user 消息追加")
            i += 2
        else:
            add_msgs(i + 1)
            emit(["l"], i + 1, f"第 {rnd} 轮 · LLM 生成", "这次没有工具调用")
            e = next_event("Stop")
            rows.append(hook_row(e))
            emit(["h4"], i + 1, "Stop hook · 收尾",
                 (e["lines"][0] if e["lines"] else "循环在此收尾")[:60])
            i += 1
    assert ei == len(events), "有 hook 事件未被任何帧消费"
    return fr


def frames_steps(unit, micro):
    """通用：每步把该机制真正改变的内容追加一行；高亮按原图结构落到当前节点。"""
    steps = micro["steps"]
    fr, rows = [], []
    for i, st in enumerate(steps):
        ls = [str(x) for x in st["lines"] if str(x).strip()]
        rows = rows + [("tool", ls[0] if ls else st["label"])]
        if len(ls) > 1:
            rows = rows + [("detail", " · ".join(ls[1:]))]
        fr.append({"active": step_active(unit["tag"], st, unit),
                   "title": f"第 {i+1} 步 · {st['label']}",
                   "note": str(st["lines"][0])[:70] if st["lines"] else "",
                   "count": i + 1, "rows": rows})
    return fr


# 语义节点 → 上游原图里的标签文本（子串；优先整串相等，再取文档序首个包含）。
# 只认原图里真实存在的文字，认不到的节点不叠加高亮（不重画、不硬造）。
NODE_TEXT = {
    "s01": {"u": "用户提问", "m": "messages[]", "l": "大模型 (LLM)", "d": "tool_use block",
            "t": "执行工具调用", "r": "追加 tool_result", "e": "返回结果"},
    "s02": {"u": "用户提问", "m": "messages[]", "l": "大模型 (LLM)", "d": "TOOL_HANDLERS 分发映射",
            "b": "bash", "r": "read_file", "w": "write_file", "e": "edit_file", "g": "glob",
            "o": "tool_result 追加到 messages"},
    "s03": {"c": "工具调用进入", "g1": "闸门 1", "g2": "闸门 2", "g3": "闸门 3",
            "x": "允许 (allow)", "n": "阻止 (deny)"},
    "s04": {"m": "messages[]", "l": "LLM", "h2": "permission_hook · log_hook", "t": "TOOL_", "h3": "large_output_hook",
            "h4": "返回结果", "r": "写入 tool_result"},
    "s05": {"l": "LLM", "p": "进程内 TODO 列表", "i": "进程内 TODO 列表",
            "c": "进程内 TODO 列表", "r": "Nag Reminder"},
    "s06": {"p": "messages[]", "l": "LLM", "k": "task → run", "s": "messages = [task]",
            "sl": "自己的 while 循环", "f": "最终文本 → Parent tool_result"},
    "s07": {"s": "技能目录", "l": "LLM", "k": "load_skill", "f": "SKILL.md", "r": "返回模型"},
    "s08": {"m": "预处理管线", "b": "tool_result_budget", "s": "snip_compact",
            "c": "micro_compact", "z": "compact_history"},
    "s09": {"t": "messages[]", "e": "Extraction", "f": ".memory/", "i": "目录",
            "s": "选择", "r": "召回"},
    "s10": {"a": "schema", "b": "tests", "c": "deploy", "g": "blockedBy", "u": "can_start"},
    "s11": {"l": "LLM call", "k": "background=true → 后台线程", "w": "后台线程执行",
            "n": "继续其他工具", "c": "后续轮次收集"},
    "s12": {"j": "CronJob + 持久化", "p": "poll_due_jobs", "q": "cron_queue",
            "i": "Agent 空闲后交付", "d": "consume"},
    "s13": {"a": "Alice (Backend)", "b": "Bob (Frontend)", "m": "Message Bus"},
    "s14": {"b": "bash · read · write · edit · glob", "c": "connect_mcp → discover",
            "s": "docs server", "p": "assemble_tool_pool"},
    "s15": {"u": "cron / background 注入", "p": "LLM 前处理", "l": "LLM",
            "t": "builtin + MCP", "m": "s09 memory selection", "r": "tool_result / task_notification"},
    "s16": {"w": "Workflow({name, args})", "s": "Execute script", "a": "Agent runner calls × N",
            "j": "Journal", "r": "resume returns cached calls"},
    "s17": {"l": "Worker model", "s": "worker proposes a stop", "e": "Evaluator",
            "c": "Goal condition", "b": "block + reason", "f": "allow / terminal"},
}

# 非循环章：按原图自身结构取高亮单位。关键字命中「步骤标签 + 正文」即并入这些节点；
# 全不命中则回退到该单元的工具节点。s08 高亮当前层、s13 高亮当前队友。
STEP_NODES = {
    "s04": [("PreToolUse", ["h2"]), ("PostToolUse", ["h3"]), ("Stop", ["h4"])],
    "s05": [("#1", ["p"]), ("#2", ["i"]), ("#3", ["c"]),
            ("达阈值", ["r"]), ("轮无 todo", ["l"])],
    "s08": [("压缩前", ["m"]), ("结果预算", ["b"]), ("裁剪", ["s"]),
            ("微压缩", ["c"]), ("摘要", ["z"]), ("管线后", ["m"])],
    "s09": [("写入", ["f", "e"]), ("提问", ["t"]), ("选择器", ["s"]),
            ("召回", ["s", "r"]), ("提取", ["e", "f"])],
    "s10": [("建 A/B", ["a", "b", "g"]), ("依赖未满足", ["b", "g"]),
            ("认领 A", ["a"]), ("完成 A", ["a", "u"]), ("再认领 B", ["b", "u"])],
    "s11": [("后台启动", ["k", "w"]), ("等待期间", ["l", "n"]),
            ("线程完成", ["w"]), ("稍后收集", ["c"])],
    "s12": [("注册", ["j"]), ("到点匹配", ["p"]), ("入队", ["q"]),
            ("consume", ["i", "d"]), ("acknowledge", ["d"])],
    "s13": [("建共享任务", ["t"]), ("同时认领", ["a", "b"]), ("仲裁", ["k", "t"]),
            ("输家", ["a", "b"]), ("MessageBus", ["m"])],
    "s14": [("未连接", ["b"]), ("connect", ["c", "s"]), ("前缀", ["p"]),
            ("assemble", ["p", "b"])],
    "s16": [("首次运行", ["w", "s"]), ("agent()", ["a"]), ("journal", ["j"]),
            ("resume", ["r"]), ("缓存命中", ["r", "j"]), ("返回相同", ["r"])],
    "s17": [("提议停", ["s"]), ("判断器评估", ["e", "c"]),
            ("block", ["b"]), ("achieved", ["f"]), ("allow", ["f"])],
}


def step_active(tag, st, unit):
    hay = st["label"] + " " + " ".join(str(x) for x in st["lines"])
    ids = []
    for kw, nids in STEP_NODES.get(tag, []):
        if kw in hay:
            ids += [n for n in nids if n not in ids]
    return ids or unit["fig_tool"]


def _path_points(d):
    """把 path 的 d 解析成点列（含曲线控制点），仅用于求包围盒做标签归属。"""
    toks = re.findall(r"[A-Za-z]|-?\d*\.?\d+(?:[eE][-+]?\d+)?", d)
    pts, i, cx, cy, sx, sy, prev = [], 0, 0.0, 0.0, 0.0, 0.0, None

    def num():
        nonlocal i
        v = float(toks[i]); i += 1
        return v

    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]; i += 1
        else:
            cmd = prev
            if cmd == "M": cmd = "L"
            if cmd == "m": cmd = "l"
        prev = cmd
        if cmd in "Zz":
            cx, cy = sx, sy; pts.append((cx, cy)); continue
        rel = cmd.islower(); c = cmd.upper()
        if c == "M":
            x, y = num(), num()
            if rel: x += cx; y += cy
            cx, cy, sx, sy = x, y, x, y; pts.append((x, y))
        elif c == "L":
            x, y = num(), num()
            if rel: x += cx; y += cy
            cx, cy = x, y; pts.append((x, y))
        elif c == "H":
            x = num(); cx = x + cx if rel else x; pts.append((cx, cy))
        elif c == "V":
            y = num(); cy = y + cy if rel else y; pts.append((cx, cy))
        elif c == "C":
            x1, y1, x2, y2, x, y = (num() for _ in range(6))
            if rel: x1 += cx; y1 += cy; x2 += cx; y2 += cy; x += cx; y += cy
            pts += [(x1, y1), (x2, y2), (x, y)]; cx, cy = x, y
        elif c in "S":
            x2, y2, x, y = (num() for _ in range(4))
            if rel: x2 += cx; y2 += cy; x += cx; y += cy
            pts += [(x2, y2), (x, y)]; cx, cy = x, y
        elif c == "Q":
            x1, y1, x, y = (num() for _ in range(4))
            if rel: x1 += cx; y1 += cy; x += cx; y += cy
            pts += [(x1, y1), (x, y)]; cx, cy = x, y
        elif c == "T":
            x, y = num(), num()
            if rel: x += cx; y += cy
            pts.append((x, y)); cx, cy = x, y
        elif c == "A":
            _, _, _, _, _, x, y = (num() for _ in range(7))
            if rel: x += cx; y += cy
            pts.append((x, y)); cx, cy = x, y
        else:
            break
    return pts


def _bbox(pts):
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def load_upstream(name):
    """读上游原图：返回 (vbW, vbH, font, 原始 inner, 元素表)。inner 逐字保留。"""
    raw = (ROOT / "images" / name).read_text()
    m = re.search(r"<svg\b[^>]*>(.*)</svg>\s*$", raw, re.S)
    inner = m.group(1)
    root = ET.fromstring(raw)
    vb = [float(x) for x in root.get("viewBox", "0 0 720 530").split()]
    els = []
    for e in root.iter():
        tag = e.tag.replace(SVGNS, "")
        if tag == "text":
            content = "".join(e.itertext()).strip()
            if not content:
                continue
            fs = float(e.get("font-size", "12"))
            x, y = float(e.get("x", "0")), float(e.get("y", "0"))
            w = width_of(content, fs)
            anchor = e.get("text-anchor", "start")
            x0 = x - w / 2 if anchor == "middle" else (x - w if anchor == "end" else x)
            els.append({"kind": "text", "content": content, "x": x, "y": y,
                        "bbox": (x0, y - fs * 0.92, x0 + w, y + fs * 0.28)})
        elif tag == "rect":
            x, y = float(e.get("x", "0")), float(e.get("y", "0"))
            w, h = float(e.get("width", "0")), float(e.get("height", "0"))
            els.append({"kind": "rect", "bbox": (x, y, x + w, y + h), "el": e})
        elif tag in ("polygon", "polyline"):
            pts = _nums_pairs(e.get("points", ""))
            els.append({"kind": tag, "bbox": _bbox(pts), "el": e})
        elif tag == "path":
            pts = _path_points(e.get("d", ""))
            if pts:
                els.append({"kind": "path", "bbox": _bbox(pts), "el": e})
        elif tag == "line":
            x1, y1 = float(e.get("x1", "0")), float(e.get("y1", "0"))
            x2, y2 = float(e.get("x2", "0")), float(e.get("y2", "0"))
            els.append({"kind": "line", "bbox": (min(x1, x2), min(y1, y2),
                                                 max(x1, x2), max(y1, y2)), "el": e})
    return vb[2], vb[3], root.get("font-family", FONT), inner, els


def _nums_pairs(s):
    ns = [float(x) for x in re.findall(r"-?\d*\.?\d+", s)]
    return list(zip(ns[0::2], ns[1::2]))


def _contains(bb, x, y, tol=1.5):
    return bb[0] - tol <= x <= bb[2] + tol and bb[1] - tol <= y <= bb[3] + tol


def _dist(bb, x, y):
    dx = max(bb[0] - x, 0.0, x - bb[2])
    dy = max(bb[1] - y, 0.0, y - bb[3])
    return (dx * dx + dy * dy) ** 0.5


def match_node(els, sub):
    """标签 → 语义节点的承载图元：优先包含该文字锚点的最小 rect/polygon；
    否则就近的 path/line（描边高亮）；再否则文字自身包围盒。认不到返回 None。"""
    texts = [e for e in els if e["kind"] == "text"]
    hit = next((t for t in texts if t["content"] == sub), None)
    if hit is None:
        hit = next((t for t in texts if sub in t["content"]), None)
    if hit is None:
        return None
    tx, ty = hit["x"], hit["y"]
    # 容器矩形（背景、包住子节点的分区框）不算承载图元，否则箭头标签会落到整块背景上
    rects = [e for e in els if e["kind"] == "rect"]

    def is_container(r):
        b = r["bbox"]; ba = (b[2] - b[0]) * (b[3] - b[1])
        for s in rects:
            if s is r:
                continue
            sb = s["bbox"]
            if (sb[0] >= b[0] - 0.5 and sb[1] >= b[1] - 0.5 and
                    sb[2] <= b[2] + 0.5 and sb[3] <= b[3] + 0.5 and
                    (sb[2] - sb[0]) * (sb[3] - sb[1]) < ba * 0.98):
                return True
        return False

    boxes = [e for e in rects if not is_container(e)]
    boxes += [e for e in els if e["kind"] in ("polygon", "polyline")]
    boxes = [e for e in boxes if _contains(e["bbox"], tx, ty)]
    if boxes:
        return min(boxes, key=lambda e: (e["bbox"][2] - e["bbox"][0]) *
                   (e["bbox"][3] - e["bbox"][1]))
    strokes = [e for e in els if e["kind"] in ("path", "line")]
    if strokes:
        near = min(strokes, key=lambda e: _dist(e["bbox"], tx, ty))
        if _dist(near["bbox"], tx, ty) <= 45:
            return near
    return hit


def overlay_svg(owner, anim_xml):
    """在承载图元上叠加逐帧高亮，几何/曲线与原图完全一致。"""
    k = owner["kind"]
    if k == "text":
        x0, y0, x1, y1 = owner["bbox"]
        return (f'<rect x="{x0-4:.1f}" y="{y0-3:.1f}" width="{x1-x0+8:.1f}" '
                f'height="{y1-y0+6:.1f}" rx="6" fill="{ACCENT}" fill-opacity="0.10" '
                f'stroke="{ACCENT}" stroke-width="1.6" opacity="0">{anim_xml}</rect>')
    e = owner["el"]
    if k == "rect":
        rx = e.get("rx", "0")
        return (f'<rect x="{e.get("x","0")}" y="{e.get("y","0")}" '
                f'width="{e.get("width","0")}" height="{e.get("height","0")}" rx="{rx}" '
                f'fill="{ACCENT}" fill-opacity="0.10" stroke="{ACCENT}" stroke-width="2" '
                f'opacity="0">{anim_xml}</rect>')
    if k in ("polygon", "polyline"):
        return (f'<polygon points="{e.get("points","")}" fill="{ACCENT}" fill-opacity="0.10" '
                f'stroke="{ACCENT}" stroke-width="2" opacity="0">{anim_xml}</polygon>')
    sw = float(e.get("stroke-width", "1.5")) + 1.4
    dash = f' stroke-dasharray="{e.get("stroke-dasharray")}"' if e.get("stroke-dasharray") else ""
    if k == "path":
        geo = f'd="{e.get("d","")}"'
    else:
        geo = (f'x1="{e.get("x1","0")}" y1="{e.get("y1","0")}" '
               f'x2="{e.get("x2","0")}" y2="{e.get("y2","0")}"')
    return (f'<{k} {geo} fill="none" stroke="{ACCENT}" stroke-width="{sw:.1f}"{dash} '
            f'opacity="0">{anim_xml}</{k}>')


def upstream_group(unit, frames, anim, wrap=False, content_h=None):
    """左半：原图 inner（id 加前缀防冲突）+ 逐节点 SMIL 高亮，整体平移缩放。"""
    vbW, vbH, font, inner, els = load_upstream(unit["image"])
    k = min(LEFT_W / vbW, 1.0)
    inner = re.sub(r'\bid="([^"]+)"', r'id="u_\1"', inner)
    inner = re.sub(r'url\(#([^)]+)\)', r'url(#u_\1)', inner)
    inner = desaturate(inner)
    n = len(frames)
    overlays = []
    for nid, sub in NODE_TEXT.get(unit["tag"], {}).items():
        hit = {i for i, f in enumerate(frames) if nid in f["active"]}
        if not hit:
            continue
        owner = match_node(els, sub)
        if owner is not None:
            overlays.append(overlay_svg(owner, anim(hit)))
    if content_h is None:
        content_h = max(vbH * k, panel_height(frames, wrap))
    dy = TOP + (content_h - vbH * k) / 2
    g = (f'<g transform="translate({LEFT_X},{dy:.1f}) scale({k:.4f})" '
         f'font-family="{font}">{inner}{"".join(overlays)}</g>')
    return g, content_h, vbW * k, vbH * k


# 仅 s10/s13 上游结构与教学错位，按 micro 真实状态重画（其余章保留上游几何）。
CUSTOM = {
    "s10": dict(vb=(720, 320), title="Task DAG — 依赖闸门与解锁（受控微例）",
                nodes=[("a", "A 写接口", "completed → 解锁下游", 60, 70, 180, 60),
                       ("b", "B 写测试", "blockedBy A · 待认领", 460, 70, 180, 60),
                       ("g", "依赖闸门", "can_start(B) = False", 270, 180, 180, 52),
                       ("u", "解锁下游", "A 完成 → B 可认领", 270, 252, 180, 44)],
                edges=[("a", "b"), ("g", "u")]),
    "s13": dict(vb=(720, 320), title="Team — 原子认领 + 绕开上下文的通信（受控微例）",
                nodes=[("t", "共享任务", "task_store 单一事实", 250, 50, 200, 56),
                       ("k", "原子认领", "task_store_lock", 480, 50, 180, 56),
                       ("a", "队友1", "独立 loop · 认领", 60, 220, 160, 60),
                       ("b", "队友2", "独立 loop · 认领", 260, 220, 160, 60),
                       ("m", "MessageBus", "绕开上下文的通信", 480, 220, 180, 60)],
                edges=[("a", "k"), ("b", "k"), ("k", "t"), ("a", "m"), ("b", "m")]),
}


def custom_left(tag, frames, anim, wrap=False):
    cfg = CUSTOM[tag]
    vbW, vbH = cfg["vb"]
    k = min(LEFT_W / vbW, 1.0)
    pos = {n[0]: n for n in cfg["nodes"]}
    s = [f'<rect width="{vbW}" height="{vbH}" fill="{PAPER}" rx="8"/>',
         f'<text x="{vbW/2}" y="28" text-anchor="middle" font-size="14" '
         f'font-weight="650" fill="{MUTE_TEXT}">{esc(cfg["title"])}</text>']
    for a, b in cfg["edges"]:
        _, _, _, ax, ay, aw, ah = pos[a]
        _, _, _, bx, by, bw, bh = pos[b]
        x1, y1 = ax + aw / 2, ay + ah / 2
        x2, y2 = bx + bw / 2, by + bh / 2
        s.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{MUTE_STROKE}" '
                 f'stroke-width="1.4" marker-end="url(#ca)"/>')
    owners = {}
    for nid, label, sub, x, y, w, h in cfg["nodes"]:
        s.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{MUTE_FILL}" '
                 f'stroke="{MUTE_STROKE}" stroke-width="1.4"/>')
        s.append(f'<text x="{x+12}" y="{y+24}" font-size="13" font-weight="600" '
                 f'fill="{MUTE_TEXT}">{esc(label)}</text>')
        s.append(f'<text x="{x+12}" y="{y+42}" font-size="10.5" fill="{MUTE_FAINT}">{esc(sub)}</text>')
        owners[nid] = {"kind": "rect",
                       "el": ET.Element("rect", {"x": str(x), "y": str(y),
                                                 "width": str(w), "height": str(h), "rx": "8"})}
    for nid, owner in owners.items():
        hit = {i for i, f in enumerate(frames) if nid in f["active"]}
        if hit:
            s.append(overlay_svg(owner, anim(hit)))
    content_h = max(vbH * k, panel_height(frames, wrap))
    dy = TOP + (content_h - vbH * k) / 2
    g = (f'<g transform="translate({LEFT_X},{dy:.1f}) scale({k:.4f})" '
         f'font-family="{FONT}">{"".join(s)}</g>')
    return g, content_h, vbW * k, vbH * k


def build(tag, unit, frames, panel_title, row_label="工具 {}", count_label="messages 实际条数"):
    n = len(frames)
    dur = n * STEP

    def anim(hit):
        key = ";".join(f"{i/n:.4f}" for i in range(n + 1))
        val = ";".join("1" if i in hit else "0" for i in range(n + 1))
        return (f'<animate attributeName="opacity" calcMode="discrete" dur="{dur:.2f}s" '
                f'repeatCount="indefinite" keyTimes="{key}" values="{val}"/>')

    wrap = tag != "s15"   # 右栏全文折行；s15 维持原有截断口径不动
    if tag in CUSTOM:
        left_g, content_h, diag_w, diag_h = custom_left(tag, frames, anim, wrap)
    else:
        left_g, content_h, diag_w, diag_h = upstream_group(unit, frames, anim, wrap)
    H = int(TOP + content_h + FOOT)

    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="{FONT}">',
         '<defs>',
         '<filter id="sh" x="-14%" y="-14%" width="128%" height="136%">'
         '<feDropShadow dx="0" dy="1.5" stdDeviation="2.4" flood-color="#0f172a" flood-opacity="0.09"/></filter>',
         f'<marker id="ca" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{MUTE_STROKE}"/></marker>',
         '<linearGradient id="pg" x1="0" x2="1"><stop offset="0%" stop-color="#2563eb"/><stop offset="100%" stop-color="#7c3aed"/></linearGradient>',
         '</defs>',
         f'<rect width="{W}" height="{H}" fill="{PAPER}"/>',
         f'<text x="28" y="36" font-size="17.5" font-weight="650" fill="{INK}">{esc(tag)} · {esc(unit["title"])}</text>',
         f'<text x="28" y="57" font-size="11.5" fill="{MUTED}">受控模型 · 真实上游循环 · 每帧一步 · 共 {n} 步</text>',
         f'<line x1="28" y1="72" x2="{W-28}" y2="72" stroke="{LINE}"/>']

    # 右侧内容卡
    s.append(f'<rect x="{PX}" y="{TOP}" width="{PW}" height="{content_h:.0f}" rx="12" fill="{CARD}" stroke="{LINE}" filter="url(#sh)"/>')
    s.append(f'<text x="{PX+18}" y="114" font-size="12" font-weight="600" fill="{INK}">{esc(panel_title)}</text>')
    s.append(f'<line x1="{PX+18}" y1="126" x2="{PX+PW-18}" y2="126" stroke="{LINE}"/>')

    # 左半：上游原图（原样保留）+ 逐帧 SMIL 高亮
    s.append(left_g)

    # 内容行：逐帧累积，最新一条高亮（hook 行用 ACCENT，messages 行用 WARM）
    for i, f in enumerate(frames):
        s.append(f'<g opacity="0">{anim({i})}')
        yy = 150
        stepno = 0
        msgno = 0
        for j, row in enumerate(f["rows"]):
            kind, text = row[0], row[1]
            meta = row[2] if len(row) > 2 else {}
            newest = j == len(f["rows"]) - 1
            if meta.get("clip"):
                body, rest = clip(text, PW - 92)
                lines = [body]
                rest = meta["total"] - (len(text) - rest)   # 剩余量按真实总长计
            elif wrap:
                lines = wrap_lines(text, PW - 92)
                rest = 0
            else:
                body, rest = clip(text, PW - 92)
                lines = [body]
            row_h = 14 * (len(lines) + 1)
            hi, hi_soft = (ACCENT, ACCENT_SOFT) if kind == "hook" else (WARM, WARM_SOFT)
            bar = hi if newest else LINE
            fill = hi_soft if newest else PAPER
            s.append(f'<rect x="{PX+18}" y="{yy-13}" width="{PW-36}" height="{row_h}" rx="6" fill="{fill}"/>')
            s.append(f'<rect x="{PX+18}" y="{yy-13}" width="3" height="{row_h}" rx="1.5" fill="{bar}"/>')
            if kind == "hook":
                tag_txt = f'hook · {meta.get("event", "")}'
            elif kind in ("tool_use", "tool_result", "text"):
                msgno += 1
                tag_txt = f"message {msgno:02d} · {kind}"
            elif kind == "detail":
                tag_txt = "└"
            else:
                stepno += 1
                tag_txt = f"{row_label} {stepno:02d}"
            s.append(f'<text x="{PX+30}" y="{yy-1}" font-size="9.5" fill="{hi if newest else FAINT}">{esc(tag_txt)}</text>')
            for li, ln in enumerate(lines):
                s.append(f'<text x="{PX+30}" y="{yy+11+li*14}" font-size="11" font-family="{MONO}" fill="{INK if newest else MUTED}">{esc(ln)}</text>')
            if rest:
                s.append(f'<text x="{PX+PW-24}" y="{yy-2}" text-anchor="end" font-size="9.5" fill="{FAINT}">+{rest} 字符</text>')
            yy += row_h + 6
        # 真实 messages 计数
        cy = H - 96 - 26
        prev = frames[i - 1]["count"] if i else None
        delta = "" if prev is None or f["count"] == prev else f"  {f['count']-prev:+d}"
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


def _render_rows(rows, yy, wrap, row_label="步"):
    """把一帧的内容行渲染成 SVG 片段，返回 (片段, 结束 y)。最新行高亮。"""
    s, stepno, msgno = [], 0, 0
    for j, row in enumerate(rows):
        kind, text = row[0], row[1]
        meta = row[2] if len(row) > 2 else {}
        newest = j == len(rows) - 1
        if meta.get("clip"):
            body, rest = clip(text, PW - 92)
            lines = [body]
            rest = meta["total"] - (len(text) - rest)
        elif wrap:
            lines = wrap_lines(text, PW - 92)
            rest = 0
        else:
            body, rest = clip(text, PW - 92)
            lines = [body]
        row_h = 14 * (len(lines) + 1)
        hi, hi_soft = (ACCENT, ACCENT_SOFT) if kind == "hook" else (WARM, WARM_SOFT)
        bar = hi if newest else LINE
        fill = hi_soft if newest else PAPER
        s.append(f'<rect x="{PX+18}" y="{yy-13}" width="{PW-36}" height="{row_h}" rx="6" fill="{fill}"/>')
        s.append(f'<rect x="{PX+18}" y="{yy-13}" width="3" height="{row_h}" rx="1.5" fill="{bar}"/>')
        if kind == "hook":
            tag_txt = f'hook · {meta.get("event", "")}'
        elif kind in ("tool_use", "tool_result", "text"):
            msgno += 1
            tag_txt = f"message {msgno:02d} · {kind}"
        elif kind == "detail":
            tag_txt = "└"
        else:
            stepno += 1
            tag_txt = f"{row_label} {stepno:02d}"
        s.append(f'<text x="{PX+30}" y="{yy-1}" font-size="9.5" fill="{hi if newest else FAINT}">{esc(tag_txt)}</text>')
        for li, ln in enumerate(lines):
            s.append(f'<text x="{PX+30}" y="{yy+11+li*14}" font-size="11" font-family="{MONO}" fill="{INK if newest else MUTED}">{esc(ln)}</text>')
        if rest:
            s.append(f'<text x="{PX+PW-24}" y="{yy-2}" text-anchor="end" font-size="9.5" fill="{FAINT}">+{rest} 字符</text>')
        yy += row_h + 6
    return s, yy


def build_s06(tag, unit, frames):
    """s06 专用：右栏上下叠主/子两个 messages 面板，同屏对比隔离。"""
    n = len(frames)
    dur = n * STEP

    def anim(hit):
        key = ";".join(f"{i/n:.4f}" for i in range(n + 1))
        val = ";".join("1" if i in hit else "0" for i in range(n + 1))
        return (f'<animate attributeName="opacity" calcMode="discrete" dur="{dur:.2f}s" '
                f'repeatCount="indefinite" keyTimes="{key}" values="{val}"/>')

    parent_h = panel_height([{"rows": f["rows"]} for f in frames], True)
    child_h = panel_height([{"rows": f["child_rows"]} for f in frames], True)
    gap2 = 16
    total_h = parent_h + gap2 + child_h
    left_g, content_h, dw, dh = upstream_group(unit, frames, anim, True, content_h=total_h)
    H = int(TOP + total_h + FOOT)
    cy0 = TOP + parent_h + gap2

    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="{FONT}">',
         '<defs>',
         '<filter id="sh" x="-14%" y="-14%" width="128%" height="136%">'
         '<feDropShadow dx="0" dy="1.5" stdDeviation="2.4" flood-color="#0f172a" flood-opacity="0.09"/></filter>',
         f'<marker id="ca" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{MUTE_STROKE}"/></marker>',
         '<linearGradient id="pg" x1="0" x2="1"><stop offset="0%" stop-color="#2563eb"/><stop offset="100%" stop-color="#7c3aed"/></linearGradient>',
         '</defs>',
         f'<rect width="{W}" height="{H}" fill="{PAPER}"/>',
         f'<text x="28" y="36" font-size="17.5" font-weight="650" fill="{INK}">{esc(tag)} · {esc(unit["title"])}</text>',
         f'<text x="28" y="57" font-size="11.5" fill="{MUTED}">受控模型 · 真实上游循环 · 每帧一步 · 共 {n} 步</text>',
         f'<line x1="28" y1="72" x2="{W-28}" y2="72" stroke="{LINE}"/>']
    # 主面板
    s.append(f'<rect x="{PX}" y="{TOP}" width="{PW}" height="{parent_h:.0f}" rx="12" fill="{CARD}" stroke="{LINE}" filter="url(#sh)"/>')
    s.append(f'<text x="{PX+18}" y="114" font-size="12" font-weight="600" fill="{INK}">主 agent messages</text>')
    s.append(f'<line x1="{PX+18}" y1="126" x2="{PX+PW-18}" y2="126" stroke="{LINE}"/>')
    # 子面板
    s.append(f'<rect x="{PX}" y="{cy0:.0f}" width="{PW}" height="{child_h:.0f}" rx="12" fill="{CARD}" stroke="{LINE}" filter="url(#sh)"/>')
    s.append(f'<text x="{PX+18}" y="{cy0+26:.0f}" font-size="12" font-weight="600" fill="{INK}">子 agent messages</text>')
    s.append(f'<line x1="{PX+18}" y1="{cy0+38:.0f}" x2="{PX+PW-18}" y2="{cy0+38:.0f}" stroke="{LINE}"/>')
    s.append(left_g)
    for i, f in enumerate(frames):
        s.append(f'<g opacity="0">{anim({i})}')
        parts, _ = _render_rows(f["rows"], 150, True)
        s += parts
        parts, _ = _render_rows(f["child_rows"], cy0 + 62, True)
        s += parts
        pcy = TOP + parent_h - 26
        pprev = frames[i - 1]["count"] if i else None
        pdelta = "" if pprev is None or f["count"] == pprev else f'  {f["count"]-pprev:+d}'
        s.append(f'<line x1="{PX+18}" y1="{pcy-16:.0f}" x2="{PX+PW-18}" y2="{pcy-16:.0f}" stroke="{LINE}"/>')
        s.append(f'<text x="{PX+18}" y="{pcy+4:.0f}" font-size="11" fill="{MUTED}">主 messages 条数</text>')
        s.append(f'<text x="{PX+PW-18}" y="{pcy+4:.0f}" text-anchor="end" font-size="14" font-family="{MONO}" fill="{INK}">{f["count"]}<tspan fill="{WARM}" font-size="11">{esc(pdelta)}</tspan></text>')
        ccy = cy0 + child_h - 26
        cprev = frames[i - 1]["child_count"] if i else None
        cdelta = "" if cprev is None or f["child_count"] == cprev else f'  {f["child_count"]-cprev:+d}'
        s.append(f'<line x1="{PX+18}" y1="{ccy-16:.0f}" x2="{PX+PW-18}" y2="{ccy-16:.0f}" stroke="{LINE}"/>')
        s.append(f'<text x="{PX+18}" y="{ccy+4:.0f}" font-size="11" fill="{MUTED}">子 messages 条数</text>')
        s.append(f'<text x="{PX+PW-18}" y="{ccy+4:.0f}" text-anchor="end" font-size="14" font-family="{MONO}" fill="{INK}">{f["child_count"]}<tspan fill="{WARM}" font-size="11">{esc(cdelta)}</tspan></text>')
        s.append("</g>")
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


def _plugin(tag):
    """每章独立插件 tools/figures/<tag>.py（并行改图时各章只动自己的文件）。

    可选属性：micro(mod, sb)（受控微例，micro.py 也用）、frames(unit, data)、
    NODE_TEXT / STEP_NODES / CUSTOM（覆盖本章）、PANEL_TITLE / ROW_LABEL /
    COUNT_LABEL、build(tag, unit, frames)（默认用本模块 build / build_s06）。
    """
    p = ROOT / "tools" / "figures" / f"{tag}.py"
    if not p.exists():
        return None
    import importlib.util
    spec = importlib.util.spec_from_file_location(f"figplug_{tag}", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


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
        tag = u["tag"]
        if tags and tag not in tags:
            continue
        pm = _plugin(tag)
        frag = ROOT / "prerun" / f"micro_{tag}.json"
        data = json.loads(frag.read_text()) if frag.exists() else micro.get(tag)
        if data is None:
            continue
        CFG = {
            "s01": (frames_msgs, "每轮输出", "工具 {}", "messages 实际条数"),
            "s02": (frames_msgs, "messages 逐条增长", "第", "messages 实际条数"),
            "s03": (frames_s03, "闸门判定", "命令 {}", "已判定命令数"),
            "s04": (frames_s04, "messages + hook 事件", "第", "messages 实际条数"),
            "s06": (frames_s06, "主/子 messages", "第", "messages 实际条数"),
            "s15": (frames_msgs, "messages 逐条增长", "第", "messages 实际条数"),
            "s05": (frames_steps, "计划清单 + reminder", "步", "已走轮次"),
            "s07": (frames_s07, "目录 + messages", "步", "messages 实际条数"),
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
        if pm is not None:
            if hasattr(pm, "NODE_TEXT"):
                NODE_TEXT[tag] = pm.NODE_TEXT
            if hasattr(pm, "STEP_NODES"):
                STEP_NODES[tag] = pm.STEP_NODES
            if hasattr(pm, "CUSTOM"):
                CUSTOM[tag] = pm.CUSTOM
            fn = getattr(pm, "frames", fn)
            title = getattr(pm, "PANEL_TITLE", title)
            rl = getattr(pm, "ROW_LABEL", rl)
            cl = getattr(pm, "COUNT_LABEL", cl)
        fr = fn(u, data)
        builder = getattr(pm, "build", None) if pm is not None else None
        if builder is not None:
            svg = builder(tag, u, fr)
        elif tag == "s06":
            svg = build_s06(tag, u, fr)
        else:
            svg = build(tag, u, fr, title, rl, cl)
        p = OUT / f"{tag}.svg"
        p.write_text(svg)
        add_figure_controls.inject(p)
        print(f"{tag}: {len(fr)} 帧, {len(fr[-1]['rows'])} 行内容")


if __name__ == "__main__":
    main(sys.argv[1:])
