# s12 · 定时：到点入队，空闲再交付 — 讲解提纲

`支线` · **6 分钟** · 对应 [s12_cron_scheduler.ipynb](../s12_cron_scheduler.ipynb)

> 用法：本稿是讲者提纲，不是逐字稿。【跑】= 现场执行该格；格子用角色锚点指认。
> 本章开头 `load_chapters(upto="s11")` 载入 s01–s11 的机制格（零 API）——循环、工具分发、后台任务都是前章地基，本章只加「定时」。
> 本章演示**零 API**：不调模型，手动驱动调度管线，关键数字是确定性的，可以念准。

---

### 开场问题（1 分钟）

- **主问题**：用户说「每天早上 9 点跑测试」。循环只在有消息进来时才干活，harness 里没有一个组件在看表——到点了，谁把这条 prompt 递给 agent？
- **追问**：进程重启之后，这些「约定」还算不算数？
- **答案**：调度侧到点只把 prompt 入队，主循环空闲时取队列交付；durable 任务落盘、重启后恢复——约定还算数。
- **机制一句话**（标题格原文）：cron 任务持久化；调度线程到点把 prompt 入队，队列线程在 agent 空闲时交付。
- 【跑】机制动画格 `show_figure('s12')`：左边是 `cron_queue` 在循环中的注入点，右边状态面板（任务表 / 队列 / 落盘文件）随帧变化，共 7 步，从「注册 job」一路走到「重启仍在」；要逐步讲就暂停后单步。
- 对应格：s12 标题 markdown 格、动画格。

### 思路讲解（3 分钟）

**要点 1 · 定时任务是一条数据：先校验，再入表**（1 分钟）

- 讲什么：`CronJob` dataclass——id / cron / prompt / recurring / durable，外加两个状态字段：`pending_delivery`（已触发未交付）与 `last_fired`（上次触发的分钟标记）。`schedule_job` 先过 `validate_cron`（五段：分 时 日 月 周，每段支持 `*`、`*/n`、`a-b`、逗号列表、精确值），**校验失败的错误文本直接作为工具结果回给模型**，让它自己改表达式；通过才生成 `cron_<随机hex>` 入 `scheduled_jobs` 表，durable 任务当场落盘 `.scheduled_tasks.json`，重启后由 `load_durable_jobs` 恢复。模型手里是三个新工具：`schedule_cron` / `list_crons` / `cancel_cron`。
- 为什么这样设计：定时是「保存意图」不是「执行动作」——任务只是一条数据，所以能校验、能落盘、能取消；校验留在 harness、错误回给模型，构成自纠错回路。handler 用 `TOOL_HANDLERS.update` 原地改共享分发表（对照 s11 的早绑定陷阱：重定义函数名不生效，改 dict 本身才生效）。
- 对应格：机制格里 `CronJob` / `validate_cron` / `schedule_job`，「-- New in s12: cron tools --」段的 `TOOLS.extend` 与 `TOOL_HANDLERS.update`。

**要点 2 · 定时侧到点只入队，不执行**（1 分钟）

- 讲什么：`cron_matches` 五段逐一判定，两个易错细节——星期要坐标转换（Python `weekday()` 周一=0，cron 周日=0，`(+1)%7` 对齐）；日与周**都受限时取 OR**（标准 cron 的特例）。`poll_due_jobs(moment)` 扫任务表：`pending_delivery` 为真、或 `last_fired` 等于当前分钟标记的任务跳过（同一分钟只触发一次、未交付的不再触发）；命中后只做三件事——置 pending、记分钟标记、append 进 `cron_queue`（durable 同步落盘），**不执行 prompt**。
- 为什么这样设计：定时侧不碰对话——入队是持锁的轻量状态操作；把 prompt 注入对话是主循环的事，两侧职责分开，锁只保护状态。
- 对应格：机制格里 `cron_matches` / `poll_due_jobs`；「代码↔图」markdown 格（到点↔cron_matches+poll_due_jobs · 队列/交付↔consume_cron_queue）。

**要点 3 · 主循环空闲交付，交付后要确认**（1 分钟）

- 讲什么：`agent_loop` 在 s11 循环上多一步：每轮开头 `consume_cron_queue()` 持锁取快照并清空队列（**取走即消费**，注入动作在锁外做），把每条 prompt 以 **user 消息**追加，带 `[Scheduled]` 前缀标明来源——模型当作新请求处理，用户不必重述。交付后由 `acknowledge_cron_jobs` 确认：recurring 清 pending 等下一周期，one-shot 直接从表里删除；确认时**按 id 重查任务表**而非复用交付时的对象——期间被取消的任务不会复活。
- 为什么这样设计：prompt 走与用户手动输入相同的入口，权限、Hooks、工具分发全部复用前章管线；「触发」与「交付」是两个状态，pending 字段就是两者之间的桥。
- 对应格：机制格里 `consume_cron_queue` / `acknowledge_cron_jobs` / `agent_loop`（首行注释标明增量范围）。

### 演示引导（1.5 分钟）【跑】

- **执行**：演示格——手动驱动完整管线，**不调模型**：清空落盘文件与任务表 / 队列 → `schedule_job("* * * * *", "运行 date 命令", recurring=True, durable=False)` → `poll_due_jobs(datetime.now())`（注入时刻，不必真的等到下一分钟）→ `consume_cron_queue()` → `acknowledge_cron_jobs(...)`。
- **看输出里的什么**：
  - 同一个 id 的两行日志：`[cron] scheduled cron_…` 紧跟 `[cron] due cron_…`——注册与到点触发前后脚发生；
  - 结果字典里三个确定性的值：`matched: True`、`delivered: 1`、`prompts: ['运行 date 命令']`。
- **一句话解读**（解读格原文）：表达式到点匹配后，任务从队列原样送达对话，用户不必再重说一遍。
- 注意：id 后缀是随机 hex、时间戳是当前时间，这两处每次不同；演示停在「交付」为止，没有调 `agent_loop`——「运行 date 命令」并未真的执行，**交付 ≠ 执行**。

### 收尾（0.5 分钟）

- **念格言格**：定时 = 落盘的意图 + 空闲时交付。进程重启，意图还在。
- **衔接问题**：定时任务能按时启动一轮对话，但这一轮仍由一个 agent 处理——需要同时调查多个模块、并行修改再汇总结果的任务，一只手忙不过来。怎么把工作分给多个 agent、再收齐各自的结果？→ s13 Agent Teams。

---

## 时间充裕时展开

- `cron_lock` 为什么是 **RLock**：`schedule_job` 持锁期间调 `save_durable_jobs`，后者内部再拿同一把锁——普通 Lock 会自己死锁。
- 落盘的原子性：`save_durable_jobs` 只写 durable 任务、每次变更全量重写快照；先写带 pid 后缀的临时文件再 `os.replace` 原子替换——崩溃不会留下半截 JSON，pid 后缀防多进程互踩。
- 重启恢复：`load_durable_jobs` 逐条重新校验、坏数据跳过；`pending_delivery=True` 的任务补回队列——触发过但没交付的，重启后仍会送达。
- `cancel_job` 要清两处：任务表 + 已入队未交付的队列，否则「取消了还会再触发一次」；队列用切片赋值 `cron_queue[:]` 原地替换，外部持有的引用看到的也是清理后的队列。