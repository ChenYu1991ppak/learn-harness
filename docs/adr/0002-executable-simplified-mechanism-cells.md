# 机制代码格＝可执行精简版，demo/消融真调用它（修订 0001 的"显示逐字 + 运行 vendored"）

## Context

0001 选择"显示逐字片段 + 运行 vendored 模块"。实际使用中暴露三个问题：
机制代码只以 `show_code(...)` 一行的**纯文本输出**出现，cell 源码里看不到代码（被感知为"折叠"）；
显示的片段与真正运行的模块是两处对象，读者无法确认"看到的就是跑到的"；
逐字整段包含大量与本章机制无关的累积代码，不够简洁。

用户要求：代码不折叠、直接展示在 cell 中；代码要体现机制图；保持简洁易解读；
以 learn-claude-code（vendored 同源）为底**简化与本章机制无关的代码**；
真 code cell 必须**可执行**，且章末示例/消融**真正调用前面 cell 构建的入口**。

## Decision

- 每章一个**真 code cell**（tag=`mechanism`），源码为上游的**可执行精简版**：保留本章机制的符号名与逻辑骨架，
  删除无关工具/分支/boilerplate；类方法去缩进为顶层 def；首行 provenance 注释指向上游文件与行号。
- `client`/`MODEL` 由 `runtime` 作为共享脚手架提供，机制格不重复建连接。
- demo/消融正文回到 notebook cell（tag=`experiment`），直接调用机制格定义的入口；
  轨迹用 `record(sys.modules["__main__"])` 包裹 notebook 全局对象录制。
- **放宽逐字断言**：不再要求"展示代码 ⊂ 上游源码"；改为 provenance 注释 + 关键符号/调用与上游一致。
  `excerpt()` 的逐字校验仅保留给仍需逐字参照的场合。
- 放映版 HTML 改按 tag 隐藏 input（`experiment`/`hide-input`），机制代码格在三种产物中都直接可见。

## Considered Options

- 维持 0001（逐字 + vendored）：看不到可执行代码、看到≠跑到，违背本轮要求。
- markdown ```python 围栏：可见但不执行，demo 仍调 vendored，看到≠跑到。
- 精简版 + demo 真调用（选中）：看到＝跑到，简洁，且与机制图同源。

## Consequences

- 精简版是"移除无关代码"而非重写；关键行为（轮数/工具序列/文件产出/闸门判定）须与上游一致，作为回归标准。
- 架构改后 `prerun/results.json` 需用新代码路径真跑重录一次，再执行预跑版与导出。
- `vendor/` 仍只读参照；升级上游时核对精简版关键符号与 provenance 行号。
- 机制格与图的高亮节点对应关系用代码外一句旁注（`CODE_FIG`）标明，不在代码内插注释。