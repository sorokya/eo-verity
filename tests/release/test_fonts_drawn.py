"""tools/release/fonts.py and verity_fontgen: the release's fonts are drawn the same every time, and the control
characters' advances (0-31 and 127) are the font files' own, not Windows' text processing's (which can answer
differently from one run to the next on the same machine).

Draws the release fonts twice (about ten seconds each) with build/client-native-release/verity_fontgen.exe, from the
free fonts in out/release-cache; skipped where either is missing (no download is made) or off Windows.

Usage: python -I -m unittest discover -s tests/release -p test_fonts_drawn.py
"""

from __future__ import annotations

import io
import os
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools" / "release"))
import fonts  # noqa: E402

CONTROLS = [*range(32), 127]


def missing() -> str:
    if os.name != "nt":
        return "verity_fontgen draws through Windows' GDI"
    if not fonts.FONTGEN.is_file():
        return (f"needs {fonts.FONTGEN.relative_to(REPO).as_posix()} (python -I client/tools/build.py native "
                "--config Release --target verity_fontgen)")
    for _url, name, _sha in (fonts.WINE, fonts.LIBERATION):
        if not (fonts.CACHE / name).is_file():
            return f"needs out/release-cache/{name} (python -I tools/release.py downloads it)"
    return ""


def advances(eofont: bytes) -> list[int]:
    """Each character's advance in an .eofont (platform/include/verity/text/FontLibrary.h)."""
    pos = 8
    pos += 1 + eofont[pos] + 4 + 1 + 5 * 4
    out = []
    for _ in range(256):
        advance, _left, width, height = struct.unpack_from("<iiii", eofont, pos)
        pos += 16 + width * height
        out.append(advance)
    return out


def truetype_advances(ttf: bytes, codes: list[int]) -> dict[int, tuple[int, int]]:
    """Each code point's (glyph, advance in font units) from the font's cmap (format 4, Windows Unicode) and hmtx;
    a code point the cmap does not map is glyph 0."""
    tables = {}
    count = struct.unpack_from(">H", ttf, 4)[0]
    for i in range(count):
        tag, _sum, offset, _length = struct.unpack_from(">4sIII", ttf, 12 + 16 * i)
        tables[tag] = offset
    cmap = tables[b"cmap"]
    subtable = None
    for i in range(struct.unpack_from(">H", ttf, cmap + 2)[0]):
        platform, encoding, offset = struct.unpack_from(">HHI", ttf, cmap + 4 + 8 * i)
        if (platform, encoding) == (3, 1):
            subtable = cmap + offset
    assert subtable is not None and struct.unpack_from(">H", ttf, subtable)[0] == 4
    segments = struct.unpack_from(">H", ttf, subtable + 6)[0] // 2
    ends = struct.unpack_from(f">{segments}H", ttf, subtable + 14)
    starts = struct.unpack_from(f">{segments}H", ttf, subtable + 16 + 2 * segments)
    deltas = struct.unpack_from(f">{segments}h", ttf, subtable + 16 + 4 * segments)
    range_at = subtable + 16 + 6 * segments
    range_offsets = struct.unpack_from(f">{segments}H", ttf, range_at)

    def glyph(code: int) -> int:
        for i in range(segments):
            if starts[i] <= code <= ends[i]:
                if range_offsets[i] == 0:
                    return (code + deltas[i]) & 0xFFFF
                at = range_at + 2 * i + range_offsets[i] + 2 * (code - starts[i])
                found = struct.unpack_from(">H", ttf, at)[0]
                return (found + deltas[i]) & 0xFFFF if found else 0
        return 0

    metrics = struct.unpack_from(">H", ttf, tables[b"hhea"] + 34)[0]
    out = {}
    for code in codes:
        g = glyph(code)
        out[code] = (g, struct.unpack_from(">H", ttf, tables[b"hmtx"] + 4 * min(g, metrics - 1))[0])
    return out


def units_per_em(ttf: bytes) -> int:
    count = struct.unpack_from(">H", ttf, 4)[0]
    for i in range(count):
        tag, _sum, offset, _length = struct.unpack_from(">4sIII", ttf, 12 + 16 * i)
        if tag == b"head":
            return struct.unpack_from(">H", ttf, offset + 18)[0]
    raise AssertionError("no head table")


