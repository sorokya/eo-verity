"""EO Verity identity geometry: the crescent+V mark and the VERITY letterforms.

All shapes are built here as plain SVG path data so every deliverable is drawn
from one source. Coordinates are rounded to 0.1 for hand-readable output.
"""
import math

# ---------------------------------------------------------------- path helpers

def f(v):
    s = f"{round(v, 1):.1f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def pt(p):
    return f"{f(p[0])} {f(p[1])}"


class Contour:
    """A closed contour: list of ('L', p) or ('Q', ctrl, p) or ('C', c1, c2, p)."""

    def __init__(self, start):
        self.start = start
        self.segs = []

    def L(self, *ps):
        for p in ps:
            self.segs.append(("L", p))
        return self

    def Q(self, c, p):
        self.segs.append(("Q", c, p))
        return self

    def C(self, c1, c2, p):
        self.segs.append(("C", c1, c2, p))
        return self

    def points(self):
        out = [self.start]
        for s in self.segs:
            out.extend(s[1:])
        return out

    def area(self):
        ps = self.points()
        a = 0.0
        for i in range(len(ps)):
            x1, y1 = ps[i]
            x2, y2 = ps[(i + 1) % len(ps)]
            a += x1 * y2 - x2 * y1
        return a / 2  # >0 = clockwise on screen (y down)

    def reversed(self):
        nodes = [self.start] + [s[-1] for s in self.segs]
        r = Contour(nodes[-1])
        for i in range(len(self.segs) - 1, -1, -1):
            s = self.segs[i]
            to = nodes[i]
            if s[0] == "L":
                r.L(to)
            elif s[0] == "Q":
                r.Q(s[1], to)
            else:
                r.C(s[2], s[1], to)
        return r

    def oriented(self, cw=True):
        return self if (self.area() > 0) == cw else self.reversed()

    def d(self, dx=0.0, dy=0.0, k=1.0):
        T = lambda p: (p[0] * k + dx, p[1] * k + dy)
        out = [f"M{pt(T(self.start))}"]
        cur = self.start
        for s in self.segs:
            if s[0] == "L":
                p = s[1]
                if abs(p[1] - cur[1]) < 1e-9:
                    out.append(f"H{f(T(p)[0])}")
                elif abs(p[0] - cur[0]) < 1e-9:
                    out.append(f"V{f(T(p)[1])}")
                else:
                    out.append(f"L{pt(T(p))}")
            elif s[0] == "Q":
                out.append(f"Q{pt(T(s[1]))} {pt(T(s[2]))}")
            else:
                out.append(f"C{pt(T(s[1]))} {pt(T(s[2]))} {pt(T(s[3]))}")
            cur = s[-1]
        out.append("Z")
        return "".join(out)


def poly(*ps):
    c = Contour(ps[0])
    c.L(*ps[1:])
    return c


def path_d(contours, dx=0.0, dy=0.0, k=1.0):
    return "".join(c.d(dx, dy, k) for c in contours)


def line_x(p, q):
    """x as a function of y along the line p-q."""
    (x1, y1), (x2, y2) = p, q
    return lambda y: x1 + (x2 - x1) * (y - y1) / (y2 - y1)


def intersect(p1, p2, p3, p4):
    x1, y1 = p1; x2, y2 = p2; x3, y3 = p3; x4, y4 = p4
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    a = x1 * y2 - y1 * x2
    b = x3 * y4 - y3 * x4
    return ((a * (x3 - x4) - (x1 - x2) * b) / den, (a * (y3 - y4) - (y1 - y2) * b) / den)


# ---------------------------------------------------------------- letter kit
# Roman capitals, cap height 100 (y 0 = cap line, y 100 = baseline).

