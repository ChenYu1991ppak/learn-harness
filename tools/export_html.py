#!/usr/bin/env python3
"""导出两份 HTML：放映版与讲义版。

用真跑版导出，HTML 里带着真实运行输出。
放映版不再全局隐藏 input：机制代码格（tag=mechanism）要直接可见，
只隐藏实验格（tag=experiment）与纯调用格（tag=hide-input）的 input。
"""
import pathlib
import sys

from nbconvert import HTMLExporter
from nbconvert.preprocessors import TagRemovePreprocessor
from traitlets.config import Config

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)
SRC = ROOT / "tutorial.ipynb"

HIDE = {"experiment", "hide-input"}


def export(name, desc, hide):
    c = Config()
    c.HTMLExporter.embed_images = True
    if hide:
        c.TagRemovePreprocessor.remove_input_tags = set(HIDE)
    exporter = HTMLExporter(config=c)
    if hide:
        exporter.register_preprocessor(TagRemovePreprocessor, enabled=True)
    body, _ = exporter.from_filename(str(SRC))
    (OUT / name).write_text(body)
    print(f"{name:22} {desc}")


export("tutorial.html", "放映版：机制代码可见，隐藏实验格 input", hide=True)
export("tutorial-full.html", "讲义版：带全部代码，课后对照上游", hide=False)
print("导出完成:", OUT)