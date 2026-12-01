"""s16 机制动图插件：编排 —— 一次调用跑完一整套（s01 标准：一步一动）。

左＝上游 workflow-runtime-overview.svg 原图叠加逐帧高亮；右＝调用轨迹编号行。
数据来自受控微例：默认 MockAgentRunner（离线、确定性），vendored 上游真实执行
Workflow → agent()×N → WorkflowJournal 逐 key 落盘 → resume 缓存命中 0 执行。

设计要点（grilling 收敛）：
- 一页一动作：脚本启动 / 每个 agent() 执行 / 每个 key 落盘 / resume 启动 /
  journal 装载缓存 / 每个 key 命中 / 首跑与续跑各一次返回。
- 右栏编号行＝调用日志（ROW_LABEL "调用 {}"）；计数行＝journal 记录数，
  只在落盘页 +1，续跑全程冻结 → 直观呈现「0 落盘 / 0 执行」。
- 并发完成序与 journal 文件行序非确定：展示按维度分组（DIMENSIONS 序，
  每维度 audit→verify，verify 按 title），既确定又贴合 pipeline 语义。
- runId 含随机 hex：帧内只显示稳定前缀 wf_review-changes_…，micro 不存随机部分。
"""
import json

NODE_TEXT = {
    "w": "Workflow({name, args})",
    "s": "Execute script",
    "a": "Agent runner calls × N",
    "j": "Journal",
    "r": "cached",                              # 独立回返箭头（区别于 Journal 框）
    "f": "return { launched, result, task }",
}
PANEL_TITLE = "调用轨迹 · journal 与续跑"
ROW_LABEL = "调用 {}"
COUNT_LABEL = "journal 记录数"


def micro(mod, sb):
    """透明观测 ExecutionState.agent，抓每个 agent() 的 label/key/value/phase；
    读 journal 文件交叉校验。保持默认 MockAgentRunner，离线确定。"""
    import asyncio
    import concurrent.futures
    import contextlib
    import io
    import shutil

    store = sb / ".runtime"
    shutil.rmtree(store, ignore_errors=True)
    store.mkdir(parents=True, exist_ok=True)
    mod.STORE = store

    holder = {"cur": []}
    RealState = mod.ExecutionState

    class ObservedState(RealState):
        async def agent(self, prompt, schema=None, label=None, phase=None):
            lab = label or (prompt[:24] + "...")
            key = self.journal.key("agent", lab, prompt, schema)
            was_cached = self.journal.cached(key) is not mod.MISS
            val = await super().agent(prompt, schema=schema, label=label, phase=phase)
            holder["cur"].append({"label": lab, "key": key, "value": val,
                                  "phase": phase or self._phase,
                                  "status": "cached" if was_cached else "done"})
            return val

    def go():
        async def run():
            with contextlib.redirect_stdout(io.StringIO()):
                a = await mod.WORKFLOW_HANDLERS["Workflow"](
                    name="review-changes",
                    args={"budget": None, "changes": mod.DEMO_CHANGES})
                rid = a["task"]["runId"]
                first_ev = list(holder["cur"]); holder["cur"] = []
                b = await mod.WORKFLOW_HANDLERS["Workflow"](
                    name="review-changes",
                    args={"budget": None, "changes": mod.DEMO_CHANGES},
                    resume_from_run_id=rid)
                return a, b, rid, first_ev, list(holder["cur"])
        return asyncio.run(run())

    mod.ExecutionState = ObservedState
    try:
        with concurrent.futures.ThreadPoolExecutor(1) as ex:
            a, b, rid, first_ev, resume_ev = ex.submit(go).result()
    finally:
        mod.ExecutionState = RealState

    dims = list(mod.DIMENSIONS)

    def order(events):
        by_label = {e["label"]: e for e in events}
        out = []
        for d in dims:
            al = f"audit:{d}"
            if al in by_label:
                out.append(by_label[al])
            out += sorted((e for e in events if e["label"].startswith(f"verify:{d}:")),
                          key=lambda e: e["label"])
        assert len(out) == len(events), "展示序未覆盖全部 agent 调用"
        return out

    first_agents, resume_agents = order(first_ev), order(resume_ev)

    # journal 文件交叉校验（文件行序随并发变化，只校验 key/value 集合）
    jpath = store / f"{rid}.journal.jsonl"
    recs = [json.loads(l) for l in jpath.read_text().splitlines()]
    jmap = {r["key"]: r["value"] for r in recs}
    assert {e["key"] for e in first_agents} == set(jmap), "journal key 与捕获不一致"
    for e in first_agents:
        assert jmap[e["key"]] == e["value"], "journal value 与捕获不一致"

    return {
        "workflow": "review-changes",
        "run_id_head": "wf_" + mod.SAMPLE_META["name"],   # 稳定前缀，不含随机 hex
        "dimensions": dims,
        "phases": list(mod.SAMPLE_META.get("phases", [])),
        "changes": mod.DEMO_CHANGES,
        "same_result": a["result"] == b["result"],
        "first": {
            "usage": a["task"]["usage"], "status": a["task"]["status"],
            "result": a["result"], "agents": first_agents,
            "journal_count": len(recs),
        },
        "resume": {
            "usage": b["task"]["usage"], "status": b["task"]["status"],
            "result": b["result"], "agents": resume_agents,
            "journal_count": len(recs),
        },
    }


