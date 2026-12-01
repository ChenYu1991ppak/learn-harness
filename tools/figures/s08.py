"""s08 机制动图插件：右栏＝每帧当前上下文快照（替换式，不累积）。

设计（已与用户逐轮确认）：
- 右栏不再逐帧累积「层日志」，而是展示当前上下文本身：没压缩 → 每一层压缩后的样子。
- 消息按重复模板分组：连续重复的 (assistant tool_use ＋ user tool_result) 轮次合一行，
  孤立消息（请求、归档标记、摘要……）各自一行；压缩打断模板后行自然展开。
- 行内容＝role · 类型 · ×N · 真实字符数＋关键预览（请求原文、归档标记、磁盘指针、
  <persisted-output> 预览、摘要原文）；40,000 字符填充只显示 xxxx…。
- 本层改动行 WARM 高亮（与上一帧快照做行级 diff），闸门判定行 ACCENT 高亮。
- 快照下 1–2 行紧凑 diff 条（被改 id、落盘/归档路径、条数/字符增减）；
  快照顶部小字「N 条消息 · X 字符」；底部保留 estimate_chars 计数行＋增量。
- 帧序列不变：压缩前 → 层1 → 闸门 → 层2 → 闸门 → 层3 → 闸门 → 层3b → 层4 → 管线后。

微例驱动真实 ContextCompactor.prepare 四层管线（调低阈值让四层在一次运行里
都真实触发，同 demo/消融口径），透明包住五个层方法抓每层前后快照与逐结果
diff（同 m04 包 trigger_hooks 的受控口径）；闸门判定用 prepare 的真实谓词
在捕获快照上重算。transcript 文件名的 uuid 在模块命名空间内换成确定性 stub
（同 stub client 口径，只影响本模块），摘要模型回复保持脚本化。
"""
import copy
import pathlib
import re
import types

# 语义节点 → 上游 compaction-layers.svg 里真实存在的标签子串。
# g＝「自动压缩决策」标题栏（Step 4 前的闸门）；fit_tool_results 属 Step 3b，高亮 c。
NODE_TEXT = {"m": "预处理管线", "b": "tool_result_budget", "s": "snip_compact",
             "c": "micro_compact", "z": "compact_history", "g": "自动压缩决策"}
PANEL_TITLE = "当前上下文 · 逐层快照 · 0 API×4 → 1 API"
ROW_LABEL = "条目"
COUNT_LABEL = "上下文 estimate_chars"

REQUEST = "整理输出"
SUMMARY = "历史摘要：已读 f0–f31 共 32 个文件，输出均已落盘可恢复；结论与待办保留。"
BATCH_LIMIT = 10000      # 调低 TOOL_RESULT_BATCH_CHAR_LIMIT，让第一步真的触发
CONTEXT_LIMIT = 2000     # 调低 CONTEXT_CHAR_LIMIT，让三/四步在一次运行里都触发
RESULT_CHARS = 40000     # 单条结果 > LARGE_RESULT_CHAR_LIMIT(30000)
HISTORY_ROUNDS = 29      # 29 轮历史 + 末批 3 条 → 61 条 ≥ snip 触发阈值 50


def _rel(p, sb):
    try:
        return str(pathlib.Path(p).relative_to(sb))
    except ValueError:
        return str(p)


