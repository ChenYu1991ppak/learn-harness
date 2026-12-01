"""s15 集成机制动图插件：messages 增长 + 挂载点事件页 interleaved（frames_s04 式）。

教学目标：前十四章的子系统挂在同一个 while True 上——
  cron/background 通知注入 → prepare_context(s08 压缩) → update_context(s09 记忆选择)
  → assemble_tool_pool(s14) → LLM → tool_use? → PreToolUse 闸门(s03/s04)
  → 工具执行(builtin+MCP) → PostToolUse(s04) → tool_result 写回 → 下一轮；
  末轮无 tool_use → Stop hook → remember_after_turn(s09 记忆提取) → 返回。

微例复现 micro.run() 的 s15 预置（记忆文件 / 后台任务 / 一次性 cron），脚本回复沿用 S15。
透明包住挂载点函数抓真实事件（同 m04 抓 hook 的受控口径），上游源码一字不动。
"""
import contextlib
import io
import json
import pathlib
import re
import sys
import threading
import time
import types

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import figure_content as fc  # noqa: E402

# ---- 右栏 / 高亮配置 -------------------------------------------------------
PANEL_TITLE = "messages + 挂载点事件"
ROW_LABEL = "挂载 {}"
COUNT_LABEL = "messages 实际条数"

# 语义节点 → 上游 system-architecture.svg 里真实存在的标签子串（已用 match_node 验证）。
# 写回不用 "tool_result / task_notification" 标签：它会就近匹配到「治理→闸门」的对角箭头，
# 而非真正的返回箭头；返回箭头落点是 messages[]，故写回页高亮 msg。
NODE_TEXT = {
    "msg": "messages[]",
    "cron": "s12 cron scheduler",
    "bg": "s11 background",
    "inject": "cron / background 注入",
    "prep": "s08 compact pipeline",
    "mem": "s09 memory selection",
    "pool": "TOOL POOL: 26 builtins",
    "llm": "LLM",
    "dec": "tool_use block?",
    "gate": "工具前闸门",
    "exec": "handlers",
    "post": "s04 hooks",
    "stop": "Stop hooks",
}


# ---- 受控微例 -------------------------------------------------------------
class _Block:
    """stub 模型回复 block：属性访问同 SimpleNamespace，但 repr 稳定（无内存地址），
    保证上游 estimate_size = len(json.dumps(messages, default=str)) 跨进程确定。"""
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def __repr__(self):
        return json.dumps(self.__dict__, ensure_ascii=False, sort_keys=True, default=str)


def _resp(blocks):
    return types.SimpleNamespace(content=blocks, stop_reason="end_turn")


def _tool(i, name, **inp):
    return _Block(type="tool_use", id=f"t{i}", name=name, input=inp)


def _text(t):
    return _Block(type="text", text=t)


def _snapshot(msgs):
    """真实 messages → 紧凑显示结构。修复 dict text block 取 content 致空文本的问题。"""
    out = []
    for m in msgs:
        c = m.get("content")
        if isinstance(c, str):
            out.append({"role": m["role"], "kind": "text", "text": c})
            continue
        for b in c:
            if isinstance(b, dict):
                t = b.get("type", "?")
                if t == "tool_use":
                    out.append({"role": m["role"], "kind": "tool_use",
                                "name": b.get("name", ""),
                                "text": json.dumps(b.get("input", {}), ensure_ascii=False)[:200]})
                elif t == "tool_result":
                    out.append({"role": m["role"], "kind": "tool_result",
                                "text": str(b.get("content", ""))[:400]})
                else:
                    out.append({"role": m["role"], "kind": t,
                                "text": str(b.get("text", ""))[:400]})
            else:
                t = getattr(b, "type", "?")
                if t == "tool_use":
                    out.append({"role": m["role"], "kind": "tool_use",
                                "name": getattr(b, "name", ""),
                                "text": json.dumps(getattr(b, "input", {}), ensure_ascii=False)[:200]})
                elif t == "tool_result":
                    out.append({"role": m["role"], "kind": "tool_result",
                                "text": str(getattr(b, "content", ""))[:400]})
                else:
                    out.append({"role": m["role"], "kind": t,
                                "text": str(getattr(b, "text", ""))[:400]})
    return out