def raster_strikes(fon: bytes) -> list[tuple[int, int, int, list[int]]]:
    """Each strike's (first character, last character, default character, widths from the first character on) in a
    .fon's FONT resources (Windows 2.x and 3.x font files: a 118- or 148-byte header, then the character table)."""
    ne = struct.unpack_from("<I", fon, 0x3C)[0]
    table = ne + struct.unpack_from("<H", fon, ne + 0x24)[0]
    shift = struct.unpack_from("<H", fon, table)[0]
    pos = table + 2
    out = []
    while True:
        kind, count = struct.unpack_from("<HH", fon, pos)
        if kind == 0:
            return out
        pos += 8
        for _ in range(count):
            offset = struct.unpack_from("<H", fon, pos)[0] << shift
            if kind == 0x8008:  # RT_FONT
                first, last, default = fon[offset + 95], fon[offset + 96], fon[offset + 97]
                version = struct.unpack_from("<H", fon, offset)[0]
                table_at, entry = (offset + 148, 6) if version >= 0x300 else (offset + 118, 4)
                widths = [struct.unpack_from("<H", fon, table_at + entry * i)[0] for i in range(last - first + 1)]
                out.append((first, last, first + default, widths))
            pos += 12


@unittest.skipIf(missing(), missing())
class FontsDrawn(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.scratch = tempfile.TemporaryDirectory()
        cls.draws = []
        for run in ("first", "second"):
            out = Path(cls.scratch.name) / run
            with redirect_stdout(io.StringIO()):
                fonts.make(out, fonts.FONTGEN)
            cls.draws.append({p.name: p.read_bytes() for p in sorted(out.glob("*.eofont"))})
        cls.work = fonts.CACHE / "fonts-work"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.scratch.cleanup()

    def test_two_draws_are_the_same_bytes(self) -> None:
        first, second = self.draws
        self.assertEqual(len(first), 56)
        self.assertEqual(sorted(first), sorted(second))
        for name in first:
            self.assertEqual(first[name], second[name], name)

    def test_arials_controls_are_liberations_own_advances(self) -> None:
        for style in ("Regular", "Bold"):
            ttf = (self.work / f"LiberationSans-{style}.ttf").read_bytes()
            em = units_per_em(ttf)
            table = truetype_advances(ttf, CONTROLS)
            for size in range(7, 21):
                name = f"Arial-{size}{'-bold' if style == 'Bold' else ''}.eofont"
                ppem = (size * 96 + 36) // 72  # MulDiv(size, 96, 72): the font's height in pixels
                got = advances(self.draws[0][name])
                for code in CONTROLS:
                    glyph, units = table[code]
                    with self.subTest(name=name, character=code, glyph=glyph):
                        self.assertEqual(got[code], (units * ppem + em // 2) // em)

    def test_ms_sans_serifs_controls_are_its_width_tables(self) -> None:
        # GDI draws a size from one of the three strikes, scaled by a whole number, and bold one pixel wider. The
        # strike and scale are the ones that give every printable ASCII character its drawn advance; a control
        # character then has its own width in that strike's table or, outside the strike's range, the default
        # character's.
        strikes = raster_strikes((self.work / "sserife-vs.fon").read_bytes())
        self.assertEqual(len(strikes), 3)

        def width(strike: tuple[int, int, int, list[int]], code: int) -> int:
            first, last, default, widths = strike
            return widths[(code if first <= code <= last else default) - first]

        for name, data in self.draws[0].items():
            if not name.startswith("MS_Sans_Serif-"):
                continue
            got = advances(data)
            bold = 1 if name.endswith("-bold.eofont") else 0
            fits = [(strike, scale) for strike in strikes for scale in (1, 2, 3)
                    if all(got[c] == scale * width(strike, c) + bold for c in range(32, 127))]
            self.assertTrue(fits, f"{name}: no strike and scale give its printable advances")
            strike, scale = fits[0]
            for code in CONTROLS:
                with self.subTest(name=name, character=code):
                    self.assertEqual(got[code], scale * width(strike, code) + bold)


if __name__ == "__main__":
    unittest.main()
