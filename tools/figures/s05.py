"""s05 机制动图插件：计划清单 + nag reminder，一步一动（s01 标准）。

左＝上游 todo-overview.svg 原图 + 逐帧高亮（NODE_TEXT 覆盖内置映射：
内置 p/i/c 都指向「进程内 TODO 列表」，该文字会被 match_node 误落到回环
path 的 bbox 上，故改用有独立承载图元的节点）。
右＝真实 messages 逐页累积 + reminder 注入事件行（frames_s04 式 interleaved）。
微例：脚本化 stub client 驱动真实上游 agent_loop，透明包裹 todo_write handler
抓 TodoManager 真实渲染；rounds_since_todo 按上游同一规则从真实轮次推导，
并用 messages 里真实出现的 reminder 位置断言校验。
"""
import json
import os
import pathlib
import shutil
import types

NODE_TEXT = {
    "m": "messages[]",
    "l": "LLM",
    "d": "是",
    "n": "tool_use block?",
    "t": "bash · read · write",
    "k": "todo_write",
    "w": "结果追加到 messages[]，循环继续",
    "r": "Nag Reminder",
    "e": "返回结果",
}

PANEL_TITLE = "messages + 清单 + reminder"
ROW_LABEL = "轮"
COUNT_LABEL = "messages 实际条数"


def _resp(blocks):
    return types.SimpleNamespace(content=blocks, stop_reason="end_turn")


def _tool(i, name, **inp):
    return types.SimpleNamespace(type="tool_use", id=f"t{i}", name=name, input=inp)


def _text(t):
    return types.SimpleNamespace(type="text", text=t)


def _snapshot(msgs):
    """与 micro.snapshot 同口径：把真实 messages 压成可显示结构。"""
    out = []
    for m in msgs:
        c = m.get("content")
        if isinstance(c, str):
            out.append({"role": m["role"], "kind": "text", "text": c})
            continue
        for b in c:
            if isinstance(b, dict):
                bt = b.get("type", "?")
                txt = b.get("text", "") if bt == "text" else b.get("content", "")
                out.append({"role": m["role"], "kind": bt, "text": str(txt)[:400]})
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
    """7 轮脚本化真实循环：todo_write 规划 → 建包/写文件/验证（连续 3 轮无
    todo，第 4 轮达阈值注入 reminder）→ todo_write 更新×2 → 作答。"""
    shutil.rmtree(sb / "demo_pkg", ignore_errors=True)
    (sb / "utils.py").unlink(missing_ok=True)

    t1 = [{"content": "建包", "status": "in_progress"},
          {"content": "验证导入", "status": "pending"}]
    t2 = [{"content": "建包", "status": "completed"},
          {"content": "验证导入", "status": "in_progress"}]
    t3 = [{"content": "建包", "status": "completed"},
          {"content": "验证导入", "status": "completed"}]
    replies = [
        [_tool(1, "todo_write", todos=t1)],
        [_tool(2, "bash", command="mkdir -p demo_pkg && touch demo_pkg/__init__.py")],
        [_tool(3, "write_file", path="demo_pkg/utils.py",
               content="def add(a, b):\n    return a + b\n")],
        [_tool(4, "bash", command='python3 -c "import demo_pkg; print(demo_pkg.__name__)"')],
        [_tool(5, "todo_write", todos=t2)],
        [_tool(6, "todo_write", todos=t3)],
        [_text("demo_pkg 已建好并通过导入验证，清单两项全部 completed。")],
    ]
    prompt = "建一个 demo_pkg 包并验证能导入，先用 todo_write 列清单，边做边更新。"

    # 透明包裹 todo_write handler：调真实 run_todo_write，抓调用后的真实清单状态
    todos_seen = []
    real_todo = mod.TOOL_HANDLERS["todo_write"]
    state = {"i": 0, "round": 0}

    def observed_todo(**kw):
        out = real_todo(**kw)
        todos_seen.append({"round": state["round"], "render": mod.TODO.render(),
                           "items": [dict(t) for t in mod.TODO.items]})
        return out

    def create(*a, **kw):
        state["round"] += 1
        i = state["i"]
        state["i"] += 1
        return _resp(replies[i] if i < len(replies) else [_text("done")])

    initial_render = mod.TODO.render()
    real_client = mod.client
    mod.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
    mod.TOOL_HANDLERS["todo_write"] = observed_todo
    msgs = [{"role": "user", "content": prompt}]
    old = os.getcwd()
    os.chdir(sb)
    try:
        mod.agent_loop(msgs)
    finally:
        os.chdir(old)
        mod.client = real_client
        mod.TOOL_HANDLERS["todo_write"] = real_todo

    final = _snapshot(msgs)

    # 从真实 messages 切轮次：assistant(tool_use...) + user(results...) 为一轮
    rounds, reminders = [], []
    i = 1
    rnd = 0
    counter = 0
    while i < len(final):
        m = final[i]
        rnd += 1
        if m["kind"] == "tool_use":
            names = [m["name"]]
            j = i + 1
            while j < len(final) and final[j]["role"] == "assistant":
                names.append(final[j]["name"])
                j += 1
            used = "todo_write" in names
            counter = 0 if used else counter + 1
            injected = counter >= 3
            # 真实 user 结果块（tool_result + 可能的 reminder text）
            res = []
            k = j
            while k < len(final) and final[k]["role"] == "user":
                res.append(final[k])
                k += 1
            rem = next((r["text"] for r in res if r["kind"] == "text"
                        and "<reminder>" in r["text"]), None)
            assert injected == (rem is not None), \
                f"推导计数与真实 reminder 错位：第 {rnd} 轮 counter={counter} rem={rem}"
            if injected:
                reminders.append({"round": rnd, "text": rem})
                counter = 0
            rounds.append({"round": rnd, "tools": names, "used_todo": used,
                           "counter": counter, "injected": injected,
                           "use_idx": i, "res_idx": j, "res_end": k})
            i = k
        else:
            rounds.append({"round": rnd, "tools": [], "used_todo": False,
                           "counter": counter, "injected": False,
                           "use_idx": i, "res_idx": i + 1, "res_end": i + 1})
            i += 1

    return {"prompt": prompt, "final": final, "rounds": rounds,
            "todos": todos_seen, "reminders": reminders,
            "initial_render": initial_render}


