"""s13 团队：认领必须原子 —— s01 标准一步一动插件。

左图沿用 CUSTOM 重画（共享任务 / 原子认领 / 队友 alice / 队友 bob / MessageBus），
队友标签改成微例里的真实名字。右栏＝团队事件逐页累积，计数行＝真实认领尝试数。

微例覆盖 m13：透明包一层 claim_task 抓每个队友的 enter/exit 与真实返回值
（同 m04 包 trigger_hooks 的受控口径，上游源码一字不动），并补抓：
建任务/仲裁后的任务快照、teammate_assignments、信箱原始 jsonl、
read_inbox 的真实消息与「读后即删」事实。赢家由真实结果动态判定，不写死。
"""
import shutil
import threading
import time

PANEL_TITLE = "团队事件 · 真实状态"
ROW_LABEL = "步"
COUNT_LABEL = "认领尝试"

CUSTOM = dict(
    vb=(720, 320), title="Team — 原子认领 + 绕开上下文的通信（受控微例）",
    nodes=[("t", "共享任务", "task_store 单一事实", 250, 50, 200, 56),
           ("k", "原子认领", "task_store_lock", 480, 50, 180, 56),
           ("a", "队友 alice", "独立 loop · claim_task", 60, 220, 160, 60),
           ("b", "队友 bob", "独立 loop · claim_task", 260, 220, 160, 60),
           ("m", "MessageBus", "绕开上下文的通信", 480, 220, 180, 60)],
    edges=[("a", "k"), ("b", "k"), ("k", "t"), ("a", "m"), ("b", "m")])


def micro(mod, sb):
    shutil.rmtree(mod.TASKS_DIR, ignore_errors=True)
    mod.TASKS_DIR.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(mod.MAILBOX_DIR, ignore_errors=True)
    mod.teammate_assignments.clear()

    task = mod.create_task("共享任务")
    created = dict(task.__dict__)

    # 透明包 claim_task：只记录 enter/exit 与真实返回值，行为不变
    events = []
    elock = threading.Lock()
    real_claim = mod.claim_task

    def claim_probe(task_id, owner="agent"):
        with elock:
            events.append({"ev": "enter", "owner": owner, "t": time.monotonic()})
        r = real_claim(task_id, owner=owner)
        with elock:
            events.append({"ev": "exit", "owner": owner, "result": r,
                           "t": time.monotonic()})
        return r

    mod.claim_task = claim_probe
    bar = threading.Barrier(2)
    names = ("alice", "bob")

    def w(n):
        bar.wait()
        claim_probe(task.id, owner=n)

    ths = [threading.Thread(target=w, args=(n,)) for n in names]
    [t.start() for t in ths]
    [t.join() for t in ths]
    mod.claim_task = real_claim

    results = {e["owner"]: e["result"] for e in events if e["ev"] == "exit"}
    winners = [n for n in names if results[n].startswith("Claimed")]
    assert len(winners) == 1, f"锁内仲裁应恰有一个赢家: {results}"
    winner = winners[0]
    loser = next(n for n in names if n != winner)
    task_after = dict(mod.load_task(task.id).__dict__)
    assignments = {k: v["task_id"] for k, v in mod.teammate_assignments.items()}

    content = "我认领到了共享任务"
    mod.BUS.send(winner, loser, content)
    mailbox = mod.MAILBOX_DIR / f"{loser}.jsonl"
    raw = mailbox.read_text(encoding="utf-8").strip()
    inbox = mod.BUS.read_inbox(loser)
    deleted = not mailbox.exists()

    return {
        "task_id": task.id, "created": created,
        "events": events, "results": results,
        "winner": winner, "loser": loser,
        "attempts": sum(1 for e in events if e["ev"] == "enter"),
        "task_after": task_after, "assignments": assignments,
        "send": {"from": winner, "to": loser, "content": content},
        "mailbox_file": f".mailboxes/{loser}.jsonl", "mailbox_raw": raw,
        "inbox": inbox, "inbox_file_deleted": deleted,
    }


