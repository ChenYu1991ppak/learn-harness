"""s06 子 agent 机制动图插件 —— s01 标准：一步一动，父/子双面板同屏对比。

设计（grilling 收敛）：
- 子循环每个「读 f{k}」拆成 3 页：子 LLM 生成 → 执行 read_file → 结果写回子 messages；
  另补父侧「分发 task → run_subagent」页（旧帧从未高亮 k 节点）。共 26 页。
- 子循环期间父面板 rows/count 严格冻结——隔离机制的可视化证据。
- 高亮：子 LLM 矩形无法用标签唯一匹配（父/子两个 "LLM"，match_node 取文档序首个），
  故生成页落 sl（while 循环框）、执行页落 st（框内工具列表，同一承载矩形）、
  写回页落 sr（"子 Agent 的工具调用与结果 / 不复制到父" 隔离框）；
  父回填页落 pr（父侧绿色 tool_result 框）。不重画、不硬造。
- 微例沿用 m06 场景（stub client，离线确定性），补抓 6 个 tool_result 的真实长度
  （snapshot 截到 400 字符，旧帧 +N 以 400 计是假的），并保留 parent/child_chars 实算。
- 整图缺省走共享 build_s06（双面板）。其计数行不渲染 +N 增量，已写进报告供主会话定夺。
"""
import contextlib
import io
import json
import os
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import figure_content as fc  # noqa: E402  复用 _mrow / clip / PW（只读）

# 语义节点 → 上游 subagent-overview.svg 真实标签（新增 st / sr / pr）
NODE_TEXT = {
    "p": "messages[]",
    "l": "LLM",
    "k": "task → run",
    "s": "messages = [task]",
    "sl": "自己的 while 循环",
    "st": "bash · read · write · edit · glob",
    "sr": "子 Agent 的工具调用与结果",
    "f": "最终文本 → Parent tool_result",
    "pr": "tool_result",
}


def _resp(blocks):
    return types.SimpleNamespace(content=blocks, stop_reason="end_turn")


def _tool(i, name, **inp):
    return types.SimpleNamespace(type="tool_use", id=f"t{i}", name=name, input=inp)


def _text(t):
    return types.SimpleNamespace(type="text", text=t)


def _snapshot(msgs):
    """与 tools/micro.py snapshot 同口径：真实 messages → 紧凑结构。"""
    out = []
    for m in msgs:
        c = m.get("content")
        if isinstance(c, str):
            out.append({"role": m["role"], "kind": "text", "text": c})
            continue
        for b in c:
            if isinstance(b, dict):
                out.append({"role": m["role"], "kind": b.get("type", "?"),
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


def _rchars(ms):
    t = 0
    for m in ms:
        c = m.get("content")
        if isinstance(c, str):
            t += len(c)
        else:
            for b in c:
                if isinstance(b, dict):
                    t += len(str(b.get("content", b.get("text", ""))))
                else:
                    t += len(getattr(b, "text", "") or
                             json.dumps(getattr(b, "input", {}), ensure_ascii=False))
    return t


def micro(mod, sb):
    """m06 同场景：子循环读 6 文件，父只收一次 task 调用与一轮回填。

    补抓的真实状态：
    - result_chars：6 个 tool_result 的真实字符数（snapshot 截断前）；
    - parent_chars / child_chars：父/子上下文的真实字符总量。
    """
    for i in range(6):
        (sb / f"f{i}.py").write_text(f"# fact {i}\n" + "x" * 2800 + "\n")
    task_prompt = "读 f0.py 到 f5.py，报告用了什么测试框架"
    child_replies = ([[_tool(i + 1, "read_file", path=f"f{i}.py")] for i in range(6)]
                     + [[_text("子 agent 报告：六个文件都用 pytest。")]])
    parent_replies = [[_tool(1, "task", prompt=task_prompt)],
                      [_text("子 agent 读完六个文件，结论：pytest。")]]
    cs, ps = {"i": 0}, {"i": 0}
    child_live = {"msgs": None}

    def create(*a, **kw):
        msgs = kw.get("messages") or []
        if msgs and msgs[0]["content"] == task_prompt:
            child_live["msgs"] = msgs
            i = cs["i"]; cs["i"] += 1
            return _resp(child_replies[i] if i < len(child_replies) else [_text("done")])
        i = ps["i"]; ps["i"] += 1
        return _resp(parent_replies[i] if i < len(parent_replies) else [_text("done")])

    real = mod.client
    mod.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
    msgs = [{"role": "user", "content": "用子任务读 f0-f5，你自己不要读文件。"}]
    old = os.getcwd(); os.chdir(sb)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            mod.agent_loop(msgs)
    finally:
        os.chdir(old); mod.client = real
    child_msgs = child_live["msgs"] or []
    result_chars = [len(b["content"])
                    for m in child_msgs
                    if m["role"] == "user" and isinstance(m["content"], list)
                    for b in m["content"] if b.get("type") == "tool_result"]
    return {"final": _snapshot(msgs), "child": _snapshot(child_msgs),
            "result_chars": result_chars,
            "parent_chars": _rchars(msgs),
            "child_chars": _rchars(child_msgs) if child_msgs else 0}


def frames(unit, data):
    """一步一动：26 页。子循环期间父面板冻结；右栏只在真正追加那页多一条。"""
    P, C, RC = data["final"], data["child"], data["result_chars"]
    assert len(P) == 4 and len(C) == 14 and len(RC) == 6, "微例轨迹与帧计划不符"
    fr, pr, cr = [], [], []

    def emit(active, title, note):
        fr.append({"active": active, "title": title, "note": note,
                   "count": len(pr), "rows": list(pr),
                   "child_count": len(cr), "child_rows": list(cr)})

    def addP(n):
        for m in P[len(pr):n]:
            pr.append(fc._mrow(m))

    def addC(n):
        for idx in range(len(cr), n):
            r = fc._mrow(C[idx])
            if r[0] == "tool_result":
                # idx: 2,4,...,12 → 第 (idx-2)//2 次读；total 用真实长度而非截断后的 400
                r = (r[0], r[1], {"clip": True, "total": RC[(idx - 2) // 2]})
            cr.append(r)

    addP(1)
    emit(["p"], "主 · 用户提问", "父上下文只有这一条")
    addP(2)
    emit(["l"], "主 · LLM 生成", "提出一次 task 调用，把探索委派出去")
    emit(["k"], "主 · 分发 task → run_subagent",
         'TOOL_HANDLERS["task"] 取到 run_subagent，同步执行')
    addC(1)
    emit(["s"], "子 · 循环启动", "messages=[task]，全新上下文，不继承父对话")
    for k in range(6):
        addC(2 + 2 * k)
        emit(["sl"], f"子 · 第 {k+1} 轮 LLM 生成", f"提出 read_file f{k}.py")
        emit(["st"], "子 · 执行 read_file", f"f{k}.py 读回 {RC[k]} 字符")
        addC(3 + 2 * k)
        emit(["sr"], "子 · 结果写回子 messages", "只进子上下文，父面板冻结不动")
    addC(14)
    emit(["sl"], "子 · 第 7 轮 LLM 生成（作答）", "没有 tool_use → 子循环退出")
    emit(["f"], "子 · extract_text 返回最终文本",
         f"只取结论 {len(C[-1]['text'])} 字符；子上下文共 {data['child_chars']} 字符不回填")
    addP(3)
    emit(["pr"], "主 · tool_result 回填", "只收一次结论，不收 6 次读；父回到循环顶部")
    addP(4)
    emit(["l"], "主 · LLM 生成（作答）", "没有 tool_use → 父循环结束，上下文仍只有 4 条")
    return fr