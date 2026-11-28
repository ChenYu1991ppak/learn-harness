#!/usr/bin/env bash
# 正确的刷新顺序。顺序错了会导致 notebook 里嵌着上一轮的图。
#
#   1. 真跑一遍 tutorial.ipynb        —— 记录轨迹到 prerun/results.json
#   2. 用这份轨迹重画所有机制图        —— 图与轨迹对齐
#   3. 执行 tutorial-prerun.ipynb     —— 读存好的结果，不产生新轨迹，嵌入新图
#   4. 导出 HTML
#
# 注意：真跑版 notebook 里嵌的是**它自己那次运行之前**的图。
# 现场演示时图会和本次运行的轮数略有出入（调模型的单元轮数本就不固定）；
# 对外分发用的 prerun 版与 HTML 始终一致。
set -euo pipefail
cd "$(dirname "$0")/.."

echo "[1/4] 真跑 tutorial.ipynb ..."
python3 -I -m nbconvert --to notebook --execute --inplace \
  --ExecutePreprocessor.timeout=1800 tutorial.ipynb

echo "[2/4] 重画机制图 ..."
python3 -I tools/make_figures.py
python3 -I tools/make_loop_figure.py

echo "[3/4] 执行 prerun 版 ..."
python3 -I -m nbconvert --to notebook --execute --inplace \
  --ExecutePreprocessor.timeout=600 tutorial-prerun.ipynb

echo "[4/4] 导出 HTML ..."
python3 -I tools/export_html.py

echo "完成。"
