# 单文件教程 + vendored 上游，而不是每章一个 notebook

教程要在一场现场讲解里从头跑到尾，所以全部内容收进一个 `tutorial.ipynb`（17 个单元），每个单元只**显示**该章新增机制的关键代码片段，其余一概不显示——避免像旧版那样每章重贴前几章的工具与 hooks（旧版 markdown 占比从 41% 掉到 14%，就是这么来的）。但 s15 在 import 时用 `importlib` 加载 `../s09_memory/code.py`，s16 的 CLI 模式又加载 s15，s07/s15 还要求 cwd 里有上游根目录的 `skills/`：**这些章无法内联**。因此把上游固定在 `vendor/learn-claude-code/`（commit 见 `PINNED_COMMIT`），**所有单元都运行 vendored 的真实模块**，显示的片段则用断言校验它逐字出现在对应上游文件里。

## Considered Options

- **全内联**：真·单文件，但 s15 有 3346 行且跨文件依赖，内联等于重写，保真度丢失。
- **全 vendored 且只显示 import**：能跑，但听众看不到机制实现，与"代码要有"冲突。
- **自建共享内核 + 内联实现**：递增漂亮，但内核是我们的重写，与上游形状不同，读者对照时会困惑。
- **显示逐字片段 + 运行 vendored（选中）**：看到的即上游原文，跑的是上游本体，单元代码量最小，跨文件依赖可解析。

## Consequences

- `vendor/` 是只读参照，**不要改它**；s16 会往自己目录写 `.runtime/`，运行时需重定向或接受该产物。
- 每个单元开跑前必须 `chdir` 到该单元沙箱再 import：上游模块在 import 时绑定 `WORKDIR = Path.cwd()`，且 `sys.modules` 缓存意味着重复 import 不会重新绑定。
- 显示的片段与运行的模块是两处对象，靠"片段 ⊂ 上游源码"的断言保证一致；升级上游时断言会先失败，这是有意的。
- 真跑版与预跑版由同一份源生成，只差一个开关与一份结果数据，避免两份内容漂移。
- 升级上游 = 换 `PINNED_COMMIT` 并重新核对片段断言。
- **画图不进教程代码**：机制动画由 open-design 绘制（`tools/render_od_anim.py` 驱动，
  产物 `images/od/sNN.svg`，纯 SMIL），本地备用生成器是 `tools/make_figures.py`；
  notebook 只用 markdown 引用，同时保留上游原图。环境/加载/记录等脚手架同理移到
  `runtime.py`，实验体移到 `experiments.py`，notebook 首格四行、其余代码格只剩调用与打印。
  这样代码格里剩下的全是 harness 原理本身。