def micro(mod, sb):
    """真实 prepare 管线 + 逐层快照：每层输入→输出的消息数/字符数/被改结果，
    以及每层之后上下文的结构快照（role/类型/真实字符数/关键内容）。"""
    import contextlib
    import io
    import os
    import shutil

    C = mod.COMPACTOR
    # 清掉旧落盘（write_transcript 用排他创建，确定性文件名要求先清目录）
    shutil.rmtree(sb / ".transcripts", ignore_errors=True)
    shutil.rmtree(sb / ".task_outputs", ignore_errors=True)

    # 确定性 uuid：只重绑本模块命名空间里的名字，不改全局 uuid 模块
    real_uuid = mod.uuid
    seq = {"i": 0}

    def uuid4():
        seq["i"] += 1
        return types.SimpleNamespace(hex=f"{seq['i']:032x}")

    mod.uuid = types.SimpleNamespace(uuid4=uuid4)

    # 61 条消息：请求 + 29 轮 cat 历史 + 末尾一批 3 条超大结果
    msgs = [{"role": "user", "content": REQUEST}]
    for i in range(HISTORY_ROUNDS):
        msgs.append({"role": "assistant", "content": [
            {"type": "tool_use", "id": f"t{i}", "name": "bash",
             "input": {"command": f"cat f{i}"}}]})
        msgs.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": f"t{i}",
             "content": "x" * RESULT_CHARS}]})
    msgs.append({"role": "assistant", "content": [
        {"type": "tool_use", "id": f"t{i}", "name": "bash",
         "input": {"command": f"cat f{i}"}} for i in range(29, 32)]})
    msgs.append({"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": f"t{i}",
         "content": "x" * RESULT_CHARS} for i in range(29, 32)]})
    n0, c0 = len(msgs), C.estimate_chars(msgs)

    # ---- 结构快照：分类用上游真实内容格式（persisted_preview / 指针 / 标记 / 摘要）
    def classify(s):
        if s.startswith("<persisted-output>"):
            pm = re.search(r"Full output: (.+)", s)
            vm = re.search(r"Preview:\n(.*)\n</persisted-output>", s, re.S)
            return {"kind": "preview",
                    "path": _rel(pm.group(1), sb) if pm else None,
                    "preview_chars": len(vm.group(1)) if vm else 0}
        m = re.fullmatch(r"\[Earlier tool result saved at (.+)\]", s)
        if m:
            return {"kind": "pointer", "path": _rel(m.group(1), sb)}
        m = re.fullmatch(r"\[(\d+) messages archived at (.+)\]", s)
        if m:
            return {"kind": "marker", "archived": int(m.group(1)),
                    "path": _rel(m.group(2), sb)}
        if s.startswith("[Compacted]"):
            return {"kind": "summary"}
        return {"kind": "raw"}

    def struct(ms):
        out = []
        for m in ms:
            c = m.get("content")
            if isinstance(c, str):
                b = classify(c)
                b.update(type="text", chars=len(c), text=c)
                out.append({"role": m["role"], "blocks": [b]})
                continue
            bs = []
            for b in c:
                t = b.get("type")
                if t == "tool_use":
                    bs.append({"type": "tool_use", "kind": "use",
                               "id": b.get("id"), "name": b.get("name"),
                               "cmd": (b.get("input") or {}).get("command")})
                elif t == "tool_result":
                    s = str(b.get("content", ""))
                    info = classify(s)
                    info.update(type="tool_result", id=b.get("tool_use_id"),
                                chars=len(s))
                    bs.append(info)
            out.append({"role": m["role"], "blocks": bs})
        return out

    ini_struct = struct(msgs)   # prepare 会原地改 block，必须先抓初始快照

    def results_map(ms):
        out = {}
        for m in ms:
            if m.get("role") == "user" and isinstance(m.get("content"), list):
                for b in m["content"]:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        out[b.get("tool_use_id", "?")] = str(b.get("content", ""))
        return out

    def path_of(content):
        m = re.search(r"Full output: (.+)", content)
        if m:
            return m.group(1)
        m = re.fullmatch(r"\[Earlier tool result saved at (.+)\]", content)
        return m.group(1) if m else None

    def batch_total(ms):
        c = ms[-1].get("content")
        if not isinstance(c, list):
            return 0
        return sum(len(str(b.get("content", ""))) for b in c
                   if isinstance(b, dict) and b.get("type") == "tool_result")

    events = []
    wrapped = {}
    LAYERS = [("tool_result_budget", "b", 0), ("snip_compact", "s", 0),
              ("micro_compact", "c", 0), ("fit_tool_results", "c", 0),
              ("compact_history", "z", 1)]

    def make(name, node, api):
        real = getattr(C, name)

        def w(messages, *a, **k):
            before = copy.deepcopy(messages)   # 层会原地改 block，必须先深拷
            bn, bc = len(messages), C.estimate_chars(messages)
            ev = {"kind": "layer", "name": name, "node": node, "api": api,
                  "before_n": bn, "before_chars": bc}
            if name == "tool_result_budget":
                ev["batch_before"] = batch_total(before)
            if name == "micro_compact":
                res = [(i, j, b) for i, m in enumerate(before)
                       if m.get("role") == "user" and isinstance(m.get("content"), list)
                       for j, b in enumerate(m["content"])
                       if isinstance(b, dict) and b.get("type") == "tool_result"]
                unseen = C.unseen_tool_result_positions(before)
                consumed = [e for e in res if e[:2] not in unseen]
                ev["kept_recent"] = [b.get("tool_use_id")
                                     for _, _, b in consumed[-C.KEEP_RECENT_RESULTS:]]
            out = real(messages, *a, **k)
            ev["after_n"], ev["after_chars"] = len(out), C.estimate_chars(out)
            ev["struct"] = struct(out)         # 本层之后的上下文结构快照
            rb, ra = results_map(before), results_map(out)
            ev["changed"] = [
                {"id": tid, "before": len(ob), "after": len(ra[tid]),
                 "path": _rel(path_of(ra[tid]), sb) if path_of(ra[tid]) else None}
                for tid, ob in rb.items() if tid in ra and ra[tid] != ob]
            if name == "tool_result_budget":
                ev["batch_after"] = batch_total(out)
            if name == "snip_compact":
                marker = next((m["content"] for m in out
                               if isinstance(m.get("content"), str)
                               and re.fullmatch(r"\[\d+ messages archived at .+\]",
                                                m["content"])), None)
                if marker:
                    mm = re.fullmatch(r"\[(\d+) messages archived at (.+)\]", marker)
                    ev["archived"] = int(mm.group(1))
                    ev["transcript"] = _rel(mm.group(2), sb)
                    ev["head_n"] = next(i for i, m in enumerate(out)
                                        if m.get("content") == marker)
            if name == "compact_history":
                txt = out[0]["content"]
                mm = re.search(r"Full transcript: (.+)", txt)
                ev["transcript"] = _rel(mm.group(1), sb) if mm else None
                ev["summary"] = SUMMARY            # stub 模型的真实返回
                ev["summary_input_chars"] = len(C.summary_input(before))
                ev["message"] = txt
            events.append(ev)
            return out

        wrapped[name] = real
        setattr(C, name, w)

    for name, node, api in LAYERS:
        make(name, node, api)

    real_client = C.client
    C.client = types.SimpleNamespace(messages=types.SimpleNamespace(
        create=lambda *a, **k: types.SimpleNamespace(
            content=[types.SimpleNamespace(type="text", text=SUMMARY)],
            stop_reason="end_turn")))
    saved = (C.TOOL_RESULT_BATCH_CHAR_LIMIT, C.CONTEXT_CHAR_LIMIT)
    C.TOOL_RESULT_BATCH_CHAR_LIMIT = BATCH_LIMIT
    C.CONTEXT_CHAR_LIMIT = CONTEXT_LIMIT
    buf = io.StringIO()
    old = os.getcwd()
    os.chdir(sb)
    try:
        with contextlib.redirect_stdout(buf):
            final = C.prepare(msgs, REQUEST)
    finally:
        os.chdir(old)
        C.TOOL_RESULT_BATCH_CHAR_LIMIT, C.CONTEXT_CHAR_LIMIT = saved
        C.client = real_client
        mod.uuid = real_uuid
        for name in wrapped:
            delattr(C, name)

    names = [e["name"] for e in events]
    assert names == [l[0] for l in LAYERS], f"四层未按序全部触发: {names}"
    snip = events[1]
    # 首条 user 消息 == active_request → prepare 不会补回请求（条数守恒可验证）
    assert snip["after_n"] == snip["before_n"] - snip["archived"] + 1

    # 闸门：prepare 在 snip/micro/fit 之后用同一谓词决定是否进下一层。
    # 用捕获的真实层后快照重算，并断言与下一层真实输入一致。
    gate_node = {"snip_compact": "m", "micro_compact": "c", "fit_tool_results": "g"}
    trace = []
    for idx, ev in enumerate(events):
        if idx:
            prev = events[idx - 1]
            if prev["name"] in gate_node:
                assert ev["before_chars"] == prev["after_chars"]
                assert prev["after_chars"] > CONTEXT_LIMIT
                trace.append({"kind": "gate", "node": gate_node[prev["name"]],
                              "chars": prev["after_chars"], "limit": CONTEXT_LIMIT,
                              "next": ev["name"]})
        trace.append(ev)

    return {"request": REQUEST,
            "limits": {"batch": BATCH_LIMIT, "context": CONTEXT_LIMIT,
                       "target": int(CONTEXT_LIMIT * 0.8),
                       "large": C.LARGE_RESULT_CHAR_LIMIT,
                       "keep_recent": C.KEEP_RECENT_RESULTS},
            "initial": {"n": n0, "chars": c0, "struct": ini_struct},
            "trace": trace,
            "stdout": [l for l in buf.getvalue().splitlines() if l.strip()],
            "final": {"n": len(final), "chars": C.estimate_chars(final),
                      "message": final[0]["content"], "struct": struct(final)}}


