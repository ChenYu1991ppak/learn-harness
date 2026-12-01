"""s02 提示词中文化：SYSTEM + 五条工具 description（bash/read_file/write_file/edit_file/glob）。"""

PAIRS = [
    ("f\"You are a coding agent at {WORKDIR}. \"",
     "f\"你是一个编码 agent，工作目录 {WORKDIR}。\""),
    ("\"Use tools to solve tasks. Act, don't explain. \"",
     "\"用工具解决任务，直接行动，不要空谈。\""),
    ("\"description\": \"Run a shell command.\"",
     "\"description\": \"运行一条 shell 命令。\""),
    ("\"description\": \"Read file contents.\"",
     "\"description\": \"读取文件内容。\""),
    ("\"description\": \"Write content to a file.\"",
     "\"description\": \"把内容写入文件。\""),
    ("\"description\": \"Replace exact text in a file once.\"",
     "\"description\": \"替换文件中的精确文本，只替换一次。\""),
    ("\"description\": \"Find files matching a glob pattern; ** matches recursively.\"",
     "\"description\": \"查找匹配 glob 模式的文件；** 递归匹配。\""),
]