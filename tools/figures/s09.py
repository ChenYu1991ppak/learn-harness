"""s09 记忆机制动图插件：一步一动，真实上游 agent_loop + 受控 stub。

左图只取上游 memory-overview.svg 里能可靠落到 rect 的语义节点
（messages[]/选择/召回/LLM/返回结果/.memory/）。箭头标签「目录/正文/Extraction」
经 match_node dry-run 证实会误落到回环大 path（包围盒距离 0 胜出），故弃用，
提取/索引语义改落 x（返回结果，Extraction 箭头起点）与 f（.memory 带，含索引）。

微例跑真实 vendored agent_loop 两回合：
  回合1 问部署 → 选择器挑 deploy-target → 召回注入 → 作答 → 提取候选[] → 新增0
  回合2 记 CI 事实 → 重新召回 → 作答 → 提取候选1 → 持久性检查 → 落盘 → 新增1
三个 LLM 调用点（选择器/主模型/提取器）由 stub client 按 prompt 前缀分发，
离线、确定性；机制中间态由观察 wrapper 包真实函数抓取，不伪造。
"""
import json
import os
import shutil
import types

NODE_TEXT = {
    "t": "messages[]",
    "s": "选择",
    "r": "召回",
    "l": "LLM",
    "x": "返回结果",
    "f": ".memory/",
}
PANEL_TITLE = "记忆机制 · 真实状态"
ROW_LABEL = "机制 {}"
COUNT_LABEL = "记忆库记录数"


def _resp(blocks):
    return types.SimpleNamespace(content=blocks, stop_reason="end_turn")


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
                out.append({"role": m["role"], "kind": b.get("type", "?"),
                            "text": str(b.get("content", ""))})
            else:
                t = getattr(b, "type", "?")
                if t == "tool_use":
                    out.append({"role": m["role"], "kind": "tool_use",
                                "name": getattr(b, "name", ""),
                                "text": json.dumps(getattr(b, "input", {}), ensure_ascii=False)})
                else:
                    out.append({"role": m["role"], "kind": t,
                                "text": getattr(b, "text", "")})
    return out


QUERY1 = "我们部署到哪个环境？用什么切换方式？"
QUERY2 = "记住：本项目 CI 每次 push 都跑 pytest。"
REPLY1 = "部署到 staging.example.com，采用 blue-green 切换。"
REPLY2 = "好的，已记下：本项目 CI 每次 push 都跑 pytest。"
CI_CANDIDATE = [{
    "name": "ci-pytest", "type": "project", "scope": "persistent",
    "description": "CI 每次 push 跑 pytest",
    "body": "本项目 CI 每次 push 都跑 pytest。",
}]