# ---------------------------------------------------------------- 快照分组

def _sig(m):
    """模板签名：role＋block(类型,种类,结果字符数)。忽略 id/cmd 差异，
    让 cat f0…f28 这种同构轮次可以合并；结果种类/大小不同则不合并。"""
    return (m["role"], tuple(
        (b["type"], b["kind"], b.get("chars") if b["type"] == "tool_result" else None)
        for b in m["blocks"]))


def _group(struct):
    """重复模板分组：优先 2 消息轮次（≥3 轮），再单消息重复（≥3 条），
    否则一条消息一行。返回 [(msgs, k, r)]，孤立消息 k=r=1。"""
    out, i, n = [], 0, len(struct)
    sigs = [_sig(m) for m in struct]
    while i < n:
        hit = None
        for k in (2, 1):
            if i + 3 * k > n:
                continue
            tpl = sigs[i:i + k]
            r = 1
            while i + (r + 1) * k <= n and sigs[i + r * k:i + (r + 1) * k] == tpl:
                r += 1
            if r >= 3:
                hit = (k, r)
                break
        if hit:
            k, r = hit
            out.append((struct[i:i + k * r], k, r))
            i += k * r
        else:
            out.append(([struct[i]], 1, 1))
            i += 1
    return out


def _size_of(blocks):
    cs = [b["chars"] for b in blocks if b["type"] == "tool_result"]
    if not cs:
        return ""
    if len(set(cs)) == 1:
        return f"各 {cs[0]:,} 字符" if len(cs) > 1 else f"{cs[0]:,} 字符"
    return f"各 ≈{max(cs):,} 字符"


