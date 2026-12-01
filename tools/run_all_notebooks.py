"""全量真跑 17 个章节 notebook（用户批准），原地刷新输出。

用法：cd learn_harness && python3 -I tools/run_all_notebooks.py
--allow-errors：失败格保留在输出里便于定位；逐章报告 OK/ERRORS。
"""
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
STEMS = {p.name[:3]: p.name for p in (ROOT / "vendor" / "learn-claude-code").iterdir()
         if p.is_dir() and p.name[:2] in ("s0", "s1")}
tags = [f"s{i:02d}" for i in range(1, 18)]
failed = []
for t in tags:
    p = ROOT / f"{STEMS[t]}.ipynb"
    r = subprocess.run(
        ["jupyter", "nbconvert", "--to", "notebook", "--execute", "--inplace",
         "--allow-errors", "--ExecutePreprocessor.timeout=600", str(p)],
        capture_output=True, text=True, cwd=ROOT)
    nb = json.loads(p.read_text())
    errs = [(i, o.get("ename"), str(o.get("evalue"))[:120])
            for i, c in enumerate(nb["cells"])
            for o in c.get("outputs", []) if o.get("output_type") == "error"]
    if errs or r.returncode != 0:
        failed.append(t)
        print(t, "ERRORS", errs, "rc=", r.returncode, flush=True)
    else:
        print(t, "OK", flush=True)
print("FAILED:", failed or "无")
sys.exit(1 if failed else 0)