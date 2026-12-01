"""s11 后台任务机制格：关键逻辑注释（PAIRS 由框架按整行锚点注入）。"""

PAIRS = [
    ("def _run_bash_process(command: str) -> tuple[str, int | None]:\n",
     "# 执行体与格式化分离：返回 (output, exit_code)，同步与后台两条路径共用同一执行体\n"),

    ("        stdout, stderr = process.communicate(timeout=120)\n",
     "        # 阻塞收齐 stdout+stderr（120s 上限）；在后台线程里阻塞多久都不影响主循环\n"),

    ("def run_bash(command: str, run_in_background: bool = False) -> str:\n",
     "# 早绑定陷阱：这里重定义了全局名 run_bash，但 TOOL_HANDLERS[\"bash\"] 仍持有 s01 的旧函数对象\n"
     "# （s02 建表时绑定的是函数对象而非名字）——同步 bash 依旧走旧实现，直到 s14 按全局名重建分发表。\n"
     "# run_in_background 参数只为对齐工具 schema；真正的后台路由在 execute_tool 的拦截分支。\n"),

    ("class BackgroundManager:\n",
     "# 三份共享状态：tasks（元信息与状态）、results（输出文本）、_ready（已完成待收集的 id 队列）\n"),

    ("        self._lock = threading.Lock()\n",
     "        # 主线程（start/collect）与后台线程（_run）并发读写，所有共享状态访问都持同一把锁\n"),

    ("        if block.name != \"bash\":\n",
     "        # 白名单闸门：只有 bash 允许后台，其他工具即使带 run_in_background 也直接拒绝\n"),

    ("        threading.Thread(target=self._run, args=(task_id, command), daemon=True).start()\n",
     "        # 启动即返回 task_id，不等命令跑完；daemon=True 让进程退出时不被未完成任务卡住\n"),

    ("    def _run(self, task_id: str, command: str):\n",
     "    # 线程体：异常也兜成 failed 结果写回，任务不会无声消失；\n"
     "    # _ready 追加放在持锁写回的最后，保证 collect 看到的一定是完整结果\n"),

    ("    def collect(self) -> list[str]:\n",
     "    # 一次性消费：pop 走 tasks/results 并清空 _ready，同一任务不会通知两次\n"),

    ("                f\"  <summary>{result[:500]}</summary>\\n\"\n",
     "                # 通知只带 500 字符摘要，控制每轮注入上下文的成本\n"),

    ("BACKGROUND = BackgroundManager()\n",
     "# 模块级单例：execute_tool 往里放任务，agent_loop 从里收通知，跨轮共享同一份状态\n"),

    ("def should_run_background(tool_name: str, tool_input: dict) -> bool:\n",
     "# 后台资格判定：bash 且 run_in_background 显式为 True；缺省或 False 都走同步分支\n"),

    ("def inject_background_results(messages: list) -> int:\n",
     "# 完成通知包装成一条 user 消息追加进历史：模型下一轮自然看见，不需要专门的查询工具\n"),

    ("    if should_run_background(block.name, block.input):\n",
     "    # 关键顺序：后台拦截在查 handler 之前——即使分发表里仍是旧 run_bash，\n"
     "    # 带 run_in_background=True 的调用也不会落到旧函数上\n"),

    ("        inject_background_results(messages)\n",
     "        # 每轮调模型前先注入：保证本轮 API 请求就带上已完成的后台结果\n"),
]