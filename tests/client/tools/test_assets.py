"""client/tools/assets.py's operator options: --site-server's address check, --fonts, --out (the tools package)."""

from __future__ import annotations

import hashlib
import io
import os
import sys
import tempfile
import unittest
import urllib.error

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "client", "tools"))
import assets  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
