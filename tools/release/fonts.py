"""The client's two faces, drawn from freely licensed fonts, for the release's asset tools (no licensed font ships).

The original drew its text with Windows' MS Sans Serif (a raster font, sserife.fon) and Arial. Neither may be
redistributed. The release draws the same faces, through the same GDI path as the asset step (verity_fontgen), from:
  MS Sans Serif  Wine's replacement sserife.fon (LGPL-2.1-or-later), Debian's fonts-wine 9.0~repack-4, its face
                 renamed "VS Sans Serif" (same length; nothing else in the .fon changed) so that GDI cannot take
                 the installed MS Sans Serif instead; strikes 13, 16 and 20 px, which cover the client's 7, 8 and 10 pt
  Arial          Liberation Sans 2.1.5 (SIL OFL 1.1), Debian's fonts-liberation 1:2.1.5-3, whose advance widths are
                 Arial's; each face is then set in Arial's cell at that size (ARIAL_CELLS: its height, ascent and
                 underline, as GDI reports them), so every line keeps its height and baseline
Both packages come from snapshot.debian.org at fixed versions, checked by SHA-256, and are kept in out/release-cache.
The .eofont files are written with the licences and a README naming the sources and saying what was changed
(docs/client/ADAPTATIONS.md, "The release's fonts", records where their pixels differ from the original's).

The Wine face is LGPL, so its corresponding source goes with it (LGPL 2.1 section 4), in source/: from the same Debian
release's source package (wine 9.0~repack-4, also pinned), fonts/ms_sans_serif.sfd (which sserife.fon is built from),
fonts/genttf.ff and tools/sfnt2fon (the two build steps), Debian's patch to the .sfd, Wine's LICENSE and AUTHORS, and
this project's two conversion programs (this file and client/tools/fontgen/FontGen.cpp).

Usage: python -I tools/release/fonts.py <output folder> [--fontgen EXE]
"""

from __future__ import annotations

import argparse
import hashlib
import io
import lzma
import os
import struct
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CACHE = REPO / "out" / "release-cache"
FONTGEN = REPO / "build" / "client-native-release" / "verity_fontgen.exe"

WINE = ("https://snapshot.debian.org/file/7fc476b0a5fa41b929d1d890d7be9fc48caf5979", "fonts-wine_9.0~repack-4_all.deb",
        "03b60403a2672d070c330e020540041082e03f711b7f6a17ff739e23e58665af")
LIBERATION = ("https://snapshot.debian.org/file/e084722a90e16ede89809ae1e6f164e8c52c2978",
              "fonts-liberation_2.1.5-3_all.deb", "3d5c47480067b9615f6bf9b0eda6eefcab9d837af609827015445e8e759b5b8c")
WINE_SOURCE = ("https://snapshot.debian.org/file/51898f70c42a9ba6d9569213369cdef13f040a56",
               "wine_9.0~repack.orig.tar.xz", "b956a23e00a5083f46c5c5ce0fbb3428460548a55ec1414cc20c6c21c7c8d0a7")
WINE_DEBIAN = ("https://snapshot.debian.org/file/53bce4d5ada06f622ebe26ac9eca4b7ebd61607d",
               "wine_9.0~repack-4.debian.tar.xz", "aeca4b78be3e8e6d36799172d45f99fe5f22f76c9527857bfafad0c57c3dd53d")
# source/NAME: the file in the Wine source package that it is.
WINE_SOURCES = {
    "ms_sans_serif.sfd": "wine-9.0/fonts/ms_sans_serif.sfd",
    "genttf.ff": "wine-9.0/fonts/genttf.ff",
    "sfnt2fon.c": "wine-9.0/tools/sfnt2fon/sfnt2fon.c",
    "sfnt2fon-Makefile.in": "wine-9.0/tools/sfnt2fon/Makefile.in",
    "Wine-LICENSE": "wine-9.0/LICENSE",
    "Wine-AUTHORS": "wine-9.0/AUTHORS",
}
DEBIAN_PATCH = ("debian-fstype.patch", "debian/patches/fixes/fstype.patch")
CONVERSION = {"verity-fonts.py": REPO / "tools" / "release" / "fonts.py",
              "verity-FontGen.cpp": REPO / "client" / "tools" / "fontgen" / "FontGen.cpp"}
LGPL = ("https://www.gnu.org/licenses/old-licenses/lgpl-2.1.txt", "lgpl-2.1.txt",
        "20e50fe7aae3e56378ebf0417d9de904f55a0e61e4df315333e632a4d3555d95")