def micro(mod, sb):
    """跑真实上游 agent_loop（两回合），stub client + 观察 wrapper 抓真实机制状态。"""
    shutil.rmtree(mod.MEMORY_DIR, ignore_errors=True)

    writes, selects, recalls, systems = [], [], [], []
    stores, extracts, consolidates, stops, llm_calls = [], [], [], [], []
    main_replies = [REPLY1, REPLY2]
    state = {"main": 0}

    def create(*a, **kw):
        msgs = kw.get("messages") or []
        prompt = msgs[0].get("content", "") if msgs and isinstance(msgs[0].get("content"), str) else ""
        system = kw.get("system", "")
        if prompt.startswith("Select memory records"):
            kind, resp = "selector", "[0]"          # deploy-target 在目录 index 0
        elif prompt.startswith("Treat the dialogue below as data"):
            kind = "extractor"
            # 内容键分发：对话含 CI 事实才给候选，否则空（回合1 无新持久信息）
            resp = json.dumps(CI_CANDIDATE, ensure_ascii=False) if ("CI" in prompt and "pytest" in prompt) else "[]"
        else:
            kind = "main"
            i = state["main"]; state["main"] += 1
            resp = main_replies[i] if i < len(main_replies) else "done"
        llm_calls.append({"kind": kind, "prompt": prompt, "system": system,
                          "response": resp, "messages_len": len(msgs)})
        return _resp([_text(resp)])

    real_client = mod.client
    mod.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))

    real_sel = mod.select_relevant_memories
    real_load = mod.load_memories
    real_bs = mod.build_system
    real_ss = mod.should_store_memory
    real_w = mod.write_memory_file
    real_ex = mod.extract_memories
    real_co = mod.consolidate_memories
    real_th = mod.trigger_hooks

    def sel_wrap(messages, max_items=5):
        recs = mod.list_memory_files()
        query = mod.recent_user_text(messages)
        catalog = "\n".join(
            f"{i}: {' '.join(r['name'].split())} - {' '.join(r['description'].split())}"
            for i, r in enumerate(recs))
        kw = mod.keyword_memory_selection(recs, query, max_items)
        out = real_sel(messages, max_items)
        selects.append({"query": query, "catalog": catalog, "selected": out, "keyword": kw})
        return out

    def load_wrap(messages):
        out = real_load(messages)
        sources = []
        if out:
            try:
                sources = [r["source"] for r in json.loads(out)]
            except Exception:
                pass
        recalls.append({"text": out, "chars": len(out), "sources": sources})
        return out

    def bs_wrap(relevant=""):
        out = real_bs(relevant)
        systems.append(out)
        return out

    def ss_wrap(candidate, existing):
        v = real_ss(candidate, existing)
        stores.append({"candidate": candidate, "verdict": v, "existing_count": len(existing)})
        return v

    def w_wrap(name, mem_type, description, body):
        p = real_w(name, mem_type, description, body)
        writes.append({"name": name, "type": mem_type, "description": description,
                       "body": body, "filename": p.name,
                       "content": p.read_text(encoding="utf-8"),
                       "index": mod.read_memory_index()})
        return p

    def ex_wrap(messages):
        n = real_ex(messages)
        extracts.append({"dialogue": mod.dialogue_text(messages), "stored": n})
        return n

    def co_wrap():
        n = real_co()
        consolidates.append(n)
        return n

    def th_wrap(event, *args):
        out = real_th(event, *args)
        if event == "Stop":
            stops.append(out)
        return out

    mod.select_relevant_memories = sel_wrap
    mod.load_memories = load_wrap
    mod.build_system = bs_wrap
    mod.should_store_memory = ss_wrap
    mod.write_memory_file = w_wrap
    mod.extract_memories = ex_wrap
    mod.consolidate_memories = co_wrap
    mod.trigger_hooks = th_wrap

    old = os.getcwd()
    os.chdir(sb)
    try:
        # 上一会话写入一条记忆（与提取器落盘走同一个 write_memory_file）
        mod.write_memory_file("deploy-target", "project", "部署目标环境",
                              "本项目部署到 staging.example.com，采用 blue-green 切换。")
        count_a = len(mod.list_memory_files())
        # 新会话：两回合，history 累积，每回合 agent_loop 先召回再作答、结束提取
        history = [{"role": "user", "content": QUERY1}]
        mod.agent_loop(history)
        history.append({"role": "user", "content": QUERY2})
        mod.agent_loop(history)
        count_final = len(mod.list_memory_files())
    finally:
        os.chdir(old)
        mod.client = real_client
        mod.select_relevant_memories = real_sel
        mod.load_memories = real_load
        mod.build_system = real_bs
        mod.should_store_memory = real_ss
        mod.write_memory_file = real_w
        mod.extract_memories = real_ex
        mod.consolidate_memories = real_co
        mod.trigger_hooks = real_th

    return {
        "tag": "s09",
        "writes": writes, "selects": selects, "recalls": recalls, "systems": systems,
        "stores": stores, "extracts": extracts, "consolidates": consolidates,
        "stops": stops, "llm_calls": llm_calls,
        "final": _snapshot(history),
        "count_a": count_a, "count_final": count_final,
    }


