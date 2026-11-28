#!/usr/bin/env python3
"""导出两份 HTML：放映版（隐藏代码）与讲义版（带代码）。

用预跑版导出，这样 HTML 里带着真实输出，离线也能看。
"""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)
SRC = ROOT / "tutorial-prerun.ipynb"

jobs = [
    (["--TemplateExporter.exclude_input=True"], "tutorial.html", "放映版：隐藏代码，只看图与输出"),
    ([], "tutorial-full.html", "讲义版：带代码，课后对照上游"),
]
for extra, name, desc in jobs:
    cmd = [sys.executable, "-m", "nbconvert", "--to", "html", "--embed-images", *extra,
           "--output", name, "--output-dir", str(OUT), str(SRC)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        print(r.stderr[-800:])
        sys.exit(r.returncode)
    print(f"{name:22} {desc}")
print("导出完成:", OUT)