def micro(mod, sb):
    import os
    import shutil
    from micro import S15  # 沿用同一脚本回复 / prompt

    # 清沙箱残留，保证两次连跑一致
    shutil.rmtree(mod.MEMORY_RUNTIME.MEMORY_DIR, ignore_errors=True)
    for p in ("note.txt",):
        (sb / p).unlink(missing_ok=True)
    mod.random.seed(15)  # cron job id 确定

    # 预置：记忆文件（同 run()）
    mod.MEMORY_RUNTIME.write_memory_file(
        "deploy-target", "project", "部署目标环境",
        "部署到 staging.example.com，blue-green 切换。")

    events, seen = [], []
    msgs = [{"role": "user", "content": S15["prompt"]}]
    ansi = re.compile(r"\x1b\[[0-9;]*m")

    def ev(kind, **kw):
        kw["kind"] = kind
        kw["msg_count"] = len(msgs)
        events.append(kw)

    # 脚本回复（稳定 repr block）
    replies = []
    for reply in S15["replies"]:
        blocks = []
        for b in reply:
            if getattr(b, "type", None) == "tool_use":
                blocks.append(_tool(len(replies) + 1, b.name, **b.input))
            else:
                blocks.append(_text(b.text))
        replies.append(blocks)
    state = {"i": 0}

    def create(*a, **kw):
        msgs_in = kw.get("messages") or []
        seen.append(_snapshot(msgs_in))
        ev("llm", tools=len(kw.get("tools", [])),
           system_chars=len(str(kw.get("system", ""))))
        i = state["i"]; state["i"] += 1
        return _resp(replies[i] if i < len(replies) else [_text("done")])

    # 记忆 runtime 单独 stub（import 时绑定真实 client，必须覆盖）
    mem_candidate = [{"name": "deploy-target", "type": "project", "scope": "persistent",
                      "description": "部署目标环境",
                      "body": "部署到 staging.example.com，blue-green 切换。"}]

    def mem_create(*a, **kw):
        prompt = (kw.get("messages") or [{}])[0].get("content", "")
        if "Select memory records" in prompt:
            return _resp([_text("[0]")])
        if "Extract only durable knowledge" in prompt:
            return _resp([_text(json.dumps(mem_candidate, ensure_ascii=False))])
        return _resp([_text("[]")])

    # 透明包挂载点
    real_prep = mod.prepare_context
    real_upd = mod.update_context
    real_pool = mod.assemble_tool_pool
    real_consume = mod.consume_cron_queue
    real_collect = mod.collect_background_results
    real_ack = mod.acknowledge_cron_jobs
    real_hooks = mod.trigger_hooks
    real_exec = mod.call_tool_handler
    real_remember = mod.remember_after_turn
    real_store = mod.MEMORY_RUNTIME.should_store_memory
    store_log = []

    def prep_obs(messages, active_request):
        n0, c0 = len(messages), mod.estimate_size(messages)
        out = real_prep(messages, active_request)
        ev("prepare", n0=n0, c0=c0, n1=len(messages), c1=mod.estimate_size(messages),
           limit=mod.CONTEXT_LIMIT, over=c0 > mod.CONTEXT_LIMIT)
        return out

    def upd_obs(context, messages):
        out = real_upd(context, messages)
        ev("update", catalog=out.get("memory_catalog", ""),
           memories=out.get("memories", ""),
           mcp=out.get("connected_mcp", []), teammates=out.get("active_teammates", []))
        return out

    def pool_obs():
        tools, handlers = real_pool()
        ev("pool", tools=len(tools), handlers=len(handlers), mcp=list(mod.mcp_clients.keys()))
        return tools, handlers

    def consume_obs():
        fired = real_consume()
        if fired:
            ev("cron", jobs=[{"id": j.id, "cron": j.cron, "prompt": j.prompt,
                              "recurring": j.recurring, "durable": j.durable} for j in fired])
        return fired

    def collect_obs():
        notes = real_collect()
        if notes:
            ev("bg", notes=notes)
        return notes

    def ack_obs(jobs):
        if jobs:
            ev("ack", ids=[j.id for j in jobs])
        return real_ack(jobs)

    def hooks_obs(event, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            res = real_hooks(event, *args)
        # 后台 worker 线程的 PostToolUse 不属于主循环叙事，只执行不记录
        if threading.current_thread() is not threading.main_thread():
            return res
        lines = [ansi.sub("", l).rstrip() for l in buf.getvalue().splitlines() if l.strip()]
        kind = {"PreToolUse": "pre", "PostToolUse": "post", "Stop": "stop"}.get(event, "hook")
        e = {"event": event, "lines": lines}
        if event in ("PreToolUse", "PostToolUse"):
            e["tool"] = args[0].name
        if event == "PreToolUse":
            e["blocked"] = res
        if event == "PostToolUse":
            e["chars"] = len(str(args[1]))
        ev(kind, **e)
        return res

    def exec_obs(handler, args, name):
        out = real_exec(handler, args, name)
        ev("exec", name=name, chars=len(str(out)), out=str(out)[:200])
        return out

    def store_obs(candidate, existing):
        ok = real_store(candidate, existing)
        store_log.append({"name": candidate.get("name", ""), "stored": bool(ok)})
        return ok

    def remember_obs(messages):
        before = {r["filename"] for r in mod.MEMORY_RUNTIME.list_memory_files()}
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            real_remember(messages)
        after = {r["filename"] for r in mod.MEMORY_RUNTIME.list_memory_files()}
        ev("remember", stored=len(after - before), new_files=sorted(after - before),
           candidates=list(store_log),
           lines=[ansi.sub("", l).rstrip() for l in buf.getvalue().splitlines() if l.strip()])

    real_client = mod.client
    real_mem_client = mod.MEMORY_RUNTIME.client
    mod.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
    mod.MEMORY_RUNTIME.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=mem_create))
    mod.prepare_context = prep_obs
    mod.update_context = upd_obs
    mod.assemble_tool_pool = pool_obs
    mod.consume_cron_queue = consume_obs
    mod.collect_background_results = collect_obs
    mod.acknowledge_cron_jobs = ack_obs
    mod.trigger_hooks = hooks_obs
    mod.call_tool_handler = exec_obs
    mod.remember_after_turn = remember_obs
    mod.MEMORY_RUNTIME.should_store_memory = store_obs

    old = os.getcwd(); os.chdir(sb)
    try:
        # 预置后台任务 + 一次性 cron（同 run()），等后台完成保证通知在第 1 轮顶部注入
        bg = types.SimpleNamespace(name="bash", id="bg1",
                                   input={"command": "sleep 0.2", "run_in_background": True})
        mod.start_background_task(bg, mod.BUILTIN_HANDLERS)
        deadline = time.time() + 5
        while time.time() < deadline:
            with mod.background_lock:
                if all(t["status"] != "running" for t in mod.background_tasks.values()):
                    break
            time.sleep(0.02)
        job = mod.schedule_job("* * * * *", "run date", recurring=False, durable=False)
        mod._enqueue_due_job(job)
        with contextlib.redirect_stdout(io.StringIO()):
            mod.agent_loop(msgs, real_upd({}, msgs), S15["prompt"])
    finally:
        os.chdir(old)
        mod.client = real_client
        mod.MEMORY_RUNTIME.client = real_mem_client
        mod.prepare_context = real_prep
        mod.update_context = real_upd
        mod.assemble_tool_pool = real_pool
        mod.consume_cron_queue = real_consume
        mod.collect_background_results = real_collect
        mod.acknowledge_cron_jobs = real_ack
        mod.trigger_hooks = real_hooks
        mod.call_tool_handler = real_exec
        mod.remember_after_turn = real_remember
        mod.MEMORY_RUNTIME.should_store_memory = real_store

    return {"tag": "s15", "prompt": S15["prompt"], "seen": seen,
            "final": _snapshot(msgs), "events": events}