def _result_tail(b, multi):
    k = b["kind"]
    if k == "raw":
        return "xxxx…"
    if k == "pointer":
        return "磁盘指针" if multi else f"[Earlier tool result saved at {b['path']}]"
    if k == "preview":
        return f"<persisted-output> 落盘＋{b['preview_chars']:,} 字符预览"
    return ""


def _row_text(msgs, k, r):
    """一组消息 → 一行结构＋关键预览。"""
    if r >= 3 and k == 2:
        ub = msgs[1]["blocks"][0]
        kind = {"raw": "xxxx…", "pointer": "磁盘指针",
                "preview": "落盘预览"}[ub["kind"]]
        return (f"{r} 轮 × (assistant tool_use bash ＋ user tool_result {kind}"
                f" · {_size_of(msgs[1]['blocks'])})")
    if r >= 3 and k == 1:
        m = msgs[0]
        return f"{m['role']} · {m['blocks'][0]['type']} ×{r}"
    m = msgs[0]
    bs = m["blocks"]
    if bs[0]["type"] == "text":
        b = bs[0]
        if b["kind"] == "marker":
            return f"user · 归档标记 · [{b['archived']} messages archived at {b['path']}]"
        if b["kind"] == "summary":
            return b["text"]          # [Compacted] 全文（含请求＋摘要＋transcript 路径）
        return f"{m['role']} · text · {b['chars']} 字符 · “{b['text']}”"
    if bs[0]["type"] == "tool_use":
        if len(bs) == 1:
            return f"assistant · tool_use {bs[0]['id']} · {bs[0]['name']} {bs[0]['cmd']}"
        files = ", ".join((b.get("cmd") or "").replace("cat ", "") for b in bs)
        return f"assistant · tool_use ×{len(bs)} · bash cat {files}"
    head = (f"user · tool_result ×{len(bs)}" if len(bs) > 1
            else f"user · tool_result {bs[0]['id']}")
    return f"{head} · {_size_of(bs)} · {_result_tail(bs[0], len(bs) > 1)}"


