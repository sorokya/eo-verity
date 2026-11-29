"""client/tools/test_quick.py: its skip lines and its temporary folder's removal. (verity-test's own tests are C++:
tools/test/tests/suite_test.cpp.)"""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "client", "tools"))
import test_quick  # noqa: E402


class SkipLines(unittest.TestCase):
    def test_unittest_and_doctest_skips_reach_the_summary(self):
        lines = ["+ python -I -m unittest discover -v -s tests/release\n",
                 "test_a (test_release.T.test_a) ... ok\n",
                 "test_b (test_release.T.test_b) ... skipped 'no packages in out/release'\n",
                 "test_c (test_release.T.test_c)\n", "The docstring ... skipped 'needs Docker'\n",
                 "+ C:/b/tests/client_tests.exe\n",
                 "[doctest] test cases:   71 |   71 passed | 0 failed | 1 skipped\n",
                 "+ C:/b/tests/client_game_tests.exe\n",
                 "[doctest] test cases:   29 |   29 passed | 0 failed | 0 skipped\n"]
        found = test_quick.skips_in(lines)
        self.assertEqual(found[0], "SKIPPED: test_release.T.test_b: no packages in out/release")
        self.assertEqual(found[1], "SKIPPED: test_release.T.test_c: needs Docker")
        self.assertTrue(found[2].startswith("SKIPPED: 1 case(s) in client_tests: "), found[2])
        self.assertEqual(len(found), 3)


class TemporaryFolder(unittest.TestCase):
    def test_the_private_folder_is_removed_and_its_leftovers_named(self):
        saved = {name: os.environ.get(name) for name in ("TMP", "TEMP", "TMPDIR")}
        try:
            folder = test_quick.private_temp()
            self.assertEqual(tempfile.gettempdir(), folder)
            with open(os.path.join(tempfile.gettempdir(), "leaked.txt"), "w", encoding="utf-8") as handle:
                handle.write("x")
            os.mkdir(os.path.join(folder, "leaked-dir"))
            out = io.StringIO()
            left = test_quick.remove_temp(folder, out)
            self.assertEqual(left, ["leaked-dir", "leaked.txt"])
            self.assertIn("left 2 entries", out.getvalue())
            self.assertFalse(os.path.exists(folder))
        finally:
            for name, value in saved.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
            tempfile.tempdir = None

    def test_a_clean_run_says_nothing(self):
        folder = tempfile.mkdtemp(prefix="verity-test-suite-")
        out = io.StringIO()
        self.assertEqual(test_quick.remove_temp(folder, out), [])
        self.assertEqual(out.getvalue(), "")
        self.assertFalse(os.path.exists(folder))


if __name__ == "__main__":
    unittest.main()
