"""s01 提示词中文化：SYSTEM + bash 工具 description。"""

PAIRS = [
    ("f\"You are a coding agent at {ROOT / 'sandbox' / 's01'}. \"",
     "f\"你是一个编码 agent，工作目录 {ROOT / 'sandbox' / 's01'}。\""),
    ("\"Use bash to solve tasks. Act, don't explain. \"",
     "\"用 bash 解决任务，直接行动，不要空谈。\""),
    ("\"description\": \"Run a shell command.\"",
     "\"description\": \"运行一条 shell 命令。\""),
]