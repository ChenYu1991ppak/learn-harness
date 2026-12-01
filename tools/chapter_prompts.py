"""各章机制格提示词中文化：精确块替换，功能约束逐字保留。

每章一个 prompts/sNN.py，导出 PAIRS = [(old, new), …]：
- old：机制格源码中的精确片段（可跨行），count==1 断言
- new：中文译文。工具名/参数名/JSON 键/枚举值/被代码解析的标记串
  （<persisted-output>、Full output:、[Earlier tool result saved at …]、
  [N messages archived at …]、ok/reason/impossible 等）保持英文。
管线顺序：rewrite → 本模块翻译 → 注释注入（注释锚点落在被翻译行上的，
由注释模块同步修正）。s09 已经 rewrite_s09_mech 中文化，PAIRS 为空。
"""
import importlib
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))


def inject(tag, src, partial=False):
    """整格注入要求每对恰命中一次；partial=True 用于逐格注入（s08），
    跳过不属于当前格的对（count==0），命中仍须恰一次。"""
    mod = importlib.import_module(f"prompts.{tag}")
    for old, new in mod.PAIRS:
        n = src.count(old)
        if partial and n == 0:
            continue
        assert n == 1, f"{tag} 提示词片段命中 {n} 次（应 1）: {old[:70]!r}"
        src = src.replace(old, new)
    compile(src, f"{tag}:prompts", "exec")
    return src