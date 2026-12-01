"""单章注释自检：python3 -I tools/comments/_check.py sNN

校验 comments/sNN.py 的 PAIRS：锚点整行唯一、注释缩进一致、注入后语法可编译。
s06 自动先套用 rewrite_s06_mech。全部通过打印 OK 与注释条数。
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import chapter_comments as cc  # noqa: E402
import chapter_prompts as cp  # noqa: E402
import s08_split as s08s  # noqa: E402

tag = sys.argv[1]
idx = {v: k for k, v in cc.MECH_TAG.items()}[tag]
nb = json.loads((ROOT / "tutorial.ipynb").read_text())
src = "".join(nb["cells"][idx]["source"])
import split_tutorial as st  # noqa: E402
if tag == "s06":
    src = st.rewrite_s06_mech(src)
elif tag == "s09":
    src = st.rewrite_s09_mech(src)

if tag == "s08":
    pieces = [cp.inject("s08", p, partial=True) for p in s08s.split(src)]
    print(f"OK s08: {len(pieces)} 格翻译后语法通过（注释在 s08_split 内）")
    sys.exit(0)

if tag != "s09":  # s09 提示词已经 rewrite 中文化
    src = cp.inject(tag, src)

mod = __import__(f"comments.{tag}", fromlist=["PAIRS"])
for anchor, comment in mod.PAIRS:
    assert anchor.endswith("\n"), f"anchor 须含末尾换行: {anchor[:60]!r}"
    a_indent = len(anchor) - len(anchor.lstrip())
    for cl in comment.splitlines():
        if cl.strip():
            assert cl.lstrip().startswith("#"), f"注释行须是 # 注释: {cl[:60]!r}"
            assert (len(cl) - len(cl.lstrip())) == a_indent, \
                f"注释缩进 {len(cl) - len(cl.lstrip())} ≠ 锚点缩进 {a_indent}: {cl[:60]!r}"

out = cc.inject(tag, src)
print(f"OK {tag}: {len(mod.PAIRS)} 条注释，注入后 {len(out)} 字符，语法通过")