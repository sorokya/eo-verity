"""client/tools/egfpatch.py: the 0.3 releases' graphics updates written into an .egf library (run: python -I -m
unittest discover -s tests/client/tools)."""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "client", "tools"))
import assets  # noqa: E402
import egfpatch  # noqa: E402

SECTION_ALIGN = 0x1000
FILE_ALIGN = 0x200
HEADERS = 0x400


def dib(width, height, fill):
    """A 24-bit bottom-up DIB, its rows padded to four bytes."""
    stride = (width * 3 + 3) // 4 * 4
    header = struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, 0, stride * height, 0, 0, 0, 0)
    return header + bytes([fill]) * (stride * height)


def bmp(dib_bytes):
    """The .bmp file of a DIB: the 14-byte file header, then the DIB."""
    return b"BM" + struct.pack("<IHHI", 14 + len(dib_bytes), 0, 0, 14 + 40) + dib_bytes


def library(tree):
    """A resource-only PE file (as an .egf is) whose one section, .rsrc, holds `tree`, then a .reloc after it."""
    rsrc_rva = SECTION_ALIGN
    section = egfpatch._build(tree, rsrc_rva)
    raw_size = egfpatch._align(len(section), FILE_ALIGN)
    reloc_rva = egfpatch._align(rsrc_rva + len(section), SECTION_ALIGN)
    reloc = bytes(FILE_ALIGN)
    out = bytearray(HEADERS)
    out[:2] = b"MZ"
    struct.pack_into("<I", out, 0x3C, 0x40)
    out[0x40:0x44] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", out, 0x44, 0x14C, 2, 0, 0, 0, 0xE0, 0x2102)
    optional = 0x58
    struct.pack_into("<H", out, optional, 0x10B)
    struct.pack_into("<II", out, optional + 32, SECTION_ALIGN, FILE_ALIGN)
    struct.pack_into("<II", out, optional + 56, reloc_rva + SECTION_ALIGN, HEADERS)
    struct.pack_into("<I", out, optional + 92, 16)
    struct.pack_into("<II", out, optional + 96 + 2 * 8, rsrc_rva, len(section))
    table = optional + 0xE0
    struct.pack_into("<8sIIIIIIHHI", out, table, b".rsrc\0\0\0", len(section), rsrc_rva, raw_size, HEADERS,
                     0, 0, 0, 0, 0x40000040)
    struct.pack_into("<8sIIIIIIHHI", out, table + 40, b".reloc\0\0", len(reloc), reloc_rva, len(reloc),
                     HEADERS + raw_size, 0, 0, 0, 0, 0x42000040)
    return bytes(out) + section + bytes(raw_size - len(section)) + reloc


def bitmaps(data):
    """{id: DIB} as the asset step reads the library (an independent reader of the same directory)."""
    return {rid: data[start:start + size] for rid, start, size in assets.bitmap_resources(data)}


