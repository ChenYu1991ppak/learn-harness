"""s11 机制动图插件：后台 —— 慢操作不阻塞主循环。

受控微例：stub client 驱动 vendored 真实 agent_loop（同 m04 的受控口径），
透明包一层 wrapper 抓取各机制入口的真实状态；上游源码一字不动。

轨迹（4 次模型调用 = 3 工具轮 + 作答）：
  #1 bash `sleep 1 && echo build-ok` (run_in_background=true)
     → 判定 True → start 立即返回 bg_0001 → 占位 tool_result 写回
  #2 bash `echo main-continues`（同步；后台线程仍在跑 → 真实「等待期间干别的」）
  #3 read_file package.json（同步）；这次模型调用模拟真实 API 延迟，
     轮询等待后台就绪 —— 保证通知在第 4 轮循环顶部被 inject 收集
  #4 纯文本作答（通知已在 messages 里）

时序确定性：inject_background_results 只在循环顶部跑；#3 的等待保证线程
在第 4 轮顶部之前完成。状态文本（task_id / status / 通知原文）恒定，
计时数字（start 返回耗时、线程耗时）量级一致。

右栏：会话 block 用 message NN 编号；机制事件（判定 / start 返回 / 线程完成 /
inject 计数）用 detail（└ 不编号），同 frames_s03 闸门口径。通知按 vendored
真实行为渲染——inject 把通知 extend 进最后一条 user 消息的 content（非新 message）。
"""
import json
import types


# ---- 受控微例的小工具（与 micro.py 同格式，自包含避免加载副作用）----

def _resp(blocks):
    return types.SimpleNamespace(content=blocks, stop_reason="end_turn")


def _tool(i, name, **inp):
    return types.SimpleNamespace(type="tool_use", id=f"t{i}", name=name, input=inp)


def _text(t):
    return types.SimpleNamespace(type="text", text=t)


def _snapshot(msgs):
    out = []
    for m in msgs:
        c = m.get("content")
        if isinstance(c, str):
            out.append({"role": m["role"], "kind": "text", "text": c})
            continue
        for b in c:
            if isinstance(b, dict):
                bt = b.get("type", "?")
                if bt == "tool_use":
                    out.append({"role": m["role"], "kind": "tool_use",
                                "name": b.get("name", ""),
                                "text": json.dumps(b.get("input", {}), ensure_ascii=False)[:200]})
                elif bt == "text":
                    # vendored inject 的通知 block 是 {"type":"text","text":…}（读 text 而非 content）
                    out.append({"role": m["role"], "kind": "text",
                                "text": str(b.get("text", ""))[:400]})
                else:
                    out.append({"role": m["role"], "kind": bt,
                                "text": str(b.get("content", ""))[:400]})
            else:
                t = getattr(b, "type", "?")
                if t == "tool_use":
                    out.append({"role": m["role"], "kind": "tool_use",
                                "name": getattr(b, "name", ""),
                                "text": json.dumps(getattr(b, "input", {}), ensure_ascii=False)[:200]})
                else:
                    out.append({"role": m["role"], "kind": t,
                                "text": getattr(b, "text", "")[:400]})
    return out


def _mrow(m):
    k = m["kind"]
    if k == "tool_use":
        return ("tool_use", f'{m.get("name", "")} {m["text"]}')
    if k == "tool_result":
        return ("tool_result", m["text"])
    return ("text", m["text"])


def _blocks(msgs):
    return sum(len(m["content"]) if isinstance(m["content"], list) else 1 for m in msgs)


# ---- 语义节点 → 上游 background-tasks-overview.svg 真实标签子串 ----
NODE_TEXT = {
    "m": "messages",
    "l": "LLM call",
    "k": "background=true → 后台线程",   # TOOL DISPATCH 框（含 false/true 两分支）
    "w": "后台线程执行",                  # BackgroundManager.start(block) 所在框
    "n": "继续其他工具",                  # s11 时间线：主循环继续干别的
    "c": "后续轮次收集",                  # collect / inject 通知框
}

PANEL_TITLE = "messages + 后台机制"
ROW_LABEL = "步"
COUNT_LABEL = "后台任务数"


