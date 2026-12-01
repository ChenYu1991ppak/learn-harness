"""s15 机制格提示词中文化：精确块替换，功能约束逐字保留。

工具名/参数名/f-string 占位符/<reminder> 标签保持英文；记忆段标题与
s09 rewrite 的「记忆目录：」「相关记忆记录：」一致。本格不直接出现 s08
压缩标签（prepare_context 委托 COMPACTOR.prepare，标签由 s08 翻译负责）。
"""

PAIRS = [
    # 三条新增工具的 description
    ("Create and manage a task list for your current coding session.",
     "为当前编码会话创建并管理任务列表。"),
    ("Load the full SKILL.md content by skill name.",
     "按技能名称加载完整的 SKILL.md 内容。"),
    ("Schedule a prompt on a 5-field cron expression.",
     "按 5 字段 cron 表达式定时调度一条提示词。"),
    # assemble_system_prompt：记忆段标题（与 s09 一致）
    (r'''f"Memory catalog:\n{context['memory_catalog']}"''',
     r'''f"记忆目录：\n{context['memory_catalog']}"'''),
    (r'''f"Relevant memory records:\n{context['memories']}"''',
     r'''f"相关记忆记录：\n{context['memories']}"'''),
    # 循环注入的模型可见消息（均无代码解析，占位符逐字保留）
    ('messages.append({"role": "user", "content": f"[Scheduled] {job.prompt}"})',
     'messages.append({"role": "user", "content": f"[定时任务] {job.prompt}"})'),
    ('show_message("user", f"[Scheduled] {job.prompt}")',
     'show_message("user", f"[定时任务] {job.prompt}")'),
    ('"<reminder>Update your todos.</reminder>"',
     '"<reminder>请更新你的计划。</reminder>"'),
    ('f"[Background task {start_background_task(block)} started]"',
     'f"[后台任务 {start_background_task(block)} 已启动]"'),
    ('f"Unknown: {block.name}"',
     'f"未知工具：{block.name}"'),
    ('f"[Error] {type(error).__name__}: {error}"',
     'f"[错误] {type(error).__name__}: {error}"'),
]