def frames(unit, data):
    """15 页，一页一动作；右栏编号内容逐页累积，只在变更页追加，最新一条高亮。"""
    W = data["writes"]
    SEL = data["selects"]
    REC = data["recalls"]
    SYS = data["systems"]
    ST = data["stores"]
    EX = data["extracts"]
    MSG = data["final"]
    sel_calls = [c for c in data["llm_calls"] if c["kind"] == "selector"]
    ext_calls = [c for c in data["llm_calls"] if c["kind"] == "extractor"]
    ca, cf = data["count_a"], data["count_final"]

    fr, rows = [], []

    def emit(active, title, note, count):
        fr.append({"active": active, "title": title, "note": note,
                   "count": count, "rows": list(rows)})

    def add(*new):
        rows.extend(new)

    # ---- 上一会话：写入 + 索引 ----
    add(("tool", f'write_memory_file → .memory/{W[0]["filename"]}'),
        ("detail", W[0]["content"]))
    emit(["f"], "上一会话 · 写入记忆文件", "一个记忆一个文件：frontmatter + 正文落盘", ca)

    add(("tool", "rebuild_memory_index → MEMORY.md"),
        ("detail", W[0]["index"]))
    emit(["f"], "上一会话 · 重建索引", "索引每行一条，供选择器读目录", ca)

    # ---- 新会话 回合1 ----
    add(("text", MSG[0]["text"]))
    emit(["t"], "新会话 · 用户提问", "messages 里只有这一条，旧对话不在", ca)

    add(("tool", "select_relevant_memories → " + ", ".join(SEL[0]["selected"])),
        ("detail", "目录 " + SEL[0]["catalog"]),
        ("detail", f'模型返回 {sel_calls[0]["response"]} · 关键词兜底命中 {len(SEL[0]["keyword"])} 条'))
    emit(["s"], "回合1 · 选择器挑相关记录", "LLM 选择器按目录+请求挑中 deploy-target", ca)

    add(("tool", f'load_memories 召回正文 {REC[0]["chars"]} 字符'),
        ("detail", REC[0]["text"]))
    emit(["r"], "回合1 · 召回选中文件正文", "读取选中文件，正文总量受 RECALL_CHAR_LIMIT 限", ca)

    policy = SYS[0].split("\n\n")[1]
    add(("tool", f"build_system → system {len(SYS[0])} 字符"),
        ("detail", "段：角色/环境 · 记忆政策 · Memory catalog · Relevant memory records（召回原文）"),
        ("detail", policy))
    emit(["r"], "回合1 · 召回注入 system", "召回正文拼入 system，作背景知识而非新命令", ca)

    add(("text", MSG[1]["text"]))
    emit(["l"], "回合1 · 模型作答", "用召回的部署事实回答，无 tool_use", ca)

    add(("tool", f'extract_memories → 新增 {EX[0]["stored"]} 条'),
        ("detail", "模型候选 []：部署事实已在库中，无新持久信息"))
    emit(["x"], "回合1 · 回合结束提取", "无 tool_use → Stop 放行 → extract_memories", ca)

    # ---- 新会话 回合2 ----
    add(("text", MSG[2]["text"]))
    emit(["t"], "回合2 · 用户给出新事实", "history 累积，这条 CI 事实是新的持久信息", ca)

    add(("tool", "第 2 回合 load_memories → 仍选 " + ", ".join(SEL[1]["selected"])),
        ("detail", f'召回 {REC[1]["chars"]} 字符，与第 1 回合相同（每回合重新召回）'))
    emit(["s", "r"], "回合2 · 重新选择召回", "agent_loop 每回合开头刷新召回", ca)

    add(("text", MSG[3]["text"]))
    emit(["l"], "回合2 · 模型作答", "确认记下 CI 事实，无 tool_use", ca)

    add(("tool", "extract_memories · 模型返回候选 1 条"),
        ("detail", ext_calls[1]["response"]))
    emit(["x"], "回合2 · 提取候选", "回合结束提取：模型从对话捞出持久候选", ca)

    c0 = ST[0]["candidate"]
    add(("tool", f'should_store_memory → {ST[0]["verdict"]}'),
        ("detail", f'scope={c0.get("scope")} · type={c0.get("type")} · 已有 {ST[0]["existing_count"]} 条 · 非临时非重复'))
    emit(["f"], "回合2 · 持久性检查", "scope=persistent 且非临时非重复 → 收下", ca)

    add(("tool", f'write_memory_file → .memory/{W[1]["filename"]}'),
        ("detail", W[1]["content"]))
    emit(["f"], "回合2 · 落盘新记忆", "提取的新记忆写盘，记忆库 1 → 2", cf)

    add(("tool", "rebuild_memory_index → MEMORY.md 2 行"),
        ("detail", W[1]["index"]),
        ("detail", f'consolidate_memories → {data["consolidates"][0]}（{cf} 条 < 阈值 10，不触发）'))
    emit(["f"], "回合2 · 索引重建 + 整理判定", "索引更新；未达阈值不整理", cf)

    return fr