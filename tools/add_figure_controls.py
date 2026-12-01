#!/usr/bin/env python3
"""给 open-design 产出的 SMIL SVG 注入翻页控件，并统一左栏布局。

同一个文件两种用法：
  <img src=...>     脚本被忽略 → 照常自动循环（导出/打印用）
  <iframe srcdoc=...> 脚本生效 → ◀ ▶ 单步、暂停/播放，键盘 ←/→/空格

左栏布局（注入期静态重排，全部元素都在左图宽度内，从上到下）：
  ① 机制图（顶对齐 y=88）→ ② 控件条（◀ ▶ ⏸ + 页码）→ ③ 步骤字幕（按左栏宽折行）
  → ④ 分段进度条。原整幅图底部的全宽字幕带/分隔线移除，viewBox 高度收缩到
  max(左栏堆叠底部, 右栏面板底部) + 边距；右栏面板位置尺寸不变。
控件条驱动 SVG 自己的 SMIL 时钟（pauseAnimations / setCurrentTime），
不改动画数据，所以帧序仍与真实轨迹一致。
"""
import html as _html
import math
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

TOP = 88          # 内容区起点（与 figure_content.py 一致）
BAR_H = 40        # 控件条高
CAP_GAP = 12      # 控件条 → 字幕间距
TITLE_LH = 18     # 字幕标题行高（字号 13.5）
NOTE_LH = 16      # 字幕说明行高（字号 12）
PROG_GAP = 10     # 字幕 → 进度条间距
BOTTOM_PAD = 24   # 收缩后画布底部边距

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
  // 控件条位置由注入期静态算好（左图顶对齐 + 底卡高度），与字幕/进度条同源
  var ctrlX = __CX__, ctrlW = __CW__, ctrlY = __CY__;

  var bar = document.createElementNS(ns, "g");
  bar.setAttribute("id", "od-controls");
  var bg = document.createElementNS(ns, "rect");
  bg.setAttribute("x", ctrlX); bg.setAttribute("y", ctrlY);
  bg.setAttribute("width", ctrlW); bg.setAttribute("height", 40);
  bg.setAttribute("fill", "#f8fafc");
  bar.appendChild(bg);

  function mk(x, label, act){
    var g = document.createElementNS(ns, "g");
    g.setAttribute("style", "cursor:pointer");
    var r = document.createElementNS(ns, "rect");
    r.setAttribute("x", x); r.setAttribute("y", ctrlY + 8);
    r.setAttribute("width", 62); r.setAttribute("height", 24);
    r.setAttribute("rx", 6); r.setAttribute("fill", "#ffffff");
    r.setAttribute("stroke", "#cbd5e1");
    var t = document.createElementNS(ns, "text");
    t.setAttribute("x", x + 31); t.setAttribute("y", ctrlY + 24);
    t.setAttribute("text-anchor", "middle");
    t.setAttribute("font-size", "12"); t.setAttribute("fill", "#334155");
    t.textContent = label;
    g.appendChild(r); g.appendChild(t);
    g.addEventListener("click", act);
    bar.appendChild(g);
    return t;
  }

  function idx(){ return Math.floor((svg.getCurrentTime() % total) / STEP); }
  function jump(d){ var i = (idx() + d + n) % n; svg.setCurrentTime(i * STEP + 0.01); }
  var playBtn;
  function step(d){ svg.pauseAnimations(); playing = false; playBtn.textContent = "▶ 播放"; jump(d); }
  function toggle(){
    if (playing){ svg.pauseAnimations(); playing = false; playBtn.textContent = "▶ 播放"; }
    else { svg.unpauseAnimations(); playing = true; playBtn.textContent = "⏸ 暂停"; }
  }
  mk(ctrlX + 12, "◀ 上一步", function(){ step(-1); });
  mk(ctrlX + 82, "下一步 ▶", function(){ step(1); });
  playBtn = mk(ctrlX + 152, "⏸ 暂停", toggle);
  // 插在字幕帧组之前：页码（随帧动画）留在字幕组里，绘制在控件条背景之上
  var capG = svg.querySelector('g[data-od="caption"]');
  if (capG) { svg.insertBefore(bar, capG); } else { svg.appendChild(bar); }

  // 兜底：图没有页码时用脚本计数（正常情况页码已静态搬进控件条右侧）
  if (!svg.querySelector('text[data-od="pagenum"]')) {
    var pos = document.createElementNS(ns, "text");
    pos.setAttribute("x", ctrlX + ctrlW - 14); pos.setAttribute("y", ctrlY + 24);
    pos.setAttribute("text-anchor", "end");
    pos.setAttribute("font-size", "12"); pos.setAttribute("fill", "#94a3b8");
    bar.appendChild(pos);
    setInterval(function(){ pos.textContent = (idx() + 1) + " / " + n; }, 200);
  }

  // 键盘翻页：← / → 单步，空格 暂停/播放（先点击图使其获得焦点）
  document.addEventListener("keydown", function(e){
    if (e.key === "ArrowLeft"){ step(-1); e.preventDefault(); }
    else if (e.key === "ArrowRight"){ step(1); e.preventDefault(); }
    else if (e.key === " " || e.code === "Space"){ toggle(); e.preventDefault(); }
  });
})();
</script>"""

# 底部字幕帧组：animate + 左侧小竖条 + 标题 + 说明 + 页码（四种生成变体格式一致）
CAP_RE = re.compile(
    r'<g opacity="0">(<animate[^>]*?/>)\s*'
    r'<rect x="28" y="[\d.]+" width="3" height="17" rx="1.5" fill="#2563eb"/>\s*'
    r'<text x="42" y="[\d.]+" font-size="13.5" font-weight="600" fill="#0f172a">(.*?)</text>\s*'
    r'<text x="42" y="[\d.]+" font-size="12" fill="#64748b">(.*?)</text>\s*'
    r'<text x="1212" y="[\d.]+" text-anchor="end" font-size="11.5" font-family="[^"]*" fill="#94a3b8">([^<]*)</text>\s*'
    r'</g>', re.S)


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _wrap(text, size, limit):
    """按显示宽度折行（CJK=size，其余=0.56*size），与 figure_content 同口径。"""
    text = " ".join(_html.unescape(text).split())
    lines, cur, used = [], "", 0.0
    for ch in text:
        w = size if ord(ch) > 0x2E80 else size * 0.56
        if used + w > limit and cur:
            lines.append(cur)
            cur, used = "", 0.0
        cur += ch
        used += w
    lines.append(cur)
    return lines or [""]


def inject(path: pathlib.Path) -> bool:
    s = path.read_text()
    # 去掉旧控件脚本（含 od-controls）再重注入，便于更新控件布局/键盘
    s = re.sub(r'<script type="text/javascript">.*?</script>\s*', '', s, flags=re.S)
    kt = re.findall(r'keyTimes="([^"]+)"', s)
    if not kt:
        raise ValueError(f"{path.name}: 没有 SMIL keyTimes，无法确定步数")
    n = len(kt[0].split(";")) - 1
    # 步长从本图的 SMIL dur 反推（dur = n * STEP），避免与画图脚本的常量错位
    dm = re.search(r'dur="([0-9.]+)s"', s)
    step = float(dm.group(1)) / n if dm and n else STEP_SECONDS

    vb = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', s)
    W, H = float(vb.group(1)), float(vb.group(2))

    # 左图组：translate(24,dy) scale(k)，首张无 x/y 的 rect 是底卡（=上游 viewBox 背景）
    g = re.search(r'<g transform="translate\(24,([\d.]+)\) scale\(([\d.]+)\)"', s)
    if not g:
        raise ValueError(f"{path.name}: 找不到左图组")
    k = float(g.group(2))
    card = re.search(r'<rect width="([\d.]+)" height="([\d.]+)"', s[g.end():])
    if not card:
        raise ValueError(f"{path.name}: 左图组内找不到底卡 rect")
    leftW = min(k * float(card.group(1)), 720.0)
    leftH = k * float(card.group(2))

    # ② 控件条位置（静态，运行时脚本用同一组常量）
    ctrlX, ctrlW = 24.0, leftW
    ctrlY = TOP + leftH + 2

    # 已转换过的文件（字幕带 data-od 标记）只更新运行时脚本，几何不动 → 可重复执行
    if 'data-od="caption"' not in s:
        s = _relayout(s, path.name, n, W, H, g, k, ctrlX, ctrlW, ctrlY)

    script = (CONTROLS.replace("__STEP__", str(step)).replace("__N__", str(n))
              .replace("__CX__", f"{ctrlX:.1f}").replace("__CW__", f"{ctrlW:.1f}")
              .replace("__CY__", f"{ctrlY:.1f}"))
    s = s.replace("</svg>", script + "\n</svg>")
    path.write_text(s)
    return True


def _relayout(s, name, n, W, H, g, k, ctrlX, ctrlW, ctrlY):
    """未转换的生成器产物 → 左栏统一布局（顶对齐/字幕入左栏/进度条/收缩画布）。"""
    # ① 左图顶对齐
    s = s.replace(g.group(0), f'<g transform="translate(24,{TOP:.1f}) scale({k:.4f})"', 1)

    # ③ 字幕：搬进左栏（控件条之下），按左栏宽折行；页码搬进控件条右侧
    capTop = ctrlY + BAR_H + CAP_GAP
    textX = ctrlX + 18
    textW = ctrlW - 28
    caps = list(CAP_RE.finditer(s))
    if len(caps) != n:
        raise ValueError(f"{name}: 字幕帧组 {len(caps)} ≠ 步数 {n}")
    wrapped = []
    for m in caps:
        tl = _wrap(m.group(2), 13.5, textW)
        nl = _wrap(m.group(3), 12.0, textW)
        wrapped.append((m, tl, nl))
    maxT = max(len(tl) for _, tl, _ in wrapped)
    maxN = max(len(nl) for _, _, nl in wrapped)
    noteY0 = capTop + 13 + TITLE_LH * (maxT - 1) + 21
    capBottom = noteY0 + NOTE_LH * (maxN - 1) + 5
    progY = capBottom + PROG_GAP

    def rebuild(m, tl, nl):
        anim = m.group(1)
        page = m.group(4)
        out = [f'<g opacity="0" data-od="caption">{anim}',
               f'<rect x="28" y="{capTop:.1f}" width="3" height="17" rx="1.5" fill="#2563eb"/>']
        for i, ln in enumerate(tl):
            out.append(f'<text x="{textX:.0f}" y="{capTop + 13 + TITLE_LH * i:.1f}" '
                       f'font-size="13.5" font-weight="600" fill="#0f172a">{_esc(ln)}</text>')
        for j, ln in enumerate(nl):
            out.append(f'<text x="{textX:.0f}" y="{noteY0 + NOTE_LH * j:.1f}" '
                       f'font-size="12" fill="#64748b">{_esc(ln)}</text>')
        out.append(f'<text x="{ctrlX + ctrlW - 14:.1f}" y="{ctrlY + 24:.1f}" text-anchor="end" '
                   f'font-size="11.5" font-family="\'SF Mono\',\'JetBrains Mono\',ui-monospace,monospace" '
                   f'fill="#94a3b8" data-od="pagenum">{page}</text>')
        out.append('</g>')
        return "\n".join(out)

    # 从后往前替换，避免位置偏移
    for m, tl, nl in reversed(wrapped):
        s = s[:m.start()] + rebuild(m, tl, nl) + s[m.end():]

    # ④ 进度条：全宽分段缩到左栏宽，搬到字幕之下
    def move_prog(m):
        ox, oy, ow = float(m.group(1)), float(m.group(2)), float(m.group(3))
        if abs(oy - (H - 16)) > 0.5:
            return m.group(0)
        nx = ctrlX + (ox - 28) / (W - 56) * ctrlW
        nw = ow / (W - 56) * ctrlW
        return f'<rect x="{nx:.1f}" y="{progY:.1f}" width="{nw:.1f}" height="3"{m.group(4)}{m.group(5)}'

    s = re.sub(r'<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="3"([^>]*?)(/>|>.*?</rect>)',
               move_prog, s, flags=re.S)

    # 移除原全宽分隔线（字幕带已不存在）
    sep = f'<line x1="28" y1="{H - 82:.0f}" x2="{W - 28:.0f}" y2="{H - 82:.0f}" stroke="#e2e8f0"/>'
    if sep not in s:
        raise ValueError(f"{name}: 找不到底部全宽分隔线")
    s = s.replace(sep, "", 1)

    # 收缩画布：max(左栏堆叠底部, 右栏面板底部) + 边距；右栏不动
    panels = re.findall(r'<rect x="764" y="([\d.]+)" width="452" height="([\d.]+)"', s)
    rightBottom = max(float(y) + float(h) for y, h in panels)
    newH = int(math.ceil(max(progY + 3, rightBottom) + BOTTOM_PAD))
    s = s.replace(f'viewBox="0 0 {W:.0f} {H:.0f}"', f'viewBox="0 0 {W:.0f} {newH}"', 1)
    s = re.sub(r'(<rect width="1240" height=")[\d.]+(" fill="#f8fafc"/>)',
               rf'\g<1>{newH}\g<2>', s, count=1)
    return s


if __name__ == "__main__":
    tags = sys.argv[1:] or sorted(p.stem for p in OD.glob("*.svg"))
    for tag in tags:
        p = OD / f"{tag}.svg"
        changed = inject(p)
        print(f"{tag}: {'注入控件' if changed else '已有控件'}")