# Arial's cell at each size the asset step draws, (point size, bold): (tmHeight, tmAscent, underline top, underline
# thickness), as GDI reported them for Arial on Windows 11 at 96 dpi (numbers only; nothing of the font itself).
ARIAL_CELLS = {
    (7, False): (12, 9, 10, 1), (7, True): (11, 9, 10, 1), (8, False): (14, 11, 12, 1), (8, True): (14, 11, 12, 1),
    (9, False): (15, 12, 13, 1), (9, True): (15, 12, 13, 1), (10, False): (16, 13, 14, 1),
    (10, True): (16, 13, 14, 1), (11, False): (17, 14, 16, 1), (11, True): (18, 14, 16, 2),
    (12, False): (18, 15, 17, 1), (12, True): (19, 15, 17, 2), (13, False): (19, 15, 17, 1),
    (13, True): (19, 15, 17, 2), (14, False): (22, 18, 20, 1), (14, True): (22, 18, 20, 2),
    (15, False): (23, 19, 21, 1), (15, True): (24, 19, 21, 2), (16, False): (24, 19, 21, 2),
    (16, True): (24, 19, 21, 2), (17, False): (26, 21, 23, 2), (17, True): (27, 22, 24, 2),
    (18, False): (27, 21, 24, 2), (18, True): (29, 23, 26, 3), (19, False): (28, 23, 26, 2),
    (19, True): (30, 24, 27, 3), (20, False): (32, 26, 29, 2), (20, True): (32, 25, 28, 3),
}

ORIGINAL_FACE = b"MS Sans Serif\0"
RENAMED_FACE = b"VS Sans Serif\0"
FACES = {"MS Sans Serif": "VS Sans Serif", "Arial": "Liberation Sans"}

README = """The fonts EO Verity's page draws its text with

The original client drew its text with Windows' MS Sans Serif and Arial, which may not be redistributed. These
.eofont files hold the same faces, drawn by Windows' GDI as the original drew them, from freely licensed fonts. The
.eofont format is glyph bitmaps: for each of the 256 Windows-1252 characters, its pixels, its advance and its offset,
and the face's cell (height, ascent, underline). No font program is in this folder.

MS_Sans_Serif-*.eofont
  Made from Wine's MS Sans Serif replacement, sserife.fon, as built by Debian (fonts-wine 9.0~repack-4) from Wine
  9.0's fonts/ms_sans_serif.sfd. Copyright (C) 2004 Huw D M Davies, Dmitry Timoshkov, and the Wine project authors
  (source/Wine-AUTHORS). GNU Lesser General Public License 2.1 or later (LICENSE-Wine-fonts.txt). The corresponding
  source is in source/ (source/README.txt says how it builds).
  Changed by EO Verity on 2026-11-27 (each release build repeats the same steps, tools/release/fonts.py):
  1. In sserife.fon, the face name "MS Sans Serif" was replaced by "VS Sans Serif" in every place it appears (the
     font directory, each of the three strikes and the module description), so that Windows draws this font and not
     an installed MS Sans Serif. Nothing else in the file was changed.
  2. That font was drawn by Windows' GDI (CreateFont, non-antialiased, 96 dpi) at every size from 7 to 20 points,
     regular and bold (bold being GDI's own emboldening of the regular strikes), into .eofont glyph bitmaps for
     Windows-1252 characters 0-255.
  3. Each .eofont records the face name "MS Sans Serif", the name the client asks for, and is named after it.

Arial-*.eofont
  Made from Liberation Sans 2.1.5, LiberationSans-Regular.ttf and LiberationSans-Bold.ttf, as packaged by Debian
  (fonts-liberation 1:2.1.5-3). Digitized data copyright (c) 2010 Google Corporation with Reserved Font Arimo, Tinos
  and Cousine; copyright (c) 2012 Red Hat, Inc. with Reserved Font Name Liberation. SIL Open Font License 1.1
  (LICENSE-Liberation.txt). Source: https://github.com/liberationfonts/liberation-fonts (tag 2.1.5).
  Changed by EO Verity on 2026-11-27 (each release build repeats the same steps, tools/release/fonts.py):
  1. The two fonts were drawn by Windows' GDI (CreateFont, non-antialiased, 96 dpi) at every size from 7 to 20
     points, regular and bold, into .eofont glyph bitmaps for Windows-1252 characters 0-255. The font files
     themselves were not changed.
  2. Each face was then moved into Arial's cell at its size: the glyphs' rows were shifted so their baseline sits at
     Arial's ascent, and the cell's height, ascent, underline row and underline thickness were set to Arial's (as
     Windows reports them for Arial at that size). The glyphs' shapes, advances and left offsets were not changed.
  3. Each .eofont records the face name "Arial", the name the client asks for, and is named after it; none uses the
     Reserved Font Names.

The asset step (assets.py) copies these files into the site's assets/verity/fonts/.
"""

