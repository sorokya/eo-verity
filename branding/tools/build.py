"""Builds every EO Verity SVG deliverable into logo/v2/ from tools/geo.py.

    python -I tools/build.py        (then tools/render.sh for the PNGs)
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from geo import *

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

# ---------------------------------------------------------------- palette
NAVY_950 = "#060A1C"   # tile edge, deepest night
NAVY_900 = "#0B1230"   # primary background
NAVY_700 = "#1A2858"   # tile glow
GOLD_100 = "#FFE8A8"   # moon highlight
GOLD_400 = "#F0BF4F"   # moon gold (flat / one-colour accent)
GOLD_700 = "#C4861F"   # moon shadow
SILVER = "#F2F5FF"     # verity silver (V highlight, light ink)
BLUE_300 = "#A9C1F4"   # verity blue (V shadow)
INK = "#14214F"        # ink navy for light backgrounds
INK_BLUE = "#2D4C9E"   # verity blue on light backgrounds
GOLD_DEEP_A = "#E0A238"  # moon on light backgrounds
GOLD_DEEP_B = "#A8690F"

LIGHT = dict(moon=(GOLD_DEEP_A, GOLD_DEEP_B, None), v=(INK_BLUE, INK), small=GOLD_DEEP_B, word=(INK, INK))
DARK = dict(moon=(GOLD_100, GOLD_400, GOLD_700), v=(SILVER, BLUE_300), small=GOLD_400, word=(SILVER, "#C3D3F7"))

TRACK = 16.0
SMALL = 0.25      # small line cap height, relative to VERITY


def write(rel, text):
    p = os.path.join(ROOT, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text.strip() + "\n")


def svg(w, h, body, title, vb=None, extra=""):
    vb = vb or f"0 0 {f(w)} {f(h)}"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" width="{f(w)}" height="{f(h)}"{extra}>\n'
            f'  <title>{title}</title>\n{body}</svg>')


# ---------------------------------------------------------------- mark pieces

def mark_defs(p, x0, y0, x1, y1, moon_d, v_d, gap, scheme):
    """Gradients, the shared V/moon paths and the gap mask. p = id prefix."""
    out = []
    if scheme in ("dark", "light"):
        g = DARK["moon"] if scheme == "dark" else LIGHT["moon"]
        vv = DARK["v"] if scheme == "dark" else LIGHT["v"]
        stops = (f'<stop offset="0" stop-color="{g[0]}"/><stop offset=".55" stop-color="{g[1]}"/>'
                 f'<stop offset="1" stop-color="{g[2]}"/>' if g[2] else
                 f'<stop offset="0" stop-color="{g[0]}"/><stop offset="1" stop-color="{g[1]}"/>')
        out.append(f'    <linearGradient id="{p}gold" x1="{f(x0)}" y1="{f(y0)}" x2="{f(x1)}" y2="{f(y1)}" '
                   f'gradientUnits="userSpaceOnUse">{stops}</linearGradient>')
        out.append(f'    <linearGradient id="{p}silver" x1="0" y1="{f(y0)}" x2="0" y2="{f(y1)}" gradientUnits="userSpaceOnUse">'
                   f'<stop offset="0" stop-color="{vv[0]}"/><stop offset="1" stop-color="{vv[1]}"/></linearGradient>')
    out.append(f'    <path id="{p}moon" d="{moon_d}"/>')
    out.append(f'    <mask id="{p}gap" maskUnits="userSpaceOnUse" x="{f(x0-20)}" y="{f(y0-20)}" '
               f'width="{f(x1-x0+40)}" height="{f(y1-y0+40)}">\n'
               f'      <rect x="{f(x0-20)}" y="{f(y0-20)}" width="{f(x1-x0+40)}" height="{f(y1-y0+40)}" fill="#fff"/>\n'
               f'      <use href="#{p}moon" fill="#000" stroke="#000" stroke-width="{f(2*gap)}" stroke-linejoin="round"/>\n'
               f'    </mask>')
    return out


def mark_group(size, cx, cy, p, scheme="dark", ink=None, vparts=None, P=MARK, gapw=None):
    """Returns (defs_lines, body_lines) for the mark centred on (cx, cy)."""
    moon_d, v_d, gap = mark_paths(size, cx, cy, P, vparts, gapw)
    x0, y0 = cx - size / 2, cy - size / 2
    x1, y1 = cx + size / 2, cy + size / 2
    defs = mark_defs(p, x0, y0, x1, y1, moon_d, v_d, gap, None if ink else scheme)
    vf = ink or f"url(#{p}silver)"
    mf = ink or f"url(#{p}gold)"
    body = [f'  <path d="{v_d}" fill="{vf}" mask="url(#{p}gap)"/>',
            f'  <use href="#{p}moon" fill="{mf}"/>']
    if isinstance(ink, tuple):
        body = [f'  <path d="{v_d}" fill="{ink[1]}" mask="url(#{p}gap)"/>', f'  <use href="#{p}moon" fill="{ink[0]}"/>']
    return defs, body


def sparkle(x, y, r, fill, op=1.0):
    k = r * 0.16
    d = (f"M{f(x)} {f(y-r)}Q{f(x+k)} {f(y-k)} {f(x+r)} {f(y)}Q{f(x+k)} {f(y+k)} {f(x)} {f(y+r)}"
         f"Q{f(x-k)} {f(y+k)} {f(x-r)} {f(y)}Q{f(x-k)} {f(y-k)} {f(x)} {f(y-r)}Z")
    o = "" if op >= 1 else f' opacity="{op}"'
    return f'  <path d="{d}" fill="{fill}"{o}/>'


def tile_bg(p, n, rx, c_hi=NAVY_700, c_mid=NAVY_900, c_lo=NAVY_950, rim=True):
    defs = [f'    <radialGradient id="{p}sky" cx="{f(n*0.42)}" cy="{f(n*0.34)}" r="{f(n*0.78)}" gradientUnits="userSpaceOnUse">'
            f'<stop offset="0" stop-color="{c_hi}"/><stop offset=".6" stop-color="{c_mid}"/>'
            f'<stop offset="1" stop-color="{c_lo}"/></radialGradient>']
    body = [f'  <rect width="{f(n)}" height="{f(n)}" rx="{f(rx)}" fill="url(#{p}sky)"/>']
    if rim and rx > 0:
        sw = n / 256
        body.append(f'  <rect x="{f(sw/2)}" y="{f(sw/2)}" width="{f(n-sw)}" height="{f(n-sw)}" rx="{f(rx-sw/2)}" '
                    f'fill="none" stroke="{GOLD_100}" stroke-opacity=".14" stroke-width="{f(sw)}"/>')
    return defs, body


def build_svg(w, h, title, defs, body, vb=None):
    d = "  <defs>\n" + "\n".join(defs) + "\n  </defs>\n" if defs else ""
    return svg(w, h, d + "\n".join(body) + "\n", title, vb)


# ---------------------------------------------------------------- 1. marks

def make_marks():
    n = 256
    defs, body = mark_group(224, 128, 128, "ev-", "dark")
    write("mark.svg", build_svg(n, n, "EO Verity", defs, body))
    defs, body = mark_group(224, 128, 128, "ev-", "light")
    write("mark-light.svg", build_svg(n, n, "EO Verity", defs, body))
    defs, body = mark_group(224, 128, 128, "ev-", ink=SILVER)
    write("mark-mono-light.svg", build_svg(n, n, "EO Verity (one colour, light ink)", defs, body))
    defs, body = mark_group(224, 128, 128, "ev-", ink=NAVY_900)
    write("mark-mono-dark.svg", build_svg(n, n, "EO Verity (one colour, dark ink)", defs, body))
    write("mark-on-navy.svg", tile_svg(256, rx=56))
    write("apple-touch-icon.svg", tile_svg(256, rx=0, content=0.62))
    write("icon-maskable.svg", tile_svg(256, rx=0, content=0.54))


def tile_svg(n=256, rx=56, content=0.66, sparkles=True, title="EO Verity", colours=None, badge=None, at=(128, 126)):
    k = n / 256
    p = "ev-"
    if colours:
        tdefs, tbody = tile_bg(p, n, rx * k, *colours)
    else:
        tdefs, tbody = tile_bg(p, n, rx * k, rim=rx > 0)
    cx, cy = at[0] * k, at[1] * k
    mdefs, mbody = mark_group(content * 256 * k, cx, cy, p, "dark")
    body = tbody[:]
    if sparkles:
        s = content / 0.66
        body.append(sparkle(cx + 70 * s * k, cy - 66 * s * k, 9 * s * k, GOLD_100, 0.95))
        body.append(sparkle(cx + 88 * s * k, cy - 40 * s * k, 4.2 * s * k, GOLD_100, 0.7))
    body += mbody
    if badge:
        bdefs, bbody = badge
        mdefs += bdefs
        body += bbody
    return build_svg(n, n, title, tdefs + mdefs, body)


# ---------------------------------------------------------------- 2. favicon (simplified small mark)

FAV_V = dict(width=80.0, thick_h=27.0, thin_h=15.0, apex_flat=6.0, serifs=False)
FAV_P = dict(MARK, d=42.0, r2=98.0, vk=1.32, gap=9.0)


def favicon_svg(n=32, rx=7, content=0.84, tile=(NAVY_700, NAVY_900, NAVY_950), title="EO Verity", badge=None,
                flat=True):
    p = "fv-"
    defs = [f'    <linearGradient id="{p}sky" x1="0" y1="0" x2="0" y2="{n}" gradientUnits="userSpaceOnUse">'
            f'<stop offset="0" stop-color="{tile[0]}"/><stop offset="1" stop-color="{tile[2]}"/></linearGradient>']
    body = [f'  <rect width="{n}" height="{n}" rx="{f(rx)}" fill="url(#{p}sky)"/>']
    vparts = glyph_V(**FAV_V)
    md, mb = mark_group(content * n, n / 2, n / 2 + 0.46 * n / 32, p, ink=(GOLD_400, SILVER) if flat else None,
                        vparts=vparts, P=FAV_P)
    defs += md
    body += mb
    if badge:
        defs += badge[0]
        body += badge[1]
    return build_svg(n, n, title, defs, body)


def make_favicon():
    write("favicon.svg", favicon_svg())


# ---------------------------------------------------------------- 3. wordmarks

def verity_paths(x, y, cap):
    """VERITY as one path per letter, cap line at y, cap height `cap`. Returns (paths_d, width)."""
    k = cap / 100.0
    ds, (w, h, y0) = verity_d(TRACK, x, y, k)
    return [d for _, d in ds], w


def text_block(x, y, cap, p, scheme, small=True):
    """Small line + VERITY. y = top of the small line. Returns defs, body, (w, h)."""
    vp, w = verity_paths(0, 0, cap)
    sc = cap * SMALL
    gapy = cap * 0.3
    vy = y + (sc + gapy if small else 0)
    vp, w = verity_paths(x, vy, cap)
    S = DARK if scheme == "dark" else LIGHT
    defs = [f'    <linearGradient id="{p}word" x1="0" y1="{f(vy)}" x2="0" y2="{f(vy+cap)}" gradientUnits="userSpaceOnUse">'
            f'<stop offset="0" stop-color="{S["word"][0]}"/><stop offset="1" stop-color="{S["word"][1]}"/></linearGradient>']
    body = [f'  <g fill="url(#{p}word)">'] + [f'    <path d="{d}"/>' for d in vp] + ['  </g>']
    if small:
        # small line spans the full VERITY width; inset by half a stroke so ink edges align
        md, sw = mono_d("ENDLESS ONLINE", w - 2.0 * cap / 100, sc, x + 1.0 * cap / 100, y, weight=2.5)
        body.insert(0, f'  <path d="{md}" fill="none" stroke="{S["small"]}" stroke-width="{f(sw)}" '
                       f'stroke-linejoin="round" stroke-linecap="butt"/>')
    h = (vy - y) + cap * 1.02
    return defs, body, (w, h)


def lockup_horizontal(scheme, cap=60.0, pad=None):
    mh = cap * 2.05                       # mark height (bbox) relative to VERITY cap height
    bx0, by0, bx1, by1 = mark_bbox()
    mw = mh * (bx1 - bx0) / (by1 - by0)
    msize = max(mw, mh)
    gapx = cap * 0.62
    sc = cap * SMALL
    th = sc + cap * 0.3 + cap * 1.02
    pad = cap * 0.5 if pad is None else pad
    H = mh + 2 * pad
    mx = pad + mw / 2
    my = H / 2
    p = "ev-"
    md, mb = mark_group(msize, mx, my, p, scheme)
    tx = pad + mw + gapx
    ty = my - th / 2 + cap * 0.03
    tdefs, tbody, (tw, _) = text_block(tx, ty, cap, p, scheme)
    W = tx + tw + pad
    return W, H, md + tdefs, mb + tbody


def lockup_stacked(scheme, cap=60.0, pad=None):
    bx0, by0, bx1, by1 = mark_bbox()
    mh = cap * 2.6
    mw = mh * (bx1 - bx0) / (by1 - by0)
    vp, tw = verity_paths(0, 0, cap)
    pad = cap * 0.5 if pad is None else pad
    W = tw + 2 * pad
    p = "ev-"
    md, mb = mark_group(max(mw, mh), W / 2, pad + mh / 2, p, scheme)
    ty = pad + mh + cap * 0.5
    tdefs, tbody, (_, th) = text_block(pad, ty, cap, p, scheme)
    H = ty + th + pad
    return W, H, md + tdefs, mb + tbody


def make_wordmarks():
    for scheme, tag in (("dark", "on-dark"), ("light", "on-light")):
        W, H, d, b = lockup_horizontal(scheme)
        write(f"wordmark-horizontal-{tag}.svg", build_svg(W, H, "EO Verity", d, b))
        W, H, d, b = lockup_stacked(scheme)
        write(f"wordmark-stacked-{tag}.svg", build_svg(W, H, "EO Verity", d, b))


# ---------------------------------------------------------------- 4. banner

STARS = [(0.06, 0.22, 3.2, .55), (0.13, 0.74, 2.2, .4), (0.21, 0.36, 1.6, .35), (0.83, 0.24, 2.6, .5),
         (0.91, 0.66, 3.4, .55), (0.76, 0.8, 1.8, .35), (0.96, 0.18, 1.6, .3), (0.03, 0.55, 1.5, .3)]


def starfield(W, H, scale=1.0):
    return [sparkle(W * x, H * y, r * scale, GOLD_100, o) for x, y, r, o in STARS]


def make_banner():
    W, H = 1200, 300
    lw, lh, ld, lb = lockup_horizontal("dark", cap=78, pad=0)
    ox, oy = (W - lw) / 2, (H - lh) / 2
    p = "bn-"
    defs = [f'    <radialGradient id="{p}sky" cx="{W/2}" cy="{H*0.2}" r="{W*0.62}" gradientUnits="userSpaceOnUse">'
            f'<stop offset="0" stop-color="{NAVY_700}"/><stop offset=".55" stop-color="{NAVY_900}"/>'
            f'<stop offset="1" stop-color="{NAVY_950}"/></radialGradient>'] + ld
    body = [f'  <rect width="{W}" height="{H}" rx="20" fill="url(#{p}sky)"/>',
            f'  <rect x=".75" y=".75" width="{W-1.5}" height="{H-1.5}" rx="19.25" fill="none" stroke="{GOLD_100}" '
            f'stroke-opacity=".16" stroke-width="1.5"/>'] + starfield(W, H)
    body.append(f'  <g transform="translate({f(ox)} {f(oy)})">')
    body += ["  " + l for l in lb]
    body.append("  </g>")
    write("readme-banner.svg", build_svg(W, H, "EO Verity", defs, body))


# ---------------------------------------------------------------- 5. product icon family
# The mark stays fixed; each tool changes the tile night colour and adds an accent badge
# (bottom-right). 32 px and up: badge with glyph. 16-24 px: badge is a plain accent dot.

TOOLS = {
    #  name               tile (glow, mid, edge)               accent     glyph
    "verity-server":    (("#17544D", "#0A2F2D", "#041716"), "#4FD8AE", "server"),
    "verity-dbtool":    (("#3B2C7A", "#1D1646", "#0D0A23"), "#B79BFF", "db"),
    "verity-worldtool": (("#5C3A14", "#2F1D0A", "#160D04"), "#FFAA55", "globe"),
    "verity-assets":    (("#5E1B40", "#30102A", "#170713"), "#FF86A8", "image"),
}

# glyphs on a +-26 unit badge, drawn in the tile's edge colour
GLYPHS_BADGE = {
    "server": lambda ink, acc: (
        f'<rect x="-21" y="-19" width="42" height="16" rx="4" fill="{ink}"/>'
        f'<rect x="-21" y="3" width="42" height="16" rx="4" fill="{ink}"/>'
        f'<circle cx="12" cy="-11" r="3.4" fill="{acc}"/><circle cx="12" cy="11" r="3.4" fill="{acc}"/>'),
    "db": lambda ink, acc: (
        f'<path d="M-19 -13A19 7 0 0 1 19 -13V13A19 7 0 0 1 -19 13Z" fill="{ink}"/>'
        f'<path d="M-19 -13A19 7 0 0 0 19 -13M-19 0A19 7 0 0 0 19 0" fill="none" stroke="{acc}" stroke-width="3.4"/>'),
    "globe": lambda ink, acc: (
        f'<circle r="18.5" fill="none" stroke="{ink}" stroke-width="5.5"/>'
        f'<path d="M0 -18.5C-11 -9 -11 9 0 18.5C11 9 11 -9 0 -18.5ZM-18.5 0H18.5" fill="none" stroke="{ink}" '
        f'stroke-width="4.2"/>'),
    "image": lambda ink, acc: (
        f'<rect x="-20" y="-16" width="40" height="32" rx="5" fill="{ink}"/>'
        f'<path d="M-15 11L-4 -2L3 6L8 1L15 11Z" fill="{acc}"/><circle cx="8" cy="-7" r="3.6" fill="{acc}"/>'),
}


BADGE = (200, 44, 9)            # centre, radius, ring on the 256 board
TOOL_MARK = (0.62, (118, 118))  # mark size and centre in tool tiles


def badge(n, tool, glyph=True):
    tile, acc, g = TOOLS[tool]
    k = n / 256
    cx = cy = BADGE[0] * k
    r = BADGE[1] * k
    ring = BADGE[2] * k
    body = [f'  <circle cx="{f(cx)}" cy="{f(cy)}" r="{f(r + ring)}" fill="{tile[2]}"/>',
            f'  <circle cx="{f(cx)}" cy="{f(cy)}" r="{f(r)}" fill="{acc}"/>']
    if glyph:
        body.append(f'  <g transform="translate({f(cx)} {f(cy)}) scale({round(r / 34, 3)})">'
                    + GLYPHS_BADGE[g](tile[2], acc) + '</g>')
    return [], body


def small_badge(n, tool, glyph):
    """Badge for the 32-grid small icon."""
    tile, acc, g = TOOLS[tool]
    k = n / 32
    cx = cy = 24.6 * k
    r = (6.6 if glyph else 5.6) * k
    ring = 1.4 * k
    body = [f'  <circle cx="{f(cx)}" cy="{f(cy)}" r="{f(r + ring)}" fill="{tile[2]}"/>',
            f'  <circle cx="{f(cx)}" cy="{f(cy)}" r="{f(r)}" fill="{acc}"/>']
    if glyph:
        body.append(f'  <g transform="translate({f(cx)} {f(cy)}) scale({round(r / 31, 3)})">'
                    + GLYPHS_BADGE[g](tile[2], acc) + '</g>')
    return [], body


def make_tools():
    for tool, (tile, acc, g) in TOOLS.items():
        title = f"EO Verity {tool.split('-')[1]}"
        write(f"icons/{tool}/{tool}.svg", tile_svg(256, rx=56, colours=tile, title=title, badge=badge(256, tool),
                                                     content=TOOL_MARK[0], at=TOOL_MARK[1]))
        write(f"icons/{tool}/{tool}-32.svg", favicon_svg(32, tile=tile, title=title, badge=small_badge(32, tool, True)))
        write(f"icons/{tool}/{tool}-16.svg", favicon_svg(32, tile=tile, title=title, badge=small_badge(32, tool, False)))


# ---------------------------------------------------------------- run

if __name__ == "__main__":
    make_marks()
    make_favicon()
    make_wordmarks()
    make_banner()
    make_tools()
    print("ok")