def _fmt(v):
    return f"{v:,}"


def _ids(changed):
    return ", ".join(c["id"] for c in changed)


def frames(unit, data):
    """一步一动：每帧右栏＝当前上下文快照（替换式）＋紧凑 diff 条。
    快照行与上一帧做行级 diff，本层改动行高亮；闸门帧快照不变、判定行高亮。"""
    import difflib
    fr = []
    ini, lim = data["initial"], data["limits"]
    prev_texts = None
    cur_struct = ini["struct"]

    def emit(active, title, note, count, struct, diff_rows):
        nonlocal prev_texts
        texts = [_row_text(*g) for g in _group(struct)]
        hi = set()
        if prev_texts is not None:
            sm = difflib.SequenceMatcher(None, prev_texts, texts, autojunk=False)
            for op, _i1, _i2, j1, j2 in sm.get_opcodes():
                if op != "equal":
                    hi.update(range(j1, j2))
        rows = [("header", f"当前上下文 · {len(struct)} 条消息 · {_fmt(count)} 字符")]
        for idx, t in enumerate(texts):
            rows.append(("ctx", t, {"hi": True} if idx in hi else {}))
        rows.extend(diff_rows)
        fr.append({"active": active, "title": title, "note": note,
                   "count": count, "rows": rows})
        prev_texts = texts

    emit(["m"], "压缩前 · 进入管线",
         f"{ini['n']} 条消息 · {_fmt(ini['chars'])} 字符，四层按成本从低到高执行",
         ini["chars"], ini["struct"],
         [("detail", f"历史＝{HISTORY_ROUNDS} 轮 cat f0…f{HISTORY_ROUNDS-1}"
                     f"（各 {_fmt(RESULT_CHARS)} 字符）＋末批 3×{_fmt(RESULT_CHARS)} 结果")])

    for ev in data["trace"]:
        if ev["kind"] == "gate":
            nxt = ev["next"]
            label = {"micro_compact": "进入 micro_compact",
                     "fit_tool_results": "仍超限 → fit_tool_results（Step 3b）",
                     "compact_history": "仍超限 → compact_history（1 API）"}[nxt]
            emit([ev["node"]], "闸门 · 仍超限？", label, ev["chars"], cur_struct,
                 [("detail", f"判定：{_fmt(ev['chars'])} > {_fmt(ev['limit'])}"
                             f"（CONTEXT_CHAR_LIMIT）→ {label}", {"hi": "accent"})])
            continue

        name, node = ev["name"], ev["node"]
        bc, ac = ev["before_chars"], ev["after_chars"]
        bn, an = ev["before_n"], ev["after_n"]
        ch = ev["changed"]
        cur_struct = ev["struct"]
        total = ("detail", f"总量 {_fmt(bc)} → {_fmt(ac)} 字符 · 消息 {bn} → {an}")
        if name == "tool_result_budget":
            diff = [("detail", f"本层：{_ids(ch)} 落盘 .task_outputs/tool-results/"
                               f" · 上下文保留路径＋2,000 字符预览"),
                    ("detail", f"末批 {_fmt(ev['batch_before'])} → {_fmt(ev['batch_after'])}"
                               f" 字符 · 总量 {_fmt(bc)} → {_fmt(ac)} · 消息 {bn} → {an}")]
            emit([node], "层 1 · tool_result_budget",
                 "只处理末批：超大结果落盘，保留预览 · 0 API", ac, ev["struct"], diff)
        elif name == "snip_compact":
            diff = [("detail", f"本层：中间 {ev['archived']} 条归档 → {ev['transcript']}"
                               f" · 保留头 {ev['head_n']}＋标记 1＋尾 {an - ev['head_n'] - 1}"),
                    total]
            emit([node], "层 2 · snip_compact",
                 "头尾保留，中间归档到磁盘 · 0 API", ac, ev["struct"], diff)
        elif name == "micro_compact":
            diff = [("detail", f"本层：{_ids(ch)} → [Earlier tool result saved at …]"
                               f" · 保留最近 {lim['keep_recent']} 条"
                               f"（{', '.join(ev['kept_recent'])}）"),
                    total]
            emit([node], "层 3 · micro_compact",
                 "旧结果转可恢复磁盘指针，压向阈值 80% · 0 API", ac, ev["struct"], diff)
        elif name == "fit_tool_results":
            diff = [("detail", "本层：" + " · ".join(
                        f"{c['id']}（{_fmt(c['before'])}→{_fmt(c['after'])}）" for c in ch)
                        + " → 1,000 字符预览"),
                    total]
            emit([node], "层 3b · fit_tool_results",
                 "仍超限：最大结果落盘换 1,000 字符预览 · 0 API", ac, ev["struct"], diff)
        elif name == "compact_history":
            diff = [("detail", f"本层：先存 transcript → {ev['transcript']}"
                               f" · 摘要输入 {_fmt(ev['summary_input_chars'])} 字符"
                               f" · 1 API（受控模型），摘要全文见上方快照")]
            emit([node], "层 4 · compact_history",
                 "最后手段：一条摘要替换全部历史 · 1 API", ac, ev["struct"], diff)

    fin = data["final"]
    pct = (1 - fin["chars"] / ini["chars"]) * 100
    emit(["m"], "管线后 · 可发送",
         f"{fin['n']} 条消息 · {_fmt(fin['chars'])} 字符，请求与摘要保留", fin["chars"],
         fin["struct"],
         [("detail", f"[Compacted]＝Current user request＋Conversation summary"
                     f"＋transcript 路径 · 压缩 {pct:.2f}%")])
    return fr


