# s10 · 任务图：排好序，持久化 — 讲解提纲

`支线` · **7 分钟** · 对应 [s10_task_system.ipynb](../s10_task_system.ipynb)

> 用法：本稿是讲者提纲，不是逐字稿。【跑】= 现场执行该格；格子用角色锚点指认。
> 本章开头 `load_chapters(upto="s09")` 载入 s01–s09 的机制格（零 API）——循环、工具、记忆都是前章地基，本章只加「任务图」。
> 本章演示**零 API**：不调模型，三个布尔断言是确定性的，可以念准；任务 ID 由运行时随机生成，文件名每次不同。

---

### 开场问题（1 分钟）

- **主问题**：s05 的 TODO 清单能显示「写测试」还没做，但它答不了「写测试**现在能开始吗**」——「先写接口才能写测试」这种依赖、「这个任务归谁」这种分工，清单里都没有。任务之间的关系放哪、由谁来把关？
- **追问**：进程退出了，任务进度还在吗？
- **答案**：关系写进任务文件（blockedBy / owner），一任务一 JSON 落盘；把关的是代码闸门——依赖没完成不许认领，完成后自动解锁下游。进程退出，进度还在磁盘上。
- **机制一句话**：任务带依赖与归属，落盘成文件；依赖没完成就不许认领，完成后自动解锁下游。
- 【跑】机制动画格 `show_figure('s10')`：单步帧演示任务图流转，右侧状态面板随帧变化；要逐步讲就暂停后单步。
- 对应格：s10 标题 markdown 格、动画格。

### 思路讲解（3.5 分钟）

**要点 1 · Task 是磁盘记录：一任务一文件**（1 分钟）

- 讲什么：`Task` 是纯数据 dataclass，六个字段——`id` / `subject` / `description` / `status` / `owner` / `blockedBy`；比 TODO 项多出的正是**归属**（owner）和**依赖**（blockedBy）。`TaskStore` 一任务一文件 `task_<id>.json`，没有中央索引；`asdict` 序列化、`Task(**dict)` 反序列化，往返即持久化。ID 用 `secrets.token_hex(4)` 随机生成，**模型必须用返回值里的 ID 引用任务**，不能凭空猜测。
- 为什么这样设计：每次状态变更立即整文件落盘——**磁盘 JSON 是事实源，内存对象只是临时载体**；改一个任务只写一个文件，避免整表覆盖（对照 s05 TODO 的整表替换）。
- 对应格：机制格（首行注释 `vendor/.../s10_task_system/code.py:74-279,347-428`）里的 `Task` 与 `TaskStore.create/save/load`。

**要点 2 · 依赖闸门：依赖没完成就不许开始**（1 分钟）

- 讲什么：`update_dependencies` 添加边时先校验**依赖必须指向已存在的任务**——写入时就拒绝悬空引用；只追加不覆盖，重复添加同一依赖是幂等的。闸门谓词 `can_start` = `blockedBy` 里每个任务都 `completed`；`incomplete_dependencies` 逐个读前置任务文件，**文件丢失/损坏一律按未完成处理**。
- 为什么这样设计：宁可误阻塞也不放行（fail-closed）——依赖判定是安全闸门，读不到证据就当没完成；claim 与 complete 的解锁判定**共用同一个谓词**，标准只有一份。
- 对应格：机制格里的 `update_dependencies` / `incomplete_dependencies` / `can_start`。

**要点 3 · claim / complete 两个动作，推着任务图走**（1.5 分钟）

- 讲什么：状态机 `pending → claim → in_progress → complete → completed`，每步都有守卫——只有 pending 可认领（防重复认领）；只有 in_progress 可完成，且 **owner 必须是认领者本人**（防互相干扰，为多 agent 分工打底）。`complete_task` 的关键三步：完成前先快照「有依赖的 pending 任务」的就绪基线 `ready_before`；置 completed 落盘；再算一次差集——**因本次完成而新就绪的任务**，把 `Unblocked: ...` 拼进工具结果回传给模型。
- 为什么这样设计：解锁不是广播全图，而是**差集**——只告诉模型「这次新解锁了谁」，模型据此继续认领，依赖图靠工具结果一步步推进；owner 校验 + 状态守卫让「谁在做、做到哪」随时可查。六个任务工具（create / update / list / get / claim / complete）**只追加**到 s09 的工具表与分发表——模型调的是普通工具，状态机在背后执行。
- 对应格：机制格里的 `claim_task` / `complete_task`、任务工具包装与 `TOOLS` / `TOOL_HANDLERS` 追加段；「代码↔图」markdown 格（节点↔Task · 依赖闸门↔can_start · 认领↔claim_task · 解锁↔complete_task）。

### 演示引导（2 分钟）【跑】

- **执行**：演示格——手工创建三个任务「写接口」「写测试」「发布」，链式依赖（写测试 blockedBy 写接口，发布 blockedBy 写测试）；先**抢先认领**「写测试」，再正常认领并完成「写接口」，然后再次认领「写测试」。**不调模型**，纯状态机演示。
- **看输出里的什么**：
  - 抢先认领被拒，返回 `Blocked by: [...]`——结果字典里 `early_blocked: True`；
  - 完成「写接口」时打印 `[unblocked] 写测试`，返回消息含 `Unblocked`——`unblocked: True`；
  - 再次认领成功，打印 `[claim] 写测试 -> in_progress (owner: agent)`——`then_claimed: True`；
  - `persisted` 列出 **3 个** `task_*.json`——一任务一文件真的在磁盘上（ID 随机，文件名每次不同，但三个布尔恒为 True）。
- **一句话解读**（解读格原文）：依赖闸门在认领前检查 blockedBy，所以 A 未完成时 B 被拒；A 完成后 B 被解锁并可正常认领。
- 注意：解读里的 A/B 就是「写接口/写测试」；「发布」全程没被解锁——它的依赖「写测试」只是 in_progress，不是 completed。演示格开头清空 `.tasks/` 目录，可反复重跑。

### 收尾（0.5 分钟）

- **念格言格**：TODO 是给自己看的清单；任务图是多 agent 协作的地基。
- **衔接问题**：任务图排好了顺序，但全量测试、装依赖、部署这类命令一跑很久——同步执行时循环停在当前工具调用上，其他任务只能干等。慢操作能不能放到后台，agent 继续干别的、完成后再收通知？→ s11 后台任务。

---

## 时间充裕时展开

- 两阶段建图：演示格先 create 三个节点拿到运行时 ID，再用 `update_task` 加边——ID 是创建时才生成的，引用必须来自返回值（机制格 `create` 的注释）。
- `run_claim_task` / `run_complete_task` 按名字**晚绑定**底层实现，owner 固定 `"agent"`：s13 多 agent 会替换这两个函数，工具表与分发表无需改动——留给后续章节的扩展点（机制格注释原文）。
- `list_tasks` 与 `get_task` 的粒度差：list 一行摘要，用 `[ ]` / `[>]` / `[x]` 标记状态，附 owner 与 blockedBy；get 返回完整任务 JSON（含 description）——查进度看 list，看细节用 get。
- 落盘现场：`sandbox/s10/.tasks/` 里能看到三个任务 JSON，打开就是 `asdict` 的六字段——「持久化」不是口号，是文件。