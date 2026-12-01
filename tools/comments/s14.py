"""s14 机制格关键逻辑注释：PAIRS = [(锚点整行, 注释), …]，由框架注入。

重点：MCP 连接后才由服务器自报工具（发现）；名字规范化 + mcp__ 前缀命名空间；
授权只来自宿主策略（默认 confirm）；工具池每轮重组（connect 即扩充）；
BASE_HANDLERS 按当前全局名重建，拿到 s11 的 run_bash（与早绑定的旧表不同）。
"""

PAIRS = [
    # -- 内置工具池重建 --
    ('BASE_HANDLERS = {"bash": run_bash, "read_file": run_read, "write_file": run_write,\n',
     "# 按当前全局名重建映射：run_bash 已是 s11 的安全加固版——旧 TOOL_HANDLERS\n"
     "# 早绑定的是旧函数对象，这里重新取名才拿到新实现。\n"
     "# 池子保留基础工具＋web 工具：s08 的 compact 与 s10-s13 的任务图工具全部退出\n"),

    # -- MCP 客户端：连接后才发现工具 --
    ("        self.tools: list[dict] = []\n",
     "        # 构造时工具表为空：工具不是宿主预置的，连接后由服务器自报（discover 发现）\n"),
    ("        self.tools = mcp_list_tools(self.url)\n",
     "        # 真 tools/list：连接后由服务器自报工具（发现），宿主不预置工具表\n"),
    ("        return str(mcp_call_tool(self.url, tool_name, args))\n",
     "        # 真 tools/call：结果统一转 str 回填模型；错误收口成文本而不抛异常，循环不中断\n"),
    ("mcp_clients: dict[str, MCPClient] = {}\n",
     "# 已连接服务器登记表：connect_mcp 写入、assemble_tool_pool 每轮读取——动态扩充的唯一通道\n"),
    ('_DISALLOWED_CHARS = re.compile(r"[^a-zA-Z0-9_-]")\n',
     "# 模型工具名只允许字母/数字/_/-：白名单之外的字符一律替换成 _（normalize 用它）\n"),

    # -- connect_mcp：连接即发现 --
    ("def connect_mcp(name: str) -> str:\n",
     "# 连接即发现：MCPClient(url) 建连、discover() 真 tools/list 后才知道有哪些工具；\n"
     "# 发现的工具名写进返回文本回填模型，模型下一轮才「看得见」它们\n"),
    ("CONNECT_TOOL = {\n",
     "# 把「连接服务器」本身做成工具暴露给模型：由模型决定何时扩充工具池（enum 限定可连的服务器）\n"),

    # -- assemble_tool_pool：每轮组装 --
    ("    tools = list(BUILTIN_TOOLS)\n",
     "    # 拷贝内置表作起点：每轮都从干净基线重建，不残留上一轮并入的 MCP 工具\n"),
    ('            prefixed = f"mcp__{safe_server}__{normalize_mcp_name(raw_name)}"\n',
     "            # mcp__服务器__工具 三段前缀：命名空间隔离不同服务器的同名工具，\n"
     "            # 循环里也凭 mcp__ 前缀识别外部工具、走授权闸门\n"),
    ("            if len(prefixed) > 64:\n",
     "            # API 对工具名有 64 字符上限：超长直接报错，不静默截断\n"),
    ("            if prefixed in origins:\n",
     "            # 规范化可能把不同原名撞成同名（如 a.b 与 a-b 都成 a_b）：冲突即报错，不静默覆盖\n"),
    ("            handlers[prefixed] = make_mcp_handler(server, raw_name)\n",
     "            # 前缀名只给模型看；分发仍用服务器原始工具名，闭包固定 server+tool\n"),
    ('            policies[prefixed] = MCP_HOST_POLICY.get((server_name, raw_name), "confirm")\n',
     '            # 按原始 (服务器, 工具) 查宿主策略；没配置的一律默认 confirm——授权从不来自服务器\n'),
    ("    mcp_tool_policies = policies\n",
     "    # 重绑全局名（上面 global 声明）：循环里的授权闸门按名读取，拿到的就是本轮新表\n"),

    # -- 循环：动态工具池 + 授权闸门 --
    ("        tools, handlers = assemble_tool_pool()          # s14: dynamic merge\n",
     "        # 每轮调模型前重建工具池：上一轮 connect_mcp 连上的服务器，本轮就出现在\n"
     "        # 随请求发送的 tools 列表里——工具集是运行时状态，不是启动时定死的\n"),
    ('                if input("   Allow? [y/N] ").strip().lower() not in ("y", "yes"):\n',
     '                # 默认拒绝：非明确 y/yes 都算拒绝，拒绝文本作为工具结果回填模型\n'),
]