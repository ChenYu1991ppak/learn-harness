"""s05 计划（TodoManager + todo_write + reminder 计数）关键逻辑注释。

锚点为机制格源码完整一行（含末尾 \\n），整行精确匹配恰命中一次；
注释插在锚点前，缩进与锚点一致。代码逻辑逐字保留。
"""

PAIRS = [
    # SYSTEM：把「先计划后干活」写成硬要求
    ('    "开始任何多步骤任务之前，先用 todo_write 规划你的步骤。"\n',
     '    # 系统提示把「先计划后干活」写成硬要求：计划是模型维护给自己的工作状态，不是给人看的展示\n'),

    # 状态载体：Python 对象而非消息
    ('class TodoManager:\n',
     '# 计划状态放在 Python 对象里，不在 messages 里：模型经工具写入，循环直接读取\n'),

    # 参数容错
    ('        todos = json.loads(todos) if isinstance(todos, str) else todos\n',
     '        # 容错两种入参：模型可能传数组，也可能传 JSON 字符串\n'),

    # 全量替换语义
    ('        self.items = [{"content": str(t.get("content", "")).strip(),\n',
     '        # 全量替换而非增量补丁：每次提交完整新清单，状态永远等于模型最后一次提交\n'),

    # 单焦点约束
    ('        if sum(t["status"] == "in_progress" for t in self.items) > 1:\n',
     '        # 同时最多一项 in_progress：强制串行聚焦，防止模型把一切都标成「在做」\n'),

    # 更新即回读
    ('        return self.render()\n',
     '        # 渲染后的清单直接作为工具结果返回：模型每次更新计划都会立刻重读一遍自己的计划\n'),

    # 单例
    ('TODO = TodoManager()\n',
     '# 模块级单例：工具 handler 与循环共享同一份计划状态\n'),

    # 校验失败走结果而非异常
    ('    except ValueError as e:\n',
     '    # 校验失败不抛异常：Error 字符串回填给模型，让它自行修正后重交\n'),

    # 工具表扩展方式
    ('TOOLS = TOOLS + [{\n',
     '# 在 s02/s04 沿用的工具表上扩展：+ 拼出新列表，原表对象不动\n'),
    ('TOOL_HANDLERS = TOOL_HANDLERS | {"todo_write": run_todo_write}\n',
     '# 字典合并注册新 handler；分发逻辑零改动（仍是 .get(name) 查表）\n'),

    # reminder 计数器
    ('    rounds_since_todo = 0\n',
     '    # 提醒计数器：连续多少轮没动过清单\n'),
    ('        rounds_since_todo = 0 if used_todo else rounds_since_todo + 1\n',
     '        # 本轮用过 todo_write → 清零；没用 → 累加\n'),
    ('        if rounds_since_todo >= 3:\n',
     '        # 连续 3 轮不更新计划 → 注入提醒（软约束：只提醒，不拦截任何工具执行）\n'),
    ('            results.append({"type": "text",\n',
     '            # 提醒作为 text 块搭本轮工具结果的 user 消息顺路注入，不额外花一次 API 往返\n'),
    ('            rounds_since_todo = 0\n',
     '            # 提醒后清零，避免之后每轮都催\n'),
]