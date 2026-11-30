# s07 · 技能：用到时再加载 — 讲解提纲

`支线` · **6 分钟** · 对应 [s07_skill_loading.ipynb](../s07_skill_loading.ipynb)

> 用法：本稿是讲者提纲，不是逐字稿。【跑】= 现场执行该格；格子用角色锚点指认。
> 本章开头 `load_chapters(upto="s06")` 载入 s01–s06 的机制格（零 API）——循环、工具、Hook、子 agent 都是前章地基，本章只加「技能加载」。
> 本章演示**真调模型**：措辞与轮数每次可能不同，抓结构特征，不背输出。

---

### 开场问题（1 分钟）

- **主问题**：项目里有一堆规范文档——React 组件规范、SQL 风格指南、API 设计文档。想让 agent 都遵守，最直接的做法是把全文塞进 system prompt。可任务只改 React 组件时，另外两份每轮也照发不误，白占输入 token 和上下文。**知识能不能「用到时再加载」？**
- **追问**：模型没读过全文，它怎么知道该加载哪一份？
- **答案**：能——system prompt 常驻的只有「名字 + 一句话」目录，模型据此判断哪份适用，调 load_skill 才取回全文。没用过的技能零成本。
- **机制一句话**：system prompt 只放技能目录；模型按名称 load_skill 才拿到完整正文。
- 【跑】机制动画格 `show_figure('s07')`：左边是「启动扫描 → 运行时按需取回」两段机制在循环中的位置，右边是 system prompt 与 messages 条目随帧变化（共 11 步）；要逐步讲就暂停后单步。动画里有一组现成的对比数字：只放目录时 system prompt 1300 字符，四份技能正文全部内联则是 16741 字符。
- 对应格：s07 标题 markdown 格、动画格。

### 思路讲解（2.5 分钟）

**要点 1 · 目录约定与扫描：常驻层只留「名字 + 一句话」**（1 分钟）

- 讲什么：一个子目录一个技能，`SKILL.md` 是入口文件。`SkillLoader` 构造时 `sorted(glob("*/SKILL.md"))` 扫描一次：解析 YAML frontmatter（两条 `---` 之间是元数据，之后是正文），`yaml.safe_load` 只解析纯数据、失败退回空 dict——坏 manifest 不炸扫描；name/description 都有兜底（目录名 / 正文首行）。全文 `content` 存进注册表，但 `catalog()` 只输出 `- name: description` 一行。
- 为什么这样设计：**渐进披露的两层在 scan 这里分开**——常驻 system prompt 的目录层尽可能薄，正文留在注册表里等待被取回；模型靠「名字 + 一句话」判断哪个技能适用（回答开场追问）。`sorted` 保证目录顺序稳定，系统提示内容可复现。
- 对应格：机制格（首行注释 `vendor/.../s07_skill_loading/code.py:59-260`）里的 `SkillLoader.scan` / `catalog`。

**要点 2 · 两个入口：目录进 system prompt，正文走 tool_result**（1.5 分钟）

- 讲什么：`build_system_prompt` 组装身份 + 环境 + 技能目录 + 一句使用说明「技能适用时，用 load_skill 读取完整指令」，然后**重绑 s06 的 `SYSTEM`**——循环下一轮就读到新值。工具侧只在 s06 的 `TOOLS` 上多一条 `load_skill`（参数就一个 `name`），handler 指向 `SkillLoader.load`：按名称查启动时建好的注册表字典（不拼文件路径），命中返回全文；未命中返回 `Error: Unknown skill ...` 并列出可用名字。返回的正文由原有循环包成 `tool_result` 追加进 messages——**循环本身一行没改**。
- 为什么这样设计：
  - 正文经 tool_result 进入对话而非系统提示——**用过的技能才占上下文，没用过的零成本**；
  - 加载时机写在 system prompt 里交给模型判断，harness 不替它猜哪个技能适用；
  - 出错时列出可用名字，模型拿到的是可自行纠正重试的错误信息，不是异常。
- 对应格：机制格 `build_system_prompt` / `LOAD_SKILL_TOOL` / `TOOLS` / `TOOL_HANDLERS`；「代码↔图」markdown 格（目录↔`SkillLoader.catalog`+`build_system_prompt` · SKILL.md↔`SkillLoader.load`）。

### 演示引导（2 分钟）【跑】

- **执行**：演示格——`agent_loop`，任务「当前有哪些可用技能？加载 code-review 技能，并引用它的第一条规则。」（可见的 `contextlib.chdir(sandbox/s07)` 切工作目录，`record` 录轨迹）。
- **看输出里的什么**：
  - 第一轮 assistant 发出 `tool_use load_skill {"name": "code-review"}`，`[HOOK]` 行同步打印 `load_skill(['code-review'])`——Hook 是 s04 的地基，由 `load_chapters` 载入，不是本章新机制；
  - 随后的 `tool_result` 就是 SKILL.md 全文：展示层只截开头预览、标着「+4026 字符已截断，全文在 messages」——**模型拿到的是完整正文**，别和 s08 的压缩预览混为一谈；
  - 最后一轮是纯文本总结：列出 4 个技能（agent-builder / code-review / mcp-builder / pdf），引用第一条规则「Security (Critical)」（注入漏洞、硬编码凭据等），没有 tool_use——循环自然停止。
- **一句话解读**（解读格原文）：启动 prompt 只放技能名和一句话目录，技能正文在 load_skill 被调用后才作为工具结果进入对话。
- 注意：真调模型，本次真跑里模型还顺带发了 bash 去 `ls` / `find` 技能目录——这类额外调用与具体措辞每次会变，抓「load_skill → 全文 tool_result → 纯文本收尾」这个结构。

### 收尾（0.5 分钟）

- **念格言格**：知识不是塞进 prompt 的，是按需取回的——和读文件一样自然。
- **衔接问题**：技能正文按需进来了，可它一旦进入 messages 就只增不减——文件内容、工具结果越积越多，上下文总会满。除了让模型把历史全总结一遍，还有没有更便宜的整理办法？→ s08 压缩。

---

## 时间充裕时展开

- scan 的容错细节：`yaml.YAMLError` 退回空 dict；name 兜底目录名、description 兜底正文首行（去 `# ` 前缀、折叠空白）——缺字段的 manifest 也能进目录，一个坏文件不拖垮整次扫描。
- 启动快照：scan 只在构造时跑一次，之后新增 SKILL.md 要重扫才会出现；单例 `SKILL_LOADER` 让 catalog 与 load 共享同一次扫描结果。
- 目录来源兜底：`SKILLS_DIR` 优先沙箱 `sandbox/s07/skills`，缺省退回仓库副本 `vendor/learn-claude-code/skills`；`WORKDIR` 固定到沙箱，与技能目录来源无关。
- 成本账（动画帧里的确定性数字）：目录层 system prompt 1300 字符（基础指令 + 目录 1037），全部内联 16741 字符；单个 agent-builder 正文 4713 字符——「用到时才离开磁盘」省的就是这个量级。