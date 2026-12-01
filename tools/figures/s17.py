"""s17 · 目标：模型想停，判断器说了算 —— s01 标准一步一动。

微例：真实 AgentSession（vendored s17_goal_loop）+ 脚本化 worker client +
stub 判断器（保持 m17 口径，零 API）。messages / nudge 写回 / tool_result /
goal_status 事件全部由上游 _run_query 与 GoalController 真实产生。

帧：messages 与判定记录混排（frames_s04 式），只在真正追加那页多一条；
计数行 = 判断器真实评估次数（GoalState.iterations）。
左图高亮全部落在 goal-loop-overview.svg 的真实标签上（不重画）。
"""
import json

NODE_TEXT = {
    "l": "Worker model",
    "s": "worker proposes a stop",
    "g": "Stop-hook checks",
    "e": "Evaluator",
    "c": "Goal condition",
    "v": "Conversation",
    "b": "block + reason",
    "a": "append the evaluator reason to messages[]",
    "f": "allow / terminal",
    "r": "return to user",
    "m": "messages[]",
    "t": "tools and actions",
}
PANEL_TITLE = "messages + 判定记录"
ROW_LABEL = "判定 {}"
COUNT_LABEL = "判断器已评估次数"


def _snapshot(msgs):
    """把上游真实 messages 压成可显示结构（同 micro.py snapshot 口径）。"""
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
                                "text": json.dumps(getattr(b, "input", {}),
                                                   ensure_ascii=False)[:200]})
                else:
                    out.append({"role": m["role"], "kind": t,
                                "text": getattr(b, "text", "")[:400]})
    return out


def micro(mod, sb):
    """真实 AgentSession 跑 /goal：2 次 block 拉回 + 1 次 achieved 放行。

    worker 回复是脚本（5 轮），判断器是 stub（oks=[False,False,True]，保持
    m17 口径）；reason 与沙箱真实文件状态一一对应。透明包装
    evaluate_after_turn 与 evaluator.evaluate 只为捕获真实判定/事件。
    """
    import asyncio
    import concurrent.futures
    import contextlib
    import io
    import shutil
    import types

    shutil.rmtree(sb, ignore_errors=True)
    sb.mkdir(parents=True, exist_ok=True)

    condition = "demo.txt 存在且包含 OK"
    prompt = "/goal " + condition

    def _text(t):
        return types.SimpleNamespace(type="text", text=t)

    def _tool(i, name, **inp):
        return types.SimpleNamespace(type="tool_use", id=f"t{i}", name=name, input=inp)

    replies = [
        [_text("我觉得已经做完了。")],                              # R1 空口想停
        [_tool(1, "write_file", path="demo.txt", content="hello")],  # R2 补做
        [_text("demo.txt 已创建。")],                                # R3 又想停
        [_tool(2, "write_file", path="demo.txt", content="OK")],     # R4 再补做
        [_text("已把 demo.txt 内容改为 OK，写入结果见上。")],        # R5 想停
    ]
    seen, state = [], {"i": 0}

    def create(*a, **kw):
        seen.append(_snapshot(kw["messages"]))
        i = state["i"]; state["i"] += 1
        return types.SimpleNamespace(content=replies[i], stop_reason="end_turn")

    client = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))

    evals = []
    reasons = ["对话中还没有 demo.txt 的写入结果",
               "文件已存在，但写入内容里没有 OK",
               "文件已含 OK"]

    class StubEval:
        def __init__(self, oks):
            self.oks = list(oks)

        async def evaluate(self, cond, messages):
            ok = self.oks.pop(0) if self.oks else True
            reason = reasons[len(evals)]
            evals.append({"n": len(evals) + 1, "condition": cond, "ok": ok,
                          "reason": reason, "impossible": False,
                          "msg_count": len(messages)})
            return mod.GoalEvaluation(ok=ok, reason=reason)

    gc = mod.GoalController(evaluator=StubEval([False, False, True]))
    decisions = []
    real_eat = gc.evaluate_after_turn

    async def observed(messages, background_running=False):
        before = gc.active.iterations if gc.active else 0
        d = await real_eat(messages, background_running=background_running)
        decisions.append({"n": len(decisions) + 1, "action": d.action,
                          "reason": d.reason, "iterations": before + 1,
                          "consecutive_blocks": gc.consecutive_blocks})
        return d

    gc.evaluate_after_turn = observed

    session = mod.AgentSession(client=client, model="stub-worker", goal=gc, workdir=sb)

    async def run():
        with contextlib.redirect_stdout(io.StringIO()):
            return await session.submit(prompt)

    with concurrent.futures.ThreadPoolExecutor(1) as ex:
        result = ex.submit(lambda: asyncio.run(run())).result()

    final = _snapshot(session.messages)
    # goal_status 事件剔除 duration（墙钟，非确定性）；其余字段原样保留
    events = [{k: v for k, v in e.items() if k != "duration"} for e in gc.events]

    # 剧情与真实状态一致性自检
    assert [d["action"] for d in decisions] == ["block", "block", "achieved"]
    assert result.status == "achieved"
    assert (sb / "demo.txt").read_text() == "OK"
    assert len(final) == 10 and len(evals) == 3

    return {"goal": condition, "prompt": prompt, "seen": seen, "final": final,
            "evals": evals, "decisions": decisions, "events": events,
            "block_cap": gc.block_cap,
            "result": {"text": result.text, "status": result.status,
                       "reason": result.reason}}


