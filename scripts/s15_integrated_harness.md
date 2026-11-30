# s15 · 集成：多种机制，一个循环 — 讲解提纲

`主线` · **8 分钟** · 对应 [s15_integrated_harness.ipynb](../s15_integrated_harness.ipynb)

> 用法：本稿是讲者提纲，不是逐字稿。【跑】= 现场执行该格；格子用角色锚点指认。
> 本章开头 `load_chapters(upto="s14")` 载入 s01–s14 的机制格（零 API）——循环、工具表、hooks、压缩、记忆、后台、cron、MCP 都是前章地基，本章只加「集成挂载点」。
> 本章演示**真调模型**：轮数、命令与措辞每次不同，抓结构特征，不背输出。

---

### 开场问题（1 分钟）

- **主问题**：前面十四章，每章一个机制、各自一段小循环，都单独跑通了。现在要把它们合成一个能长期干活的 agent——**是不是得写一个更大的新循环？**
- **追问**：这些机制各自在循环的哪一步进入？顺序能不能随便换？
- **答案**：不用——循环还是 s01 那个 while True，十四章机制全挂在固定事件点上；顺序不能随便换，配对约束与成本排序决定了挂载位置。
- **机制一句话**：工具、权限、记忆、技能、任务、团队、压缩、后台、cron、MCP 全挂在同一个 while True 上。
- 【跑】机制动画格 `show_figure('s15')`：单步帧，右侧状态面板随帧变化；要逐步讲就暂停后单步。
- 对应格：s15 标题 markdown 格、动画格。

### 思路讲解（4 分钟）

**要点 1 · 集成不是重写，是增量接线**（1 分钟）

- 讲什么：机制格首行注释标明这是上游 `s15_integrated_harness/code.py:3092-3279` 的**增量**——「集成循环的挂载点；子系统沿用 s04-s14，不重复实现」。本章真正新写的只有工具池与 handler 表的合并：用 `+` 把 `todo_write` / `TASK_TOOL` / `load_skill` / `schedule_cron` 并进 s14 的 `BUILTIN_TOOLS`，用 `|` 合并 `BUILTIN_HANDLERS`——**拼接/合并产生新对象再重绑定**，不是原地 append，旧列表对象不被修改。`assemble_tool_pool()`（s14）每轮从这两个模块级名字拷贝干净基线，所以重绑定后下一轮自动带上新工具。
- 为什么这样设计：
  - 十四章的机制已各自验证过，集成层只做接线，不做第二份实现——出错时能立刻定位是哪一章的机制；
  - `TOOL_HANDLERS = BUILTIN_HANDLERS` 是**别名引用**（两个名字同一个 dict，任何一方原地更新对方都看得见），而 `TOOLS = assemble_tool_pool()[0]` 只是**导入时快照**，循环里每轮重新组池——「静态快照」与「活引用」分工明确；
  - handler 表里 `load_skill` 存的是**绑定方法** `SKILL_LOADER.load`：早绑定这个对象、晚绑定它内部的属性——演示格随后改 `SKILL_LOADER.skills_dir` 再 `scan()`，技能系统接入后仍是「活」的。
- 对应格：`load_chapters(upto="s14")` 格、机制格「集成层新增」注释段（`BUILTIN_TOOLS` / `BUILTIN_HANDLERS` / `TOOL_HANDLERS` / `TOOLS`）。

**要点 2 · 每轮都取「当前值」：system 现拼、记忆现读、压缩现跑、池现组**（1.5 分钟）

- 讲什么：四个函数把前章机制接到 LLM 调用之前，其中两个是**同名后定义覆盖**（集成 notebook 按名字查函数，循环调到的是这一版）：
  - `assemble_system_prompt`：`build_system_prompt()`（s07 工作目录 + 技能目录）→ 记忆目录 → 召回的记忆，三段用空行拼接，**全部经 system 进入模型**；技能只放目录，正文靠 `load_skill` 按需取。
  - `update_context`：与 s09 同名覆盖。每轮从磁盘重读 `MEMORY_INDEX` + 按当前 messages 召回——记忆是**逐轮刷新**，不是会话开始时的一次性快照。
  - `prepare_context`：与 s08 同名覆盖，直接转 `COMPACTOR.prepare`；循环里写 `messages[:] = prepare_context(...)`，**原地换内容**，外部持有同一列表引用看到的就是压缩后的历史。
  - `call_llm`：统一 API 出口——system 现拼、tools 用本轮 `assemble_tool_pool()` 现组的池（s14：每轮并入已连接的 MCP 工具）。
- 为什么这样设计：能力与上下文一直在变（MCP 新连接、记忆新落盘、历史增长），任何一次性快照都会过期。把「取当前值」放进循环内每轮做，模型这一轮看到的世界才是真的；而 `remember_after_turn`（`extract_memories`）反过来放在**回合结束**——先干活，再沉淀。
- 对应格：机制格「Prompt assembly: skills + memory all enter the model here」段、「Context: refresh recalled memory every turn」段、「Every LLM turn goes through the same context budget pipeline (s08)」段与 `call_llm`；「代码↔图」markdown 格（LLM 前处理↔`prepare_context`+`update_context` · 记忆提取↔`remember_after_turn`）。

**要点 3 · 一个 while True 上的挂载点顺序**（1.5 分钟）