class PatchLibraryTest(unittest.TestCase):
    def setUp(self):
        self.old = {101: dib(2, 2, 1), 102: dib(3, 1, 2), 105: dib(1, 1, 3)}
        tree = {egfpatch.RT_BITMAP: {rid: [(1033, image, 0)] for rid, image in self.old.items()},
                "DVCLAL": {"PACKAGEINFO": [(0, b"named", 0)]}}
        self.egf = library(tree)

    def test_replaces_adds_and_keeps(self):
        new_102, new_110 = dib(4, 4, 9), dib(2, 3, 8)
        out = egfpatch.patch_library(self.egf, {102: new_102, 110: new_110})
        got = bitmaps(out)
        self.assertEqual(got[102], new_102)
        self.assertEqual(got[110], new_110)
        self.assertEqual(got[101], self.old[101])
        self.assertEqual(got[105], self.old[105])
        self.assertEqual(sorted(got), [101, 102, 105, 110])

    def test_keeps_languages_and_named_resources(self):
        out = egfpatch.patch_library(self.egf, {101: dib(1, 2, 7)})
        tree = egfpatch._resources(egfpatch._Pe(out))
        self.assertEqual([language for language, _blob, _cp in tree[egfpatch.RT_BITMAP][101]], [1033])
        self.assertEqual(tree["DVCLAL"]["PACKAGEINFO"], [(0, b"named", 0)])

    def test_the_new_section_is_last_and_the_old_bytes_stay(self):
        out = egfpatch.patch_library(self.egf, {110: dib(1, 1, 5)})
        table = 0x58 + 0xE0
        self.assertEqual(out[table:table + 80], self.egf[table:table + 80])  # the old sections' headers
        self.assertEqual(out[HEADERS:len(self.egf)], self.egf[HEADERS:])  # and their bytes
        pe = egfpatch._Pe(out)
        self.assertEqual(pe.sections, 3)
        rva = struct.unpack_from("<I", out, pe.directories + 2 * 8)[0]
        self.assertEqual(rva, max(va for va, _size, _raw, _raw_size in pe.table))
        size_of_image = struct.unpack_from("<I", out, pe.optional + 56)[0]
        self.assertGreaterEqual(size_of_image, rva + 1)
        self.assertEqual(size_of_image % SECTION_ALIGN, 0)

    def test_patching_twice_equals_the_second_set_over_the_first(self):
        first = {102: dib(2, 2, 4), 110: dib(1, 1, 4)}
        second = {102: dib(2, 2, 6), 111: dib(1, 1, 6)}
        chained = bitmaps(egfpatch.patch_library(egfpatch.patch_library(self.egf, first), second))
        self.assertEqual(chained[102], second[102])
        self.assertEqual(chained[110], first[110])
        self.assertEqual(chained[111], second[111])

    def test_a_library_with_no_room_for_another_section_header_is_refused(self):
        tight = bytearray(self.egf)
        optional = 0x58
        struct.pack_into("<I", tight, optional + 60, optional + 0xE0 + 2 * 40)  # SizeOfHeaders: two headers, no more
        with self.assertRaises(ValueError):
            egfpatch.patch_library(bytes(tight), {110: dib(1, 1, 5)})

    def test_not_a_pe_file(self):
        with self.assertRaises(ValueError):
            egfpatch.patch_library(b"MZ" + bytes(0x3A) + struct.pack("<I", 0x40) + b"NE\0\0" + bytes(300), {})


