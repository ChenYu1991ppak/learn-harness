# learn_harness

按 [shareAI-lab/learn-claude-code](https://github.com/shareAI-lab/learn-claude-code) 的顺序做成的 notebook 教材。
代码来自仓库 `s01`-`s03` 的 `code.py`（去掉 REPL 入口，函数体未改），图来自各章 `images/*.svg`，文字取自 `README.zh.md`。

| # | Notebook | 主题 | Harness 层 |
|---|---|---|---|
| s01 | [01_agent_loop.ipynb](01_agent_loop.ipynb) | Agent Loop | 循环 |
| s02 | [02_tool_use.ipynb](02_tool_use.ipynb) | Tool Use | 工具分发 |
| s03 | [03_permission.ipynb](03_permission.ipynb) | Permission | 权限 |
| s04 | [04_hooks.ipynb](04_hooks.ipynb) | Hooks | 扩展点 |
| s05 | [05_todo.ipynb](05_todo.ipynb) | TodoWrite | 规划 |
| s06 | [06_subagent.ipynb](06_subagent.ipynb) | Subagent | 委派 |

## 准备

```bash
pip install -r requirements.txt
cp .env.example .env   # 填 ANTHROPIC_API_KEY 和 MODEL_ID
```

各 notebook 会自动切换到 `sandbox/sNN/` 下运行，互不干扰。

## 文件说明

- `images/` — 仓库各章的原始 SVG（中文版）
- `refs/` — 仓库各章的 `README.zh.md` 原文，s02 的演练会把它当作"项目文档"来读
- `requirements.txt` / `.env.example` — 仓库原文件
