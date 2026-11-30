# s14 · MCP：连接后才发现工具 — 讲解提纲

`支线` · **5 分钟** · 对应 [s14_mcp_plugin.ipynb](../s14_mcp_plugin.ipynb)

> 用法：本稿是讲者提纲，不是逐字稿。【跑】= 现场执行该格；格子用角色锚点指认。
> 听众假设：会 Python、没接触过 agent 内部。
> 本章开头 `load_chapters(upto="s13")` 载入 s01–s13 的机制格（零 API）——循环、具名工具、Hook、安全版 bash 都是前章地基，本章只加「MCP 发现与并入」。
> 本章演示**零 API**：不调模型，数字是确定性的，可以念准。docs / deploy 是进程内模拟 server，真实 MCP transport 不在本章。

---

### 开场问题（1 分钟）

- **主问题**：前面每个工具都手写在代码里——接文档系统要写 `search_docs`，接部署平台要写 `deploy_status`，每加一个服务就得重新维护一遍工具定义、参数格式和调用代码。**能不能让工具池在运行中自己长出来：用到哪个服务就连上它，工具自动出现？**
- **追问**：外部服务器自报的工具，凭什么直接拿到执行权？
- **答案**：能——连接即发现，工具加前缀并入池、每轮重组；但执行权不来自服务器：宿主策略说了算，没配置的一律要审批。
- **机制一句话**：connect_mcp 发现服务端工具，加 mcp__server__tool 前缀并入工具池；权限由宿主策略决定。
- 【跑】机制动画格 `show_figure('s14')`：左边是机制在循环中的位置，右侧状态面板随帧变化；单步帧，要逐步讲就暂停后单步。
- 对应格：s14 标题 markdown 格、动画格。

### 思路讲解（2.5 分钟）

**要点 1 · 连接即发现：工具不是宿主预置的，是服务器自报的**（1 分钟）

- 讲什么：`MCPClient` 构造时 `tools` 为空；`register` 才把服务器自报的工具定义 + handler 存进来（名字重复、缺 handler 都直接报错）。`connect_mcp(name)` 建出服务器、登记进 `mcp_clients`，并把发现的工具名写进返回文本——这段文本作为 tool_result 回填，模型下一轮才「看得见」新工具。而「连接」本身也被做成工具 `CONNECT_TOOL`（enum 限定 docs / deploy），由模型决定何时扩充工具池。
- 为什么这样设计：宿主不必预知每个服务有什么工具。发现权在服务器、连接时机在模型、登记与命名在 harness——三个角色各管一段，接新服务不用改 harness 代码。
- 对应格：机制格（首行注释 `vendor/learn-claude-code/s14_mcp_plugin/code.py:132-368`）里的 `MCPClient`、`connect_mcp`、`CONNECT_TOOL`。

**要点 2 · 三段前缀命名 + 每轮重建工具池**（1 分钟）

- 讲什么：并入时改名 `mcp__{server}__{tool}`；`normalize_mcp_name` 把字母/数字/_/- 之外的字符一律换成 `_`；规范化撞名（如 a.b 与 a-b 都成 a_b）或超过 API 的 64 字符上限都**直接报错**，不静默覆盖、不静默截断。前缀名只给模型看，handler 由 `make_mcp_handler` 用闭包固定「哪个服务器 + 哪个原始工具名」。`assemble_tool_pool` 每轮从内置基线重建，`agent_loop` 每次调模型前都调它——上一轮 connect_mcp 连上的服务器，本轮就出现在随请求发送的 tools 列表里。
- 为什么这样设计：不同服务器可能都提供 `search` / `status`，三段前缀做命名空间隔离；循环也凭 `mcp__` 前缀识别外部工具、走授权闸门；**工具集是运行时状态，不是启动时定死的**。
- 对应格：机制格 `normalize_mcp_name` / `assemble_tool_pool` / `make_mcp_handler` / `agent_loop`；「代码↔图」markdown 格（前缀↔normalize_mcp_name · 连接↔connect_mcp）。

**要点 3 · 权限由宿主策略决定，服务器说了不算**（0.5 分钟）

- 讲什么：`MCP_HOST_POLICY` 按**原始 (服务器, 工具)** 配置：docs 的两个工具与 deploy.status 是 allow，deploy.trigger 是 confirm；没配置的一律默认 confirm。循环里的闸门：名字以 `mcp__` 开头且策略非 allow → 现场问 `Allow? [y/N]`，非明确 y/yes 都算拒绝，拒绝文本 `Permission denied by host policy` 作为 tool_result 回填模型。
- 为什么这样设计：服务器自报的 annotations（`readOnlyHint` / `destructiveHint`）只是它的一面之词——即使 description 写着 readOnly 也不自动放行，**授权从不来自服务器**。
- 对应格：机制格 `MCP_HOST_POLICY` 与 `agent_loop` 里的授权闸门；「代码↔图」markdown 格（权限↔MCP_HOST_POLICY）。

### 演示引导（1 分钟）【跑】

- **执行**：演示格——清空 `mcp_clients`，先 `assemble_tool_pool()` 数一次，`connect_mcp("docs")` 后再数一次。**不调模型**，纯工具池演示；saved / finally 保证重复跑从干净状态开始、结束后还原。
- **看输出里的什么**（零 API，数字确定，可以念准）：
  - `before: 6 → after: 8`——5 个基础工具 + connect_mcp 共 6 个，连上 docs 多出 2 个；
  - `mcp_tools: ['mcp__docs__search', 'mcp__docs__get_version']`——三段前缀名；
  - `connect_msg: "Connected to MCP server 'docs'. Discovered 2 tools: search, get_version"`——发现结果以文本回填，模型下一轮才看得见。
- **一句话解读**（解读格原文）：连接 MCP 服务后，服务器自报的工具以带前缀的名字并入工具池，从 6 个变成 8 个。

### 收尾（0.5 分钟）

- **念格言格**：外部工具晚绑定：用到才连接，前缀避免撞名，权限留在宿主手里。
- **衔接问题**：MCP 现在还是一根独立支线——把它和 Hooks、压缩、记忆、任务图这些前章机制全部装进同一个运行时，会是什么样？→ s15 集成 harness。

---

## 时间充裕时展开

- `register` 的两个细节：校验通过后 `list(tool_defs)` / `dict(handlers)` 拷贝再存，与服务器传入的对象断开别名，外部后续修改不影响已注册工具；`call_tool` 对未知工具返回错误文本而不抛异常，循环不中断。
- `make_mcp_handler` 为什么用闭包：把 client 和 tool 绑进闭包后，工具输入里的任何键都替换不了它们（docstring 原文：Bind client and tool in a closure so tool input cannot replace them）。
- `BASE_HANDLERS` 按当前全局名重绑：`run_bash` 已是 s11 的安全加固版，旧 `TOOL_HANDLERS` 早绑定的是旧函数对象，重新取名才拿到新实现；本章池子只留五个基础工具，s08 的 compact 与 s10–s13 的任务图工具全部退出。
- docs / deploy 是进程内模拟 server（`MOCK_SERVERS` 工厂），用来展示「自报工具 + 调用入口」的协议边界，真实 MCP transport 不在本章实现；模块级 `TOOLS` 只是初始池，真正的动态合并发生在循环里每一轮。