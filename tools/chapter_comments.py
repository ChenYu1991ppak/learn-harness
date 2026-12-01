"""各章机制格关键逻辑注释：整行锚点注入，代码逻辑逐字保留。

每章一个 comments/sNN.py，导出 PAIRS = [(anchor, comment), …]：
- anchor：机制格源码中的完整一行（含末尾换行），整行精确匹配、恰命中一次
- comment：插在 anchor 行之前的一行或多行注释（含末尾换行），缩进与 anchor 行一致
s06 的锚点针对 rewrite_s06_mech 之后的源码；s08 走独立的 s08_split.py。
"""
import importlib
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

MECH_TAG = {7: "s01", 14: "s02", 21: "s03", 30: "s04", 39: "s05", 46: "s06",
            55: "s07", 64: "s08", 73: "s09", 82: "s10", 91: "s11", 100: "s12",
            109: "s13", 118: "s14", 127: "s15", 136: "s16", 145: "s17"}


def inject(tag, src):
    lines = src.splitlines(keepends=True)
    mod = importlib.import_module(f"comments.{tag}")
    for anchor, comment in mod.PAIRS:
        hits = [i for i, ln in enumerate(lines) if ln == anchor]
        assert len(hits) == 1, f"{tag} 锚点整行命中 {len(hits)} 次（应 1）: {anchor[:70]!r}"
        assert comment.endswith("\n"), f"{tag} 注释须以换行结尾: {comment[:50]!r}"
        lines[hits[0]:hits[0]] = [comment]
    out = "".join(lines)
    compile(out, f"{tag}:commented", "exec")  # 注释不得破坏语法
    return out