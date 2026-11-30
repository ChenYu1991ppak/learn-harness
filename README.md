# learn_harness

一套现场讲解 agent harness 的教程，覆盖上游 [shareAI-lab/learn-claude-code](https://github.com/shareAI-lab/learn-claude-code) 的 **s01–s17 全部 17 章**。

## 两份 notebook，自己切换

| 文件 | 用途 |
|---|---|
| `tutorial.ipynb` | **真跑版**：每个演示现场调模型 |
| `tutorial-prerun.ipynb` | **预跑版**：读 `prerun/results.json`，不联网，网关抖动时切到它 |

两份由 `tools/build_tutorial.py` 从同一份源生成，只差一个开关，内容不会漂移。

## 时间

全讲 **128 分钟**；只讲**主线**（开场 + s01–s06 + s08 + s15 + 收尾）**68 分钟**。
每章一份问题驱动讲解提纲，在 [scripts/](scripts/)；分钟数与主线/支线标在稿头，整场时间轴如下。

| 单元 | 主题 | 分钟 | 线 | 讲稿 |
|---|---|---|---|---|
| 开场 | 模型 ≠ Agent | 4 | 主线 | 并入 [s01](scripts/s01_agent_loop.md) |
| s01 | 循环：有 tool_use 就继续，没有就停 | 6 | 主线 | [s01](scripts/s01_agent_loop.md) |
| s02 | 分发表：加一个工具只加一行 | 7 | 主线 | [s02](scripts/s02_tool_use.md) |
| s03 | 权限：执行前的三道闸门 | 7 | 主线 | [s03](scripts/s03_permission.md) |
| s04 | Hook：挂在循环上，不写进循环里 | 7 | 主线 | [s04](scripts/s04_hooks.md) |
| s05 | 计划：先列清单，再做 | 8 | 主线 | [s05](scripts/s05_todo_write.md) |
| s06 | 子 agent：给子任务一段独立上下文 | 8 | 主线 | [s06](scripts/s06_subagent.md) |
| s07 | 技能：用到时再加载 | 6 | 支线 | [s07](scripts/s07_skill_loading.md) |
| s08 | 压缩：先整理，再总结 | 9 | 主线 | [s08](scripts/s08_context_compact.md) |
| s09 | 记忆：跨会话留下来 | 7 | 支线 | [s09](scripts/s09_memory.md) |
| s10 | 任务图：排好序，持久化 | 7 | 支线 | [s10](scripts/s10_task_system.md) |
| s11 | 后台：慢操作不阻塞主循环 | 6 | 支线 | [s11](scripts/s11_background_tasks.md) |
| s12 | 定时：到点入队，空闲再交付 | 6 | 支线 | [s12](scripts/s12_cron_scheduler.md) |
| s13 | 团队：认领必须原子 | 8 | 支线 | [s13](scripts/s13_agent_teams.md) |
| s14 | MCP：连接后才发现工具 | 5 | 支线 | [s14](scripts/s14_mcp_plugin.md) |
| s15 | 集成：多种机制，一个循环 | 8 | 主线 | [s15](scripts/s15_integrated_harness.md) |
| s16 | 编排：一次调用跑完一整套 | 8 | 支线 | [s16](scripts/s16_workflow_runtime.md) |
| s17 | 目标：模型想停，判断器说了算 | 7 | 支线 | [s17](scripts/s17_goal_loop.md) |
| 收尾 | 挂载点普查 | 4 | 主线 | 并入 [s17](scripts/s17_goal_loop.md) |

## 每个单元的节拍

机制一句话 → **上游原图** + **机制动画**（open-design 绘制的 SMIL SVG，自动循环）→ 关键代码（逐字取自上游，标了文件与行号）→ 现场演示 → **消融实验**（关掉这一个机制，用代码算出指标差异）→ 一行结论。

教程的代码格里**没有任何画图或脚手架代码**：动画由 open-design 绘制（`tools/render_od_anim.py` 驱动，本地备用生成器是 `tools/make_figures.py`），环境/加载/记录在 `runtime.py`，实验体在 `experiments.py`。notebook 首格四行，其余代码格只有上游 harness 原文、一行实验调用、几行结果打印（全部代码格合计约 200 行）。

## 目录

```
tutorial.ipynb / tutorial-prerun.ipynb   教程本体
scripts/             每章讲解提纲（问题驱动，s01–s17 各一份，含分钟数与主线/支线）
GLOSSARY.md          术语表：章节/单元/机制/轨迹/机制图/消融实验
docs/adr/            架构决定记录
vendor/learn-claude-code/   上游固定 commit（见 PINNED_COMMIT），只读参照
refs/                上游各章 README.zh.md；pilot/ 是归档的旧版分章 notebook
images/              上游原图（17 张，教程里保留）
  od/                open-design 绘制的机制动画（17 张，SMIL）
  anim/            本地备用生成器的产物（tools/make_figures.py）
runtime.py           运行时脚手架（不是 harness 原理，故不进 notebook）
experiments.py       各单元的演示与消融实验体（同上）
prerun/results.json  预跑结果
sandbox/             每单元运行目录（gitignore）
out/                 导出的 HTML
```

## 准备

```bash
pip install -r requirements.txt
cp .env.example .env    # 填 ANTHROPIC_API_KEY / MODEL_ID / ANTHROPIC_BASE_URL
```

凭据也可来自 `/root/.codebuddy/models.json`（`models[0]` = deepseek-flash）。

## 保真

显示的代码片段逐字来自 `vendor/`，notebook 里有断言校验；运行的就是 vendored 的上游模块本体。
升级上游 = 换 `PINNED_COMMIT` 重新拉取，断言会先失败提醒你核对。

## 机制动画怎么来的

`tools/render_od_anim.py` 从 `prerun/results.json` 的真实轨迹导出布局与帧序
（`prerun/anim_spec.json`），交给本机 open-design 的 `motion-design` 技能绘制，
产出 **纯 SMIL 的独立 SVG**——`<img>` 里脚本不执行、外部 CSS 不加载，只有 SMIL 会动。

```bash
python3 tools/render_od_anim.py            # 默认 s01
python3 tools/render_od_anim.py s02 s03    # 指定单元
```

依赖本机 open-design：daemon `:7456`（systemd `open-design.service`）、
MCP 桥接 `:3335`（`open-design-companion.service`）。模型 `qwen4-max`，
配在 `/app/open-design/.od/app-config.json` 的 `agentModels.claude.model`。
上游代码在 `/app/open-design`（v0.27.3，Node 24 工具链在 `/opt/node24`）。

**手动翻页**：`tools/add_figure_controls.py` 往 SVG 里注入控件脚本。
同一文件两种用法——`<img>` 引用时脚本被忽略、自动循环（导出/打印）；
notebook 里 `show_figure("sNN")` 以 iframe 文档加载，脚本生效，可 ◀ ▶ 单步与暂停。
控件驱动的是 SVG 自己的 SMIL 时钟，不改动画数据。

校验：每张图都要满足零 CSS 动画、`keyTimes`/`values` 长度 = 步数+1、
全部 `repeatCount="indefinite"`、节点标签与字幕齐全。

### 一张图：流程与内容同步

每单元只有**一张**机制图：左边是机制在循环中的位置，右边是**该机制真正改变的具体内容**，
同一帧同步切换。不再拆成「流程图 + messages 图」两张。

内容由 `tools/micro.py` 的**受控微例**产生：模型回复是脚本，但 messages / 状态由
vendored 上游代码真实产生（s01 的 pytest 是真跑的）。图上标注「受控模型 · 真实上游循环」。
真跑格仍负责对比效果，与图不要求同源。

面板按教学目标裁剪，只留该机制真正改变的那一样：
s01 每轮输出、s02 每轮选中的工具名、s03 三道闸门的真实判定文本、
s05 计划清单、s08 上下文条目与转存、s10 任务状态与解锁、s13 两个队友各自的认领结果……
每单元 3–6 帧，最新一行琥珀高亮，角落保留真实计数。

```bash
python3 tools/micro.py            # 生成受控微例
python3 tools/figure_content.py   # 渲染 17 张统一图（含控件注入）
```

### 控件真的能用吗——浏览器实测

```bash
/opt/node24/bin/node tools/test_figures.mjs s01
```

用 Playwright + 本机 Chromium 加载图，断言控件存在、无 pageerror，
并模拟点击"下一步"检查 SMIL 时钟是否跳到该步起点且进入暂停。

踩过的两个坑（都已修）：
1. `iframe srcdoc` 按 **HTML** 解析，`document.documentElement` 是 `<html>` 不是 `<svg>`，
   拿不到 SMIL 时钟 → 改用 `document.querySelector('svg')`，并把 SVG 包进 html/body。
2. `<script>` 里的 `<![CDATA[...]]>` 在 HTML 解析下是字面文本，会导致 JS 语法错误 →
   去掉 CDATA（脚本内无 `<` 与 `&`，两种解析都安全）。

## 刷新顺序（重要）

图是从**真实轨迹**生成的，而轨迹由 notebook 运行时写入 `prerun/results.json`。
顺序错了，notebook 里会嵌着上一轮的图：

```bash
./tools/refresh.sh          # 1 真跑 → 2 重画 → 3 执行 prerun → 4 导出
```

真跑版 notebook 嵌的是**本次运行之前**的图；对外分发的 `tutorial-prerun.ipynb`
与 `out/*.html` 始终与图一致（它们不产生新轨迹）。
