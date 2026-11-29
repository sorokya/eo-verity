"""client/tools/assets.py: the operator options (--site-server's address check, --server, --fonts, --out, --version
with --update), the data copy, the map index read from map files, and the manifest with its bitmap packs, start-up
packs and compressed copies. Every input is bytes the test writes itself."""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import zlib

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "client", "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import assets  # noqa: E402
import egfpatch  # noqa: E402
from test_egfpatch import dib, library  # noqa: E402  (a synthetic .egf and its bitmaps)


def enc(value: int, width: int) -> bytes:
    """The original's number encoding: base-253 digits plus one, lowest first, padded with 254."""
    digits = []
    while True:
        digits.append(value % 253 + 1)
        value //= 253
        if not value:
            break
    return bytes(digits + [254] * (width - len(digits)))


@contextlib.contextmanager
def assets_folder():
    """assets.py writing under a fresh temporary folder; its module settings restored afterwards."""
    saved = (assets.ASSETS, assets.FONT_FOLDER, assets.STARTUP_LIST, assets.soundfont.ASSETS, assets.soundfont.OUT)
    with tempfile.TemporaryDirectory() as folder:
        try:
            assets.use_folder(folder)
            with contextlib.redirect_stdout(io.StringIO()):
                yield folder
        finally:
            (assets.ASSETS, assets.FONT_FOLDER, assets.STARTUP_LIST, assets.soundfont.ASSETS,
             assets.soundfont.OUT) = saved


def write(root: str, rel: str, data: bytes) -> str:
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)
    return path


class SiteServerTest(unittest.TestCase):
    def test_names_and_addresses_are_taken(self) -> None:
        self.assertEqual(assets.site_address("eo.example.org:443"), ("eo.example.org", 443))
        self.assertEqual(assets.site_address("play-eo.example.co.uk:8079"), ("play-eo.example.co.uk", 8079))
        self.assertEqual(assets.site_address("203.0.113.7:8080"), ("203.0.113.7", 8080))

    def test_anything_else_is_refused(self) -> None:
        for wrong in ("eo.example.org:8078", "eo.example.org", "eo.example.org:0", "eo.example.org:70000",
                      "-eo.example.org:443", "eo..example.org:443", "eo.example.org/game:443", "user@eo.org:443",
                      "eo example.org:443", ":443", "eo.example.org:44x"):
            with self.subTest(address=wrong), self.assertRaises(SystemExit):
                assets.site_address(wrong)


