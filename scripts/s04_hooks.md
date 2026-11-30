# s04 · Hook：挂在循环上，不写进循环里 — 讲解提纲

`主线` · **7 分钟** · 对应 [s04_hooks.ipynb](../s04_hooks.ipynb)

> 用法：本稿是讲者提纲，不是逐字稿。【跑】= 现场执行该格；格子用角色锚点指认。
> 本章开头 `load_chapters(upto="s03")` 载入 s01–s03 的机制格（零 API）——循环、工具、权限闸门都是前章地基，本章把闸门从循环里拆出来挂到事件上。
> 本章演示**真调模型**：轮数与具体命令每次可能不同，抓结构特征，不背输出。

---

### 开场问题（1 分钟）

- **主问题**：s03 给循环装上了权限闸门。可每加一个新检查——记一条日志、执行后自动 git add——都要打开 `agent_loop` 改一行。你想扩展的是 agent 的行为，改的却是循环本身。**怎么让「加一个检查」不必改循环？**
- **追问**：循环应该认识每个具体的检查函数，还是只认识「事件」？
- **答案**：把检查注册到事件上，循环只在固定位置触发事件——它只认识事件名，不认识任何具体检查。加检查只动注册那几行。
- **机制一句话**：扩展逻辑注册到事件上，循环只负责在固定位置触发。加一个检查不必改循环。
- 【跑】机制动画格 `show_figure('s04')`：单步帧演示事件触发，右侧状态面板随帧变化；要逐步讲就暂停后单步。
- 对应格：s04 标题 markdown 格、动画格。

### 思路讲解（3.5 分钟）

**要点 1 · 注册表 + 唯一触发入口：循环只认识事件名**（1 分钟）

- 讲什么：`HOOKS` 就是一个字典——事件名 → 回调列表，本章有四个事件位：`UserPromptSubmit` / `PreToolUse` / `PostToolUse` / `Stop`。`register_hook(event, callback)` 把函数对象 append 进对应列表；`trigger_hooks(event, *args)` 是循环唯一的触发入口，按注册顺序逐个调用回调。返回值约定：**None = 放行，非 None = 拦截**——第一个返回非 None 的 hook 短路后续所有 hook，返回值直接成为工具输出。
- 为什么这样设计：循环只认识事件名、不认识具体 hook——这就是解耦点。增删扩展只动注册那几行，循环代码零改动；同一事件可挂多个 hook，注册顺序 = 执行顺序。
- 对应格：机制格（首行注释 `vendor/learn-claude-code/s04_hooks/code.py:135-258`）里的 `HOOKS` / `register_hook` / `trigger_hooks`。

**要点 2 · s03 的闸门整体搬进 PreToolUse hook：逻辑不变，身份变了**（1.5 分钟）

- 讲什么：`permission_hook` 就是 s03 的 `check_permission()` 逻辑原样搬家——deny list 命中直接拒绝、破坏性命令（正则识别命令边界上的 `rm`/`del` + 关键词表）和越出工作目录的路径都要人工 y/N。循环里唯一的改动：`if not check_permission(block)` 换成 `blocked = trigger_hooks("PreToolUse", block)`。拦截时 hook 返回的字符串**直接当作 tool_result 内容**回给模型，命令根本不会执行。另有观察型 `log_hook`：只打印一行灰色 `[HOOK]` 日志、返回 None 放行，注册在 permission_hook **之后**——被拦截的调用轮不到它（短路）。
- 为什么这样设计：
  - 闸门从「循环里硬编码」变成「注册进来的插件」——s03 的安全能力一点没丢，但循环不再认识它；
  - 拦截理由由 hook 自己写（"Permission denied by deny list" / "by user"），比 s03 统一的拒绝语更有信息量，模型能据此换路子；
  - 先闸门后日志的顺序不是巧合：注册顺序就是执行顺序，安全检查必须排在观察之前。
