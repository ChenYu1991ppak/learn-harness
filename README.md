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
每单元的分钟数与主线/支线标记见 [SCRIPT.md](SCRIPT.md)。

## 每个单元的节拍

机制一句话 → **机制动画**（构建时从真实轨迹烘成的 SVG，自动循环）→ 关键代码（逐字取自上游，标了文件与行号）→ 现场演示 → **消融实验**（关掉这一个机制，用代码算出指标差异）→ 一行结论。

教程的代码格里**没有任何画图或脚手架代码**：动画在 `tools/make_figures.py` 里生成，环境/加载/记录在 `runtime.py`，实验体在 `experiments.py`。notebook 首格四行，其余代码格只有上游 harness 原文、一行实验调用、几行结果打印（全部代码格合计约 200 行）。

## 目录

```
tutorial.ipynb / tutorial-prerun.ipynb   教程本体
SCRIPT.md            讲者稿件（分钟数、主线/支线、演示提示）
GLOSSARY.md          术语表：章节/单元/机制/轨迹/机制图/消融实验
docs/adr/            架构决定记录
vendor/learn-claude-code/   上游固定 commit（见 PINNED_COMMIT），只读参照
refs/                上游各章 README.zh.md；pilot/ 是归档的旧版分章 notebook
images/              上游 SVG；anim/ 是从真实轨迹生成的机制动画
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