def frames(unit, data):
    tid = data["task_id"]
    sid = tid[:12]
    winner, loser = data["winner"], data["loser"]
    node = {"alice": "a", "bob": "b"}   # 真实名字 → CUSTOM 左图节点 id
    res = data["results"]
    created, after = data["created"], data["task_after"]
    send, inbox = data["send"], data["inbox"]
    msg = inbox[0]
    raw = data["mailbox_raw"]
    fr, rows = [], []

    def emit(active, count, title, note):
        fr.append({"active": active, "title": title, "note": note,
                   "count": count, "rows": list(rows)})

    # 1 建共享任务（count=真实认领尝试数，此刻为 0）
    rows.append(("tool", f'create_task("共享任务") → {tid}'))
    rows.append(("detail", f'status={created["status"]} · owner={created["owner"]}'
                           ' · task_store 单一事实'))
    emit(["t"], 0, "建共享任务", "任务落盘 .tasks/，此时无人认领")

    # 2/3 两队友各自进入 claim（barrier 对齐，同时抢）
    rows.append(("tool", f'alice → claim_task("{sid}", owner="alice")'))
    rows.append(("detail", "Barrier(2) 对齐：两个独立线程同时到锁门口"))
    emit(["a"], 1, "alice 进入 claim_task", "barrier 对齐后与 bob 同时抢同一任务")
    rows.append(("tool", f'bob → claim_task("{sid}", owner="bob")'))
    rows.append(("detail", "两人看到的是同一份候选快照；所有权变更必须在锁内"))
    emit(["b"], 2, "bob 进入 claim_task", "两个独立线程都到锁门口")

    # 4 锁内仲裁出唯一赢家（高亮赢家队友 + 原子认领节点）
    rows.append(("tool", f"{winner}: {res[winner]}"))
    rows.append(("detail", f'task_store: owner={after["owner"]} · '
                           f'status={after["status"]}（锁内临时文件 + os.replace 原子写）'))
    emit(["k", node[winner]], 2, f"锁内仲裁 · {winner} 赢",
         "读-改-写整个在 task_store_lock 内，只有一个赢家")

    # 5 输家被拒（高亮输家队友）
    rows.append(("tool", f"{loser}: {res[loser]}"))
    rows.append(("detail", "输家在锁内重读同一任务，看到的已是赢家写下的状态"))
    emit([node[loser]], 2, f"{loser} 被拒", "锁内重读：status 已是 in_progress")

    # 6 BUS.send 写信箱（高亮 MessageBus + 发送方）
    rows.append(("tool", f'BUS.send("{send["from"]}", "{send["to"]}", '
                         f'"{send["content"]}")'))
    rows.append(("detail", f'{data["mailbox_file"]} 追加 1 行：{raw}',
                 {"clip": True, "total": len(raw)}))
    emit(["m", node[winner]], 2, "BUS.send 写信箱",
         f'{winner} → {loser}，文件信箱追加，不进模型上下文')

    # 7 信箱送达：read_inbox 读取并删除（高亮 MessageBus + 收件方）
    rows.append(("tool", f'read_inbox("{loser}") → {len(inbox)} 条消息'))
    rows.append(("detail", f'from={msg["from"]} · to={msg["to"]} · '
                           f'type={msg["type"]} · content="{msg["content"]}"'))
    rows.append(("detail", f'读后信箱文件已删除: {data["inbox_file_deleted"]}'
                           '（破坏性读取）；全程不经过模型上下文'))
    emit(["m", node[loser]], 2, "信箱送达 · read_inbox",
         "读后即删；通信绕开双方的模型上下文")

    # 8 task_store 终态核对（真实 load_task 读动作）
    rows.append(("tool", f'load_task("{sid}") → owner={after["owner"]} · '
                         f'status={after["status"]}'))
    rows.append(("detail", f'teammate_assignments: {winner} → {sid}'
                           '（一个队友同时只持一个任务）'))
    emit(["t"], 2, "task_store 终态", "owner/status 已落盘，assignment 绑定工作目录")
    return fr