def _mrow(m):
    k = m["kind"]
    if k == "tool_use":
        return ("tool_use", f'{m.get("name", "")} {m["text"]}')
    if k == "tool_result":
        return ("tool_result", m["text"])
    return ("text", m["text"])


def frames(unit, data):
    """一步一动：messages 只在真正追加那页多一条；reminder 注入单独成页
    （事件行先于写回页，因果忠实：注入暂存 results，写回一次性进 messages）。"""
    msgs = data["final"]
    rounds = data["rounds"]
    rems = {r["round"]: r["text"] for r in data["reminders"]}
    rows = []
    fr = []

    def emit(active, count, title, note):
        fr.append({"active": active, "title": title, "note": note,
                   "count": count, "rows": list(rows)})

    def add_msg(idx):
        rows.append(_mrow(msgs[idx]))

    # 首页：用户提问
    add_msg(0)
    emit(["m"], 1, "用户提问", "messages 里只有这一条；清单还是空的（No todos.）")

    for r in rounds:
        rnd = r["round"]
        ui, ri, re_ = r["use_idx"], r["res_idx"], r["res_end"]
        if not r["tools"]:
            # 末轮：纯文本作答
            add_msg(ui)
            emit(["l"], ui + 1, f"第 {rnd} 轮 · LLM 生成", "这次没有工具调用")
            emit(["n"], ui + 1, "判断：无 tool_use", "走「否」分支 → 退出循环")
            emit(["e"], ui + 1, "结束 · 返回结果", "循环停止，给出回复")
            continue

        name = msgs[ui].get("name", "")
        add_msg(ui)
        emit(["l"], ui + 1, f"第 {rnd} 轮 · LLM 生成", "提出一次工具调用")
        emit(["d"], ui + 1, "判断 / 分发", "有 tool_use → TOOL_HANDLERS 取处理函数")
        node = "k" if name == "todo_write" else "t"
        if name == "todo_write":
            emit([node], ui + 1, f"执行 {name}", "TodoManager.update 校验并替换清单")
        else:
            emit([node], ui + 1, f"执行 {name}", msgs[ui]["text"][:60])

        if r["injected"]:
            # reminder 注入页：事件行（真实原文），count 不变（尚未写回 messages）
            rows.append(("hook", rems[rnd], {"event": "nag reminder"}))
            rows.append(("detail", "└ rounds_since_todo: 3 → 0（注入后清零）"))
            emit(["r"], ui + 1, "reminder 注入 · 达阈值",
                 "连续 3 轮无 todo → 追加进本轮 results，计数清零")
            # 写回页：tool_result 行；reminder 与它同一条 user 消息（count +2）
            add_msg(ri)
            emit(["w"], re_, "结果写回 messages",
                 "tool_result 与 reminder 同一条 user 消息写回")
        else:
            add_msg(ri)
            c = r["counter"]
            if r["used_todo"]:
                note = f"作为 user 消息追加；rounds_since_todo = {c}（用了 todo，清零）"
            else:
                note = f"作为 user 消息追加；rounds_since_todo = {c}（无 todo，+1）"
            emit(["w"], re_, "结果写回 messages", note)

    return fr