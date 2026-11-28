"""Drive open-design to render mechanism animations as standalone SMIL SVGs."""
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import od_client as od

PROJECT = "agent-harness-anim"
ROOT = pathlib.Path(__file__).resolve().parent.parent
SPEC_FILE = ROOT / "prerun" / "anim_spec.json"
SPEC = json.loads(SPEC_FILE.read_text()) if SPEC_FILE.exists() else {}

PROMPT = """读 spec/{tag}.json，产出文件 {tag}.svg。

这是一张**独立的机制动画 SVG**，要能直接放进 Jupyter notebook 的 markdown 里用 <img> 引用并自动播放。

硬性要求：
1. 纯 SVG，动画用 **SMIL**（<animate>），不要用 JavaScript、不要用 CSS @keyframes——
   因为 <img> 标签里脚本不执行、外部 CSS 不加载，只有 SMIL 会动。
2. viewBox="0 0 760 {height}"，白色背景，字体栈 system-ui,'Noto Sans CJK SC','PingFang SC',sans-serif。
3. 节点与连线严格按 spec 里的 nodes/edges 坐标画，不要改布局。
   节点圆角矩形 rx=9，底色 #f8fafc、描边 #cbd5e1；
   高亮态另画一层同样的矩形，填充 #dbeafe、描边 #2563eb，用 opacity 动画切换。
4. 帧序严格按 spec.steps：第 i 步点亮 active 里的节点；
   一条边只有当两个端点都在 active 里时才高亮。
   每步 1.6 秒，整段循环（repeatCount="indefinite"），
   calcMode="discrete"，keyTimes 与 values 都是 n+1 项。
5. 底部字幕区：每步一句 note，同一时刻只显示当前步那句（opacity 动画）。
   右下角显示 "i/n"。顶部左侧写标题，右侧写 "帧序来自真实运行"。
6. 中文字幕超过 62 字就截断加省略号，避免超出 760 宽度。

只产出 {tag}.svg 一个文件，不要产出 HTML、不要写解释文档。"""


def height_for(tag):
    return max(n["y"] + n["h"] for n in SPEC[tag]["nodes"]) + 78


def run(tags):
    for tag in tags:
        od.call("write_file", {"project": PROJECT, "path": f"spec/{tag}.json",
                               "content": json.dumps(SPEC[tag], ensure_ascii=False, indent=1)})
        r = json.loads(od.call("start_run", {
            "project": PROJECT, "skill": "motion-design",
            "prompt": PROMPT.format(tag=tag, height=height_for(tag))}))
        rid = r.get("runId") or r.get("run", {}).get("id")
        print(f"{tag}: run {rid}", flush=True)
        # 编排器可能派生后续 run，所以等产物文件出现，而不是等第一个 run 终止
        target = pathlib.Path(f"/app/open-design/.od/projects/{PROJECT}/{tag}.svg")
        # 产物可能已存在（重画场景），必须等 mtime 变化，否则会立刻误判成功
        before = target.stat().st_mtime if target.exists() else 0
        for i in range(180):
            time.sleep(10)
            if target.exists() and target.stat().st_size > 500 and target.stat().st_mtime > before:
                print(f"{tag}: ok ({target.stat().st_size}B, {10*(i+1)}s)", flush=True)
                break
        else:
            print(f"{tag}: TIMEOUT no artifact", flush=True)


if __name__ == "__main__":
    run(sys.argv[1:] or ["s01"])


def export_spec():
    """从真实轨迹导出布局与帧序，供 open-design 绘制。"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("bt", ROOT / "tools" / "build_tutorial.py")
    bt = importlib.util.module_from_spec(spec)
    sys.modules["bt"] = bt
    spec.loader.exec_module(bt)
    sys.path.insert(0, str(ROOT / "tools"))
    import make_figures as mf
    data = {}
    for u in bt.UNITS:
        steps = mf.steps_for(u)
        data[u["tag"]] = {
            "title": u["title"], "mechanism": u["mechanism"],
            "nodes": [{"id": n[0], "label": n[1], "x": n[2], "y": n[3],
                       "w": n[4], "h": n[5]} for n in u["layout"]["nodes"]],
            "edges": [[a, b] for a, b in u["layout"]["edges"]],
            "steps": [{"active": ids, "note": note} for ids, note in steps],
        }
    SPEC_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    print("written", SPEC_FILE)
