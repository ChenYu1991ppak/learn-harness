"""s06 机制格提示词中文化：SYSTEM ＋ SUB_SYSTEM ＋ task 描述。

身份行在 SYSTEM/SUB_SYSTEM 各出现一次，故用跨行片段唯一定位；
工具名 task/read_file/todo_write、参数名 prompt 保持英文。
锚点针对 rewrite_s06_mech 之后的源码（_check 自动套用）。
"""

PAIRS = [
    # SYSTEM：父 agent——聚焦探索 / 自包含子任务交给 task
    ('f"You are a coding agent at {WORKDIR}. "\n'
     '    "Use task for focused exploration or a self-contained subtask. "',
     'f"你是一个编码 agent，工作目录 {WORKDIR}。"\n'
     '    "用 task 做聚焦探索，或处理自包含的子任务。"'),

    # SUB_SYSTEM：子 agent——完成任务后返回简洁最终结论
    ('f"You are a coding agent at {WORKDIR}. "\n'
     '    "Complete the given task, then return a concise final answer. "',
     'f"你是一个编码 agent，工作目录 {WORKDIR}。"\n'
     '    "完成给定任务，然后返回简洁的最终结论。"'),

    # task 工具描述
    ('"Run a subagent with fresh conversation context and return its final text."',
     '"以全新对话上下文运行一个子 agent，并返回其最终文本。"'),
]