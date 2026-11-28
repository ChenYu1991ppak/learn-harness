#!/usr/bin/env python3
"""给 open-design 产出的 SMIL SVG 注入翻页控件。

同一个文件两种用法：
  <img src=...>     脚本被忽略 → 照常自动循环（导出/打印用）
  <iframe srcdoc=...> 脚本生效 → ◀ ▶ 单步、暂停/播放

驱动的是 SVG 自己的 SMIL 时钟（pauseAnimations / setCurrentTime），
不改动画数据，所以帧序仍与真实轨迹一致。
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
OD = ROOT / "images" / "od"
# 从帧生成器读步长，避免两边各写一个数字而错位
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
try:
    from make_figures import STEP as STEP_SECONDS
except Exception:
    STEP_SECONDS = 1.7

CONTROLS = """<script type="text/javascript">
(function(){
  // srcdoc 按 HTML 解析，documentElement 是 html 元素而非 svg
  var svg = document.querySelector('svg');
  if (!svg || !svg.getCurrentTime) { return; }
  var STEP = __STEP__;
  var n = __N__;
  var total = n * STEP;
  var playing = true;
  var ns = "http://www.w3.org/2000/svg";

  var bar = document.createElementNS(ns, "g");
  bar.setAttribute("id", "od-controls");
  var vb = (svg.getAttribute("viewBox") || "0 0 760 320").split(/\\s+/).map(Number);
  var W = vb[2], H = vb[3];
  svg.setAttribute("viewBox", "0 0 " + W + " " + (H + 40));
  var bg = document.createElementNS(ns, "rect");
  bg.setAttribute("x", 0); bg.setAttribute("y", H);
  bg.setAttribute("width", W); bg.setAttribute("height", 40);
  bg.setAttribute("fill", "#f8fafc");
  bar.appendChild(bg);

  function mk(x, label, act){
    var g = document.createElementNS(ns, "g");
    g.setAttribute("style", "cursor:pointer");
    var r = document.createElementNS(ns, "rect");
    r.setAttribute("x", x); r.setAttribute("y", H + 8);
    r.setAttribute("width", 62); r.setAttribute("height", 24);
    r.setAttribute("rx", 6); r.setAttribute("fill", "#ffffff");
    r.setAttribute("stroke", "#cbd5e1");
    var t = document.createElementNS(ns, "text");
    t.setAttribute("x", x + 31); t.setAttribute("y", H + 24);
    t.setAttribute("text-anchor", "middle");
    t.setAttribute("font-size", "12"); t.setAttribute("fill", "#334155");
    t.textContent = label;
    g.appendChild(r); g.appendChild(t);
    g.addEventListener("click", act);
    bar.appendChild(g);
    return t;
  }

  function idx(){ return Math.floor((svg.getCurrentTime() % total) / STEP); }
  function jump(d){
    var i = (idx() + d + n) % n;
    svg.setCurrentTime(i * STEP + 0.01);
  }
  mk(12, "\\u25C0 \\u4E0A\\u4E00\\u6B65", function(){ svg.pauseAnimations(); playing=false; playBtn.textContent="\\u25B6 \\u64AD\\u653E"; jump(-1); });
  mk(82, "\\u4E0B\\u4E00\\u6B65 \\u25B6", function(){ svg.pauseAnimations(); playing=false; playBtn.textContent="\\u25B6 \\u64AD\\u653E"; jump(1); });
  var playBtn = mk(152, "\\u23F8 \\u6682\\u505C", function(){
    if (playing){ svg.pauseAnimations(); playing=false; playBtn.textContent="\\u25B6 \\u64AD\\u653E"; }
    else { svg.unpauseAnimations(); playing=true; playBtn.textContent="\\u23F8 \\u6682\\u505C"; }
  });
  var pos = document.createElementNS(ns, "text");
  pos.setAttribute("x", W - 14); pos.setAttribute("y", H + 24);
  pos.setAttribute("text-anchor", "end");
  pos.setAttribute("font-size", "12"); pos.setAttribute("fill", "#94a3b8");
  bar.appendChild(pos);
  svg.appendChild(bar);
  setInterval(function(){ pos.textContent = (idx() + 1) + " / " + n; }, 200);
})();
</script>"""


def inject(path: pathlib.Path) -> bool:
    s = path.read_text()
    if "od-controls" in s:
        return False
    kt = re.findall(r'keyTimes="([^"]+)"', s)
    if not kt:
        raise ValueError(f"{path.name}: 没有 SMIL keyTimes，无法确定步数")
    n = len(kt[0].split(";")) - 1
    script = CONTROLS.replace("__STEP__", str(STEP_SECONDS)).replace("__N__", str(n))
    s = s.replace("</svg>", script + "\n</svg>")
    path.write_text(s)
    return True


if __name__ == "__main__":
    tags = sys.argv[1:] or sorted(p.stem for p in OD.glob("*.svg"))
    for tag in tags:
        p = OD / f"{tag}.svg"
        changed = inject(p)
        print(f"{tag}: {'注入控件' if changed else '已有控件'}")
