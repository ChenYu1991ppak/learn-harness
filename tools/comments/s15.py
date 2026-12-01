"""s15 机制格关键逻辑注释：整行锚点注入，代码逐字保留。"""

PAIRS = [
    ('BUILTIN_TOOLS = BUILTIN_TOOLS + [\n',
     '# 集成用 + 拼接再重绑定（不是原地 append）：把支线各章的新工具（计划/子代理/技能/cron）并进 s14 的池\n'
     '# 拼接产生新列表，旧列表对象不被修改\n'),
    ('BUILTIN_HANDLERS = BUILTIN_HANDLERS | {\n',
     '# dict | 合并同样产生新表再重绑定，与上面工具列表的 + 拼接同一套路\n'),
    ('    "load_skill": SKILL_LOADER.load, "schedule_cron": schedule_job,\n',
     '    # load_skill 存的是绑定方法：早绑定 SKILL_LOADER 这个对象，但方法内部的属性查找仍是晚绑定——\n'
     '    # 之后更换 loader 的内部状态照样生效，技能系统接入后仍是「活」的\n'),
    ('TOOL_HANDLERS = BUILTIN_HANDLERS\n',
     '# 别名引用而非拷贝：两个名字指向同一个 dict，任何一方的原地更新对方都看得见\n'),
    ('TOOLS = assemble_tool_pool()[0]\n',
     '# 只取 [0] 工具定义列表（给 API 用），handler 走上面的表；这只是导入时的快照，\n'
     '# 循环里每轮都会重新组当前的池\n'),
    ('    return "\\n\\n".join(sections)\n',
     '    # 叠加顺序：基础 prompt（含技能目录）→ 记忆目录 → 召回的记忆，全部经 system 进入模型\n'),
    ('    return {"memory_catalog": MEMORY_INDEX.read_text(encoding="utf-8").strip()\n',
     '    # 与 s09 同名、后定义覆盖。每轮都从磁盘重读索引 + 按当前消息召回——\n'
     '    # 记忆是逐轮刷新的，不是会话开始时的一次性快照\n'),
    ('def prepare_context(messages: list, active_request: str) -> list:\n',
     '# 与 s08 同名、后定义覆盖：集成 notebook 按名字查函数，循环调到的是这一版\n'),
    ('    return client.messages.create(\n',
     '    # 统一 API 出口：system 现拼、tools 用本轮现组的池——上下文与工具池都取「当前值」\n'),
    ('    global rounds_since_todo\n',
     '    # 循环要写模块级计数器，必须先声明 global（否则会被当成局部变量）\n'),
    ('            messages.append({"role": "user", "content": "<reminder>请更新你的计划。</reminder>"})\n',
     '            # 久未更新计划时用 user 消息 nudge：不动 system，不破坏已有的 prompt 结构\n'),
    ('        messages[:] = prepare_context(messages, active_request)  # s08: 压缩管线\n',
     '        # messages[:] 原地换内容：外部持有同一列表的引用，看到的就是压缩后的历史\n'),
    ('            if ("context_length_exceeded" in str(error).lower()\n',
     '            # 压缩是启发式的，可能仍超限：命中上下文溢出错误就再压一次重试；\n'
     '            # 其他错误写成 assistant 文本回填并结束本轮，不让循环崩溃\n'),
    ('                results.append({"type": "tool_result", "tool_use_id": block.id,\n',
     '                # 被闸门拦下也要回填按 id 配对的 tool_result：API 要求每个 tool_use 都有结果，\n'
     '                # 缺了下一轮请求会直接报错\n'),
    ('                output = f"[后台任务 {start_background_task(block)} 已启动]"\n',
     '                # 后台任务立即回填占位结果保住配对；真实输出在后续轮次以通知形式收集\n'),
    ('                rounds_since_todo = 0 if block.name == "todo_write" else rounds_since_todo + 1\n',
     '                # 只有 todo_write 重置计数，其余工具 +1；循环顶部 >=3 的计划提醒就靠它\n'),
]
