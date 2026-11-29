"""Release-notes header (1600 x 900) with the version drawn as paths (no font needed).

    python -I tools/release_header.py 1.3.0                -> release/release-header-1.3.0.svg
    python -I tools/release_header.py --template           -> release/release-header-template.svg
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from geo import f, transform_d
import build as B

# monoline figures and capitals on the ENDLESS ONLINE grid (cap height 18), centre-line strokes
FIG = {
    "0": ("M6 0C9.6 0 12 3.6 12 9S9.6 18 6 18S0 14.4 0 9S2.4 0 6 0Z", 12),
    "1": ("M1.4 3.6L6.2 0V18", 6.2),
    "2": ("M.8 4.6C1 1.8 3.2 0 6 0C9 0 11.2 2 11.2 5C11.2 7.6 9.6 9.3 7.4 11.2L.6 18H11.8", 11.8),
    "3": ("M1 0H11L5.4 7.2C9 7.2 11.6 9.4 11.6 12.6C11.6 15.9 9.1 18 5.9 18C3.4 18 1.4 16.8 .4 14.8", 11.6),
    "4": ("M8.8 18V0L0 12.6H12", 12),
    "5": ("M10.8 0H2.2L1.2 8.2C2.4 7.4 3.9 7 5.6 7C9 7 11.6 9.3 11.6 12.5C11.6 15.8 9 18 5.8 18C3.4 18 1.4 16.9 .4 14.9", 11.6),
    "6": ("M9.8 1.2C8.6 .4 7.3 0 6 0C2.6 0 .4 3.6 .4 9.6C.4 15 2.6 18 6 18C9.2 18 11.6 15.6 11.6 12.2C11.6 9 9.4 6.8 6.2 6.8C3.6 6.8 1.4 8.2 .6 10.6", 11.6),
    "7": ("M0 0H11.6L4 18", 11.6),
    "8": ("M6 8.2C3.4 8.2 1.4 6.4 1.4 4.1S3.4 0 6 0S10.6 1.8 10.6 4.1S8.6 8.2 6 8.2ZM6 8.2C9.2 8.2 11.6 10.2 11.6 13.1S9.2 18 6 18S.4 16 .4 13.1S2.8 8.2 6 8.2Z", 12),
    "9": ("M2.2 16.8C3.4 17.6 4.7 18 6 18C9.4 18 11.6 14.4 11.6 8.4C11.6 3 9.4 0 6 0C2.8 0 .4 2.4 .4 5.8C.4 9 2.6 11.2 5.8 11.2C8.4 11.2 10.6 9.8 11.4 7.4", 11.6),
    ".": ("M1.6 16.9H1.6", 3.2),
    "-": ("M0 10.5H7", 7),
    "R": ("M0 18V0H6.2C9.2 0 11.2 1.9 11.2 4.8S9.2 9.6 6.2 9.6H0M6.2 9.6L11.6 18", 11.6),
    "E": ("M10 0H0V18H10M0 9H8.6", 10),
    "L": ("M0 0V18H9.6", 9.6),
    "A": ("M0 18L7 0L14 18M2.6 11.6H11.4", 14),
    "S": ("M10.6 3.2C9.6 1.2 7.8 0 5.4 0C2.6 0 .7 1.7 .7 4.5C.7 7.4 3 8.3 5.7 9C8.6 9.7 11 10.8 11 13.6C11 16.4 8.8 18 5.6 18C3 18 1 16.8 0 14.6", 11),
}


def run(text, cap, track):
    """One path for `text` at cap height `cap`, letter gap `track` (cap-18 units). Returns d, width."""
    k = cap / 18.0
    x, ds = 0.0, []
    for i, ch in enumerate(text):
        d, w = FIG[ch]
        ds.append(transform_d(d, k, x * k, 0))
        x += w + (track if i < len(text) - 1 else 0)
    return "".join(ds), x * k


def header(version):
    W, H = 1600, 900
    p = "rh-"
    defs = [f'    <radialGradient id="{p}sky" cx="800" cy="250" r="1000" gradientUnits="userSpaceOnUse">'
            f'<stop offset="0" stop-color="{B.NAVY_700}"/><stop offset=".5" stop-color="{B.NAVY_900}"/>'
            f'<stop offset="1" stop-color="{B.NAVY_950}"/></radialGradient>']
    body = [f'  <rect width="{W}" height="{H}" fill="url(#{p}sky)"/>'] + B.starfield(W, H, 1.6)
    lw, lh, ld, lb = B.lockup_horizontal("dark", cap=96, pad=0)
    ox, oy = (W - lw) / 2, 196
    defs += ld
    body.append(f'  <g transform="translate({f(ox)} {f(oy)})">')
    body += ["  " + l for l in lb]
    body.append("  </g>")
    # rule + label
    ry = oy + lh + 92
    body.append(f'  <path d="M{f(W/2-260)} {f(ry)}H{f(W/2-70)}M{f(W/2+70)} {f(ry)}H{f(W/2+260)}" stroke="{B.GOLD_400}" '
                f'stroke-opacity=".55" stroke-width="1.5"/>')
    body.append(B.sparkle(W / 2, ry, 9, B.GOLD_100))
    ld_, lw_ = run("RELEASE", 16, 9)
    body.append(f'  <path transform="translate({f(W/2 - lw_/2)} {f(ry + 34)})" d="{ld_}" fill="none" '
                f'stroke="{B.GOLD_400}" stroke-width="{f(2.4 * 16 / 18)}" stroke-linejoin="round"/>')
    # version slot
    vd, vw = run(version, 120, 6.5)
    vy = ry + 96
    body.append('  <!-- version slot: regenerate with  python -I tools/release_header.py X.Y.Z -->')
    body.append(f'  <g id="{p}version" transform="translate({f(W/2 - vw/2)} {f(vy)})">')
    body.append(f'    <path d="{vd}" fill="none" stroke="url(#{p}silver-v)" stroke-width="{f(2.0 * 120 / 18)}" '
                f'stroke-linejoin="round" stroke-linecap="round"/>')
    body.append('  </g>')
    defs.append(f'    <linearGradient id="{p}silver-v" x1="0" y1="0" x2="0" y2="120" gradientUnits="userSpaceOnUse">'
                f'<stop offset="0" stop-color="{B.SILVER}"/><stop offset="1" stop-color="{B.BLUE_300}"/></linearGradient>')
    return B.build_svg(W, H, f"EO Verity {version}", defs, body)


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else "--template"
    if arg == "--template":
        B.write("release/release-header-template.svg", header("1.3.0"))
    else:
        if any(c not in FIG for c in arg):
            sys.exit("version may use only 0-9 . -")
        B.write(f"release/release-header-{arg}.svg", header(arg))
    print("ok")
