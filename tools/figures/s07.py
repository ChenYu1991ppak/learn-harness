"""s07 插件：技能懒加载，一步一动（s01 标准）。

左图＝上游 skill-overview.svg 原几何：启动链（skills/ → SkillLoader.scan →
技能目录 → system prompt）与运行时链（LLM → load_skill → 注册表查询 →
完整内容 → tool_result → messages[] → 虚线回到 LLM）每个动作各占一页。
右栏＝启动目录行（真实 catalog，逐行 clip）持久累积 + messages 逐条增长；
tool_result 的 clip total 用真实正文字符数。
数据来自插件 micro：stub client 驱动 vendored 上游 agent_loop，离线确定性。
"""
import json
import os
import types

NODE_TEXT = {
    "sk": "skills/",
    "sc": "SkillLoader.scan",
    "s": "技能目录",
    "sp": "system prompt",
    "l": "LLM",
    "k": "load_skill",
    "q": "注册表查询",
    "f": "完整内容",
    "tr": "tool_result",
    "m": "messages[]",
    "back": "下一次 LLM 调用",
}
PANEL_TITLE = "技能目录 + messages"
ROW_LABEL = "启动"
COUNT_LABEL = "messages 实际条数"


def _resp(blocks):
    return types.SimpleNamespace(content=blocks, stop_reason="end_turn")


def _text(t):
    return types.SimpleNamespace(type="text", text=t)


def _snap(msgs):
    """真实 messages → 紧凑结构；tool_result 保留全文（clip 由 frames 负责）。"""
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
                                "text": json.dumps(getattr(b, "input", {}),
                                                   ensure_ascii=False)})
                else:
                    out.append({"role": m["role"], "kind": t,
                                "text": getattr(b, "text", "")})
    return out


def micro(mod, sb):
    """启动只放目录；load_skill 被调用后正文才作 tool_result 进对话。

    补抓的真实状态：全部目录行、目录/system/全内联反事实字符数、
    正文字符数与全文、正文首句引用（作答用）。
    """
    loader = mod.SKILL_LOADER
    cat = loader.catalog()
    lines = [l for l in cat.splitlines() if l.strip()]
    names = sorted(loader.skills)
    name = "agent-builder"
    body = loader.load(name)
    system = mod.build_system_prompt()
    full = sum(len(p.read_text(encoding="utf-8"))
               for p in sorted(mod.SKILLS_DIR.glob("*/SKILL.md")))
    quote = next(l.strip().lstrip("> ").replace("**", "").strip()
                 for l in body.splitlines() if l.strip().startswith(">"))
    reply = (f"技能正文第一句：{quote} —— 模型本就会当 agent，"
             "代码只提供机会、让出位置。")
    replies = [[types.SimpleNamespace(type="tool_use", id="t1",
                                      name="load_skill", input={"name": name})],
               [_text(reply)]]
    state = {"i": 0}

    def create(*a, **kw):
        i = state["i"]; state["i"] += 1
        return _resp(replies[i] if i < len(replies) else [_text("done")])

    real = mod.client
    mod.client = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
    msgs = [{"role": "user", "content":
             "我想设计一个 AI agent。加载适用的技能，按它的流程回答。"}]
    old = os.getcwd(); os.chdir(sb)
    try:
        mod.agent_loop(msgs)
    finally:
        os.chdir(old); mod.client = real
    return {"skill": name, "skill_names": names,
            "catalog_lines": lines, "catalog_chars": len(cat),
            "system_chars": len(system),
            "full_inline_chars": len(system) - len(cat) + full,
            "body_chars": len(body), "quote": quote,
            "final": _snap(msgs)}


def frames(unit, data):
    """11 页一步一动：启动两页 + 提问 + 两轮循环（分发/查询/取回/写回各一页）。"""
    d = data
    msgs = d["final"]
    rows, fr = [], []

    def emit(active, count, title, note):
        fr.append({"active": active, "title": title, "note": note,
                   "count": count, "rows": list(rows)})

    def add_msg(i):
        m = msgs[i]
        if m["kind"] == "tool_use":
            rows.append(("tool_use", f'{m["name"]} {m["text"]}'))
        elif m["kind"] == "tool_result":
            rows.append(("tool_result", m["text"],
                         {"clip": True, "total": d["body_chars"]}))
        else:
            rows.append(("text", m["text"]))

    # ① 启动 · 扫描技能目录（SkillLoader.scan 解析 frontmatter）
    rows.append(("tool", f'SkillLoader.scan：{len(d["skill_names"])} 个 SKILL.md → '
                         + " · ".join(d["skill_names"])))
    emit(["sk", "sc"], 0, "启动 · 扫描技能目录",
         "解析 frontmatter，只取 name + description")
    # ② 启动 · 目录进 system prompt（build_system_prompt）
    for line in d["catalog_lines"]:
        rows.append(("tool", line, {"clip": True, "total": len(line)}))
    rows.append(("detail", f'system prompt {d["system_chars"]} 字符 = 基础指令 + '
                           f'目录 {d["catalog_chars"]} 字符；'
                           f'全部内联则 {d["full_inline_chars"]} 字符'))
    emit(["s", "sp"], 0, "启动 · 目录进 system prompt",
         "正文不进 system，留在磁盘")
    # ③ 用户提问
    add_msg(0)
    emit(["m"], 1, "用户提问", "messages 里只有这一条")
    # ④ 第 1 轮 · 模型生成（提议 load_skill）
    add_msg(1)
    emit(["l"], 2, "第 1 轮 · 模型生成", "按目录提议 load_skill")
    # ⑤ 判断 / 分发
    emit(["k"], 2, "判断 / 分发",
         "有 tool_use → TOOL_HANDLERS['load_skill']")
    # ⑥ 执行 · 注册表查询
    emit(["q"], 2, "执行 · 注册表查询",
         f'self.skills.get("{d["skill"]}") 命中')
    # ⑦ 取回完整内容（懒加载发生的瞬间）
    rows.append(("detail", f'取回 SKILL.md 全文 {d["body_chars"]} 字符 · '
                           "用到时才离开磁盘"))
    emit(["f"], 2, "取回完整内容",
         f'正文 {d["body_chars"]} 字符，尚未进 messages')
    # ⑧ 正文作 tool_result 写回 messages
    add_msg(2)
    emit(["tr", "m"], 3, "正文作 tool_result 写回",
         "作为 user 消息追加，知识此时才进对话")
    # ⑨ 回到循环顶部（上游虚线边）
    emit(["back"], 3, "回到循环顶部",
         "下一次 LLM 调用带着更新后的 messages[]")
    # ⑩ 第 2 轮 · 用技能作答
    add_msg(3)
    emit(["l"], 4, "第 2 轮 · 用技能作答",
         "引用正文第一句，这次没有工具调用")
    # ⑪ 判断：无 tool_use → 结束
    emit(["k"], 4, "判断：无 tool_use", "退出循环，给出回复")
    return fr