def _mrow(m):
    k = m["kind"]
    if k == "tool_use":
        return ("tool_use", f'{m.get("name", "")} {m["text"]}')
    if k == "tool_result":
        return ("tool_result", m["text"])
    return ("text", m["text"])


def frames(unit, data):
    """一动一页：生成/提议停/评估/闸门/写回/分发/执行/结果写回/返回。

    右栏混排真实 messages 与判定记录；计数 = 真实评估次数。
    """
    msgs, evals, decisions = data["final"], data["evals"], data["decisions"]
    assert len(evals) == len(decisions)
    rows, fr = [], []

    def emit(active, title, note, count):
        fr.append({"active": active, "title": title, "note": note,
                   "count": count, "rows": list(rows)})

    def add_msg(i, clip=False):
        r = _mrow(msgs[i])
        if clip:
            r = (r[0], r[1], {"clip": True, "total": len(r[1])})
        rows.append(r)

    # P1 /goal：条件存入 GoalState，并立即作为本轮任务交给 worker
    add_msg(0)
    rows.append(("detail", f'condition 已保存 · iterations=0 · '
                           f'block_cap={data["block_cap"]}'))
    emit(["c", "m"], "/goal · 设定完成条件",
         "条件存入 GoalState，立即作为任务交给 worker", 0)

    i, rnd, k = 1, 0, 0
    while i < len(msgs):
        m = msgs[i]; rnd += 1
        if m["kind"] == "tool_use":
            add_msg(i)
            emit(["l"], f"第 {rnd} 轮 · worker 生成",
                 "被拉回后继续干活：提出一次工具调用", k)
            emit(["t"], "判断：有 tool_use",
                 "有工具调用 → 执行，不进 Stop 闸门", k)
            emit(["t"], f'执行 {m.get("name", "")}', m["text"][:60], k)
            add_msg(i + 1)
            emit(["m"], "结果写回 messages",
                 "tool_result 追加 → 回到循环顶部（此轮不评估）", k)
            i += 2
        else:
            add_msg(i)
            emit(["l"], f"第 {rnd} 轮 · worker 生成", "只回文本，没有 tool_use", k)
            emit(["s", "g"], f"第 {rnd} 轮 · 提议停",
                 "没有 tool_use ≠ 目标达成，先过 Stop 闸门", k)
            ev, d = evals[k], decisions[k]
            assert ev["reason"] == d["reason"]
            rows.append(("detail", f'evaluator 返回 ok={str(ev["ok"]).lower()} · '
                                   f'impossible={str(ev["impossible"]).lower()}'))
            emit(["e", "c"], f'第 {k + 1} 次 · 判断器评估',
                 "独立模型调用：读 condition + 对话记录，无工具", k + 1)
            rows.append(("judge", f'第 {rnd} 轮 · {d["action"]} · {d["reason"]}'))
            if d["action"] == "block":
                emit(["b"], f'第 {k + 1} 次 · 闸门 block',
                     "条件未达成 → 阻止停止", k + 1)
                add_msg(i + 1, clip=True)
                emit(["a", "m"], "reason 写回 messages",
                     "作 user 消息追加，continue 拉回同一循环", k + 1)
                i += 2
            else:
                emit(["f"], f'第 {k + 1} 次 · 闸门放行',
                     "条件达成 → achieved，允许终止", k + 1)
                nmsg = sum(1 for r in rows
                           if r[0] in ("tool_use", "tool_result", "text"))
                rows.append(("detail", f'SessionResult(status={data["result"]["status"]})'
                                       f' · 回复即 message {nmsg:02d}'))
                emit(["r"], "返回用户", "循环终止，Goal 清除（active=None）", k + 1)
                i += 1
            k += 1
    assert k == len(evals) and i == len(msgs)
    return fr