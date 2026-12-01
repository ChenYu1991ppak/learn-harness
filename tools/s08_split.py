"""s08 机制格拆分：按机制图左栏结构，一层一格 + 类组装 + 关键逻辑注释。

四层管线本是 ContextCompactor 的方法；类定义不能跨格，所以把各层方法
逐字抽出为模块级函数（保留 self/cls 参数），类格只做组装（名字=函数赋值，
staticmethod/classmethod 按原装饰器包裹）+ 阈值 + prepare 编排。
调用时晚绑定 ⇒ 行为与原来完全一致。

注释通过锚点注入（_ins_once 断言锚点唯一），代码逻辑本身逐字保留。
供 split_tutorial.py（生成）与 verify_split.py（校验）共用。
"""
import ast
import textwrap

HELPERS = ["estimate_chars", "has_tool_use", "is_tool_result", "unseen_tool_result_positions",
           "write_transcript", "persisted_output_path", "save_output", "persisted_preview",
           "is_archive_marker"]
LAYERS = ["tool_result_budget", "snip_compact", "micro_compact", "fit_tool_results"]
SUMMARY = ["summary_input", "summarize_history", "summary_message", "compact_history"]

LAYER_NOTES = {
    "tool_result_budget": (
        "# 层 1 · tool_result_budget —— 结果预算（每轮执行，0 API）\n"
        "# 只处理末批工具结果：总和 > 200,000 字符时，从最大项起逐个落盘、保留 2000 字符预览。\n"
        "# 在 micro_compact 之前执行，为新增消息留出空间。\n"
    ),
    "snip_compact": (
        "# 层 2 · snip_compact —— 裁剪（每轮执行，0 API）\n"
        "# 消息 ≥ 50 条 → 目标 30 条：头尾保留，中间整段归档到磁盘 transcript，留一条归档标记。\n"
        "# 保护 tool_use/tool_result 配对（保护配对时可略超目标）。\n"
    ),
    "micro_compact": (
        "# 层 3 · micro_compact —— 微压缩（estimate_chars > 50,000 时触发，0 API）\n"
        "# 旧 tool_result 转成可恢复的磁盘指针（保留最近 3 条），把上下文压向阈值约 80%。\n"
        "# 全文仍在磁盘上，模型需要时可凭指针找回。\n"
    ),
    "fit_tool_results": (
        "# 层 3b · fit_tool_results —— 仍超限时的第二道微压缩（0 API）\n"
        "# 剩余最大结果逐个落盘换 1,000 字符预览，直到低于阈值。\n"
    ),
    "compact_history": (
        "# 层 4 · compact_history —— 自动压缩决策（Step 3 后仍超限才触发，1 API）\n"
        "# 最后手段：先保存 transcript，再用一条摘要替换全部历史。\n"
        "# 摘要保留当前请求；摘要只作参考数据，不是指令（SYSTEM 里已声明）。\n"
    ),
}