class Kit:
    def __init__(self, stem=15.0, thin=6.4, serif_h=3.6, bracket=7.0, serif_out=7.0):
        self.stem, self.thin = stem, thin
        self.sh, self.br, self.so = serif_h, bracket, serif_out

    # a vertical stem from x0 with optional serifs at each of its four corners
    def stem_v(self, x0, y0=0.0, y1=100.0, w=None, tl=True, tr=True, bl=True, br=True, tl_len=None):
        w = w or self.stem
        x1 = x0 + w
        sh, b = self.sh, self.br
        so = self.so
        tl_o = (tl_len if tl_len is not None else so) if tl else 0
        tr_o = so if tr else 0
        bl_o = so if bl else 0
        br_o = so if br else 0
        c = Contour((x0 - tl_o, y0))
        c.L((x1 + tr_o, y0))
        if tr:
            c.L((x1 + tr_o, y0 + sh)).Q((x1, y0 + sh), (x1, y0 + sh + b))
        if br:
            c.L((x1, y1 - sh - b)).Q((x1, y1 - sh), (x1 + br_o, y1 - sh)).L((x1 + br_o, y1))
        else:
            c.L((x1, y1))
        c.L((x0 - bl_o, y1))
        if bl:
            c.L((x0 - bl_o, y1 - sh)).Q((x0, y1 - sh), (x0, y1 - sh - b))
        if tl:
            c.L((x0, y0 + sh + b)).Q((x0, y0 + sh), (x0 - tl_o, y0 + sh))
        else:
            c.L((x0, y0))
        return c.oriented()

    # a thin horizontal arm ending in a vertical beak serif (down if top arm, up if bottom arm)
    def arm(self, x0, x1, y_top, direction, beak=18.0, beak_w=None):
        t = self.thin
        bw = beak_w or 4.4          # width of the terminal serif
        bh, bv = 9.0, 7.0           # bracket run along the arm / along the serif
        if direction == "down":  # top arm: serif hangs below
            c = Contour((x0, y_top)).L((x1, y_top), (x1, y_top + beak), (x1 - bw, y_top + beak - 1.2))
            c.L((x1 - bw, y_top + t + bv)).Q((x1 - bw, y_top + t), (x1 - bw - bh, y_top + t))
            c.L((x0, y_top + t))
        elif direction == "up":  # bottom arm: y_top is the baseline here
            yb = y_top
            c = Contour((x0, yb - t)).L((x1 - bw - bh, yb - t)).Q((x1 - bw, yb - t), (x1 - bw, yb - t - bv))
            c.L((x1 - bw, yb - beak + 1.2), (x1, yb - beak), (x1, yb), (x0, yb))
        else:  # middle arm: short symmetric serif
            yc = y_top
            h = beak / 2
            c = Contour((x0, yc - t / 2)).L((x1 - bw - bh * 0.7, yc - t / 2))
            c.Q((x1 - bw, yc - t / 2), (x1 - bw, yc - h + 0.8)).L((x1, yc - h), (x1, yc + h))
            c.L((x1 - bw, yc + h - 0.8)).Q((x1 - bw, yc + t / 2), (x1 - bw - bh * 0.7, yc + t / 2))
            c.L((x0, yc + t / 2))
        return c.oriented()

    # top serif cap for a diagonal arm whose left/right edges are given as x(y) functions
    def diag_cap(self, xl, xr, y0=0.0, out_l=None, out_r=None, depth=24.0):
        sh, b = self.sh, self.br
        ol = self.so if out_l is None else out_l
        orr = self.so if out_r is None else out_r
        c = Contour((xl(y0) - ol, y0)).L((xr(y0) + orr, y0), (xr(y0) + orr, y0 + sh))
        c.Q((xr(y0 + sh), y0 + sh), (xr(y0 + sh + b), y0 + sh + b))
        c.L((xr(y0 + depth), y0 + depth), (xl(y0 + depth), y0 + depth), (xl(y0 + sh + b), y0 + sh + b))
        c.Q((xl(y0 + sh), y0 + sh), (xl(y0) - ol, y0 + sh))
        return c.oriented()


K = Kit()


def glyph_V(k=K, width=74.0, thick_h=None, thin_h=None, apex_flat=2.0, overshoot=2.0, serifs=True):
    """Roman V: thick left diagonal, thin right diagonal, near-sharp apex."""
    th = thick_h or k.stem * 1.2   # horizontal width so the diagonal reads as heavy as a stem
    tn = thin_h or k.thin * 1.2
    yb = 100 + overshoot
    ax = width / 2 + 2.0                                  # apex sits a touch right (thick stroke weight)
    lo_top, lo_bot = (0.0, 0.0), (ax - apex_flat / 2, yb)  # outer left edge
    ro_top, ro_bot = (width, 0.0), (ax + apex_flat / 2, yb)  # outer right edge
    li_top = (th, 0.0)
    li_bot = (ax - apex_flat / 2 + th, yb)
    ri_top = (width - tn, 0.0)
    ri_bot = (ax + apex_flat / 2 - tn, yb)
    crotch = intersect(li_top, li_bot, ri_top, ri_bot)
    body = poly(lo_top, li_top, crotch, ri_top, ro_top, ro_bot, lo_bot).oriented()
    out = [body]
    if serifs:
        out.append(k.diag_cap(line_x(lo_top, lo_bot), line_x(li_top, li_bot), out_l=k.so + 1, out_r=k.so - 1))
        out.append(k.diag_cap(line_x(ri_top, ri_bot), line_x(ro_top, ro_bot), out_l=k.so - 1.5, out_r=k.so))
    return out


