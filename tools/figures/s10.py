"""s10 任务图：一步一动（s01 标准）。

左＝CUSTOM 重画（上游 task-dag.svg 与教学错位，沿用几何、子标签改中性，
时态交给逐帧高亮）；右＝真实 TaskStore 的操作日志：每个操作页追加一条
handler 返回原文 + 一条 └ 状态 detail（id/status/owner/blockedBy 真实快照），
计数行＝list_tasks() 的真实任务数。

微例走真实工具 handler（run_create_task / run_update_task / run_claim_task /
run_complete_task / run_list_tasks，与模型调用同路），每次操作后抓全量任务
快照与 can_start 闸门判定。task id 的随机源 secrets.token_hex 被 stub 成
固定序列（与 stub client 同受控口径，跑完恢复），保证离线、确定性。
"""
import contextlib
import io

PANEL_TITLE = "任务状态变迁（真实 TaskStore）"
ROW_LABEL = "操作 {}"
COUNT_LABEL = "任务实际个数"

CUSTOM = dict(
    vb=(720, 320), title="Task DAG — 依赖闸门与解锁（受控微例）",
    nodes=[("a", "A 写接口", ".tasks/{id}.json 落盘", 60, 70, 180, 60),
           ("b", "B 写测试", "blockedBy=[A]", 460, 70, 180, 60),
           ("g", "依赖闸门", "can_start(B) 闸门判定", 270, 180, 180, 52),
           ("u", "解锁下游", "A 完成 → B 可认领", 270, 252, 180, 44)],
    edges=[("a", "b"), ("g", "u")])


def micro(mod, sb):
    """9 个真实操作/观察点，每点抓操作返回原文 + 全量任务快照 + 闸门判定。"""
    import shutil
    shutil.rmtree(mod.TASKS_DIR, ignore_errors=True)
    mod.TASKS_DIR.mkdir(parents=True, exist_ok=True)

    # 确定性 id：stub 随机源（状态仍由 vendored 代码真实产生），跑完恢复
    real_hex = mod.secrets.token_hex
    seq = {"n": 0}

    def det_hex(n):
        seq["n"] += 1
        return format(0x1A2B3C40 + seq["n"], "08x")[:2 * n]

    mod.secrets.token_hex = det_hex
    steps = []

    def snap():
        return [{"id": t.id, "subject": t.subject, "status": t.status,
                 "owner": t.owner, "blockedBy": list(t.blockedBy)}
                for t in mod.list_tasks()]

    def rec(op, result, **extra):
        tasks = snap()
        steps.append({"op": op, "result": result, "tasks": tasks,
                      "count": len(tasks), **extra})

    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rec("init", None)
            ra = mod.run_create_task("写接口")
            a_id = ra.split()[1].rstrip(":")
            rec("create_a", ra)
            rb = mod.run_create_task("写测试")
            b_id = rb.split()[1].rstrip(":")
            rec("create_b", rb)
            ru = mod.run_update_task(b_id, addBlockedBy=[a_id])
            rec("set_blocked_by", ru)
            gate_b = mod.can_start(b_id)
            inc = mod.incomplete_dependencies(mod.load_task(b_id))
            rej = mod.run_claim_task(b_id)
            rec("claim_b_blocked", rej, gate=gate_b, incomplete=inc)
            gate_a = mod.can_start(a_id)
            ca = mod.run_claim_task(a_id)
            rec("claim_a", ca, gate=gate_a)
            gate_b_before = mod.can_start(b_id)
            da = mod.run_complete_task(a_id)
            rec("complete_a", da, gate_b_before=gate_b_before,
                gate_b_after=mod.can_start(b_id))
            cb = mod.run_claim_task(b_id)
            rec("claim_b", cb, gate=mod.can_start(b_id))
            listing = mod.run_list_tasks()
            fresh = mod.TaskStore(mod.TASKS_DIR).list()   # 跨"会话"从磁盘读回
            files = sorted(p.name for p in mod.TASKS_DIR.glob("task_*.json"))
            rec("persist", listing, files=files,
                reload=[{"id": t.id, "status": t.status, "owner": t.owner}
                        for t in fresh])
    finally:
        mod.secrets.token_hex = real_hex
    return {"tag": "s10", "steps": steps, "files": files,
            "tasks_dir": mod.TASKS_DIR.name}


def frames(unit, data):
    """一页一动作：建 A / 建 B / 设 blockedBy / 认领 B 被拒 / 认领 A /
    完成 A / 再认领 B，另加空库开场与持久化收尾。右栏只在变更页追加。"""
    steps = data["steps"]

    def state(tasks, subject):
        t = next(t for t in tasks if t["subject"] == subject)
        bb = "[" + ", ".join(t["blockedBy"]) + "]"
        return f"status={t['status']} owner={t['owner']} blockedBy={bb}"

    fr, rows = [], []
    for st in steps:
        op, tasks = st["op"], st["tasks"]
        active, title, note = [], "", ""
        if op == "init":
            title, note = "空任务库", ".tasks/ 目录为空 · 任务图尚未建立"
        elif op == "create_a":
            rows.append(("task", st["result"]))
            rows.append(("detail", "A: " + state(tasks, "写接口")))
            active = ["a"]
            title = "建 A · 写接口"
            note = "TaskStore.create 分配 id，写入 .tasks/{id}.json"
        elif op == "create_b":
            rows.append(("task", st["result"]))
            rows.append(("detail", "B: " + state(tasks, "写测试")))
            active = ["b"]
            title = "建 B · 写测试"
            note = "两阶段建图：先创建全部节点，再连边"
        elif op == "set_blocked_by":
            rows.append(("task", st["result"]))
            rows.append(("detail", "B: " + state(tasks, "写测试")))
            active = ["b", "g"]
            title = "设 blockedBy · B 依赖 A"
            note = "update_task 用 create 返回的 id 加边，落盘"
        elif op == "claim_b_blocked":
            rows.append(("task", st["result"]))
            rows.append(("detail",
                         f"can_start(B)={st['gate']} → 拒绝 · B: "
                         + state(tasks, "写测试")))
            active = ["g", "b"]
            title = "认领 B · 闸门拒绝"
            note = "blockedBy 未全部 completed，claim_task 拒绝"
        elif op == "claim_a":
            rows.append(("task", st["result"]))
            rows.append(("detail", "A: " + state(tasks, "写接口")))
            active = ["a"]
            title = "认领 A · 无依赖"
            note = f"can_start(A)={st['gate']} → pending → in_progress"
        elif op == "complete_a":
            rows.append(("task", st["result"]))
            rows.append(("detail",
                         "A: status=completed · can_start(B): "
                         f"{st['gate_b_before']} → {st['gate_b_after']}"))
            active = ["a", "u"]
            title = "完成 A · 解锁下游"
            note = "complete_task 扫描刚刚被解锁的任务：B"
        elif op == "claim_b":
            rows.append(("task", st["result"]))
            rows.append(("detail", "B: " + state(tasks, "写测试")))
            active = ["b", "u"]
            title = "再认领 B · 闸门放行"
            note = "依赖全部 completed → pending → in_progress"
        elif op == "persist":
            rows.append(("task", st["result"]))
            rows.append(("detail",
                         f"新 TaskStore 读回 {len(st['reload'])} 个任务 · "
                         + " · ".join(st["files"])))
            active = ["a", "b"]
            title = "持久化 · 跨会话可恢复"
            note = ".tasks/ 文件还在，读文件即可恢复进度"
        fr.append({"active": active, "title": title, "note": note,
                   "count": st["count"], "rows": list(rows)})
    return fr