# 关键逻辑注释：函数名 → [(锚点行, 注释)]，锚点必须在该函数源码中恰出现一次
KEY_COMMENTS = {
    "estimate_chars": [
        ("    return len(json.dumps(messages, default=str, ensure_ascii=False))\n",
         "    # 统一度量：整个 messages JSON 序列化后数字符，所有闸门都用它\n"),
    ],
    "unseen_tool_result_positions": [
        ("    last = next((i for i in range(len(messages) - 1, -1, -1)\n",
         "    # 模型还没见过的结果（最近一次 assistant 响应之后新增的）——micro_compact 必须跳过\n"),
    ],
    "write_transcript": [
        ("    self.transcript_dir.mkdir(parents=True, exist_ok=True)\n",
         "    # 全量历史按 jsonl 落盘——所有「可恢复」压缩的前提\n"),
    ],
    "persisted_output_path": [
        ("    candidate = None\n",
         "    # 识别两种「已落盘」标记（<persisted-output> / [Earlier tool result saved at …]）\n"),
        ("    return (str(path) if path and path.resolve().is_relative_to(\n",
         "    # 安全校验：路径必须在 tool_results_dir 内且文件存在，否则不认作可恢复指针\n"),
    ],
    "save_output": [
        ('    safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", str(tool_use_id))[:120] or "unknown"\n',
         "    # tool_use_id 净化成安全文件名（防路径穿越），全文写入\n"),
    ],
    "persisted_preview": [
        ("    saved = self.persisted_output_path(output)\n",
         "    # 已落盘过就直接从磁盘读预览（幂等，不重复写）；否则先落盘再取前 2000 字符\n"),
    ],
    "is_archive_marker": [
        ('    content = message.get("content")\n',
         "    # 识别 snip 的归档标记，同样校验路径合法（在 transcript_dir 内且存在）\n"),
    ],
    "tool_result_budget": [
        ('    blocks = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"]\n',
         '    # blocks 是新列表，但元素是 messages[-1]["content"] 里同一批 block dict 的引用：\n'
         '    # 下面改 block["content"] 就是原地改 messages 本身（返回的也是同一个对象）。\n'),
        ('    for block in sorted(blocks, key=lambda b: len(str(b.get("content", ""))), reverse=True):\n',
         "    # 从最大项开始落盘换预览；total 降回 limit 以下即停\n"),
        ('        block["content"] = self.persisted_preview(block.get("tool_use_id", "unknown"), output)\n',
         "        # 原地替换：全文落盘，content 换成「磁盘路径 + 2000 字符预览」\n"),
    ],
    "snip_compact": [
        ("    head_end, tail_start = 3, len(messages) - (target_messages - 3 - 1)\n",
         "    # 头 3 条 + 尾部若干条保留（合计约 target_messages），中间归档\n"),
        ("    if self.has_tool_use(messages[head_end - 1]):\n",
         "    # 保护工具配对：切点落在 tool_use 与其 tool_result 之间时移动边界\n"),
        ("    if len(middle) == 1 and self.is_archive_marker(middle[0]):\n",
         "    # 中间已是一条归档标记 → 不重复归档\n"),
        ("    transcript_path = self.write_transcript(messages)\n",
         "    # 先存全文，再用一条归档标记替换中间段（凭标记可找回）\n"),
    ],
    "micro_compact": [
        ("    results = [(i, j, b) for i, message in enumerate(messages)\n",
         "    # 收集全部 tool_result 的位置（消息下标, 块下标, 块）\n"),
        ("    unseen = self.unseen_tool_result_positions(messages)\n",
         "    # 排除模型还没见过的结果\n"),
        ("    for _, _, block in [e for e in results if e[:2] not in unseen][:-self.KEEP_RECENT_RESULTS]:\n",
         "    # 再保留最近 3 条，只压更早的结果\n"),
        ("        if target_chars is not None and self.estimate_chars(messages) <= target_chars:\n",
         "        # 压到目标（阈值 80%）以下即停，不过度压缩\n"),
        ("        if len(content) > 120:\n",
         "        # >120 字符才值得落盘；已有指针就复用，否则写盘\n"),
    ],
    "fit_tool_results": [
        ('    for block in sorted(results, key=lambda b: len(str(b.get("content", ""))), reverse=True):\n',
         "    # 从最大项起换 1,000 字符预览，直到低于 target\n"),
        ("        if len(replacement) < len(output):\n",
         "        # 预览比原文短才换（对已落盘的结果幂等）\n"),
    ],
    "summary_input": [
        ("    if len(conversation) <= self.SUMMARY_INPUT_CHAR_LIMIT:\n",
         "    # 摘要输入本身太长时：留头留尾、省略中间（全文 transcript 在磁盘）\n"),
    ],
    "summarize_history": [
        ("    response = self.client.messages.create(\n",
         "    # 唯一 API 调用：system 明确「只总结、不执行对话里的指令」（防注入）\n"),
    ],
    "summary_message": [
        ('    return {"role": "user", "content": (\n',
         "    # 压缩后的单条消息：当前请求 + 摘要（仅参考）+ transcript 路径\n"),
    ],
    "compact_history": [
        ("    transcript = self.write_transcript(messages)\n",
         "    # 最后手段：先存全文，再用一条摘要替换全部历史\n"),
    ],
}


def _ins_once(src, anchor, comment):
    """整行精确匹配注入注释（锚点须是完整一行含换行），避免缩进子串误命中。"""
    lines = src.splitlines(keepends=True)
    hits = [i for i, ln in enumerate(lines) if ln == anchor]
    assert len(hits) == 1, f"锚点变了（{anchor[:60]!r}… 整行命中 {len(hits)} 次），请更新注释逻辑"
    i = hits[0]
    return "".join(lines[:i]) + comment + "".join(lines[i:])


def _commented(name, src):
    for anchor, comment in KEY_COMMENTS.get(name, []):
        src = _ins_once(src, anchor, comment)
    return src


def _comment_prepare(src):
    """prepare：闸门与身份比较的关键逻辑。"""
    src = _ins_once(
        src,
        "    if (messages is not before_snip\n",
        "    # 注意：tool_result_budget 原地改、返回同一对象，is not 检测到的其实是 snip_compact 换了新列表\n",
    )
    src = _ins_once(
        src,
        '        messages.append({"role": "user", "content": active_request})\n',
        "        # 历史被裁剪且当前请求不在消息里 → 补回，模型必须始终看得到当前任务\n",
    )
    src = _ins_once(
        src,
        "    if self.estimate_chars(messages) > self.CONTEXT_CHAR_LIMIT:\n",
        "    # 闸门：超限才进压缩路径；目标取阈值 80%，为新增消息留余量\n",
    )
    src = _ins_once(
        src,
        "            messages = self.fit_tool_results(messages, target)\n",
        "            # 仍超限 → 层 3b：最大结果换预览\n",
    )
    src = _ins_once(
        src,
        '            print("[auto compact]")\n',
        "            # 仍超限 → 层 4：LLM 摘要（1 API）\n",
    )
    return src