def glyph_E(k=K):
    s = k.stem
    return [
        k.stem_v(0, tr=False, br=False),
        k.arm(s - 1, 50, 0, "down"),
        k.arm(s - 1, 44, 49.5, "mid", beak=13),
        k.arm(s - 1, 54, 100, "up", beak=20),
    ]


def glyph_I(k=K):
    return [k.stem_v(0)]


def glyph_T(k=K, width=64.0):
    s = k.stem
    x0 = (width - s) / 2
    bar = k.arm(0, width / 2 + 1, 0, "down", beak=17)
    # mirror for the left half
    m = Contour((width - bar.start[0], bar.start[1]))
    for sg in bar.segs:
        if sg[0] == "L":
            m.L((width - sg[1][0], sg[1][1]))
        else:
            m.Q((width - sg[1][0], sg[1][1]), (width - sg[2][0], sg[2][1]))
    return [bar.oriented(), m.oriented(), k.stem_v(x0, tl=False, tr=False)]


def glyph_R(k=K):
    s, t = k.stem, k.thin
    out = [k.stem_v(0, tr=False)]
    jy = 52.0  # bowl joins the stem a touch above the middle
    ox = 58.0  # outer right of bowl
    ix = ox - s - 1.0
    outer = Contour((s - 2, 0)).L((30, 0)).C((48, 0), (ox, 9), (ox, 25.5)).C((ox, 42), (47, jy), (30, jy)).L((s - 2, jy))
    hole = Contour((s, t)).L((s, jy - t), (29, jy - t)).C((38.5, jy - t), (ix, 39), (ix, 25.5)).C((ix, 13), (38.5, t), (29, t))
    out.append(outer.oriented(True))
    out.append(hole.oriented(False))
    # leg: from the bowl junction down to a flared foot on the right
    l_top, r_top = (23.0, jy - 3), (37.5, jy - 3)
    l_bot, r_bot = (50.0, 100.0), (66.0, 100.0)
    leg = Contour(l_top).L(r_top, (r_bot[0] - 2, 100 - k.sh - 3))
    leg.Q((r_bot[0] - 1, 100 - k.sh), (r_bot[0] + 6, 100 - k.sh)).L((r_bot[0] + 6, 100), l_bot)
    out.append(leg.oriented())
    return out


def glyph_Y(k=K, width=72.0):
    s = k.stem
    cx = width / 2 + 1
    jy = 54.0
    x0 = cx - s / 2
    th, tn = s * 1.2, k.thin * 1.2
    # arms meet over the stem
    lo_top, li_top = (0.0, 0.0), (th, 0.0)
    ro_top, ri_top = (width, 0.0), (width - tn, 0.0)
    lo_bot, li_bot = (x0, jy), (x0 + s, jy)
    ri_bot = (x0 + s - tn * 0.2, jy)
    ro_bot = (x0 + s + 0.5, jy)
    crotch = intersect(li_top, (x0 + s, jy), ri_top, (x0 + 1.5, jy))
    arms = poly(lo_top, li_top, crotch, ri_top, ro_top, ro_bot, lo_bot).oriented()
    out = [arms, k.stem_v(x0, y0=jy - 6, tl=False, tr=False)]
    out.append(k.diag_cap(line_x(lo_top, lo_bot), line_x(li_top, (x0 + s, jy)), out_l=k.so + 1, out_r=k.so - 1))
    out.append(k.diag_cap(line_x(ri_top, (x0 + 1.5, jy)), line_x(ro_top, ro_bot), out_l=k.so - 1.5, out_r=k.so))
    return out


def bbox(contours):
    xs = [p[0] for c in contours for p in c.points()]
    ys = [p[1] for c in contours for p in c.points()]
    return min(xs), min(ys), max(xs), max(ys)