# ---- 帧序列 ---------------------------------------------------------------
def _mrow(m):
    k = m["kind"]
    if k == "tool_use":
        return ("tool_use", f'{m.get("name", "")} {m["text"]}')
    if k == "tool_result":
        return ("tool_result", m["text"])
    return ("text", m["text"])


def _mem_body(memories_json):
    try:
        items = json.loads(memories_json) if memories_json else []
    except Exception:
        return 0, ""
    if not items:
        return 0, ""
    content = items[0].get("content", "")
    body = content.split("---")[-1].strip()
    return len(items), body


def frames(unit, data):
    msgs = data["final"]
    events = data["events"]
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

    def next_ev(kind=None):
        nonlocal ei
        e = events[ei]; ei += 1
        if kind is not None:
            assert e["kind"] == kind, f"事件序错位: {e['kind']} != {kind}"
        return e

    def msg_count():
        return sum(1 for r in rows if r[0] in ("tool_use", "tool_result", "text"))

    def hook_row(e):
        if e["lines"]:
            text = "\n".join(e["lines"])
        elif e["event"] == "PostToolUse":
            text = f'（无 stdout：{e["chars"]} 字符 ≤ 100000，未触发警告）'
        else:
            text = "（无 stdout）"
        return ("hook", text, {"event": e["event"]})

    # 丢弃循环启动前那次 assemble_tool_pool（与第 1 轮重复）
    if events and events[0]["kind"] == "pool":
        ei = 1

    add_msgs(1)
    emit(["msg"], 1, "用户提问", "messages 里只有这一条")

    # 第 1 轮顶部注入：cron / background（仅有事件时成页）
    i = 1
    while i < len(msgs) and msgs[i]["role"] == "user" and msgs[i]["kind"] == "text":
        e = next_ev()
        assert e["kind"] in ("cron", "bg")
        add_msgs(i + 1)
        if e["kind"] == "cron":
            j = e["jobs"][0]
            rows.append(("detail", f'└ {j["cron"]} · {j["prompt"]} · 一次性（非持久）'))
            emit(["cron", "inject"], i + 1, "第 1 轮 · cron 到点注入",
                 "consume_cron_queue 取出到点 job，注入 messages")
        else:
            emit(["bg", "inject"], i + 1, "第 1 轮 · 后台完成通知注入",
                 "后台任务完成 → task_notification 注入 messages")
        i += 1

    rnd = 0
    while i < len(msgs):
        m = msgs[i]; rnd += 1
        # 每轮 LLM 前的三个挂载点
        ep = next_ev("prepare")
        rows.append(("mount", f'prepare_context：{ep["n0"]} 条 / {ep["c0"]:,} 字符 → '
                              f'{ep["n1"]} 条 / {ep["c1"]:,}（未超限，0 API）'))
        emit(["prep"], msg_count(),
             f"第 {rnd} 轮 · 压缩管线", "每轮 LLM 前都过同一管线")
        eu = next_ev("update")
        k, body = _mem_body(eu["memories"])
        rows.append(("mount", f"update_context → 召回 {k} 条记忆"))
        if rnd == 1 and body:
            rows.append(("detail", f"└ {body}"))
        emit(["mem"], msg_count(),
             f"第 {rnd} 轮 · 记忆选择注入",
             "选中正文进 system prompt" if rnd == 1 else "每轮刷新召回（同一请求）")
        eo = next_ev("pool")
        rows.append(("mount", f'assemble_tool_pool → {eo["tools"]} 工具 / '
                              f'{eo["handlers"]} handlers（MCP {len(eo["mcp"])}）'))
        emit(["pool"], msg_count(),
             f"第 {rnd} 轮 · 工具池现组", "builtin + 已连接 MCP 每轮重组")

        if m["kind"] == "tool_use":
            next_ev("llm")
            add_msgs(i + 1)
            if ei < len(events) and events[ei]["kind"] == "ack":
                next_ev("ack")
                rows.append(("detail", "└ cron acknowledge：一次性 job 已移除"))
            emit(["llm"], i + 1, f"第 {rnd} 轮 · LLM 生成", "提出一次工具调用")
            emit(["dec"], i + 1, "判断：有 tool_use？", "有 → 继续循环")
            epre = next_ev("pre")
            rows.append(hook_row(epre))
            emit(["gate"], i + 1, "PreToolUse 闸门 · 放行",
                 (epre["lines"][0] if epre["lines"] else "permission 未拦")[:60])
            eexec = next_ev("exec")
            emit(["exec"], i + 1, f'执行 {eexec["name"]}', eexec["out"][:60])
            epost = next_ev("post")
            rows.append(hook_row(epost))
            emit(["post"], i + 1, "PostToolUse hook",
                 f'{epost["chars"]} 字符，未过阈值')
            add_msgs(i + 2)
            emit(["msg"], i + 2, "结果写回 messages", "作为 user 消息追加，回到循环顶部")
            i += 2
        else:
            next_ev("llm")
            add_msgs(i + 1)
            emit(["llm"], i + 1, f"第 {rnd} 轮 · LLM 生成", "这次没有工具调用")
            emit(["dec"], i + 1, "判断：无 tool_use", "退出循环")
            estop = next_ev("stop")
            rows.append(hook_row(estop))
            emit(["stop"], i + 1, "Stop hook · 收尾",
                 (estop["lines"][0] if estop["lines"] else "循环在此收尾")[:60])
            erem = next_ev("remember")
            cand = erem["candidates"]
            rows.append(("mount", f'remember_after_turn → 提取候选 {len(cand)} 条，'
                                  f'新增 {erem["stored"]}'))
            if cand and not cand[0]["stored"]:
                rows.append(("detail", f'└ should_store_memory：{cand[0]["name"]} 同名已在库 → 去重跳过'))
            emit(["mem"], i + 1, "回合结束 · 记忆提取", "循环返回；记忆去重落盘")
            i += 1
    assert ei == len(events), "有事件未被任何帧消费"
    return fr


