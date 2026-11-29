"""Screenshot frame: a navy mat with a gold hairline and a footer strip that carries the
wordmark (right) and a caption (left). The screenshot itself is never scaled, cropped or covered.

    python -I tools/frame.py <screenshot.png> <out.png> "<caption>"
        -> writes work/_frame.html and prints "W H"; tools/shot.sh renders it.
"""
import os, struct, sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def png_size(path):
    with open(path, "rb") as fh:
        b = fh.read(24)
    return struct.unpack(">II", b[16:24])


def page(src, caption):
    w, h = png_size(src)
    m = max(24, round(w * 0.022))          # mat
    foot = round(m * 2.8)                    # footer strip height
    W, H = w + 2 * m, h + m + foot
    word_h = round(foot * 0.6)
    cap_px = max(13, round(foot * 0.21))
    src_url = "file:///" + os.path.abspath(src).replace("\\", "/")
    html = f"""<!doctype html><html><head><meta charset="utf-8"><style>
html,body{{margin:0;width:{W}px;height:{H}px;overflow:hidden}}
body{{background:radial-gradient(120% 90% at 50% 0%,#16224F 0%,#0B1230 55%,#060A1C 100%);position:relative}}
.shot{{position:absolute;left:{m - 1}px;top:{m - 1}px;border:1px solid rgba(255,232,168,.32);
  box-shadow:0 {round(m*0.4)}px {round(m*1.2)}px rgba(0,0,0,.55);line-height:0}}
.shot img{{display:block;width:{w}px;height:{h}px}}
.foot{{position:absolute;left:{m}px;right:{m}px;top:{m + h}px;height:{foot}px;display:flex;align-items:center;
  justify-content:space-between}}
.cap{{font:500 {cap_px}px/1 "Segoe UI",system-ui,sans-serif;letter-spacing:.14em;text-transform:uppercase;
  color:#A9C1F4;opacity:.85}}
.foot img{{height:{word_h}px;display:block}}
</style></head><body>
<div class="shot"><img src="{src_url}"></div>
<div class="foot"><div class="cap">{caption}</div><img src="../wordmark-horizontal-on-dark.svg"></div>
</body></html>"""
    with open(os.path.join(ROOT, "work", "_frame.html"), "w", encoding="utf-8") as fh:
        fh.write(html)
    return W, H


if __name__ == "__main__":
    W, H = page(sys.argv[1], sys.argv[3] if len(sys.argv) > 3 else "")
    print(W, H)