def build(tag, unit, frames):
    """s08 专用右栏：每帧当前上下文快照（替换式）＋紧凑 diff 条。
    复用共享左图/折行/高度工具；行高亮从「最新一行」改为「本层改动行」。
    共享 figure_content.py 不改。"""
    import figure_content as fc
    fc.NODE_TEXT[tag] = NODE_TEXT
    n = len(frames)
    dur = n * fc.STEP

    def anim(hit):
        key = ";".join(f"{i/n:.4f}" for i in range(n + 1))
        val = ";".join("1" if i in hit else "0" for i in range(n + 1))
        return (f'<animate attributeName="opacity" calcMode="discrete" dur="{dur:.2f}s" '
                f'repeatCount="indefinite" keyTimes="{key}" values="{val}"/>')

    wrap = True
    left_g, content_h, diag_w, diag_h = fc.upstream_group(unit, frames, anim, wrap)
    H = int(fc.TOP + content_h + fc.FOOT)
    PX, PW, W = fc.PX, fc.PW, fc.W
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="{fc.FONT}">',
         '<defs>',
         '<filter id="sh" x="-14%" y="-14%" width="128%" height="136%">'
         '<feDropShadow dx="0" dy="1.5" stdDeviation="2.4" flood-color="#0f172a" flood-opacity="0.09"/></filter>',
         f'<marker id="ca" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{fc.MUTE_STROKE}"/></marker>',
         '<linearGradient id="pg" x1="0" x2="1"><stop offset="0%" stop-color="#2563eb"/><stop offset="100%" stop-color="#7c3aed"/></linearGradient>',
         '</defs>',
         f'<rect width="{W}" height="{H}" fill="{fc.PAPER}"/>',
         f'<text x="28" y="36" font-size="17.5" font-weight="650" fill="{fc.INK}">{fc.esc(tag)} · {fc.esc(unit["title"])}</text>',
         f'<text x="28" y="57" font-size="11.5" fill="{fc.MUTED}">受控模型 · 真实上游循环 · 每帧一步 · 共 {n} 步</text>',
         f'<line x1="28" y1="72" x2="{W-28}" y2="72" stroke="{fc.LINE}"/>']

    # 右侧内容卡
    s.append(f'<rect x="{PX}" y="{fc.TOP}" width="{PW}" height="{content_h:.0f}" rx="12" fill="{fc.CARD}" stroke="{fc.LINE}" filter="url(#sh)"/>')
    s.append(f'<text x="{PX+18}" y="114" font-size="12" font-weight="600" fill="{fc.INK}">{fc.esc(PANEL_TITLE)}</text>')
    s.append(f'<line x1="{PX+18}" y1="126" x2="{PX+PW-18}" y2="126" stroke="{fc.LINE}"/>')

    # 左半：上游原图（原样保留）+ 逐帧 SMIL 高亮
    s.append(left_g)

    # 内容行：每帧一份完整快照；本层改动行 WARM，闸门判定行 ACCENT
    for i, f in enumerate(frames):
        s.append(f'<g opacity="0">{anim({i})}')
        yy = 150
        ctxno = 0
        for row in f["rows"]:
            kind, text = row[0], row[1]
            meta = row[2] if len(row) > 2 else {}
            lines = fc.wrap_lines(text, PW - 92)
            if kind == "header":
                s.append(f'<text x="{PX+18}" y="{yy+2}" font-size="11" fill="{fc.MUTED}">{fc.esc(lines[0])}</text>')
                yy += 24
                continue
            row_h = 14 * (len(lines) + 1)
            hi = meta.get("hi")
            if hi:
                bar, fill = ((fc.ACCENT, fc.ACCENT_SOFT) if hi == "accent"
                             else (fc.WARM, fc.WARM_SOFT))
            else:
                bar, fill = fc.LINE, fc.PAPER
            s.append(f'<rect x="{PX+18}" y="{yy-13}" width="{PW-36}" height="{row_h}" rx="6" fill="{fill}"/>')
            s.append(f'<rect x="{PX+18}" y="{yy-13}" width="3" height="{row_h}" rx="1.5" fill="{bar}"/>')
            if kind == "ctx":
                ctxno += 1
                tag_txt = f"{ctxno:02d}"
            else:
                tag_txt = "└"
            ink = fc.INK if hi else fc.MUTED
            s.append(f'<text x="{PX+30}" y="{yy-1}" font-size="9.5" fill="{bar if hi else fc.FAINT}">{fc.esc(tag_txt)}</text>')
            for li, ln in enumerate(lines):
                s.append(f'<text x="{PX+30}" y="{yy+11+li*14}" font-size="11" font-family="{fc.MONO}" fill="{ink}">{fc.esc(ln)}</text>')
            yy += row_h + 6
        # 底部计数：estimate_chars ＋ 逐帧增量（减少显示为 -N）
        cy = H - 96 - 26
        prev = frames[i - 1]["count"] if i else None
        delta = "" if prev is None or f["count"] == prev else f"  {f['count']-prev:+d}"
        s.append(f'<line x1="{PX+18}" y1="{cy-16}" x2="{PX+PW-18}" y2="{cy-16}" stroke="{fc.LINE}"/>')
        s.append(f'<text x="{PX+18}" y="{cy+4}" font-size="11" fill="{fc.MUTED}">{fc.esc(COUNT_LABEL)}</text>')
        s.append(f'<text x="{PX+PW-18}" y="{cy+4}" text-anchor="end" font-size="14" font-family="{fc.MONO}" fill="{fc.INK}">{f["count"]:,}<tspan fill="{fc.WARM}" font-size="11">{fc.esc(delta)}</tspan></text>')
        s.append("</g>")

    # 底部字幕
    by = H - 66
    s.append(f'<line x1="28" y1="{by-16}" x2="{W-28}" y2="{by-16}" stroke="{fc.LINE}"/>')
    for i, f in enumerate(frames):
        s.append(f'<g opacity="0">{anim({i})}')
        s.append(f'<rect x="28" y="{by-7}" width="3" height="17" rx="1.5" fill="{fc.ACCENT}"/>')
        s.append(f'<text x="42" y="{by+6}" font-size="13.5" font-weight="600" fill="{fc.INK}">{fc.esc(f["title"])}</text>')
        s.append(f'<text x="42" y="{by+27}" font-size="12" fill="{fc.MUTED}">{fc.esc(f["note"])}</text>')
        s.append(f'<text x="{W-28}" y="{by+6}" text-anchor="end" font-size="11.5" font-family="{fc.MONO}" fill="{fc.FAINT}">{i+1:02d} / {n:02d}</text>')
        s.append("</g>")
    s.append(f'<rect x="28" y="{H-16}" width="{W-56}" height="3" rx="1.5" fill="{fc.LINE}"/>')
    for i in range(n):
        seg = (W - 56) / n
        s.append(f'<rect x="{28+i*seg:.1f}" y="{H-16}" width="{max(seg-2,1):.1f}" height="3" rx="1.5" fill="url(#pg)" opacity="0">{anim({i})}</rect>')
    s.append("</svg>")
    return "\n".join(s)