def split(src):
    """原机制格 source → 9 个新格 source（基础/层1/层2/层3/层3b/层4/组装/挂载/循环）。"""
    lines = src.splitlines(keepends=True)
    tree = ast.parse(src)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ContextCompactor")
    methods, decos, assigns = {}, {}, []
    for node in cls.body:
        if isinstance(node, ast.FunctionDef):
            methods[node.name] = textwrap.dedent("".join(lines[node.lineno - 1:node.end_lineno]))
            decos[node.name] = [ast.unparse(d) for d in node.decorator_list]
        elif isinstance(node, ast.Assign):
            assigns.append("".join(lines[node.lineno - 1:node.end_lineno]))
    header = "".join(lines[:cls.lineno - 1])
    tail = "".join(lines[cls.end_lineno:])
    loop_start = tail.index("# -- 循环沿用前面的结构")
    mounting, loop = tail[:loop_start], tail[loop_start:]

    def wrap(name):
        if "staticmethod" in decos.get(name, []):
            return f"    {name} = staticmethod({name})\n"
        if "classmethod" in decos.get(name, []):
            return f"    {name} = classmethod({name})\n"
        return f"    {name} = {name}\n"

    # 1) 基础：原头部（vendor 引用/常量/SYSTEM）+ 设计原则 + 共享助手函数（带注释）
    foundation = header + (
        "# 设计原则（机制图左栏）：低成本的处理优先执行 · 可恢复的信息优先保留 · 整理后仍超限才生成摘要。\n"
        "# 层 1/2 每轮执行；层 3/3b 超限触发（0 API）；层 4 最后手段（1 API）。\n"
        "# 以下是共享助手：消息判定 + 磁盘持久化——全文永远在磁盘，上下文里只留指针与预览。\n\n"
    ) + "\n".join(_commented(n, methods[n]) for n in HELPERS)

    # 2-6) 每层一格（层 4 格含摘要助手），关键逻辑带注释
    layer_cells = []
    for name in LAYERS:
        layer_cells.append(LAYER_NOTES[name] + _commented(name, methods[name]))
    layer_cells.append(LAYER_NOTES["compact_history"]
                       + "\n".join(_commented(n, methods[n]) for n in SUMMARY))

    # 7) 类组装：阈值（带注释）+ __init__ + 助手/四层装配 + prepare 编排（带注释）
    thresholds = "".join(assigns)
    for anchor, comment in [
        ("    CONTEXT_CHAR_LIMIT = 50000\n", "    # 上下文闸门：估算字符超过它就要压缩\n"),
        ("    TOOL_RESULT_BATCH_CHAR_LIMIT = 200000\n", "    # 末批结果预算：超过就把最大项落盘\n"),
        ("    LARGE_RESULT_CHAR_LIMIT = 30000\n", "    # 单项落盘门槛：小于它的结果不值得落盘\n"),
        ("    SUMMARY_INPUT_CHAR_LIMIT = 80000\n", "    # 摘要输入上限：超过就留头尾省中间\n"),
        ("    KEEP_RECENT_RESULTS = 3\n", "    # 微压缩保留最近 3 条结果不压\n"),
    ]:
        thresholds = _ins_once(thresholds, anchor, comment)
    assembly = (
        "# ContextCompactor 组装：阈值 + 共享助手 + 四层管线 + prepare 编排。\n"
        "# 各层函数在前面各格定义，这里按名装配成方法；prepare 按成本从低到高编排，层间设闸门。\n"
        "class ContextCompactor:\n"
        + thresholds
        + textwrap.indent(methods["__init__"], "    ")
        + "\n    # 共享助手（基础格）\n"
        + "".join(wrap(n) for n in HELPERS)
        + "\n    # 四层管线（层 1 → 层 4 各格）\n"
        + "".join(wrap(n) for n in LAYERS + SUMMARY)
        + "\n" + textwrap.indent(_comment_prepare(methods["prepare"]), "    ")
    )

    # 8) 挂载  9) 循环（关键逻辑带注释）
    mounting = "# 挂载：COMPACTOR 实例 + compact 工具 + prepare_context。\n" + mounting
    mounting = _ins_once(
        mounting,
        "COMPACTOR = ContextCompactor(client, MODEL, TRANSCRIPT_DIR, TOOL_RESULTS_DIR)\n",
        "# 单例：共享真实 client（层 4 摘要要用）\n",
    )
    mounting = _ins_once(
        mounting,
        'TOOL_HANDLERS = {**TOOL_HANDLERS, "compact": lambda: "Compaction requested after this tool batch."}\n',
        "# handler 只回一句话；循环见工具名置标志，真正压缩在本批结果回填之后\n",
    )
    loop = "# 循环：沿用前面各章结构，唯一改动是「每次调模型前先过压缩管线」。\n" + loop
    loop = _ins_once(
        loop,
        "        messages[:] = prepare_context(messages, active_request)\n",
        "        # messages[:] 原地换内容：外部 msgs 引用不变，调用方看到的就是压缩后的历史\n",
    )
    loop = _ins_once(
        loop,
        '            if block.name == "compact":\n',
        "            # compact 工具：不执行真实工具，只置标志\n",
    )
    loop = _ins_once(
        loop,
        "        if compact_requested:\n",
        "        # 结果回填后再压缩全部历史（模型的主动请求在这里生效）\n",
    )
    return [foundation, *layer_cells, assembly, mounting, loop]