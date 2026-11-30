# s16 · 编排：一次调用跑完一整套 — 讲解提纲

`支线` · **8 分钟** · 对应 [s16_workflow_runtime.ipynb](../s16_workflow_runtime.ipynb)

> 用法：本稿是讲者提纲，不是逐字稿。【跑】= 现场执行该格；格子用角色锚点指认。
> 本章开头 `load_chapters(upto="s15")` 载入 s01–s15 的机制格（零 API）——主循环沿用 s15，本章只加「编排运行时 + journal」。
> 本章演示用上游自带的 `MockAgentRunner`：**零 API、确定性、毫秒级**，数字可以念准，适合现场反复跑。

---

### 开场问题（1 分钟）

- **主问题**：代码审查这类固定流程——多维度审计、逐条核实发现、按严重程度排序——步骤和先后关系在执行前就已经知道了。为什么还要让模型在聊天里一轮轮现凑？跑到一半断了，难道全部从头再来？
- **追问**：续跑的时候，哪些调用可以直接用缓存，哪些必须重跑？靠什么对上号？
- **答案**：步骤已知的流程写成脚本，一次 tool_use 跑完；journal 按语义 key 记录每次调用，续跑时未改的直接命中缓存——靠内容哈希对上号，不靠完成顺序。
- **机制一句话**：Workflow 工具启动可恢复的脚本运行时；journal 记录每次 agent 调用，续跑时未改的直接用缓存。
- 【跑】机制动画格 `show_figure('s16')`：单步帧，右侧状态面板随帧变化；要逐步讲就暂停后单步。
- 对应格：s16 标题 markdown 格、动画格。

### 思路讲解（4.5 分钟）

**要点 1 · 计划写在代码里，不是靠聊天一轮轮凑**（1.5 分钟）

- 讲什么：s15 的主循环一行不改，只在工具池里加一个 `Workflow` 工具。模型可见的 schema 只接受 `name` / `args` / `resume_from_run_id` 三个字段，`name` 的枚举值来自宿主注册表 `WORKFLOWS`——可信的元数据和脚本函数都注册在宿主代码里，模型只能按名字选工作流，**不能提交任意脚本**。`run_workflow` 适配器按名称查注册表；同步 handler `run_workflow_sync` 用 `run_async(lambda: ...)` 把 async 运行时桥接进 s15 的同步循环（lambda 把协程的创建推迟进事件循环）。
- 为什么这样设计：后续路径取决于上一步发现了什么时，模型逐轮决定很合适；步骤已知的固定流程写成代码更便宜、更稳定——一次 `tool_use` 跑完一整套，中间结果存在脚本变量里，不塞进对话历史。信任边界与 s05 的教训同源：可执行代码来自宿主，不来自模型输出。
- 对应格：机制格「-- Sample Workflow --」段末尾的 `WORKFLOWS` 注册表、`run_workflow` 适配器与 `WORKFLOW_TOOL` / `run_workflow_sync`（首行注释标了上游文件与行号，注明「循环沿用 s15」）。

**要点 2 · agent() 是唯一的编排原语，runner 是可替换的边界**（1.5 分钟）

- 讲什么：脚本拿到一个 `ExecutionState`，只暴露 `agent(prompt, schema, label)` 一个原语——派一个子 agent 干活。示例工作流 `review-changes`：四个维度（correctness / security / performance / style）逐个审计，每条发现再派一次**对抗性核实**，只留确认属实的，按 severity 排序——计划是代码，不是聊天轮次。`FINDINGS_SCHEMA` / `VERDICT_SCHEMA` 让下游代码拿到的是对象，不用从散文里抠字段。runner 边界：`RunnerOutput(value, tokens)`；演示用的 `MockAgentRunner` 输出由 `_stable_hash(prompt)` 推导，同样输入永远同样结果。
- 为什么这样设计：编排运行时本身与模型无关——把「派 agent」抽成 runner 边界，演示与单测零 API、可复现；`RUNNER_FACTORY` 存的是**类本身而非实例**，换真实 runner 只需改这一个名字。同步 runner 经 `asyncio.to_thread` 丢进线程池，不阻塞事件循环，为并发 await 多个 agent 留出空间。
- 对应格：机制格「-- Workflow State --」段（`ExecutionState.agent`）、「-- Agent Runner --」段（`MockAgentRunner` / `RUNNER_FACTORY`）、「-- Sample Workflow --」段（`sample_workflow` 与两个 schema）。

