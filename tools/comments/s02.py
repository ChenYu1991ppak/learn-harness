"""s02 工具分发表：关键逻辑注释（锚点整行精确匹配，注释插在锚点行之前）。"""

PAIRS = [
    ('WORKDIR = (ROOT / "sandbox" / "s02").resolve()\n',
     "# 先 resolve 成绝对路径：后面 is_relative_to 的比较需要统一基准\n"),
    ("def safe_path(p: str) -> Path:\n",
     "# 路径逃逸守卫：模型给的路径是不可信输入（可能带 ../ 或绝对路径），文件工具统一过这道闸\n"),
    ("    path = (WORKDIR / p).resolve()\n",
     "    # 先 resolve 再判断：把 ../ 和符号链接折叠成真实路径后才比较；\n"
     "    # 注意 p 为绝对路径时 Path 拼接会直接丢掉 WORKDIR，所以下一行的检查不可省\n"),
    ("    if not path.is_relative_to(WORKDIR):\n",
     "    # 落在工作区外立即抛错；异常被工具捕获成 Error 文本回给模型\n"),
    ("def run_read(path: str, limit: int | None = None) -> str:\n",
     "# 每个工具自带 try/except：异常变成 \"Error: …\" 字符串回填，让模型自行纠错而不是崩掉循环\n"),
    ("        if limit and limit < len(lines):\n",
     "        # 读取截断并留「还有 N 行」提示：控制上下文成本，模型可自行决定续读\n"),
    ('        file_path.write_text(text.replace(old_text, new_text, 1), encoding="utf-8")\n',
     "        # replace(..., 1) 只改第一处命中：精确小改避免误伤；old_text 找不到时先报错、不落写\n"),
    ("        shown = matches[:200]\n",
     "        # glob 结果上限 200：防止过宽 pattern 刷屏撑爆上下文\n"),
    ("TOOLS = [\n",
     "# 工具菜单从 1 个扩到 5 个：仍只声明名字 + JSON Schema，与实现完全分离\n"),
    ("TOOL_HANDLERS = {\n",
     "# 分发表：工具名 → 函数对象。存的是引用（run_bash 沿用 s01 的函数，早绑定进 dict），\n"
     "# 循环按名查表，不再硬编码任何工具\n"),
    ('    "bash": run_bash, "read_file": run_read, "write_file": run_write,\n',
     "    # 加一个工具 = TOOLS 加一条声明 + 这里加一行，agent_loop 一行不用改\n"),
    ("        tool_calls = [\n",
     "        # 一次 assistant 响应可含多个 tool_use（并行申请），下面逐个执行、结果合并成同一批回填\n"),
    ("            handler = TOOL_HANDLERS.get(block.name)\n",
     "            # 用 .get 而非 []：未知工具名不会崩，走下面的错误文本\n"),
    ('            output = handler(**block.input) if handler else f"Unknown: {block.name}"\n',
     "            # ** 把模型填的 JSON 参数直接解包成函数实参：schema 参数名必须与函数签名一致；\n"
     "            # 未知工具也作为结果回填，模型可纠错重试\n"),
]