- 对应格：机制格里的 `permission_hook` / `log_hook` 与三行 `register_hook`；「代码↔图」markdown 格（Pre/PostToolUse↔`trigger_hooks` · 挂接↔`register_hook`+`HOOKS` · 日志↔`log_hook`）。

**要点 3 · PostToolUse 只能观察，Stop 可以挽留**（1 分钟）

- 讲什么：`large_output_hook` 挂在 PostToolUse，比 Pre 多拿一个 `output` 参数——执行后检查输出超过 100000 字符就打提醒（上下文成本预警）；循环在这里**忽略返回值**，所以 Post 只能观察、不能拦截。Stop 事件点插在「没有 tool_use、即将 return」之前：`force = trigger_hooks("Stop", messages)`，拿到非 None 文本就作为 **user 消息**塞回历史、`continue` 强制再跑一轮——给 hook 一个挽留的机会。
- 为什么这样设计：四个事件位覆盖循环的关键节点，但控制流权力不同——Pre 能拦执行、Stop 能拦退出、Post 只旁观。权力写在循环对返回值的处理方式里，不是写在 hook 里。
- 对应格：机制格里的 `large_output_hook`、`agent_loop` 的 Stop 分支与 `trigger_hooks("PostToolUse", block, output)` 行。

### 演示引导（2 分钟）【跑】

- **执行**：演示格——先把本章 README 复制进 `sandbox/s04`，再给三个事件各挂一个探针 lambda（把 `["pre", 工具名]` / `["post", 工具名]` / `["stop", 消息数]` 记进 `events` 列表），然后 `agent_loop` 跑任务「阅读 README.md，用一句话告诉我它讲的是什么。」**真调模型**。
- **看输出里的什么**：
  - 每次工具执行前出现灰色 `[HOOK]` 日志行——本次真跑里有 `[HOOK] bash(['ls -la …'])` 和 `[HOOK] read_file([…README.md])`，这是 log_hook 在 PreToolUse 事件点被触发的痕迹；
  - 最后一轮是纯文本总结、没有 tool_use，循环走到 Stop 事件点后退出；
  - 跑完后查看 `events` 列表：三个探针按 `pre → post → stop` 的顺序记下事件——触发点全在循环的固定位置，探针本身没碰循环一行代码。
- **一句话解读**（解读格原文）：三个 hook 按 `pre → post → stop` 顺序被触发，说明循环只在固定事件点调 `trigger_hooks`，扩展逻辑全在循环之外注册。
- 注意：真跑的轮数、命令与总结措辞会变，抓「每次执行前有 [HOOK] 日志 + 事件按 pre/post/stop 落位」这个结构。

### 收尾（0.5 分钟）

- **念格言格**：循环是稳定核心，扩展挂在外面——这是后面所有章节能叠加而不膨胀的前提。
- **衔接问题**：agent 现在能安全执行操作了。但它有没有停下来想过「我应该先做什么，再做什么」？给它一个复杂任务，它是一上来就动手，还是先列个计划？→ s05 TodoWrite，给 agent 一个计划工具。

---

## 时间充裕时展开

- `trigger_hooks` 用 `is not None` 而非真值判断：空字符串也算拦截——返回值约定要精确，`""` 和 `None` 语义完全不同。
- 破坏性命令识别的两层：`DESTRUCTIVE_COMMAND_WORD` 正则只认命令边界上的 `rm`/`del`（避免误伤含这两个字母的普通词），再叠加 `DESTRUCTIVE` 关键词表（`rm ` / `> /etc/` / `chmod 777`）；命中不直接拒，而是人工 y/N。
- `UserPromptSubmit` 在注册表里预留了事件位，但本章没挂 hook、循环里也没有它的触发点——事件表可以先留位，机制按需接线；本章真正接线的是 Pre/Post/Stop 三个。
- 演示探针为什么天然放行：lambda 体是 `events.append(...)`，append 返回 None——观察型 hook 的返回值纪律（必须 None）在这里顺便被满足；若 Stop 探针返回了文本，循环就会被强制续跑。