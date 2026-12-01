"""验证拆分结果：静态逐字 diff + 载入链冒烟 + 零 API 格真跑。

契约（与用户确认）：
- 消融整体移除（14 代码格 + 14 结论 markdown + s03 引言行）；标题格/读前须知最小改写。
- s06：run_subagent 消息显示（channel="sub"）+ 演示格 message_columns() 两栏。
- s08：机制格按机制图左栏展开 9 格（s08_split）。
- 全部机制格注入关键逻辑注释（chapter_comments + comments/sNN.py）。
- 其余格 source 与输出逐字保留。

用法：cd learn_harness && python3 tools/verify_split.py
退出码非 0 表示有硬失败；输出对比差异单独列出（时间戳类软差异人工判断）。
"""
import ast
import contextlib
import io
import json
import linecache
import os
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # Jupyter 的 cwd 在 sys.path 里；-I 运行时手动补齐
sys.path.insert(0, str(ROOT / "tools"))
import split_tutorial as st  # noqa: E402  复用同一套改写函数/DROP 集，避免两份逻辑
import s08_split as s08s  # noqa: E402
import chapter_comments as cc  # noqa: E402
import chapter_prompts as cp  # noqa: E402

TAGS = [f"s{i:02d}" for i in range(1, 18)]
MECH = st.MECH
# 零 API 演示格（消融已整体移除），按章内原序真跑
RUN = {
    "s08": [66], "s10": [84], "s11": [93], "s12": [102], "s13": [111],
    "s14": [120], "s16": [138], "s17": [147, 153],
}

orig = json.loads((ROOT / "tutorial.ipynb").read_text())["cells"]
STEMS = {p.name[:3]: p.name for p in (ROOT / "vendor" / "learn-claude-code").iterdir()
         if p.is_dir() and p.name[:2] in ("s0", "s1")}
splits = {t: json.loads((ROOT / f"{STEMS[t]}.ipynb").read_text())["cells"] for t in TAGS}
src = lambda c: "".join(c["source"])
failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL:", msg)


# ---------- 变换契约：原格 → 最终 source ----------
MECH_REWRITES = {46: st.rewrite_s06_mech, 73: st.rewrite_s09_mech}


def final_mech(i):
    tag = cc.MECH_TAG[i]
    base = MECH_REWRITES[i](src(orig[i])) if i in MECH_REWRITES else src(orig[i])
    if tag != "s09":  # s09 提示词已经 rewrite 中文化
        base = cp.inject(tag, base)
    return cc.inject(tag, base)


TRANSFORMED = {
    0: ("s01", st.rewrite_title(src(orig[0]))),
    2: ("s01", st.rewrite_readme(src(orig[2]))),
    19: ("s03", st.rewrite_s03_heading(src(orig[19]))),
    48: ("s06", st.rewrite_s06_demo(src(orig[48]))),
    75: ("s09", st.rewrite_s09_demo(src(orig[75]))),
}
for i in MECH:
    if i != 64:
        TRANSFORMED[i] = (cc.MECH_TAG[i], final_mech(i))
EXPANDED = {64: ("s08", [cp.inject("s08", p, partial=True) for p in s08s.split(src(orig[64]))])}  # 一格 → 多格

# ---------- 1. 静态 ----------
def stream_text(cell):
    return "".join(
        "".join(o.get("text", [])) for o in cell.get("outputs", [])
        if o.get("output_type") == "stream" and o.get("name") == "stdout"
    )


# 消融格必须彻底消失
for i in sorted(st.DROP):
    hits = [t for t in TAGS if any(src(c) == src(orig[i]) for c in splits[t])]
    check(not hits, f"应删除的原格 {i} 仍出现在 {hits}")

# 变换格：与同一套变换函数的输出逐字一致，恰命中一次
for i, (t, want) in TRANSFORMED.items():
    hits = [tt for tt in TAGS if any(src(c) == want for c in splits[tt])]
    check(hits == [t], f"原格 {i} 的变换版命中 {hits}（应 ['{t}']）")

# 展开格：每个片段在对应文件恰命中一次
for i, (t, pieces) in EXPANDED.items():
    for k, piece in enumerate(pieces):
        hits = [tt for tt in TAGS if any(src(c) == piece for c in splits[tt])]
        check(hits == [t], f"原格 {i} 展开片段 {k} 命中 {hits}（应 ['{t}']）")

# 其余格：逐字命中恰一次（输出经用户批准的全量真跑刷新，不再与原输出比对；
# 行为正确性由冒烟＋零 API 回归＋全量执行结果证明）
for i, oc in enumerate(orig):
    if i in (1,) or i in TRANSFORMED or i in EXPANDED or i in st.DROP:
        continue
    hits = [(t, j) for t in TAGS for j, c in enumerate(splits[t]) if src(c) == src(oc)]
    check(len(hits) == 1, f"原格 {i} 在拆分文件中命中 {len(hits)} 次（应 1）")

