"""s14 MCP 提示词中文化：SYSTEM＋五个基础工具＋mock 服务器四工具＋CONNECT_TOOL。

保持英文：工具名、参数名、f-string 占位符 {WORKDIR}、glob 的 ** 标记、
MCP 前缀命名；"description": tool_def.get("description", "") 是代码，不动。
已有中文片段「始终用中文文本回复。」原样保留。
"""

PAIRS = [
    # SYSTEM：前三句英译中，第四句已是中文，保留
    ('    f"You are a coding agent at {WORKDIR}. "\n'
     '    "Use built-in and connected MCP tools to solve tasks. "\n'
     '    "Call connect_mcp before using a server. "\n',
     '    f"你是一个编码 agent，工作目录 {WORKDIR}。"\n'
     '    "使用内置工具和已连接的 MCP 工具解决任务。"\n'
     '    "使用服务器前，先调用 connect_mcp。"\n'),
    # 基础工具（BASE_TOOLS）
    ('"Run a shell command."',
     '"运行 shell 命令。"'),
    ('"Read file contents."',
     '"读取文件内容。"'),
    ('"Write content to a file."',
     '"把内容写入文件。"'),
    ('"Replace exact text once."',
     '"精确替换文本，只替换一次。"'),
    ('"Find files by glob pattern; ** matches recursively."',
     '"按 glob 模式查找文件；** 递归匹配。"'),
    # mock 服务器自报的工具描述
    ('"Search the documentation."',
     '"搜索文档。"'),
    ('"Get the documentation API version."',
     '"获取文档 API 版本。"'),
    ('"Trigger a deployment."',
     '"触发一次部署。"'),
    ('"Check deployment status."',
     '"查看部署状态。"'),
    # CONNECT_TOOL
    ('"Connect to an MCP server and discover its tools."',
     '"连接 MCP 服务器并发现其工具。"'),
]