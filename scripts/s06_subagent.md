# s06 · 子 agent：给子任务一段独立上下文 — 讲解提纲

`主线` · **8 分钟** · 对应 [s06_subagent.ipynb](../s06_subagent.ipynb)

> 用法：本稿是讲者提纲，不是逐字稿。【跑】= 现场执行该格；格子用角色锚点指认。
> 本章开头 `load_chapters(upto="s05")` 载入 s01–s05 的机制格（零 API）——循环、工具、Hook、工具表都是前章地基，本章只加「委派」。
> 本章演示**真调模型**：轮数与措辞每次可能不同，抓结构特征，不背输出。

---

### 开场问题（1 分钟）

- **主问题**：agent 修一个 bug，为追调用链读了一堆文件——调用链弄清之后，多数中间细节不再需要，却仍一条条躺在父循环的 messages 里占上下文。有没有办法让「探索的过程」根本不进父上下文？
- **追问**：子任务干了几十轮，父到底该看见多少？
- **答案**：有——task 工具开一段全新 messages 的嵌套循环，子的几十轮过程留在子上下文里，父只看见一条最终文本。
- **机制一句话**：task 工具启动一个全新 messages[] 的嵌套循环，只把最终文本交回父上下文。
- 【跑】机制动画格 `show_figure('s06')`：单步帧，右侧状态面板随帧变化；要逐步讲就暂停后单步。
- 对应格：s06 标题 markdown 格、动画格。

### 思路讲解（4 分钟）

**要点 1 · task 只是一个普通工具**（1 分钟）

- 讲什么：`TASK_TOOL` 的入参 schema 只有一句 `prompt`——父把子任务整体委托出去，具体步骤由子自己决定。`TOOLS = [*TOOLS, TASK_TOOL]`：s05 的工具表上只多这一条；`TOOL_HANDLERS` 里 `"task"` 指向 `run_subagent`。对父循环来说 task 与 bash 没有区别：一次 tool_use 调用、一条字符串 tool_result 回填。
- 为什么这样设计：委派完全复用 s01 定下的工具协议——父循环不需要为「子任务」增加任何新的控制逻辑，子的几十轮消息与工具过程对父完全不可见。
- 对应格：机制格（首行注释 `vendor/.../s06_subagent/code.py:245-361`）里的 `TASK_TOOL` 与 TOOLS/TOOL_HANDLERS 追加；「代码↔图」markdown 格（task↔TASK_TOOL+run_subagent）。

**要点 2 · run_subagent：一段全新 messages 的嵌套循环**（1.5 分钟）

- 讲什么：`messages = [{"role": "user", "content": prompt}]`——全新列表，父的历史一条不复制。子有自己的 `SUB_SYSTEM`（「完成给定任务，然后返回简洁的最终结论」）。循环结构与 s01 相同：调模型 → append assistant → 没有 tool_use 就用 `extract_text` 抽最终文本返回；有就执行、以 tool_result 回填进**子自己的** messages。外面套 `for _ in range(30)` 的硬上限；`show_message(..., channel="sub")` 让子的过程走独立展示通道，不混进父对话流。
- 为什么这样设计：
  - 探索的价值在结论不在过程——读文件的几十个来回留在子的 messages 里，父上下文只增加一条结果；
  - 30 轮上限保证子循环必须能终止；超时也返回字符串，对父而言只是一次普通的（失败的）工具结果，不会把父循环挂死。
- 对应格：机制格 `run_subagent` / `SUB_SYSTEM` / `extract_text`。

**要点 3 · 边界：隔离的是消息，共享的是世界**（1.5 分钟）

- 讲什么：父子共享 `WORKDIR`（sandbox/s06）与真实工具——子写的文件父立刻能读，隔离的是对话上下文，不是文件系统。`SUB_TOOLS` / `SUB_HANDLERS` 是**定义时快照**：此刻 task 还没追加进 TOOLS，子工具表天然没有 task（只允许一层委派）；显式滤掉的是 `todo_write`——计划是父的状态，子 agent 不维护它。`execute_tool` 把 s04 内联的 PreToolUse → 执行 → PostToolUse 抽成函数：父传 `TOOL_HANDLERS`、子传 `SUB_HANDLERS`——同一条执行路径，不同的能力。父循环沿用 s04/s05 结构，唯一改动是工具执行改走一次 `execute_tool(block, TOOL_HANDLERS)`。
- 为什么这样设计：
  - 隔离是为省上下文，不是造安全沙箱——权限闸门仍是同一套 hooks，子循环的工具调用与父受同样的检查；
  - 共用执行路径意味着权限策略天然覆盖子循环，不用为委派另写一套。
- 对应格：机制格 `WORKDIR` / `SUB_TOOLS` / `SUB_HANDLERS` / `execute_tool` / `agent_loop`；格言 markdown 格。

### 演示引导（2.5 分钟）【跑】

- **执行**：演示格——先清空沙箱、只写三个文件（`requirements.txt` 内容是 `pytest>=8.0`、`app.py` 定义 `add(a, b)`、`test_app.py` 用 pytest 测它），再发任务「用一个子任务查清这个项目用的是哪套测试框架，不要自己直接读文件。」
- **看输出里的什么**（真调模型，措辞每次不同，抓结构）：
  - 父通道只出现**一次** `[HOOK] task(...)`；随后一串 `[HOOK] bash(...)` 全在子通道——本次真跑里子在列目录、find、cat requirements.txt、试跑 pytest；
  - 父收到的回填只有一条字符串结论（pytest 这套框架），子的多轮探索过程对父不可见。
- **一句话解读**（解读格原文）：子 agent 读文件、跑测试的动作都留在它自己的上下文里，父循环只收到一次 task 调用、一轮回填和最终结论。
- 注意：真跑的轮数与具体命令会变，抓「父通道一次 task + 子通道一串 bash + 一条字符串收尾」这个结构。

### 收尾（0.5 分钟）

- **念格言格**：隔离的是消息，不是文件系统：子 agent 写的文件，父 agent 立刻能读。
- **衔接问题**：agent 现在能拆任务了，但每个任务需要的知识不一样——改前端要知道 React 规范，写 SQL 要知道表结构。全塞进 system prompt，上下文直接爆了。知识能不能用到时才加载？→ s07 技能加载。

---

## 时间充裕时展开

- `extract_text` 只取最终响应里的 text 块，tool_use 等过程块全部丢弃；没有文本时兜底 `"(no summary)"`——交回父的字符串永远非空。
- 30 轮上限的兜底串 `"Subagent stopped after 30 turns without a final answer."`：失败也走普通 tool_result 通道，父循环自己决定下一步，不需要异常处理分支。
- 防套娃双保险：`SUB_TOOLS` 是定义时快照（task 尚未追加），`SUB_HANDLERS` 也是定义时副本——之后注册的 task handler 不会进这个字典，两条路都堵死无限委派。
- 演示格的沙箱清理：清掉历次消融/微例遗留（只保留 `.env`），保证子 agent 的探索报告只看见本故事的三个文件，输出不随运行顺序漂移。