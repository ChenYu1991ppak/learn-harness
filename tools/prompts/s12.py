"""s12 定时任务提示词中文化：三条 cron 工具的 description。

工具名/参数名（prompt）保持英文；「五段」与 validate_cron 的中文 docstring 对齐。
"""

PAIRS = [
    ('"Schedule a prompt with a 5-field cron expression."',
     '"用五段式 cron 表达式调度一个 prompt。"'),
    ('"List scheduled cron jobs."',
     '"列出已调度的 cron 任务。"'),
    ('"Cancel a cron job by ID."',
     '"按 ID 取消 cron 任务。"'),
]