- 讲什么：按「Agent loop v15」段从上往下数，循环本体仍是 s01 那四步，新增的全是**固定位置的事件点**：
  - **轮首注入**（都以 user 消息进 messages）：`consume_cron_queue()`（s12，到点 prompt 加 `[定时任务]` 前缀）→ `collect_background_results()`（s11，后台完成通知）→ `rounds_since_todo >= 3` 时注入 `<reminder>请更新你的计划。</reminder>`（s05，**不动 system**，不破坏已有 prompt 结构）。
  - **LLM 前处理**：压缩 → 记忆 → 组池 → `call_llm`；调用包在 try 里：命中 `context_length_exceeded` / `prompt too long` 就**再压一次 continue 重试**，其他异常写成 assistant 文本回填并 return，不让循环崩溃。
  - **没有 tool_use**：先 `trigger_hooks("Stop")`（s04，返回 force 就把循环拉回来 continue），没有 force 才 `remember_after_turn` 并 return——停止权仍在模型，hook 可以否决一次。
  - **有 tool_use**：逐块过 `PreToolUse` 闸门（s03/s04），**被拦下也回填按 id 配对的 tool_result**；`should_run_background` 命中就立即回填占位结果（s11）；否则查 handlers 执行 + `PostToolUse`；只有 `todo_write` 把计数器归零，其余工具 +1。最后 `results` 与同轮收来的后台通知**一起**作为一条 user 消息回填。
- 为什么这样设计：机制挂在事件点上而不是写进循环体，所以十四章能叠加而不膨胀；配对是协议硬约束——闸门拒绝、后台占位、错误回填三条路径都必须闭合每个 `tool_use`，缺一个下一轮 API 直接报错。
- 注意：本格的事件源只有 cron 队列、后台通知、计划提醒、hooks 与工具结果。上游完整版的队友收件箱唤醒、worktree 绑定、plan approval 等挂载点**不在这一格**，别顺着 README 讲。
- 对应格：机制格「Agent loop v15: every earlier subsystem hangs off this one while True」段。

### 演示引导（2.5 分钟）【跑】

- **执行**：演示格——先把沙箱重绑到 `sandbox/s15`（`SKILLS_DIR` / `MEMORY_DIR` / `MEMORY_INDEX` / `TRANSCRIPT_DIR` / `TOOL_RESULTS_DIR` / `DURABLE_PATH`），`SKILL_LOADER.skills_dir` 改指后 `scan()`，`COMPACTOR` 的落盘目录与 client 就位，删掉旧 `note.txt`；再 `context = update_context({}, [])`，一条 query 同时含干活与记忆两件事：「创建 note.txt，内容包含单词 integrated，然后把它读回来。另外请记住：这个项目部署到 staging.example.com。」在 `chdir(sandbox/s15)` + `record(...)` 下跑 `agent_loop`。**真调模型**。
- **看输出里的什么**（抓结构，不背措辞）：
  - 每个放行的工具调用前都有一行 `[HOOK] 工具名(参数…)`——s04 的 PreToolUse 日志 hook 在跑（它注册在权限 hook 之后，被拦下的调用轮不到它）；
  - 模型先 bash 探路（`pwd && ls -la`），再 `ls -la .memory && cat .memory/*.md`——记忆目录与 `deploy-target` 记录被读进上下文；本次真跑发现该记录已存在，就没有重复写一条；
  - `<reminder>请更新你的计划。</reminder>` 以 **user 消息**出现（本次真跑出现两次）——非 todo 工具调用累计到 3 次的 nudge；紧接着 `todo_write` 打印 `## Current Tasks`，从 `(0/3 completed)` 走到 `(3/3 completed)`；
  - `write_file` → `Wrote 33 bytes to .../note.txt`，然后 `read_file` + bash `grep` **同一轮两个 tool_use**，回来两条按 id 配对的 tool_result（`1:This system is fully integrated.` / `33 note.txt`）；
  - **最后一轮是纯文本总结、没有 tool_use**——循环在这里停，`remember_after_turn` 在回合结束提取记忆。
- **一句话解读**（解读格原文）：所有子系统挂在同一个循环上，一次运行就能完成工具调用并在回合结束后落盘记忆。
- 注意：字节数、任务条数、提醒出现几次都取决于模型这次怎么干，每次会变；现场要抓的是「HOOK 日志 + 提醒注入 + 计划表从未完成到全 `[x]` + 纯文本收尾」这四个结构特征。
- 对应格：演示格及其后的解读 markdown 格。

### 收尾（0.5 分钟）

- **念格言格**：前面十四章的机制，全都挂在这同一个循环上。
- **衔接问题**：现在每一步调什么工具、按什么顺序，都由模型临场决定。可有些流程本来就是固定的——先取数据、再分析、再写报告。**能不能把编排写进代码，只让模型决定单步，而且中断了还能续跑？** → s16 编排（Workflow 工具 + journal）。

---

## 时间充裕时展开

- `global rounds_since_todo`：循环要写模块级计数器必须先声明 global，否则被当成局部变量；计数只在同步工具分支更新（`todo_write` 归零、其余 +1），后台占位分支不动它。
- 错误恢复为什么是两条路：压缩是启发式的，压完仍可能超限——所以溢出错误走「再压一次 + continue」重试；其他异常与上下文无关，重压没用，写成 assistant 文本回填让模型/用户看得到失败，然后结束本轮。
- 为什么必须有完整的 `vendor/` 目录布局：标题格注明上游 s15 在 import 时会加载 `../s09_memory/code.py`；而本章机制格是增量挂载点，子系统定义靠 `load_chapters(upto="s14")` 载入——两者缺一不可。
- 落盘现场：`sandbox/s15/.memory/MEMORY.md` 与 `deploy-target.md`（记忆）、`.task_outputs/tool-results/`（压缩转存的全文）、`skills/` 下四个技能目录（只放目录，正文按需加载）、`note.txt`（本轮产物）——「集成」不是口号，是这些文件。