"""s05 机制格提示词中文化：SYSTEM（先计划后干活）＋ todo_write 描述。

工具名 todo_write、参数名、枚举值（pending/in_progress/completed）保持英文；
已有中文行「始终用中文文本回复。」保留。身份行措辞与 rewrite_s09_mech 一致。
"""

PAIRS = [
    # SYSTEM：身份行
    ('f"You are a coding agent at {WORKDIR}. "',
     'f"你是一个编码 agent，工作目录 {WORKDIR}。"'),

    # SYSTEM：先计划后干活是硬要求
    ('"Before starting any multi-step task, use todo_write to plan your steps. "',
     '"开始任何多步骤任务之前，先用 todo_write 规划你的步骤。"'),

    # SYSTEM：随进展更新状态
    ('"Update status as you go. "',
     '"随着进展更新状态。"'),

    # todo_write 工具描述
    ('"Create and manage a task list for your current coding session."',
     '"为当前编码会话创建并管理任务清单。"'),
]