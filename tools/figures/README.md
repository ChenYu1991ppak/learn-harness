# tools/figures/<tag>.py —— 每章机制动图插件（并行改图用）

目标：把 s05–s17 的机制动图改成 **s01 标准：一步一动，且体现本章机制**。
每个 subagent 只负责一个 tag，只写自己的文件，**绝不改共享文件**。

## 文件所有权（硬性边界）

只允许创建/修改：
- `tools/figures/<tag>.py`（本插件）
- `prerun/micro_<tag>.json`（由 `python3 -I tools/micro.py <tag>` 生成）
- `images/od/<tag>.svg`（由 `python3 -I tools/figure_content.py <tag>` 生成）
- `sandbox/<tag>/**`（本单元沙箱，微例运行时自动使用）
- 临时脚本放 `/tmp/<tag>_work/`（截图脚本等）

禁止修改：`tutorial.ipynb`、`tools/figure_content.py`、`tools/micro.py`、
`tools/build_tutorial.py`、`tools/add_figure_controls.py`、`runtime.py`、
`prerun/micro.json`、`prerun/results.json`、`vendor/**`、`images/*.svg`（上游原图）、
其它 tag 的任何文件、`docs/**`。
若认为共享文件必须改，**写进报告**，由主会话统一处理。

## s01 标准（验收口径）

参考 `figure_content.py` 的 `frames_msgs`（s01/s02/s15 用）与 `frames_s04`
（messages + hook 事件 interleaved 的范例），以及成品 `images/od/s01.svg`：

1. **一页只做一个动作**。模型生成、判断/分发、执行工具、结果写回、机制事件
   （reminder 注入 / 闸门判定 / 管线某一层 / 认领仲裁 / 缓存命中……）各占一页。
   不允许一页里打包多个动作（旧 `frames_steps` 的粗粒度步就是反面教材）。
2. **右栏编号内容逐页累积，只在真正发生追加/变更的那页多一条**；
   最新一条高亮。计数行 = 真实状态量（messages 条数 / 任务数 / 工具池大小……），
   变化时标 `+N` 增量。内容必须是受控微例里真实产生的文本/数字，不伪造。
3. **左图高亮落在当前动作对应的节点**：`NODE_TEXT` 把语义节点映射到上游原图
   （`unit["image"]`，见 build_tutorial.py UNITS）里真实存在的标签子串；
   认不到的节点不叠加高亮（不重画、不硬造）。非循环章按原图自身结构取高亮单位
   （s08 当前层、s13 当前队友……）。s10/s13 已有 `CUSTOM` 重画例外，可沿用或改进。
4. **数据来自受控微例**：模型回复脚本化（stub client），但 messages / 机制状态
   必须由 vendored 上游代码真实产生（`runtime.load(tag)` 拿到的 mod）。
   微例必须**离线、确定性**（不调真实 API；s16 默认 MockAgentRunner，保持）。
5. 帧数无上限（s01 约 15 页）；每页底部有标题 + 一句说明 + `i/n`。

已确认设计见 `docs/NEXT-figures.md`（不要重新讨论其中已定事项）。

## 插件契约（全部可选，缺省回退 figure_content.py 内置）

```python
# tools/figures/sNN.py
NODE_TEXT = {...}        # 覆盖本章语义节点 → 上游原图标签子串
STEP_NODES = [...]       # 仅 frames_steps 用；自己写 frames 时通常不需要
CUSTOM = {...}           # 覆盖本章左图重画配置（格式见 figure_content.CUSTOM）
PANEL_TITLE = "..."      # 右栏标题
ROW_LABEL = "步"         # 非 message 行的编号前缀（"工具 {}" / "认领" 等）
COUNT_LABEL = "..."      # 计数行标签

def micro(mod, sb):      # 覆盖本章受控微例（micro.py 的 mNN 同契约）
    ...                  # 返回 dict（含 steps/final/... 任意结构，frames 自取）
                         # mod = runtime.load(tag) 的真实上游模块；sb = 沙箱路径
                         # 需要更细粒度数据时在这里补抓（参考 m04 抓 hook 事件）

def frames(unit, data):  # 本章帧序列（核心工作）
    ...                  # data = 本微例输出；返回帧列表，格式见下

def build(tag, unit, frames):  # 可选：自定义整图（默认 figure_content.build；
    ...                        # s06 双面板默认 build_s06，可 import 复用）
```

帧格式（`figure_content.build` 消费）：

```python
{"active": ["l"],          # 本页高亮的语义节点 id（NODE_TEXT 的键）
 "title": "第 1 轮 · LLM 生成",
 "note": "提出一次工具调用",
 "count": 2,               # 计数行的真实数值（int）
 "rows": [("tool_use", "bash {\"command\": \"ls\"}"),   # (kind, text)
          ("detail", "└ 补充说明", {"clip": True, "total": 12345})]}
```

row kind：`tool_use` / `tool_result` / `text` → 编号 `message NN`；
`hook` → 编号 `hook · 事件名`（meta 里放 event）；`detail` → `└` 不编号；
其它（如 `tool`）→ 按 ROW_LABEL 编号。meta 可选 `{"clip": True, "total": N}`
（单行截断 +N 字符）；默认全文折行。

## 构建与验证（每个 tag 独立，可并行）

```bash
cd /root/notebooks/learn_harness
python3 -I tools/micro.py sNN            # 跑微例 → prerun/micro_sNN.json
python3 -I tools/figure_content.py sNN   # 画图 → images/od/sNN.svg（自动注入控件）
node tools/test_figures.mjs sNN          # 真浏览器：SMIL 时钟/控件/翻页
```

另需自检（写进报告）：
- `xml.etree.ElementTree.fromstring(svg)` 解析通过；帧数 = keyTimes 段数；
- 逐页列出「动作 → 高亮节点 → 右栏新增行」，确认一页一动作、只在变更页追加；
- 用 playwright 截图若干页（`svg.setCurrentTime(i*STEP)` 后截图，STEP=2.0），
  Read 截图确认高亮落在正确节点、文字不溢出。chromium 路径见 test_figures.mjs。
- 微例连跑两次输出一致（确定性）。

## 报告格式（最终消息）

1. grilling 轮次摘要（每轮问题 + 采纳的推荐答案）；
2. 帧清单：页号 → 动作 → 高亮节点 → 右栏新增；
3. 微例改动说明（补抓了哪些真实状态）；
4. 验证结果（test_figures 输出、截图结论、确定性）；
5. 需要主会话处理的共享文件改动（如有）。