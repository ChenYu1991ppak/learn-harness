"""s12 定时机制动图：一步一动，真实 vendored 调度链路。

7 页各一个动作：注册 → 到点匹配 → 入队 → 空闲交付 → 模型确认 → acknowledge → 重启仍在。
交付/确认/ack 由真实 agent_loop（stub client）产生：consume 在循环顶部取队，
prompt 原文作 user 消息追加，首次成功响应后循环自动 acknowledge。
确定性：固定注入时刻 + 模块级 secrets 替换（job id 稳定），跑完恢复。
"""
import contextlib
import io
import json
import re
import types
from dataclasses import asdict
from datetime import datetime

# 上游原图标签子串（q 用队列框独有副标题，避免文档序先命中 consume 框内的 cron_queue 文字）
NODE_TEXT = {
    "j": "CronJob + 持久化",
    "p": "poll_due_jobs",
    "q": "cron_lock 保护",
    "d": "consume",
    "i": "Agent 空闲后交付",
    "m": "messages",
    "l": "LLM call",
}
PANEL_TITLE = "定时 job · 真实状态轨迹"
ROW_LABEL = "job"
COUNT_LABEL = "已交付 prompt 数"

MOMENT = datetime(2026, 1, 1, 9, 0)          # 固定注入时刻（同 notebook demo 的注入手法）
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _cap(fn, *a, **kw):
    """调真实上游函数，捕获其 stdout（去掉 ANSI 色码）。"""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        r = fn(*a, **kw)
    lines = [_ANSI.sub("", l).strip() for l in buf.getvalue().splitlines() if l.strip()]
    return r, lines


def _compact(file_text):
    """落盘 JSON 的紧凑显示（内容仍是真实文件 payload）。"""
    return json.dumps(json.loads(file_text), ensure_ascii=False)


def _snap(msgs):
    out = []
    for m in msgs:
        c = m["content"]
        if isinstance(c, str):
            out.append({"role": m["role"], "kind": "text", "text": c})
        else:
            for b in c:
                out.append({"role": m["role"], "kind": getattr(b, "type", "?"),
                            "text": getattr(b, "text", "")})
    return out


def micro(mod, sb):
    # 复位本章状态，保证连跑确定
    mod.scheduled_jobs.clear()
    mod.cron_queue.clear()
    mod.DURABLE_PATH.unlink(missing_ok=True)

    # job id 稳定化：只换本模块的 secrets 引用（new_cron_id 仍走上游代码）
    real_secrets = mod.secrets
    ctr = {"n": 0}

    def token_hex(n):
        ctr["n"] += 1
        return format(ctr["n"], "0%dx" % (n * 2))

    mod.secrets = types.SimpleNamespace(token_hex=token_hex)

    real_client = mod.client
    mod.client = types.SimpleNamespace(messages=types.SimpleNamespace(
        create=lambda *a, **k: types.SimpleNamespace(
            content=[types.SimpleNamespace(type="text", text="已收到定时任务：run date")],
            stop_reason="end_turn")))

    # 透明包一层 consume / acknowledge，捕获循环内部真实事件（上游源码不动）
    real_consume, real_ack = mod.consume_cron_queue, mod.acknowledge_cron_jobs
    events = {}

    def consume():
        before = len(mod.cron_queue)
        jobs = real_consume()
        events["consume"] = {"before": before, "after": len(mod.cron_queue),
                             "taken": [j.id for j in jobs],
                             "prompts": [j.prompt for j in jobs]}
        return jobs

    def ack(jobs):
        real_ack(jobs)
        events["ack"] = {"jobs": [j.id for j in jobs],
                         "pending_after": {j.id: mod.scheduled_jobs[j.id].pending_delivery
                                           for j in jobs if j.id in mod.scheduled_jobs},
                         "queue_after": len(mod.cron_queue),
                         "still_registered": [j.id for j in jobs if j.id in mod.scheduled_jobs]}

    mod.consume_cron_queue = consume
    mod.acknowledge_cron_jobs = ack
    try:
        job, out_reg = _cap(mod.schedule_job, "* * * * *", "run date",
                            recurring=True, durable=True)
        assert not isinstance(job, str), job
        job_reg = asdict(job)
        file_reg = mod.DURABLE_PATH.read_text(encoding="utf-8")

        matched = mod.cron_matches(job.cron, MOMENT)
        validate = mod.validate_cron(job.cron)
        names = ("minute", "hour", "day", "month", "weekday")
        vals = (MOMENT.minute, MOMENT.hour, MOMENT.day, MOMENT.month,
                (MOMENT.weekday() + 1) % 7)
        fields = {nm: mod._cron_field_matches(f, v)
                  for nm, f, v in zip(names, job.cron.split(), vals)}

        q_before = len(mod.cron_queue)
        _, out_enq = _cap(mod.poll_due_jobs, MOMENT)
        q_after = len(mod.cron_queue)
        job_enq = asdict(mod.scheduled_jobs[job.id])
        file_enq = mod.DURABLE_PATH.read_text(encoding="utf-8")

        # 真实 agent_loop：空闲启动 → consume 交付 → 模型响应 → 自动 acknowledge
        msgs = []
        _, out_loop = _cap(mod.agent_loop, msgs)
        file_ack = mod.DURABLE_PATH.read_text(encoding="utf-8")
        job_ack = asdict(mod.scheduled_jobs[job.id])

        # 模拟重启：清空内存，从盘恢复
        mod.scheduled_jobs.clear()
        jobs_before = len(mod.scheduled_jobs)
        _, out_restart = _cap(mod.load_durable_jobs)
        jobs_after = len(mod.scheduled_jobs)
        queue_restart = len(mod.cron_queue)

        _cap(mod.cancel_job, job.id)        # 清理沙箱
    finally:
        mod.secrets = real_secrets
        mod.client = real_client
        mod.consume_cron_queue = real_consume
        mod.acknowledge_cron_jobs = real_ack

    delivered = events["consume"]["prompts"]
    return {
        "tag": "s12",
        "moment": MOMENT.strftime("%Y-%m-%d %H:%M"),
        "filename": mod.DURABLE_PATH.name,
        "job_register": job_reg,
        "job_enqueue": job_enq,
        "job_ack": job_ack,
        "file_register": _compact(file_reg),
        "file_enqueue": _compact(file_enq),
        "file_ack": _compact(file_ack),
        "match": {"matched": matched, "validate": validate, "fields": fields},
        "register_stdout": out_reg,
        "enqueue": {"queue_before": q_before, "queue_after": q_after, "stdout": out_enq},
        "consume": events["consume"],
        "deliver_stdout": [l for l in out_loop if "delivered" in l],
        "ack": events["ack"],
        "restart": {"jobs_before": jobs_before, "jobs_after": jobs_after,
                    "queue": queue_restart, "stdout": out_restart},
        "delivered_count": len(delivered),
        "final": _snap(msgs),
    }