# advance positions chosen optically (serif-to-serif gaps, diagonals tucked)
VERITY_LAYOUT = [("V", 0.0), ("E", 86.0), ("R", 168.0), ("I", 268.0), ("T", 314.0), ("Y", 398.0)]
GLYPHS = {"V": glyph_V, "E": glyph_E, "R": glyph_R, "I": glyph_I, "T": glyph_T, "Y": glyph_Y}


def verity(track=0.0):
    """Returns list of (letter, contours, dx) and the total width."""
    out = []
    for i, (ch, x) in enumerate(VERITY_LAYOUT):
        cs = GLYPHS[ch]()
        out.append((ch, cs, x + i * track))
    allc = [c for _, cs, dx in out for c in [_shift(cc, dx) for cc in cs]]
    x0, y0, x1, y1 = bbox(allc)
    return out, (x0, y0, x1, y1)


def _shift(c, dx, dy=0.0):
    T = lambda p: (p[0] + dx, p[1] + dy)
    n = Contour(T(c.start))
    for s in c.segs:
        n.segs.append((s[0],) + tuple(T(p) for p in s[1:]))
    return n


def verity_d(track=0.0, x=0.0, y=0.0, k=1.0):
    letters, bb = verity(track)
    ds = []
    for ch, cs, dx in letters:
        ds.append((ch, path_d([_shift(c, dx - bb[0]) for c in cs], x, y, k)))
    return ds, ((bb[2] - bb[0]) * k, (bb[3] - bb[1]) * k, bb[1] * k)


# ---------------------------------------------------------------- small line: ENDLESS ONLINE
# monoline capitals drawn as centre-line strokes, cap height 18

MONO = {
    "E": ("M10 0H0V18H10M0 9H8.6", 10),
    "N": ("M0 18V0L13 18V0", 13),
    "D": ("M0 0V18H4.6C10.2 18 14 14.6 14 9S10.2 0 4.6 0Z", 14),
    "L": ("M0 0V18H9.6", 9.6),
    "S": ("M10.6 3.2C9.6 1.2 7.8 0 5.4 0C2.6 0 .7 1.7 .7 4.5C.7 7.4 3 8.3 5.7 9C8.6 9.7 11 10.8 11 13.6C11 16.4 8.8 18 5.6 18C3 18 1 16.8 0 14.6", 11),
    "O": ("M9 0C14 0 18 4 18 9S14 18 9 18S0 14 0 9S4 0 9 0Z", 18),
    "I": ("M0 0V18", 0),
}


def mono_line(text, width, cap=18.0):
    """Lay out text so it spans exactly `width` (in cap-18 units before scaling).
    Returns list of (d, dx) and the scale needed is applied by the caller."""
    words = text.split(" ")
    glyph_w = sum(MONO[c][1] for c in text if c != " ")
    n_gaps = len(text.replace(" ", "")) - 1 + 0  # gaps between letters
    word_gap_extra = 1.0  # a space = 2 letter gaps
    total_units = n_gaps + (len(words) - 1) * word_gap_extra
    track = (width - glyph_w) / total_units
    out, x = [], 0.0
    for ch in text:
        if ch == " ":
            x += track * word_gap_extra
            continue
        out.append((MONO[ch][0], x))
        x += MONO[ch][1] + track
    return out, track


# ---------------------------------------------------------------- the mark
# 256 x 256 design box.

def circle_hits(c1, r1, c2, r2):
    dx, dy = c2[0] - c1[0], c2[1] - c1[1]
    d = math.hypot(dx, dy)
    a = (r1 * r1 - r2 * r2 + d * d) / (2 * d)
    h = math.sqrt(r1 * r1 - a * a)
    px, py = c1[0] + a * dx / d, c1[1] + a * dy / d
    return (px + h * dy / d, py - h * dx / d), (px - h * dy / d, py + h * dx / d)


def arc_flags(c, start, end, via):
    ang = lambda p: math.atan2(p[1] - c[1], p[0] - c[0])
    a0, a1, av = ang(start), ang(end), ang(via)
    span_cw = (a1 - a0) % (2 * math.pi)       # sweep=1 direction (angle increasing)
    via_cw = (av - a0) % (2 * math.pi)
    if via_cw < span_cw:
        return (1 if span_cw > math.pi else 0), 1
    span_ccw = 2 * math.pi - span_cw
    return (1 if span_ccw > math.pi else 0), 0


