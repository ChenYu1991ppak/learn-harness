"""s01 核心循环：关键逻辑注释（锚点整行精确匹配，注释插在锚点行之前）。"""

PAIRS = [
    ("SYSTEM = (f\"你是一个编码 agent，工作目录 {ROOT / 'sandbox' / 's01'}。\"\n",
     "# 系统提示只给模型环境的文字描述；真实的工作目录与执行能力由下面的 harness 提供\n"),
    ("TOOLS = [{\n",
     "# TOOLS 只是交给模型的 JSON「菜单」：声明名字与参数 schema，不含实现；\n"
     "# 模型据此填参数生成 tool_use，真正的执行在下面的 run_bash\n"),
    ("def run_bash(command: str) -> str:\n",
     "# 真执行：模型自己跑不了任何命令，循环把它的 tool_use「申请表」变成 subprocess 动作\n"),
    ("    return out[:50000] if out else \"(no output)\"\n",
     "    # 截断防单次输出撑爆上下文；无输出也要给反馈，模型才知道命令确实执行过\n"),
    ("    while True:\n",
     "    # 核心循环：轮数不固定，完全由「模型是否还想调工具」驱动\n"),
    ("        response = client.messages.create(\n",
     "        # 每轮都把完整 messages 发过去：API 无状态，模型的「记忆」就是这个列表\n"),
    ('        messages.append({"role": "assistant", "content": response.content})\n',
     "        # 先 append assistant 原始响应（含 tool_use），再 append 下面的 tool_result：\n"
     "        # 顺序不能反，tool_use/tool_result 必须按序配对，否则下一轮 API 报错\n"),
    ('        tool_calls = [b for b in response.content if b.type == "tool_use"]\n',
     "        # 一次响应可混有文本块与多个 tool_use 块，只挑出后者\n"),
    ("        if not tool_calls:\n",
     "        # 停止条件：没有 tool_use = 模型认为任务完成，循环结束；有就继续\n"),
    ('            output = run_bash(block.input["command"])\n',
     "            # block.input 是模型按 schema 填好的 JSON 参数，直接喂给本地函数执行\n"),
    ('            results.append({"type": "tool_result",\n',
     "            # tool_use_id 把结果关联回对应调用：多个调用并行时模型靠它对上「哪条命令出了哪个结果」\n"),
    ('        messages.append({"role": "user", "content": results})\n',
     "        # 工具结果以 user 角色回填（协议约定）；下一轮 create 模型就能看到执行结果，闭环成立\n"),
]