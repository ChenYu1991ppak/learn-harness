#!/usr/bin/env bash
# 刷新顺序（全真跑，只有一份 tutorial.ipynb）：
#   1. 重新生成 notebook 结构（机制格/示例/消融/旁注）
#   2. 受控微例 + 机制图（图先于真跑，notebook 才嵌到新图）
#   3. 真跑 tutorial.ipynb（直接 _run()，可见 chdir 沙箱）
set -euo pipefail
cd "$(dirname "$0")/.."

echo "[1/3] 生成 notebook ..."
python3 -I tools/build_tutorial.py

echo "[2/3] 受控微例 + 机制图 ..."
python3 -I tools/micro.py
python3 -I tools/figure_content.py

echo "[3/3] 真跑 tutorial.ipynb ..."
python3 -I -m nbconvert --to notebook --execute --inplace \
  --ExecutePreprocessor.timeout=1800 tutorial.ipynb

echo "完成。"
