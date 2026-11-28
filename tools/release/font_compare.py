"""Compares two folders of .eofont faces, glyph by glyph, and draws a sample of each face the client uses.

Usage: python -I tools/release/font_compare.py <original folder> <other folder> [--png FILE] [--json FILE]

For each face the client sets (USED), over the printable Windows-1252 characters: how many glyphs are identical
(same advance, offset and pixels), how many differ only in their pixels, and how many have another advance (which
moves the text after them); and the face's cell height and ascent. --png draws, per face at 2x, a sample line in
the original, in the other, and their difference (red: ink only in the original, blue: ink only in the other).
docs/client/ADAPTATIONS.md, "The release's fonts".
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
import zlib
from pathlib import Path

# The faces the client's code sets (client/game: Font->Name, Font->Size, fsBold), as (file stem, label).
USED = [
    ("MS_Sans_Serif-7", "MS Sans Serif 7 pt"),
    ("MS_Sans_Serif-8", "MS Sans Serif 8 pt"),
    ("MS_Sans_Serif-8-bold", "MS Sans Serif 8 pt bold"),
    ("MS_Sans_Serif-10", "MS Sans Serif 10 pt"),
    ("Arial-7", "Arial 7 pt"),
    ("Arial-9", "Arial 9 pt"),
    ("Arial-16", "Arial 16 pt"),
    ("Arial-20", "Arial 20 pt"),
]
SAMPLE = "Endless Online: Wanderer 0123456789 (hp 40/40) Ägir's café, ok!"
PRINTABLE = [c for c in range(32, 256) if c != 127 and not 128 <= c < 160]
SCALE = 2
GAP = 4


def read_face(path: Path) -> dict:
    data = path.read_bytes()
    if data[:4] != b"EOFN":
        raise SystemExit(f"{path}: not an .eofont")
    at = 8
    name_length = data[at]
    at += 1 + name_length
    at += 4 + 1  # point size, bold
    height, ascent, underline_top, underline_thickness, overhang = struct.unpack_from("<5i", data, at)
    at += 20
    glyphs = []
    for _ in range(256):
        advance, left, width, rows = struct.unpack_from("<4i", data, at)
        at += 16
        pixels = data[at:at + width * rows]
        at += width * rows
        glyphs.append((advance, left, width, rows, pixels))
    return {"height": height, "ascent": ascent, "overhang": overhang, "glyphs": glyphs}


def compare(original: dict, other: dict) -> dict:
    same = pixels = advance = 0
    for c in PRINTABLE:
        a, b = original["glyphs"][c], other["glyphs"][c]
        if a == b:
            same += 1
        elif a[0] != b[0]:
            advance += 1
        else:
            pixels += 1
    return {"glyphs": len(PRINTABLE), "identical": same, "pixels_only": pixels, "other_advance": advance,
            "height": [original["height"], other["height"]], "ascent": [original["ascent"], other["ascent"]],
            "sample_width": [line_width(original), line_width(other)]}


def line_width(face: dict) -> int:
    return sum(face["glyphs"][b][0] for b in SAMPLE.encode("cp1252")) + face["overhang"]


def draw(face: dict, width: int) -> list[list[int]]:
    """The sample line as GDI drew it: 1 where there is ink."""
    rows = [[0] * width for _ in range(face["height"])]
    pen = 0
    for byte in SAMPLE.encode("cp1252"):
        advance, left, glyph_width, glyph_rows, pixels = face["glyphs"][byte]
        for y in range(glyph_rows):
            for x in range(glyph_width):
                if pixels[y * glyph_width + x] and 0 <= pen + left + x < width and y < len(rows):
                    rows[y][pen + left + x] = 1
        pen += advance
    return rows


def png(path: Path, pixels: list[list[tuple[int, int, int]]]) -> None:
    height, width = len(pixels), len(pixels[0])
    raw = b"".join(b"\0" + bytes(v for p in row for v in p) for row in pixels)

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def sheet(pairs: list[tuple[dict, dict]]) -> list[list[tuple[int, int, int]]]:
    width = max(max(line_width(a), line_width(b)) for a, b in pairs) + 2
    paper, ink, red, blue = (255, 255, 255), (0, 0, 0), (220, 40, 40), (40, 80, 230)
    out: list[list[tuple[int, int, int]]] = []
    for original, other in pairs:
        first, second = draw(original, width), draw(other, width)
        rows = max(len(first), len(second))
        first += [[0] * width for _ in range(rows - len(first))]
        second += [[0] * width for _ in range(rows - len(second))]
        for line in (first, second):
            out += [[ink if v else paper for v in row] for row in line]
            out += [[paper] * width for _ in range(GAP // 2)]
        for a_row, b_row in zip(first, second):
            out.append([ink if a and b else red if a else blue if b else paper for a, b in zip(a_row, b_row)])
        out += [[(200, 200, 200)] * width] + [[paper] * width for _ in range(GAP)]
    return [[p for p in row for _ in range(SCALE)] for row in out for _ in range(SCALE)]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("original", type=Path)
    parser.add_argument("other", type=Path)
    parser.add_argument("--png", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    report = {}
    pairs = []
    for stem, label in USED:
        original = read_face(args.original / f"{stem}.eofont")
        other = read_face(args.other / f"{stem}.eofont")
        report[label] = compare(original, other)
        pairs.append((original, other))
        r = report[label]
        print(f"{label}: {r['identical']}/{r['glyphs']} identical, {r['pixels_only']} differ in pixels only, "
              f"{r['other_advance']} in advance; height {r['height'][0]}/{r['height'][1]}, ascent "
              f"{r['ascent'][0]}/{r['ascent'][1]}; sample {r['sample_width'][0]}/{r['sample_width'][1]} px")
    if args.png:
        png(args.png, sheet(pairs))
    if args.json:
        args.json.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