class FontsTest(unittest.TestCase):
    def test_faces_and_licences_replace_the_folder(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            fonts = os.path.join(scratch, "fonts")
            os.makedirs(fonts)
            for name, data in (("Arial-7.eofont", b"EOFN a"), ("LICENSE-Liberation.txt", b"OFL")):
                with open(os.path.join(fonts, name), "wb") as file:
                    file.write(data)
            saved = (assets.ASSETS, assets.FONT_FOLDER, assets.soundfont.ASSETS, assets.soundfont.OUT)
            try:
                assets.use_folder(os.path.join(scratch, "site-assets"))
                self.assertEqual(assets.soundfont.OUT, os.path.join(scratch, "site-assets", "verity", "music"))
                os.makedirs(assets.FONT_FOLDER)
                with open(os.path.join(assets.FONT_FOLDER, "Old-8.eofont"), "wb") as file:
                    file.write(b"EOFN old")
                assets.copy_fonts(fonts)
                self.assertEqual(sorted(os.listdir(assets.FONT_FOLDER)), ["Arial-7.eofont", "LICENSE-Liberation.txt"])
            finally:
                assets.ASSETS, assets.FONT_FOLDER, assets.soundfont.ASSETS, assets.soundfont.OUT = saved

    def test_a_folder_without_faces_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as scratch, self.assertRaises(SystemExit):
            assets.copy_fonts(scratch)


class DownloadTest(unittest.TestCase):
    """soundfont.fetch: a failed download is tried again; when every try fails, the step says how to go on."""

    def setUp(self) -> None:
        self.saved = (assets.soundfont.RETRY_WAITS_S, assets.soundfont.urllib.request.urlopen)
        assets.soundfont.RETRY_WAITS_S = (0, 0, 0)

    def tearDown(self) -> None:
        assets.soundfont.RETRY_WAITS_S, assets.soundfont.urllib.request.urlopen = self.saved

    def answers(self, *outcomes):
        calls = []

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        def urlopen(url, timeout):
            calls.append(url)
            outcome = outcomes[len(calls) - 1]
            if isinstance(outcome, Exception):
                raise outcome
            return Response(outcome)

        assets.soundfont.urllib.request.urlopen = urlopen
        return calls

    def test_a_failed_try_is_tried_again(self) -> None:
        calls = self.answers(TimeoutError("read timed out"), urllib.error.URLError("504"), b"bank")
        digest = hashlib.sha256(b"bank").hexdigest()
        self.assertEqual(assets.soundfont.fetch("https://example.org/bank", digest), b"bank")
        self.assertEqual(len(calls), 3)

    def test_four_failures_stop_with_the_way_out(self) -> None:
        calls = self.answers(*[TimeoutError("read timed out")] * 4)
        with self.assertRaises(SystemExit) as stopped:
            assets.soundfont.fetch("https://example.org/bank", "0" * 64, "Pass --music-bank FILE.")
        self.assertEqual(len(calls), 4)
        self.assertIn("after 4 tries. Pass --music-bank FILE.", str(stopped.exception))

    def test_a_wrong_download_is_refused(self) -> None:
        self.answers(b"not the bank")
        with self.assertRaises(SystemExit):
            assets.soundfont.fetch("https://example.org/bank", "0" * 64)


class PointAtServerTest(unittest.TestCase):
    """--server and --site-server: only the Host= and Port= lines of config/setup.ini change, line endings kept."""

    INI = b"[CONNECTION]\r\nHost=eo.example.org\r\nPort=443\r\n host = other\r\n[SETTINGS]\r\nMusic=off"

    def rewritten(self, server: str, site: bool = False) -> bytes:
        with assets_folder() as folder:
            path = write(folder, "config/setup.ini", self.INI)
            assets.point_at_server(server, site=site)
            with open(path, "rb") as handle:
                return handle.read()

    def test_the_local_server(self) -> None:
        self.assertEqual(self.rewritten("127.0.0.1:43500"),
                         b"[CONNECTION]\r\nHost=127.0.0.1\r\nPort=43500\r\n host = other\r\n[SETTINGS]\r\nMusic=off")

    def test_an_operators_site(self) -> None:
        self.assertEqual(self.rewritten("play.example.net:8079", site=True).split(b"\r\n")[1:3],
                         [b"Host=play.example.net", b"Port=8079"])

    def test_the_local_server_must_be_loopback_on_a_high_port_but_8078(self) -> None:
        for wrong in ("eo.example.org:43500", "127.0.0.1:8078", "localhost:80", "127.0.0.1:70000"):
            with self.subTest(server=wrong), self.assertRaises(SystemExit):
                self.rewritten(wrong)


class VersionOptionsTest(unittest.TestCase):
    """--version and --update: refused before anything is copied when they do not go together."""

    def run_main(self, *argv: str) -> str:
        saved = (sys.argv, assets.UPDATE_SOURCE)
        try:
            sys.argv = ["assets.py", *argv]
            assets.UPDATE_SOURCE = None
            with self.assertRaises(SystemExit) as stopped:
                assets.main()
            return str(stopped.exception)
        finally:
            sys.argv, assets.UPDATE_SOURCE = saved

    def test_update_is_for_0329k_only(self) -> None:
        self.assertIn("--update is for --version 0.3.29k", self.run_main("--update", "release"))

    def test_0329k_needs_its_release(self) -> None:
        self.assertIn("needs --update", self.run_main("--version", "0.3.29k"))


class CopyDataTest(unittest.TestCase):
    def test_copies_every_folder_and_skips_what_is_current(self) -> None:
        with tempfile.TemporaryDirectory() as source, assets_folder() as out:
            for folder in assets.DATA_FOLDERS:
                write(source, f"{folder}/a.bin", folder.encode())
            write(source, "gfx/themes/t.ini", b"theme")
            first, second = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(first):
                assets.copy_data(source)
            with contextlib.redirect_stdout(second):
                assets.copy_data(source)
            with open(os.path.join(out, "gfx", "themes", "t.ini"), "rb") as handle:
                self.assertEqual(handle.read(), b"theme")
        self.assertIn(f"data: {len(assets.DATA_FOLDERS) + 1} files copied", first.getvalue())
        self.assertIn("data: 0 files copied", second.getvalue())

    def test_a_missing_data_folder_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as source, assets_folder():
            write(source, "gfx/a.bin", b"g")
            with self.assertRaises(SystemExit):
                assets.copy_data(source)


class OverlayTest(unittest.TestCase):
    """--overlay: a world's client pubs and maps over the copied data (docs/server/EOSERV_IMPORT.md 4.3)."""

    def test_the_overlay_replaces_its_kinds_and_the_maps(self) -> None:
        with tempfile.TemporaryDirectory() as overlay, assets_folder() as out:
            for rel in ("pub/dat001.eif", "pub/dtn001.enf", "maps/00001.emf"):
                write(overlay, rel, b"new " + rel.encode())
            for rel in ("pub/DAT001.EIF", "pub/dat002.eif", "pub/dat002.eif.gz", "pub/dtn001.enf.br",
                        "pub/dsl001.esf", "pub/dat001.ecf", "pub/dat001.eif.gz", "maps/00009.emf", "maps/00009.emf.gz",
                        "pub/notes.txt"):
                write(out, rel, b"old " + rel.encode())
            write(out, "pub/dtn001.enf", b"old enf")
            assets.apply_overlay(overlay)
            pub = sorted(os.listdir(os.path.join(out, "pub")))
            # The overlay has items and npcs: only its parts of those stay. Spells and classes, which it lacks, and
            # anything else are the client's; every compressed copy of a replaced or removed file is gone.
            self.assertEqual(pub, ["dat001.ecf", "dat001.eif", "dsl001.esf", "dtn001.enf", "notes.txt"])
            self.assertEqual(sorted(os.listdir(os.path.join(out, "maps"))), ["00001.emf"])
            with open(os.path.join(out, "pub", "dtn001.enf"), "rb") as handle:
                self.assertEqual(handle.read(), b"new pub/dtn001.enf")

    def test_not_an_overlay(self) -> None:
        with tempfile.TemporaryDirectory() as overlay, assets_folder(), self.assertRaises(SystemExit):
            assets.apply_overlay(overlay)


def map_file(fill: int, warps: list[int], layers: dict[int, list[int]]) -> bytes:
    """A map file as MapController::LoadMap reads it: the 46-byte head (the fill tile at 39), three skipped blocks
    (one door), a row of tile specs, a row of warps, then the nine graphic layers (`layers`: index -> graphics)."""
    head = bytearray(b"EMF" + bytes([1]) * 43)
    head[39:41] = enc(fill, 2)
    out = bytes(head)
    out += enc(0, 1)  # the skipped block
    out += enc(1, 1) + bytes([1]) * 4  # one door
    out += enc(0, 1)  # no chests
    out += enc(1, 1) + enc(2, 1) + enc(1, 1) + bytes([1]) * 2  # one row of tile specs, one spec
    out += enc(1, 1) + enc(3, 1) + enc(len(warps), 1)  # one row of warps
    for target in warps:
        out += enc(4, 1) + enc(target, 2) + bytes([1]) * 5
    for index in range(9):
        graphics = layers.get(index, [])
        if not graphics:
            out += enc(0, 1)
            continue
        out += enc(1, 1) + enc(0, 1) + enc(len(graphics), 1)
        for x, graphic in enumerate(graphics):
            out += enc(x, 1) + enc(graphic, 2)
    return out


class MapIndexTest(unittest.TestCase):
    def test_reads_warps_and_bitmaps_by_library(self) -> None:
        data = map_file(5, [7, 0, 12], {0: [10, 0], 4: [300], 7: [2]})
        warps, bitmaps = assets.read_map(data)
        self.assertEqual(warps, {7, 12})
        # Layer 0 and the fill tile are map tiles (3), layer 4 walls (6), layer 7 shadows (22); a graphic is id + 100.
        self.assertEqual(bitmaps, {3: {105, 110}, 6: {400}, 22: {102}})

    def test_not_a_map_file(self) -> None:
        self.assertIsNone(assets.read_map(b"EIF" + bytes(60)))

    def test_writes_the_index_of_the_numbered_map_files(self) -> None:
        with tempfile.TemporaryDirectory() as maps, assets_folder() as out:
            write(maps, "00002.emf", map_file(0, [3], {1: [1]}))
            write(maps, "00003.EMF", map_file(0, [], {}))
            write(maps, "notes.emf", map_file(0, [9], {}))
            write(maps, "00004.emf", b"not a map")
            assets.write_map_index(maps)
            with open(os.path.join(out, *assets.MAP_INDEX_PATH.split("/")), encoding="utf-8") as handle:
                index = json.load(handle)
        self.assertEqual(index, {"2": {"warps": [3], "bitmaps": {"4": [101]}}, "3": {"warps": [], "bitmaps": {}}})


class ManifestTest(unittest.TestCase):
    """write_manifest on a small data tree: lazy and packed files marked, each library's bitmaps in its pack, the
    start-up pack in order, compressed copies only where they save."""

    def test_the_manifest_packs_and_copies(self) -> None:
        bitmap_a, bitmap_b = dib(4, 4, 1), dib(3, 2, 2)
        egf = library({egfpatch.RT_BITMAP: {101: [(1033, bitmap_a, 0)], 102: [(1033, bitmap_b, 0)]}})
        wav = b"RIFF" + bytes(range(256)) * 2
        text = b"a line of the data file\n" * 100
        with tempfile.TemporaryDirectory() as lists, assets_folder() as out:
            write(out, "gfx/gfx001.egf", egf)
            write(out, "sfx/sfx001.wav", wav)
            write(out, "data/dat001.edf", text)
            write(out, "config/setup.ini", b"Host=127.0.0.1\nPort=43500\n")
            assets.STARTUP_LIST = write(lists, "startup.json", json.dumps({"stages": {"menu": [
                ["gfx/gfx001.egf", 102], ["sfx/sfx001.wav", None], ["gfx/gfx001.egf", 999],
                ["sfx/missing.wav", None]]}}).encode())
            assets.write_manifest()

            def read(rel):
                with open(os.path.join(out, *rel.split("/")), "rb") as handle:
                    return handle.read()

            manifest = json.loads(read(assets.MANIFEST_PATH))
            index = json.loads(read(assets.EGF_INDEX_PATH))
            pack = read("verity/egf/gfx001.pack")
            startup = read("verity/startup/menu.pack")
            gz = read("data/dat001.edf.gz")
            names = set(os.listdir(os.path.join(out, "gfx")))

        files = {entry["path"]: entry for entry in manifest["files"]}
        self.assertEqual(sorted(files), ["config/setup.ini", "data/dat001.edf", "gfx/gfx001.egf", "sfx/sfx001.wav",
                                         "verity/egf-index.json", "verity/egf/gfx001.pack",
                                         "verity/startup/menu.pack"])
        self.assertEqual(files["data/dat001.edf"], {"path": "data/dat001.edf", "size": len(text),
                                                    "hash": hashlib.sha256(text).hexdigest()[:16]})
        self.assertTrue(files["gfx/gfx001.egf"].get("lazy"))
        self.assertTrue(files["sfx/sfx001.wav"].get("lazy"))
        self.assertNotIn("lazy", files["config/setup.ini"])
        self.assertTrue(files["verity/egf/gfx001.pack"].get("pack"))
        self.assertTrue(files["verity/startup/menu.pack"].get("pack"))

        # Each bitmap is its own raw-deflate slice of the pack.
        flat = index["gfx/gfx001.egf"]["bitmaps"]
        self.assertEqual(index["gfx/gfx001.egf"]["pack"], "verity/egf/gfx001.pack")
        slices = {flat[i]: zlib.decompress(pack[flat[i + 1]:flat[i + 1] + flat[i + 2]], -15)
                  for i in range(0, len(flat), 4)}
        self.assertEqual(slices, {101: bitmap_a, 102: bitmap_b})
        self.assertEqual([flat[i + 3] for i in range(0, len(flat), 4)], [len(bitmap_a), len(bitmap_b)])

        # The start-up pack: the items found, in the list's order, as plain bytes.
        self.assertEqual(manifest["startup"], {"menu": {"pack": "verity/startup/menu.pack", "entries": [
            ["gfx/gfx001.egf", 102, 0, len(bitmap_b)], ["sfx/sfx001.wav", -1, len(bitmap_b), len(wav)]]}})
        self.assertEqual(startup, bitmap_b + wav)

        # A compressible file gets its .gz; a packed library none (its pack is sent), nor does the manifest list it.
        self.assertEqual(gzip.decompress(gz), text)
        self.assertEqual(names, {"gfx001.egf"})

    def test_a_copy_that_saves_too_little_is_not_written(self) -> None:
        with assets_folder() as out:
            path = write(out, "sfx/noise.wav", os.urandom(4096))
            with open(path, "rb") as handle:
                self.assertEqual(assets.write_compressed(path, handle.read()), {})
            small = write(out, "data/small.edf", b"x" * 100)
            self.assertEqual(assets.write_compressed(small, b"x" * 100), {})
            self.assertFalse(os.path.exists(path + ".gz") or os.path.exists(small + ".gz"))


class DecodeNumberTest(unittest.TestCase):
    def test_the_original_encoding(self) -> None:
        for value in (0, 1, 252, 253, 254, 64008, 64009, 16194276, 16194277):
            with self.subTest(value=value):
                self.assertEqual(assets.decode_number(enc(value, 4)), value)
        self.assertEqual(assets.decode_number(bytes([5, 254, 9])), 4)  # 254 ends the number


if __name__ == "__main__":
    unittest.main()