class UpdateFolderTest(unittest.TestCase):
    def test_reads_lll_iiiii_bitmaps_as_dibs(self):
        image = dib(2, 2, 3)
        with tempfile.TemporaryDirectory() as folder:
            for name in ("002-00170.bmp", "008-00109.BMP", "readme.txt", "02-170.bmp"):
                with open(os.path.join(folder, name), "wb") as handle:
                    handle.write(bmp(image))
            found = egfpatch.updates_in(folder)
        self.assertEqual(found, {2: {170: image}, 8: {109: image}})

    def test_a_bmp_with_its_pixels_after_a_gap(self):
        image = dib(1, 1, 5)
        gapped = b"BM" + struct.pack("<IHHI", 14 + len(image) + 4, 0, 0, 14 + 40 + 4) + image[:40] + bytes(4) \
            + image[40:]
        self.assertEqual(egfpatch.dib_from_bmp(gapped), image)

    def test_not_a_bmp(self):
        with self.assertRaises(ValueError):
            egfpatch.dib_from_bmp(b"GIF89a" + bytes(60))

    def test_a_palette_and_bitfield_masks_stay_in_the_dib(self):
        # 8 bits with a two-colour palette (biClrUsed 2), then a gap the file header skips.
        header = struct.pack("<IiiHHIIiiII", 40, 4, 1, 1, 8, 0, 4, 0, 0, 2, 0)
        palette = bytes([0, 0, 0, 0, 255, 255, 255, 0])
        pixels = bytes([0, 1, 1, 0])
        image = header + palette + pixels
        offset = 14 + len(header) + len(palette) + 6
        file = b"BM" + struct.pack("<IHHI", offset + len(pixels), 0, 0, offset) + header + palette + bytes(6) + pixels
        self.assertEqual(egfpatch.dib_from_bmp(file), image)
        # 8 bits, biClrUsed 0: the whole 256-colour palette.
        full = struct.pack("<IiiHHIIiiII", 40, 4, 1, 1, 8, 0, 4, 0, 0, 0, 0) + bytes(1024)
        self.assertEqual(egfpatch.dib_from_bmp(b"BM" + struct.pack("<IHHI", 0, 0, 0, 14 + len(full)) + full + pixels),
                         full + pixels)
        # 16 bits, BI_BITFIELDS with a 40-byte header: the three masks follow it.
        masks = struct.pack("<III", 0xF800, 0x07E0, 0x001F)
        rgb565 = struct.pack("<IiiHHIIiiII", 40, 2, 1, 1, 16, 3, 4, 0, 0, 0, 0) + masks
        self.assertEqual(egfpatch.dib_from_bmp(b"BM" + struct.pack("<IHHI", 0, 0, 0, 14 + len(rgb565)) + rgb565
                                               + bytes(4)), rgb565 + bytes(4))

    def test_pixels_said_to_start_inside_the_header_are_refused(self):
        full = struct.pack("<IiiHHIIiiII", 40, 4, 1, 1, 8, 0, 4, 0, 0, 0, 0) + bytes(1024) + bytes(4)
        with self.assertRaises(ValueError):
            egfpatch.dib_from_bmp(b"BM" + struct.pack("<IHHI", 0, 0, 0, 14 + 40 + 512) + full)


class ApplyUpdateTest(unittest.TestCase):
    """assets.py --version 0.3.29k --update DIR: the release's files over the copied data, its bitmaps patched in."""

    def test_a_release_folder_over_the_data(self):
        old = {101: dib(1, 1, 1)}
        new = dib(2, 2, 2)
        saved = assets.ASSETS
        with tempfile.TemporaryDirectory() as out, tempfile.TemporaryDirectory() as release:
            try:
                assets.ASSETS = out
                os.makedirs(os.path.join(out, "gfx"))
                with open(os.path.join(out, "gfx", "gfx002.egf"), "wb") as handle:
                    handle.write(library({egfpatch.RT_BITMAP: {101: [(1033, old[101], 0)]}}))
                files = {"gfx-update/002-00110.bmp": bmp(new), "gfx/gfx026.egf": b"lib", "gfx/themes/t.ini": b"t",
                         "sfx/client/sfx001.wav": b"w", "data/dat013.edf": b"d", "Endless.exe": b"MZ",
                         "gfx/stray.exe": b"MZ", "EgfUpdater.exe": b"MZ"}
                for name, data in files.items():
                    os.makedirs(os.path.dirname(os.path.join(release, name)), exist_ok=True)
                    with open(os.path.join(release, name), "wb") as handle:
                        handle.write(data)
                assets.apply_update(release)
                with open(os.path.join(out, "gfx", "gfx002.egf"), "rb") as handle:
                    patched = bitmaps(handle.read())
                written = sorted(os.path.relpath(os.path.join(root, name), out).replace(os.sep, "/")
                                 for root, _dirs, names in os.walk(out) for name in names)
            finally:
                assets.ASSETS = saved
        self.assertEqual(patched, {101: old[101], 110: new})
        self.assertEqual(written, ["data/dat013.edf", "gfx/gfx002.egf", "gfx/gfx026.egf", "gfx/themes/t.ini",
                                   "sfx/client/sfx001.wav"])

    def test_a_folder_without_gfx_update_is_refused(self):
        with tempfile.TemporaryDirectory() as release:
            with self.assertRaises(SystemExit):
                assets.apply_update(release)


if __name__ == "__main__":
    unittest.main()
