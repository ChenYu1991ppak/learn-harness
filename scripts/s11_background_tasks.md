# s11 · 后台：慢操作不阻塞主循环 — 讲解提纲

`支线` · **6 分钟** · 对应 [s11_background_tasks.ipynb](../s11_background_tasks.ipynb)

> 用法：本稿是讲者提纲，不是逐字稿。【跑】= 现场执行该格；格子用角色锚点指认。
> 本章开头 `load_chapters(upto="s10")` 载入 s01–s10 的机制格（零 API）——循环、工具表、hooks、记忆都是前章地基，本章只加「后台执行 + 通知注入」。
> 本章演示**零 API**：不调模型，通知条数与状态是确定性的，可以念准；只有毫秒计时数字每次略有浮动。

---

### 开场问题（1 分钟）

- **主问题**：装依赖、跑完整测试可能要几分钟。同步执行时，整个循环卡在这一次 bash 调用上——后面的工作明明不依赖它，却只能干等。**能不能让慢命令自己跑，主循环继续干活？**
- **追问**：命令在后台跑完了，结果怎么回到对话里？谁在什么时机去收？
- **答案**：能——模型显式声明后台，命令交给线程，先回一条占位结果；主循环每次调模型前收集已完成的任务，以通知注入对话。
- **机制一句话**：显式请求后台执行，命令交给线程；主循环继续干活，完成结果在后续轮次作为通知注入。
- 【跑】机制动画格 `show_figure('s11')`：单步帧，右侧状态面板随帧变化；要逐步讲就暂停后单步。
- 对应格：s11 标题 markdown 格、动画格。

### 思路讲解（3 分钟）

**要点 1 · 后台是模型显式请求的，先回一条占位结果**（1 分钟）

- 讲什么：`should_run_background` 只认两个条件——工具是 `bash` 且 `run_in_background` 显式为 `True`（缺省或 False 都走同步）。`execute_tool` 里 hooks 与同步分发沿用前章，新增的后台拦截放在 **PreToolUse 之后、查 handler 之前**：命中就调 `start_background_task` 拿到 task_id，立刻返回占位 tool_result——`[Background task bg_0001 started] The result will be collected on a later turn.`
- 为什么这样设计：
  - 是否后台由模型在参数里明确声明，harness 不猜；
  - 协议硬约束：一个 tool_use 只对应一个 tool_result——占位结果先把这次调用闭合，真实输出稍后以独立通知回来，不塞第二个 tool_result；
  - 拦截必须在查分发表**之前**：`TOOL_HANDLERS["bash"]` 持有的仍是 s01 的旧函数对象（早绑定陷阱，注释明说，s14 才按全局名重建分发表），放在后面就漏接了。
- 对应格：机制格（首行注释 `vendor/.../s11_background_tasks/code.py:110-168,348-523`）里的 `should_run_background` 与 `execute_tool`。

**要点 2 · BackgroundManager：一把锁管三份共享状态**（1 分钟）

- 讲什么：三份状态——`tasks`（元信息与状态）、`results`（输出文本）、`_ready`（已完成待收集队列），模块级单例 `BACKGROUND` 跨轮共享。`start` 有白名单闸门（只允许 bash，其他工具带参数也直接拒绝），持锁登记、编号 `bg_0001`，启动 **daemon 线程**后立即返回。线程体 `_run` 复用与同步路径**同一个执行体** `_run_bash_process`（`Popen` + `communicate(timeout=120)`）——在后台线程里阻塞多久都不影响主循环。
- 为什么这样设计：
  - 主线程（start/collect）与后台线程（_run）并发读写，所有共享状态访问持**同一把锁**；
  - `_ready.append` 放在持锁写回的最后一步——collect 看到的一定是完整结果；
  - 非零退出或线程内异常都兜成 `failed` 写回，任务不会无声消失；
  - `daemon=True`：进程退出时不被未完成任务卡住。
- 对应格：机制格里的 `BackgroundManager`（start / _run）与 `_run_bash_process`。

**要点 3 · 收集是一次性消费，通知以 user 消息注入**（1 分钟）

- 讲什么：`collect` 把完成任务从 tasks/results 里 **pop 走**并清空 `_ready`——同一任务不会通知两次；每个任务渲染成一条 `<task_notification>`（task_id / status / command / summary），summary 只带 **500 字符**摘要。`inject_background_results` 把通知包成一条 **user 角色**的文本消息 append 进 messages；循环的唯一改动：**每次调模型前**先注入。
- 为什么这样设计：
  - 通知是新的 user 消息、不是 tool_result——原 tool_use 已被占位结果闭合，配对不乱；
  - 调模型前注入，保证**本轮** API 请求就带上已完成的后台结果；
  - 后台完成不会主动唤醒 agent，下一次进入循环时才被收集；500 字符摘要控制每轮注入上下文的成本。
- 对应格：机制格里的 `collect` / `inject_background_results` / `agent_loop`；「代码↔图」markdown 格（后台线程↔`BackgroundManager.start` · 收集↔`BackgroundManager.collect` · 判定↔`should_run_background`）。

### 演示引导（1.5 分钟）【跑】

- **执行**：演示格——**不调模型**：手工构造一个 bash block（`sleep 2`，`run_in_background=True`），直接调 `start_background_task`；主线程紧接着写出 `now.txt`（内容「主循环没等」），再等 2.3 秒后调 `collect_background_results`。
- **看输出里的什么**：
  - `launch_seconds: 0.001`、`work_done_seconds: 0.002`——启动一条要跑 2 秒的命令、再干完一件真活，只花了毫秒级；
  - 两行日志 `[background] started bg_0001: sleep 2` → `[background] collected bg_0001: completed`；`notifications: 1`。
- **一句话解读**（解读格原文）：后台执行立即返回，主循环不等命令跑完就继续下一步，完成结果稍后由通知收回。
- 注意：毫秒数字每次略有浮动，抓「启动≈0、命令实际跑了 2 秒」这个量级对比；`notifications: 1` 与 `completed` 状态是确定性的。
- 对应格：演示格及其后的解读 markdown 格。

### 收尾（0.5 分钟）

- **念格言格**：命令还是那么慢，但主循环不必等它。
- **衔接问题**：后台解决了「慢操作不阻塞」，但干活的发起者始终是模型。如果想定时做某件事——「每天早上 9 点跑测试」「每 5 分钟检查一次服务器状态」——到点了谁来唤醒 agent？→ s12，给 agent 装一个闹钟。

---

## 时间充裕时展开

- 早绑定陷阱全貌：s11 重定义了全局 `run_bash`，但 s02 建表时 `TOOL_HANDLERS` 绑定的是**函数对象而非名字**——同步 bash 依旧走旧实现，直到 s14 重建分发表；新签名里的 `run_in_background` 参数只为对齐工具 schema，真正的后台路由在 `execute_tool` 的拦截分支。
- 执行体与格式化分离：`_run_bash_process` 返回 `(output, exit_code)`，同步与后台共用；`_format_bash_result` 给非零退出码加 `Error: command exited with status …` 前缀。50000 字符截断、`(no output)`、120s 超时都沿用 s01 的设计。
- 失败路径也走通知：exit_code 非零 → `failed`；线程内异常兜成 `Error: 异常类名: …` 写回——模型在 `<task_notification>` 里看得到失败，不是只有成功才有回音。
- 落盘现场：`sandbox/s11/now.txt` 里的「主循环没等」就是命令还在跑时主线程干活的证据；`WORKDIR` 把所有命令钉在 `sandbox/s11` 隔离目录里。