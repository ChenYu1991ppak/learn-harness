"""s10 任务工具提示词中文化：六条任务工具的 description。

工具名/参数名/JSON 键（status、owner）/枚举值（pending）保持英文；
功能性提示逐字保留：ID 是运行时生成的、依赖要用 create_task 返回的 ID。
"""

PAIRS = [
    ('"Create a task and return its runtime-generated ID."',
     '"创建一个任务，并返回其运行时生成的 ID。"'),
    ('"Add dependencies using IDs returned by create_task."',
     '"使用 create_task 返回的 ID 添加依赖。"'),
    ('"List tasks with status, owner, and dependencies."',
     '"列出任务，含 status、owner 和依赖。"'),
    ('"Get a task by ID."',
     '"按 ID 获取任务。"'),
    ('"Claim a pending task whose dependencies are complete."',
     '"认领一个依赖已全部完成的 pending 任务。"'),
    ('"Complete the task claimed by this agent."',
     '"完成由当前 agent 认领的任务。"'),
]