SOURCE_README = """Corresponding source of MS_Sans_Serif-*.eofont (GNU LGPL 2.1 or later: ../LICENSE-Wine-fonts.txt)

From Debian's wine 9.0~repack-4 source package (snapshot.debian.org: wine_9.0~repack.orig.tar.xz, SHA-256
b956a23e00a5083f46c5c5ce0fbb3428460548a55ec1414cc20c6c21c7c8d0a7, and wine_9.0~repack-4.debian.tar.xz, SHA-256
aeca4b78be3e8e6d36799172d45f99fe5f22f76c9527857bfafad0c57c3dd53d), unchanged:

  ms_sans_serif.sfd     Wine's fonts/ms_sans_serif.sfd (a FontForge bitmap font; its UComments name the .fon files
                        built from it: sserife.fon is "-d 129 13,1252,5 16,1252,7 20,1252,8")
  debian-fstype.patch   Debian's patch debian/patches/fixes/fstype.patch, applied before the build (it sets
                        FSType: 0 in ms_sans_serif.sfd, among other fonts)
  genttf.ff             Wine's fonts/genttf.ff: FontForge turns the .sfd into a bitmap-only TrueType file
  sfnt2fon.c            Wine's tools/sfnt2fon/sfnt2fon.c, with sfnt2fon-Makefile.in: turns that file into
                        sserife.fon (sfnt2fon -q -o sserife.fon ms_sans_serif.ttf -d 129 13,1252,5 16,1252,7
                        20,1252,8)
  Wine-LICENSE          Wine's LICENSE
  Wine-AUTHORS          Wine's AUTHORS, the copyright holders

The rest of Wine's build (configure, tools/makedep.c, include/) is in the same source package.

EO Verity's conversion from sserife.fon to the .eofont files (MIT, the EO Verity licence):

  verity-fonts.py       tools/release/fonts.py: renames the face, runs the drawing program, writes these files
  verity-FontGen.cpp    client/tools/fontgen/FontGen.cpp: the drawing program (Windows GDI)
"""


def fetch(source: tuple[str, str, str]) -> bytes:
    url, name, sha256 = source
    path = CACHE / name
    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == sha256:
        return path.read_bytes()
    with urllib.request.urlopen(url, timeout=300) as response:
        data = response.read()
    digest = hashlib.sha256(data).hexdigest()
    if digest != sha256:
        raise SystemExit(f"{url}: SHA-256 {digest}, expected {sha256}")
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return data


def deb_files(deb: bytes) -> tarfile.TarFile:
    """The data archive of a .deb (an ar archive holding data.tar.xz)."""
    if deb[:8] != b"!<arch>\n":
        raise SystemExit("not a .deb")
    at = 8
    while at < len(deb):
        name = deb[at:at + 16].decode("ascii").strip()
        size = int(deb[at + 48:at + 58].decode("ascii").strip())
        body = deb[at + 60:at + 60 + size]
        if name.startswith("data.tar.xz"):
            return tarfile.open(fileobj=io.BytesIO(lzma.decompress(body)))
        at += 60 + size + (size & 1)
    raise SystemExit("the .deb has no data.tar.xz")


def member(archive: tarfile.TarFile, name: str) -> bytes:
    handle = archive.extractfile(name)
    if handle is None:
        raise SystemExit(f"{name}: not in the package")
    return handle.read()


def renamed_sserife(fon: bytes) -> bytes:
    """Wine's sserife.fon with its face called VS Sans Serif: every copy of the name (the font directory, each strike
    and the module's description) is the same length, so no offset moves."""
    if fon.count(ORIGINAL_FACE) == 0 or RENAMED_FACE in fon:
        raise SystemExit("sserife.fon: not the expected font")
    return fon.replace(ORIGINAL_FACE, RENAMED_FACE)