# ---- 自定义整图（wrap=True，复用 fc 渲染助手） ----------------------------
def build(tag, unit, frames):
    # figure_content 以 __main__ 运行时，本插件 import 的是另一份模块副本；
    # main() 把 NODE_TEXT 覆盖写进 __main__ 副本，这里同步到 build 实际使用的副本。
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
    esc = fc.esc

    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" font-family="{fc.FONT}">',
         '<defs>',
         '<filter id="sh" x="-14%" y="-14%" width="128%" height="136%">'
         '<feDropShadow dx="0" dy="1.5" stdDeviation="2.4" flood-color="#0f172a" flood-opacity="0.09"/></filter>',
         f'<marker id="ca" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{fc.MUTE_STROKE}"/></marker>',
         '<linearGradient id="pg" x1="0" x2="1"><stop offset="0%" stop-color="#2563eb"/><stop offset="100%" stop-color="#7c3aed"/></linearGradient>',
         '</defs>',
         f'<rect width="{W}" height="{H}" fill="{fc.PAPER}"/>',
         f'<text x="28" y="36" font-size="17.5" font-weight="650" fill="{fc.INK}">{esc(tag)} · {esc(unit["title"])}</text>',
         f'<text x="28" y="57" font-size="11.5" fill="{fc.MUTED}">受控模型 · 真实上游循环 · 每帧一步 · 共 {n} 步</text>',
         f'<line x1="28" y1="72" x2="{W-28}" y2="72" stroke="{fc.LINE}"/>']
    s.append(f'<rect x="{PX}" y="{fc.TOP}" width="{PW}" height="{content_h:.0f}" rx="12" fill="{fc.CARD}" stroke="{fc.LINE}" filter="url(#sh)"/>')
    s.append(f'<text x="{PX+18}" y="114" font-size="12" font-weight="600" fill="{fc.INK}">{esc(PANEL_TITLE)}</text>')
    s.append(f'<line x1="{PX+18}" y1="126" x2="{PX+PW-18}" y2="126" stroke="{fc.LINE}"/>')
    s.append(left_g)
    for i, f in enumerate(frames):
        s.append(f'<g opacity="0">{anim({i})}')
        parts, _ = fc._render_rows(f["rows"], 150, wrap, ROW_LABEL)
        s += parts
        cy = H - 96 - 26
        prev = frames[i - 1]["count"] if i else None
        delta = "" if prev is None or f["count"] == prev else f'  +{f["count"]-prev}'
        s.append(f'<line x1="{PX+18}" y1="{cy-16}" x2="{PX+PW-18}" y2="{cy-16}" stroke="{fc.LINE}"/>')
        s.append(f'<text x="{PX+18}" y="{cy+4}" font-size="11" fill="{fc.MUTED}">{esc(COUNT_LABEL)}</text>')
        s.append(f'<text x="{PX+PW-18}" y="{cy+4}" text-anchor="end" font-size="14" font-family="{fc.MONO}" fill="{fc.INK}">{f["count"]}<tspan fill="{fc.WARM}" font-size="11">{esc(delta)}</tspan></text>')
        s.append("</g>")
    by = H - 66
    s.append(f'<line x1="28" y1="{by-16}" x2="{W-28}" y2="{by-16}" stroke="{fc.LINE}"/>')
    for i, f in enumerate(frames):
        s.append(f'<g opacity="0">{anim({i})}')
        s.append(f'<rect x="28" y="{by-7}" width="3" height="17" rx="1.5" fill="{fc.ACCENT}"/>')
        s.append(f'<text x="42" y="{by+6}" font-size="13.5" font-weight="600" fill="{fc.INK}">{esc(f["title"])}</text>')
        s.append(f'<text x="42" y="{by+27}" font-size="12" fill="{fc.MUTED}">{esc(f["note"])}</text>')
        s.append(f'<text x="{W-28}" y="{by+6}" text-anchor="end" font-size="11.5" font-family="{fc.MONO}" fill="{fc.FAINT}">{i+1:02d} / {n:02d}</text>')
        s.append("</g>")
    s.append(f'<rect x="28" y="{H-16}" width="{W-56}" height="3" rx="1.5" fill="{fc.LINE}"/>')
    for i in range(n):
        seg = (W - 56) / n
        s.append(f'<rect x="{28+i*seg:.1f}" y="{H-16}" width="{max(seg-2,1):.1f}" height="3" rx="1.5" fill="url(#pg)" opacity="0">{anim({i})}</rect>')
    s.append("</svg>")
    return "\n".join(s)