**要点 3 · journal 语义 key：断了能续，未改的直接用缓存**（1.5 分钟）

- 讲什么：append-only 的 `<runId>.journal.jsonl`，每次 agent() 调用记一条 `{key, value}`，**每条写完立即 flush**。key 是语义 key：`kind|label|prompt|schema(sort_keys)` 的稳定哈希——不是「第几个完成」的计数器，与并发顺序无关。续跑时逐行回放 jsonl 建起 key→value 内存缓存，命中即返回——不调 runner、不累计 usage；journal 用追加模式续写，与全新运行的 `w` 截断形成对照。快照 `<runId>.json` 持久化 args + status + usage，resume 前**双重校验**：workflowName 与 args 都必须与原运行一致。
- 为什么这样设计：
  - `_stable_hash` 用 sha256 而非 Python 内置 `hash()`——后者按进程加盐，换个进程续跑就算不出同一个 key；
  - 每条 flush：进程中断时已完成的步骤已在磁盘上——续跑能依赖的正是这一点；
  - 执行成功才记录：失败的调用不留痕，续跑时会重新执行；
  - args 必须一致：key 由 prompt 推导，换了输入会让缓存全部失效而**静默重跑**——宁可显式报错。
- 对应格：机制格「-- Journal --」段（`WorkflowJournal.key` / `cached` / `record`）、「-- Workflow Tool --」段（`WorkflowTool.call` 的 resume 分支与快照落盘）；「代码↔图」markdown 格（agent()↔`ExecutionState.agent` · journal key↔`WorkflowJournal.key` · 缓存↔`cached`+`record`）。

### 演示引导（2 分钟）【跑】

- **执行**：演示格——先 `run_workflow("review-changes", args={"changes": DEMO_CHANGES})` 首次运行（`DEMO_CHANGES` 是一段含 SQL 字符串拼接的 `load_user` 代码），拿到 `runId` 后再 `resume_from_run_id=run_id` 续跑一次。`STORE` 重绑到 `sandbox/s16/.runtime` 并先清空，不污染仓库根，现场可反复跑。全程 `MockAgentRunner`，**不调模型**。
- **看输出里的三个数字**（零 API、确定性，可以念准）：
  - `first_agents: 10`——4 次维度审计 + 6 次逐条核实，共 10 次 agent 调用；
  - `resume_agents: 0`——续跑时每个语义 key 都命中缓存，一次都没真执行；
  - `confirmed: 2`——续跑拿到与首次完全相同的确认结果。
- **一句话解读**（解读格原文）：续跑时每个 agent() 的语义 key 都命中 journal 缓存，执行数为 0，却拿到与首次相同的确认结果。
- 注意：数字由 `_stable_hash` 从固定输入推导，这份 `DEMO_CHANGES` 下每次跑都是 10 / 0 / 2；换输入首跑数字会变，但「全缓存续跑 agents=0」的结构不变。

### 收尾（0.5 分钟）

- **念格言格**：模型决定单步，脚本决定编排；journal 让整套编排断了能续。
- **衔接问题**：脚本把「怎么做」固定下来了，跑完就返回结果——可「目标到底达没达成」由谁判断？→ s17 目标循环：用一个更小、独立的循环检查既定目标是否已经达成，并据此决定是否还需要下一轮。

---

## 时间充裕时展开

- `MISS` 哨兵：缓存值可能合法地就是 `None`，用唯一对象做未命中哨兵、`is not MISS` 判断，才能区分「没缓存」和「缓存了 None」。
- 失败的运行也能续：`except` 把状态置 failed，`finally` 无论成败都关闭 journal 并落快照——断点续跑不挑「成功的运行」。
- 晚绑定的 `STORE`：`WorkflowJournal` 构造时才按名字查全局 `STORE`，所以演示格重绑 `globals()['STORE']` 能生效；也可用 `store` 参数注入临时目录做单测。
- 落盘现场：`sandbox/s16/.runtime/` 里能看到 `<runId>.journal.jsonl`（一行一条 key/value）、`<runId>.json`（args + status + usage 快照）和 `last_run.txt`（最近一次 runId）——「断了能续」不是口号，是文件。