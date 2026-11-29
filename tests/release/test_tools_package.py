"""The tools package's asset step, laid out as verity-release lays it out (assets.py, egfpatch.py, soundfont.py and
startup-assets.json side by side, the drawn faces in fonts/), run on stand-in data for 0.3.29K. The packages' own
checks are verity-release's (tools/release/tests).

Usage: python -I -m unittest discover -s tests/release
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def quiet() -> dict:
    """Idle priority and no console window on Windows; nice 19 elsewhere."""
    if os.name == "nt":
        return {"creationflags": 0x40 | 0x08000000}  # IDLE_PRIORITY_CLASS, CREATE_NO_WINDOW
    return {"preexec_fn": lambda: os.nice(19)}  # noqa: PLW1509 - nice before exec is the point


def stand_in_library(bitmaps: dict[int, bytes]) -> bytes:
    """A resource-only PE file of RT_BITMAPs, as an .egf is: one .rsrc section."""
    sys.path.insert(0, str(REPO / "client" / "tools"))
    import egfpatch  # noqa: PLC0415

    rva, align, headers = 0x1000, 0x200, 0x400
    section = egfpatch._build({egfpatch.RT_BITMAP: {rid: [(1033, dib, 0)] for rid, dib in bitmaps.items()}}, rva)
    raw = egfpatch._align(len(section), align)
    out = bytearray(headers)
    out[:2] = b"MZ"
    struct.pack_into("<I", out, 0x3C, 0x40)
    out[0x40:0x44] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", out, 0x44, 0x14C, 1, 0, 0, 0, 0xE0, 0x2102)
    struct.pack_into("<H", out, 0x58, 0x10B)
    struct.pack_into("<II", out, 0x58 + 32, rva, align)
    struct.pack_into("<II", out, 0x58 + 56, rva + egfpatch._align(len(section), rva), headers)
    struct.pack_into("<I", out, 0x58 + 92, 16)
    struct.pack_into("<II", out, 0x58 + 96 + 16, rva, len(section))
    struct.pack_into("<8sIIIIIIHHI", out, 0x58 + 0xE0, b".rsrc\0\0\0", len(section), rva, raw, headers, 0, 0, 0, 0,
                     0x40000040)
    return bytes(out) + section + bytes(raw - len(section))


def stand_in_dib(fill: int) -> bytes:
    return struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 0, 0, 0, 0) + bytes([fill]) * 4


class ToolsPackageTest(unittest.TestCase):
    """The tools package's asset step, laid out as the package lays it out, run on stand-in data for 0.3.29K."""

    def test_assets_py_version_0329k_runs_from_the_package(self) -> None:
        with tempfile.TemporaryDirectory(prefix="verity-tools-test-") as scratch:
            root = Path(scratch)
            package = root / "eo-verity-tools"
            package.mkdir()
            for name in ("assets.py", "egfpatch.py", "soundfont.py", "startup-assets.json"):
                shutil.copyfile(REPO / "client" / "tools" / name, package / name)
            (package / "fonts").mkdir()
            (package / "fonts" / "Arial-7.eofont").write_bytes(b"EOFN arial 7")
            data = root / "data-0.0.28"
            for folder in ("gfx", "sfx", "mfx", "jbox", "data", "pub", "maps", "help", "screen", "config"):
                (data / folder).mkdir(parents=True)
            (data / "gfx" / "gfx002.egf").write_bytes(stand_in_library({101: stand_in_dib(1)}))
            (data / "mfx" / "mfx001.mid").write_bytes(b"MThd")
            (data / "config" / "setup.ini").write_bytes(b"Host=eo.example.org\nPort=443\n")
            release_k = root / "Endless03X-K"
            (release_k / "gfx-update").mkdir(parents=True)
            new = stand_in_dib(9)
            (release_k / "gfx-update" / "002-00170.bmp").write_bytes(
                b"BM" + struct.pack("<IHHI", 14 + len(new), 0, 0, 54) + new)
            (release_k / "gfx").mkdir()
            (release_k / "gfx" / "gfx026.egf").write_bytes(stand_in_library({101: stand_in_dib(2)}))
            (release_k / "data").mkdir()
            (release_k / "data" / "dat013.edf").write_bytes(b"captcha")
            (release_k / "Endless.exe").write_bytes(b"MZ never run")
            out = root / "assets-0.3.29k"
            # The music bank is made once per data set; a fresh one is kept (no download in a test).
            music = out / "verity" / "music"
            music.mkdir(parents=True)
            (music / "GeneralUser-GS.sf2").write_bytes(b"bank")
            (music / "LICENSE-GeneralUser-GS.txt").write_bytes(b"licence")
            later = time.time() + 3600
            for path in music.iterdir():
                os.utime(path, (later, later))
            done = subprocess.run([sys.executable, "-I", str(package / "assets.py"), "--version", "0.3.29k",
                                   "--from", str(data), "--update", str(release_k), "--out", str(out)],
                                  capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL,
                                  **quiet())
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("update: 2 files copied, 1 bitmaps written into the libraries", done.stdout)
            self.assertTrue((out / "gfx" / "gfx026.egf").is_file())
            self.assertTrue((out / "data" / "dat013.edf").is_file())
            self.assertFalse((out / "Endless.exe").exists())
            sys.path.insert(0, str(REPO / "client" / "tools"))
            import assets  # noqa: PLC0415

            patched = (out / "gfx" / "gfx002.egf").read_bytes()
            ids = {rid: patched[start:start + size] for rid, start, size in assets.bitmap_resources(patched)}
            self.assertEqual(ids[170], new)
            self.assertEqual(ids[101], stand_in_dib(1))
            self.assertTrue((out / "verity" / "manifest.json").is_file())
            self.assertFalse((out / "verity" / "startup").exists())  # no 0.3.29K start-up list learned yet


if __name__ == "__main__":
    os.chdir(REPO)
    unittest.main()