def crescent_d(c1, r1, c2, r2, k=1.0, dx=0.0, dy=0.0):
    p1, p2 = circle_hits(c1, r1, c2, r2)
    d = math.hypot(c2[0] - c1[0], c2[1] - c1[1])
    ux, uy = (c2[0] - c1[0]) / d, (c2[1] - c1[1]) / d
    far = (c1[0] - ux * r1, c1[1] - uy * r1)
    near = (c2[0] - ux * r2, c2[1] - uy * r2)
    la1, sw1 = arc_flags(c1, p1, p2, far)
    la2, sw2 = arc_flags(c2, p2, p1, near)
    T = lambda p: (p[0] * k + dx, p[1] * k + dy)
    return (f"M{pt(T(p1))}A{f(r1*k)} {f(r1*k)} 0 {la1} {sw1} {pt(T(p2))}"
            f"A{f(r2*k)} {f(r2*k)} 0 {la2} {sw2} {pt(T(p1))}Z"), (p1, p2)


# ---------------------------------------------------------------- mark composition
# Design space: crescent and serif V as tuned on a 256 board (moon in front, V cradled).

MARK = dict(c1=(124.0, 126.0), r1=104.0, ang=-62.0, d=31.0, r2=100.0, vk=1.32, vx=76.0, vy=76.0, gap=7.0)


def _c2(P):
    a = math.radians(P["ang"])
    return (P["c1"][0] + P["d"] * math.cos(a), P["c1"][1] + P["d"] * math.sin(a))


def mark_bbox(P=MARK, vparts=None):
    c1, r1, c2, r2 = P["c1"], P["r1"], _c2(P), P["r2"]
    xs, ys = [], []
    for i in range(720):
        t = i * math.pi / 360
        x, y = c1[0] + r1 * math.cos(t), c1[1] + r1 * math.sin(t)
        if math.hypot(x - c2[0], y - c2[1]) >= r2 - 1e-6:
            xs.append(x); ys.append(y)
    vparts = vparts or glyph_V()
    bx0, by0, bx1, by1 = bbox(vparts)
    xs += [bx0 * P["vk"] + P["vx"], bx1 * P["vk"] + P["vx"]]
    ys += [by0 * P["vk"] + P["vy"], by1 * P["vk"] + P["vy"]]
    return min(xs), min(ys), max(xs), max(ys)


def mark_paths(size, cx, cy, P=MARK, vparts=None, gap=None):
    """Crescent and V path data, fitted so the larger side of the mark's bbox
    is `size` and its centre lands on (cx, cy). Returns (moon_d, v_d, gap_width)."""
    vparts = vparts or glyph_V()
    x0, y0, x1, y1 = mark_bbox(P, vparts)
    k = size / max(x1 - x0, y1 - y0)
    dx = cx - (x0 + x1) / 2 * k
    dy = cy - (y0 + y1) / 2 * k
    moon, _ = crescent_d(P["c1"], P["r1"], _c2(P), P["r2"], k, dx, dy)
    v = path_d(vparts, P["vx"] * k + dx, P["vy"] * k + dy, P["vk"] * k)
    return moon, v, (gap if gap is not None else P["gap"]) * k


# ---------------------------------------------------------------- path transform for the mono line
import re

_TOK = re.compile(r"[MLHVCSQTZ]|-?(?:\d+\.?\d*|\.\d+)")


def transform_d(d, k=1.0, dx=0.0, dy=0.0):
    """Scale+translate an absolute-command path (M L H V C S Q T Z only)."""
    toks = _TOK.findall(d)
    res, cmd, i = [], None, 0
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            res.append(t)
            i += 1
            continue
        if cmd == "H":
            res.append(f(float(t) * k + dx)); i += 1
        elif cmd == "V":
            res.append(f(float(t) * k + dy)); i += 1
        else:
            res.append(f(float(t) * k + dx) + " " + f(float(toks[i + 1]) * k + dy)); i += 2
        if i < len(toks) and not toks[i].isalpha():
            res.append(" ")
    return "".join(res)


def mono_d(text, width, cap, x=0.0, y=0.0, weight=2.1):
    """ENDLESS ONLINE style line: one path, cap height `cap`, spanning `width` exactly
    (measured on centre lines). Returns (d, stroke_width)."""
    k = cap / 18.0
    parts, track = mono_line(text, width / k)
    return "".join(transform_d(dd, k, x + dx * k, y) for dd, dx in parts), weight * k
