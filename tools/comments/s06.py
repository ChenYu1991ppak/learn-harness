"""s06 子 agent（execute_tool / run_subagent / SUB_TOOLS / task 工具）关键逻辑注释。

锚点针对 rewrite_s06_mech 之后的机制格源码（run_subagent 内多 3 行 show_message）；
整行精确匹配恰命中一次，注释缩进与锚点一致。代码逻辑逐字保留。
"""

PAIRS = [
    # 子 agent 的系统提示
    ('SUB_SYSTEM = (\n',
     '# 子 agent 有自己的系统提示：完成任务、返回简洁结论——它看不到父对话的历史\n'),

    # execute_tool：统一执行路径
    ('    blocked = trigger_hooks("PreToolUse", block)\n',
     '    # 闸门先行：hook 拦截时直接把拦截原因当工具结果返回，handler 根本不会执行\n'),
    ('    handler = handlers.get(block.name)\n',
     '    # 工具集由调用方传入：父传 TOOL_HANDLERS、子传 SUB_HANDLERS——同一条执行路径，不同的能力\n'),
    ('    except Exception as e:\n',
     '    # 异常转成 Error 字符串回填给模型：单个工具出错不会打断循环\n'),

    # 定义时快照：防套娃的关键
    ('SUB_TOOLS = [t for t in TOOLS if t["name"] != "todo_write"]\n',
     '# 定义时快照：此刻 task 还没追加进 TOOLS，子工具表天然没有 task；\n'
     '# 显式滤掉的是 todo_write——计划是父的状态，子 agent 不维护它\n'),
    ('SUB_HANDLERS = {k: v for k, v in TOOL_HANDLERS.items() if k != "todo_write"}\n',
     '# 同样是定义时副本：之后注册的 task handler 不会进这个字典，防套娃双保险\n'),

    # 只取最终结论
    ('def extract_text(content) -> str:\n',
     '# 只取最终响应里的 text 块作结论，tool_use 等过程块全部丢弃\n'),

    # run_subagent：隔离的是消息
    ('    messages = [{"role": "user", "content": prompt}]\n',
     '    # 全新 messages：隔离的是对话上下文，不是文件系统——父子共享 WORKDIR 与真实工具\n'),
    ('    show_message("user", prompt, channel="sub")\n',
     '    # channel="sub"：子的过程走独立展示通道，不混进父对话流\n'),
    ('    for _ in range(30):\n',
     '    # 30 轮硬上限：子循环必须能终止\n'),
    ('            return extract_text(response.content) or "(no summary)"\n',
     '            # 不再调工具 = 任务结束：抽取最终文本，作为普通工具结果交回父循环\n'),
    ('                    "content": execute_tool(b, SUB_HANDLERS)} for b in tool_calls]\n',
     '                    # 子循环也走 execute_tool：与父共用同一套 Pre/PostToolUse hooks\n'),
    ('    return "Subagent stopped after 30 turns without a final answer."\n',
     '    # 超时也返回字符串：对父而言只是一次普通的（失败的）工具结果\n'),

    # task 工具：父视角的一次普通调用
    ('        "properties": {"prompt": {"type": "string", "minLength": 1}},\n',
     '        # 入参只有一句 prompt：父把子任务整体委托出去，具体步骤由子自己决定\n'),
    ('TOOL_HANDLERS = {**TOOL_HANDLERS, "task": run_subagent}\n',
     '# 对父循环来说 task 只是普通工具：一次调用、一条字符串回填；\n'
     '# 子的几十轮消息与工具过程对父完全不可见\n'),
]