def _clip(kind, text):
    return (kind, text, {"clip": True, "total": len(text)})


def frames(unit, data):
    first, resume = data["first"], data["resume"]
    fa, ra = first["agents"], resume["agents"]
    n = len(fa)
    head = data["run_id_head"]
    fr, rows = [], []

    def emit(active, count, title, note):
        fr.append({"active": active, "title": title, "note": note,
                   "count": count, "rows": list(rows)})

    # P1 Workflow 调用（首跑）
    rows.append(_clip("tool", "Workflow " + json.dumps(
        {"name": data["workflow"], "args": {"budget": None, "changes": data["changes"]}},
        ensure_ascii=False)))
    emit(["w"], 0, "Workflow 调用 · 首跑", "一次 tool_use 启动整套编排")

    # P2 脚本启动
    rows.append(("detail",
                 f'sample_workflow(ctx)：phase("Review") · pipeline({len(data["dimensions"])} 维度, '
                 f'audit→verify) · 并发执行'))
    emit(["s"], 0, "脚本启动 · phase Review", "计划写在代码里；动画按维度逐条展开")

    # 首跑：每个 agent() 执行一页 + 每个 key 落盘一页
    for i, e in enumerate(fa, 1):
        rows.append(_clip("tool", f'{e["label"]} → {json.dumps(e["value"], ensure_ascii=False)}'))
        emit(["a"], i - 1, f'agent() 执行 · {e["label"]}',
             f'MockAgentRunner 真执行 · phase {e["phase"]}')
        emit(["j"], i, f'journal 落盘 · {e["key"]}',
             f'record(key, value) → flush 第 {i}/{n} 条')

    # 首跑返回
    rows.append(_clip("detail", "result.confirmed = " + json.dumps(
        first["result"].get("confirmed", []), ensure_ascii=False)))
    emit(["f"], n, "首跑完成 · 一次返回",
         f'status={first["status"]} · agents={first["usage"]["agents"]} '
         f'tokens={first["usage"]["tokens"]}')

    # resume 调用
    rows.append(_clip("tool", "Workflow " + json.dumps(
        {"name": data["workflow"], "resume_from_run_id": head + "_…"}, ensure_ascii=False)))
    emit(["w"], n, "resume 调用 · 同脚本", "带 runId 续跑同一脚本")

    # journal 装载缓存
    rows.append(("detail",
                 f'WorkflowJournal(resume=True)：读入 {resume["journal_count"]} 条记录 → cache'
                 f'（append，不 truncate）'))
    emit(["j"], n, "journal 装载缓存", "续跑前先把 journal 装进缓存")

    # 续跑：每个 key 命中一页（0 执行，计数冻结）
    for e in ra:
        rows.append(("tool", f'{e["label"]} ⇐ cached'))
        emit(["r"], n, f'缓存命中 · {e["label"]}', f'{e["key"]} 命中 → 直接返回，0 执行')

    # 续跑返回 · 结果相同
    confirmed = resume["result"].get("confirmed", [])
    rows.append(("detail",
                 f'resume.result.confirmed {"==" if data["same_result"] else "!="} '
                 f'first.result（{len(confirmed)} 条逐字段一致）'
                 f' · 本次 agents={resume["usage"]["agents"]} tokens={resume["usage"]["tokens"]}'))
    emit(["f"], n, "续跑返回 · 结果相同", "缓存命中 0 执行，结果与首跑一致")
    return fr