# 脚手架格：17 个文件各一份
for t in TAGS:
    check(any(src(c) == src(orig[1]) for c in splits[t]), f"{t} 缺脚手架格")

# 机制标签：每文件至少一个，全体 source 与变换契约一致
mech_by_tag = {}
for t in TAGS:
    tagged = [c for c in splits[t] if "mechanism" in c.get("metadata", {}).get("tags", [])]
    check(len(tagged) >= 1, f"{t} 没有机制格")
    if tagged:
        mech_by_tag[t] = tagged
expected_mech = [TRANSFORMED[i][1] for i in MECH if i != 64] + EXPANDED[64][1]
check(sorted(src(c) for cs in mech_by_tag.values() for c in cs) == sorted(expected_mech),
      "机制格集合与变换契约不一致")

# 章内格序：映射回原序号须严格递增（脚手架副本/载入格除外）
orig_index = {}
for i, oc in enumerate(orig):
    if i not in TRANSFORMED:
        orig_index.setdefault(src(oc), i)
transformed_index = {s: i for i, (t, s) in TRANSFORMED.items()}
expanded_index = {piece: i for i, (t, pieces) in EXPANDED.items() for piece in pieces}
for t in TAGS:
    seq = []
    for c in splits[t]:
        s = src(c)
        if s == src(orig[1]) and t != "s01":
            continue
        if s.startswith("# 载入前序章节"):
            continue
        if s in transformed_index:
            seq.append(transformed_index[s])
            continue
        if s in expanded_index:
            seq.append(expanded_index[s])
            continue
        check(s in orig_index, f"{t} 出现无法映射回原文件的格")
        if s in orig_index:
            seq.append(orig_index[s])
    check(seq == sorted(seq), f"{t} 格序被打乱: {seq}")

print(f"静态检查完成，累计失败 {len(failures)}")

# ---------- 2+3. 冒烟 + 零 API 真跑 ----------
def defined_names(cell_src):
    names = set()
    for node in ast.parse(cell_src).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for tg in node.targets:
                if isinstance(tg, ast.Name):
                    names.add(tg.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                names.add((a.asname or a.name).split(".")[0])
    return names


@contextlib.contextmanager
def main_namespace():
    """让 record(sys.modules['__main__']) 看到被 exec 的命名空间，与 Jupyter 一致。"""
    fake = types.ModuleType("__main__")
    real = sys.modules["__main__"]
    sys.modules["__main__"] = fake
    try:
        yield fake.__dict__
    finally:
        sys.modules["__main__"] = real


def exec_cell(cell_src, name, g):
    """像 IPython 一样 exec：登记 linecache，inspect.getsource 可用。"""
    linecache.cache[name] = (len(cell_src), None, cell_src.splitlines(keepends=True), name)
    exec(compile(cell_src, name, "exec"), g)


os.chdir(ROOT)
soft_diffs = []
for t in TAGS:
    with main_namespace() as g:
        cells = splits[t]
        scaff = next(c for c in cells if src(c) == src(orig[1]))
        mechs = mech_by_tag[t]
        loader = next((c for c in cells if src(c).startswith("# 载入前序章节")), None)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                exec_cell(src(scaff), f"{t}:scaff", g)
                if loader:
                    exec_cell(src(loader), f"{t}:loader", g)
                for k, mc in enumerate(mechs):
                    exec_cell(src(mc), f"{t}:mech{k}", g)
            expected_names = set().union(*(defined_names(src(mc)) for mc in mechs))
            missing = expected_names - set(g)
            check(not missing, f"{t} 载入链后缺符号: {sorted(missing)}")
            print(f"{t} 冒烟 OK（{len(mechs)} 个机制格，定义 {len(expected_names)} 个符号）")
        except Exception as e:
            check(False, f"{t} 冒烟异常: {type(e).__name__}: {e}")
            continue
        for i in RUN.get(t, []):
            oc = orig[i]
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    exec_cell(src(oc), f"orig:{i}", g)
                # Jupyter 外 display(HTML(...)) 回退为 stdout repr；Jupyter 里是 display_data，剔除后再比
                got = "\n".join(l for l in buf.getvalue().splitlines()
                                if l.strip() != "<IPython.core.display.HTML object>")
                want = stream_text(oc)
                if got.rstrip() == want.rstrip():
                    print(f"  格 {i} 真跑 OK，输出与原保存一致")
                else:
                    soft_diffs.append((t, i, want, got))
                    print(f"  格 {i} 真跑完成，输出与原保存有差异（见末尾）")
            except Exception as e:
                check(False, f"{t} 格 {i} 真跑异常: {type(e).__name__}: {e}")

print("\n========== 结果 ==========")
print("硬失败:", len(failures))
for f in failures:
    print(" -", f)
print("输出软差异:", len(soft_diffs))
for t, i, want, got in soft_diffs:
    print(f"--- {t} 格 {i} ---\n原保存:\n{want[:800]}\n新跑:\n{got[:800]}")
sys.exit(1 if failures else 0)