def frames(unit, data):
    d = data
    jid = d["job_register"]["id"]
    moment = d["moment"]
    fn = d["filename"]
    rows = []
    fr = []

    def emit(active, count, title, note):
        fr.append({"active": active, "title": title, "note": note,
                   "count": count, "rows": list(rows)})

    # 1 注册 job：schedule_job 落盘
    rows.append(("job", 'schedule_job(cron="* * * * *", prompt="run date", '
                        'recurring=True, durable=True)'))
    rows.append(("detail", f'id={jid} · pending_delivery=False · last_fired=None'))
    rows.append(("detail", f'落盘 {fn}：{d["file_register"]}'))
    emit(["j"], 0, "注册 job · schedule_job",
         "durable=True → 立刻落盘，重启后仍可恢复")

    # 2 到点匹配：cron_matches
    m = d["match"]
    rows.append(("job", f'cron_matches("* * * * *", {moment}) → {m["matched"]}'))
    rows.append(("detail", f'validate_cron → {m["validate"]} · 逐段命中 '
                 + " ".join(f'{k}={v}' for k, v in m["fields"].items())))
    emit(["p"], 0, "到点匹配 · cron_matches",
         f'注入时刻 {moment}，五段表达式逐段判定')

    # 3 入队：poll_due_jobs
    e = d["enqueue"]
    rows.append(("job", f'poll_due_jobs({moment}) → cron_queue '
                        f'{e["queue_before"]} → {e["queue_after"]}'))
    rows.append(("detail", f'pending_delivery False→True · last_fired None→{moment} · '
                           f'durable 文件同步更新'))
    rows.append(("detail", f'stdout: {e["stdout"][0]}'))
    emit(["p", "q"], 0, "入队 · poll_due_jobs",
         "先持久化 pending 状态，再进内存队列；last_fired 防同分钟重复")

    # 4 空闲交付：真实 agent_loop 顶部 consume → messages
    c = d["consume"]
    rows.append(("job", f'agent_loop 空闲启动 → consume_cron_queue() 取走 '
                        f'{len(c["taken"])} 条 · cron_queue {c["before"]} → {c["after"]}'))
    sched = next(r for r in d["final"] if r["text"].startswith("[Scheduled]"))
    rows.append(("text", sched["text"]))
    rows.append(("detail", f'stdout: {d["deliver_stdout"][0]}'))
    emit(["i", "d", "m"], d["delivered_count"], "空闲交付 · consume 注入 messages",
         "prompt 原文作 user 消息追加，无需用户重述")

    # 5 模型确认收到（受控回复）
    reply = next(r for r in d["final"] if r["role"] == "assistant")
    rows.append(("text", reply["text"]))
    rows.append(("detail", "受控模型回复 · 首次成功响应后循环自动 acknowledge"))
    emit(["l"], d["delivered_count"], "模型确认收到（受控回复）",
         "交付的 prompt 进入本轮模型调用；响应失败会 restore 重投")

    # 6 acknowledge：清 pending 写回
    a = d["ack"]
    rows.append(("job", f'acknowledge_cron_jobs([{jid}]) → pending_delivery True→False'))
    rows.append(("detail", f'recurring=True → job 保留待下个到点 · cron_queue={a["queue_after"]} · '
                           f'状态写回 {fn}'))
    emit(["j"], d["delivered_count"], "acknowledge · 清 pending 写回",
         "周期任务清 pending；一次性任务才会被删除")

    # 7 重启仍在：load_durable_jobs
    r = d["restart"]
    rows.append(("job", f'模拟重启：scheduled_jobs.clear() → load_durable_jobs() → '
                        f'{r["jobs_before"]} → {r["jobs_after"]}'))
    rows.append(("detail", f'stdout: {r["stdout"][0]} · cron_queue={r["queue"]}'
                           f'（pending=False 不重投，不补跑错过时刻）'))
    emit(["j"], d["delivered_count"], "重启仍在 · load_durable_jobs",
         "durable=True 的任务定义从盘恢复")
    return fr