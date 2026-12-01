"""机制动图的纯 HTML 封装（无副作用）：runtime 与 notebook 生成器共用。

SVG 自带 SMIL 动画与翻页控件（tools/add_figure_controls.py 注入）；包进
iframe srcdoc 后脚本生效，可单步/暂停。本模块只读文件、拼字符串，不建模型
连接，因此生成器离线也能把动图预烘焙进 notebook 输出——打开即见，无需运行。
"""
import html as _html
import pathlib
import re as _re


def figure_html(tag, scale=1.0, root=None):
    """返回包裹机制动图的 iframe HTML 字符串；root 缺省取当前工作目录。"""
    root = pathlib.Path(root) if root is not None else pathlib.Path.cwd()
    p = root / "images" / "od" / f"{tag}.svg"
    if not p.exists():
        raise FileNotFoundError(f"缺少机制图 {p}")
    svg = p.read_text()
    vb = _re.search(r'viewBox="([^"]+)"', svg).group(1).split()
    w, h = float(vb[2]), float(vb[3])           # 控件条紧贴左图底部，落在原高度内
    # srcdoc 是 HTML 文档：必须包一层 html/body，否则 SVG 被当成内联元素，
    # 脚本里的 documentElement 会是 <html>，拿不到 SMIL 时钟。
    doc = ('<!doctype html><html><head><meta charset="utf-8">'
           '<style>html,body{margin:0;padding:0;background:#fff}'
           'svg{display:block;width:100%;height:auto}</style></head><body>'
           + svg + '</body></html>')
    return (f'<iframe srcdoc="{_html.escape(doc, quote=True)}" '
            f'style="width:100%;max-width:{int(w*scale)}px;height:{int(h*scale)}px;'
            f'border:1px solid #e2e8f0;border-radius:8px;background:#fff"></iframe>')