def in_cell(face: bytes, cell: tuple[int, int, int, int]) -> bytes:
    """An .eofont face moved into another cell: every glyph's rows shifted so the baselines meet, the cell's height,
    ascent and underline replaced. Ink the new cell cannot hold is an error, not a crop."""
    height, ascent, underline_top, underline_thickness = cell
    at = 9 + face[8] + 5
    old_height, old_ascent, _top, _thickness, overhang = struct.unpack_from("<5i", face, at)
    shift = ascent - old_ascent
    out = bytearray(face[:at]) + struct.pack("<5i", height, ascent, underline_top, underline_thickness, overhang)
    at += 20
    for _ in range(256):
        advance, left, width, rows = struct.unpack_from("<4i", face, at)
        at += 16
        pixels = face[at:at + width * rows]
        at += width * rows
        if width == 0:
            out += struct.pack("<4i", advance, 0, 0, 0)
            continue
        moved = bytearray(width * height)
        for y in range(rows):
            line = pixels[y * width:(y + 1) * width]
            if not 0 <= y + shift < height:
                if any(line):
                    raise SystemExit(f"a glyph's ink falls outside Arial's cell {cell}")
                continue
            moved[(y + shift) * width:(y + shift + 1) * width] = line
        out += struct.pack("<4i", advance, left, width, height) + moved
    return bytes(out)


def write_sources(folder: Path) -> None:
    """The Wine face's corresponding source and this project's conversion programs (SOURCE_README)."""
    if folder.exists():
        for stale in folder.iterdir():
            stale.unlink()
    folder.mkdir(parents=True, exist_ok=True)
    wine = tarfile.open(fileobj=io.BytesIO(fetch(WINE_SOURCE)))
    for name, path in WINE_SOURCES.items():
        (folder / name).write_bytes(member(wine, path))
    debian = tarfile.open(fileobj=io.BytesIO(fetch(WINE_DEBIAN)))
    (folder / DEBIAN_PATCH[0]).write_bytes(member(debian, DEBIAN_PATCH[1]))
    for name, path in CONVERSION.items():
        (folder / name).write_bytes(path.read_bytes())
    (folder / "README.txt").write_text(SOURCE_README, encoding="utf-8", newline="\n")


def make(out: Path, fontgen: Path) -> None:
    if not fontgen.is_file():
        raise SystemExit(f"{fontgen}: not built (python -I client/tools/build.py native --config Release "
                         "--target verity_fontgen)")
    wine = deb_files(fetch(WINE))
    liberation = deb_files(fetch(LIBERATION))
    work = CACHE / "fonts-work"
    work.mkdir(parents=True, exist_ok=True)
    faces = "./usr/share/fonts/truetype/liberation/"
    files = {
        "sserife-vs.fon": renamed_sserife(member(wine, "./usr/share/wine/fonts/sserife.fon")),
        "LiberationSans-Regular.ttf": member(liberation, faces + "LiberationSans-Regular.ttf"),
        "LiberationSans-Bold.ttf": member(liberation, faces + "LiberationSans-Bold.ttf"),
    }
    for name, data in files.items():
        (work / name).write_bytes(data)
    out.mkdir(parents=True, exist_ok=True)
    for stale in out.glob("*.eofont"):
        stale.unlink()
    cmd = [str(fontgen), str(out), "nonantialiased"]
    for name in files:
        cmd += ["--font-file", str(work / name)]
    for face, substitute in FACES.items():
        cmd += ["--face", f"{face}={substitute}"]
    flags = (subprocess.CREATE_NO_WINDOW | 0x40) if os.name == "nt" else 0  # 0x40: IDLE_PRIORITY_CLASS
    result = subprocess.run(cmd, capture_output=True, text=True, creationflags=flags, check=False)
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    if result.returncode != 0:
        raise SystemExit(f"verity_fontgen failed ({result.returncode})")
    for (size, bold), cell in ARIAL_CELLS.items():
        path = out / f"Arial-{size}{'-bold' if bold else ''}.eofont"
        path.write_bytes(in_cell(path.read_bytes(), cell))
    (out / "README.txt").write_text(README, encoding="utf-8", newline="\n")
    write_sources(out / "source")
    (out / "LICENSE-Wine-fonts.txt").write_bytes(fetch(LGPL))
    (out / "LICENSE-Liberation.txt").write_bytes(member(liberation, "./usr/share/doc/fonts-liberation/copyright"))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--fontgen", type=Path, default=FONTGEN)
    args = parser.parse_args(argv)
    make(args.out, args.fontgen)
    print(f"fonts: {len(list(args.out.glob('*.eofont')))} faces in {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