def micro(mod, sb):
    """stub client 驱动真实 agent_loop，透明抓取后台机制各入口的真实状态。"""
    import contextlib
    import io
    import os
    import time

    # runtime.load 缓存模块：重置 BackgroundManager，保证 _counter 从 0 起（确定性）。
    mod.BACKGROUND = mod.BackgroundManager()

    (sb / "package.json").write_text('{"name": "demo", "scripts": {"test": "pytest"}}\n')
    prompt = ("把 sleep 1 && echo build-ok 放到后台跑，等待期间做点别的，"
              "完成后告诉我结果。")
    replies = [
        [_tool(1, "bash", command="sleep 1 && echo build-ok", run_in_background=True)],
        [_tool(2, "bash", command="echo main-continues")],
        [_tool(3, "read_file", path="package.json")],
        [_text("后台任务 bg_0001 已完成（build-ok）；等待期间跑了 echo、读了 "
               "package.json；主循环没有被 sleep 阻塞。")],
    ]

    decisions, execs, injects, collects = [], [], [], []
    start_info, thread_info = {}, {}
    state = {"i": 0, "tid": None, "t0": None}

    real_should = mod.should_run_background
    real_start = mod.start_background_task
    real_exec = mod.execute_tool
    real_inject = mod.inject_background_results
    real_collect = mod.collect_background_results
    real_client = mod.client

    def should(name, inp):
        r = real_should(name, inp)
        decisions.append({"name": name, "input": inp, "result": r})
        return r

    def start(block):
        buf = io.StringIO()
        t0 = time.time()
        with contextlib.redirect_stdout(buf):
            tid = real_start(block)
        el = time.time() - t0
        state["tid"], state["t0"] = tid, t0
        start_info.update(task_id=tid, elapsed=el, command=block.input["command"],
                          status=mod.BACKGROUND.tasks[tid]["status"],
                          stdout=buf.getvalue().strip())
        return tid

    def execute(block):
        out = real_exec(block)
        execs.append({"name": block.name, "input": block.input, "output": out,
                      "bg": {k: v["status"] for k, v in mod.BACKGROUND.tasks.items()}})
        return out

    def collect():
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            notes = real_collect()
        collects.append({"notes": notes, "stdout": buf.getvalue().strip(),
                         "tasks_after": len(mod.BACKGROUND.tasks)})
        return notes

    def inject(messages):
        bl, bb = len(messages), _blocks(messages)
        n = real_inject(messages)
        injects.append({"n": n, "before_len": bl, "after_len": len(messages),
                        "before_blocks": bb, "after_blocks": _blocks(messages)})
        return n

    seen = []

    def create(*a, **kw):
        msgs = kw.get("messages") or []
        seen.append(_snapshot(msgs))
        i = state["i"]
        state["i"] += 1
        if i == 2:
            # 第 3 次模型调用：模拟真实 API 延迟，轮询等待后台就绪。
            # inject 只在循环顶部跑，此等待保证第 4 轮顶部必然收集到通知（确定性同步）。
            tid = state["tid"]
            deadline = time.time() + 20
            while tid not in mod.BACKGROUND._ready and time.time() < deadline:
                time.sleep(0.02)
            thread_info.update(task_id=tid,
                               status=mod.BACKGROUND.tasks.get(tid, {}).get("status"),
                               result=mod.BACKGROUND.results.get(tid),
                               elapsed=time.time() - state["t0"],
                               ready=list(mod.BACKGROUND._ready))
        return _resp(replies[i] if i < len(replies) else [_text("done")])

    mod.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
    mod.should_run_background = should
    mod.start_background_task = start
    mod.execute_tool = execute
    mod.inject_background_results = inject
    mod.collect_background_results = collect
    msgs = [{"role": "user", "content": prompt}]
    old = os.getcwd()
    os.chdir(sb)
    try:
        mod.agent_loop(msgs)
    finally:
        os.chdir(old)
        mod.client = real_client
        mod.should_run_background = real_should
        mod.start_background_task = real_start
        mod.execute_tool = real_exec
        mod.inject_background_results = real_inject
        mod.collect_background_results = real_collect
    return {"tag": "s11", "prompt": prompt, "final": _snapshot(msgs), "seen": seen,
            "decisions": decisions, "execs": execs, "injects": injects,
            "collects": collects, "start": start_info, "thread": thread_info}


