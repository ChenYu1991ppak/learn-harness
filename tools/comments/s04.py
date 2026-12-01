"""s04 Hook 机制：关键逻辑注释（锚点整行精确匹配，注释插在锚点行之前）。"""

PAIRS = [
    ('HOOKS = {"UserPromptSubmit": [], "PreToolUse": [], "PostToolUse": [], "Stop": []}\n',
     "# 注册表：事件名 → 回调列表。循环只认识事件名，不认识具体 hook——这就是解耦点\n"),
    ("    HOOKS[event].append(callback)\n",
     "    # 注册的是函数对象；同一事件可挂多个 hook，按注册顺序执行\n"),
    ("def trigger_hooks(event: str, *args):\n",
     "# 唯一触发入口：循环只在固定事件点调它；*args 按事件传不同参数（Pre 传 block，Post 传 block+output）\n"),
    ("        result = callback(*args)\n",
     "        # 逐个调用 hook；返回值约定：None = 放行，非 None = 拦截\n"),
    ("        if result is not None:  # A hook result blocks this tool call.\n",
     "        # 短路：第一个返回非 None 的 hook 终止后续 hook，返回值直接成为工具输出；\n"
     "        # 用 is not None 而非真值判断：空字符串也算拦截\n"),
    ("def permission_hook(block):\n",
     "# s03 的三道闸门整体搬进 PreToolUse hook：逻辑不变，身份从「循环里硬编码」变成「注册进来的插件」\n"),
    ('                return "Permission denied by deny list"\n',
     "                # 返回字符串即拦截：该字符串会成为 tool_result 内容回给模型，命令根本不会执行\n"),
    ("def log_hook(block):\n",
     "# 观察型 hook：只打印、不拦截，所以必须返回 None；\n"
     "# 注册在 permission_hook 之后，被拦截的调用轮不到它（短路）\n"),
    ("def large_output_hook(block, output):\n",
     "# PostToolUse 比 PreToolUse 多拿一个 output 参数：执行后检查超大输出，提示上下文成本\n"),
    ('register_hook("PreToolUse", permission_hook)\n',
     "# 三个 hook 都在循环外注册：循环代码零改动，增删 hook 只动这几行\n"),
    ('register_hook("PreToolUse", log_hook)\n',
     "# 注册顺序 = 执行顺序：先闸门后日志\n"),
    ("        if not tool_calls:\n",
     "        # Stop 事件点：插在「即将结束」之前，给 hook 一个挽留的机会\n"),
    ('            force = trigger_hooks("Stop", messages)\n',
     "            # 模型想停，先问 Stop hook：拿到非 None 文本就作为 user 消息塞回历史，continue 强制再跑一轮\n"),
    ("            if blocked:\n",
     "            # blocked 是 hook 返回的字符串，直接当作工具输出（str(blocked)）：\n"
     "            # 拦截理由由 hook 自己写，比 s03 统一的 \"Permission denied.\" 更有信息量\n"),
    ('            trigger_hooks("PostToolUse", block, output)  # s04: post hook\n',
     "            # 执行后、结果回填前触发；返回值在这里被忽略——PostToolUse 只能观察，不能拦截\n"),
]