def frames(unit, data):
    """一动一页：18 页 = s01 基线 15 页 + 3 个后台机制页。

    计数行 = len(BACKGROUND.tasks) 的真实生命周期：0 →1(start) →1(线程完成仍登记)
    →0(collect 弹出)。机制事件用 detail 行，会话 block 用 message 行，只在变更页追加。
    """
    msgs = data["final"]
    dec, execs = data["decisions"], data["execs"]
    start, thread = data["start"], data["thread"]
    injects, collects = data["injects"], data["collects"]
    rows, fr = [], []

    def emit(active, count, title, note):
        fr.append({"active": active, "title": title, "note": note,
                   "count": count, "rows": list(rows)})

    def add_msg(idx):
        rows.append(_mrow(msgs[idx]))

    # 1 用户提问
    add_msg(0)
    emit(["m"], 0, "用户提问", "messages 里只有这一条；后台任务数 0")
    # 2 轮1 · LLM 生成
    add_msg(1)
    emit(["l"], 0, "第 1 轮 · LLM 生成", "提出带 run_in_background=true 的 bash")
    # 3 判定 True
    rows.append(("detail", f"should_run_background('bash', run_in_background=True) → {dec[0]['result']}"))
    emit(["k"], 0, "判定：要后台执行吗？", "bash 且 run_in_background 为 True → 走后台分支")
    # 4 start 立即返回（真实返回文本 + 耗时）
    rows.append(("detail", f"BACKGROUND.start → {start['task_id']!r} · {start['elapsed']:.3f}s 返回 · status={start['status']}"))
    emit(["w"], 1, "start 立即返回", "登记任务 + 起 daemon 线程，立刻返回 bg_id，不等命令跑完")
    # 5 占位结果写回
    add_msg(2)
    emit(["m"], 1, "占位结果写回 messages", "tool_result 是占位文本，主循环得以继续")
    # 6 轮2 · LLM 生成
    add_msg(3)
    emit(["l"], 1, "第 2 轮 · LLM 生成", "bg_0001 仍在跑，主循环提出 echo")
    # 7 判定 False（echo）
    rows.append(("detail", f"should_run_background('bash', {{command: echo …}}) → {dec[1]['result']} → 同步"))
    emit(["k"], 1, "判定：要后台执行吗？", "没有 run_in_background → 走同步分支")
    # 8 主循环继续干别的：执行 echo（真实输出 + 此刻后台仍 running）
    rows.append(("detail", f"run_bash('echo main-continues') → {execs[1]['output']!r} · bg_0001 仍 {execs[1]['bg'].get('bg_0001')}"))
    emit(["n"], 1, "主循环继续其他工具", "等待期间同步执行 echo，没有被 sleep 阻塞")
    # 9 echo 结果写回
    add_msg(4)
    emit(["m"], 1, "结果写回 messages", "echo 结果作为 user 消息追加")
    # 10 轮3 顶部 · collect 检查仍 running
    rows.append(("detail", f"inject_background_results → {injects[2]['n']} 条通知（bg_0001 running，保留任务状态）"))
    emit(["c"], 1, "第 3 轮顶部 · 收集检查", "LLM 调用前 collect：未完成 → 0 条通知")
    # 11 线程完成结果就绪
    rows.append(("detail", f"bg_0001 status={thread['status']} · results={thread['result']!r} · 线程耗时 ~{thread['elapsed']:.1f}s"))
    emit(["w"], 1, "线程完成，结果就绪", "模型调用等待期间，线程把结果写回 results / _ready")
    # 12 轮3 · LLM 生成
    add_msg(5)
    emit(["l"], 1, "第 3 轮 · LLM 生成", "提出 read_file（模型调用延迟覆盖线程完成）")
    # 13 判定 False（read_file）
    rows.append(("detail", f"should_run_background('read_file', …) → {dec[2]['result']} → 同步"))
    emit(["k"], 1, "判定：要后台执行吗？", "非 bash 工具 → 一律同步")
    # 14 执行 read_file
    rows.append(("detail", f"run_read('package.json') → {len(execs[2]['output'])} 字符 · bg_0001 {execs[2]['bg'].get('bg_0001')}"))
    emit(["n"], 1, "主循环继续其他工具", "同步读取 package.json")
    # 15 read 结果写回
    add_msg(6)
    emit(["m"], 1, "结果写回 messages", "文件内容作为 user 消息追加")
    # 16 轮4 顶部 · collect 注入通知（真实通知原文）
    add_msg(7)
    rows.append(("detail", "通知 extend 进上一条 user 消息（message 07）的 content，不是新 message；一个 tool_use 仍只对应一个 tool_result"))
    emit(["c", "m"], collects[3]["tasks_after"], "第 4 轮顶部 · 收集注入通知",
         "collect 弹出已完成任务，渲染 <task_notification> 注入 messages")
    # 17 轮4 · LLM 作答
    add_msg(8)
    emit(["l"], 0, "第 4 轮 · LLM 作答", "模型看到通知，给出最终回复")
    # 18 判定退出
    emit(["k"], 0, "判定：无 tool_use", "没有工具调用 → 退出循环")
    return fr