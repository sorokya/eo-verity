"""tools/test.py and client/tools/test_quick.py: the summary, the exit code, and the temporary folder's removal."""

from __future__ import annotations

import importlib.util
import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "client", "tools"))
import test_quick  # noqa: E402

# tools/test.py by its path: the name "test" is also the standard library's own package.
_spec = importlib.util.spec_from_file_location("verity_suite", os.path.join(HERE, "..", "..", "tools", "test.py"))
suite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(suite)


class Halves(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="verity-test-suite-")
        self.saved = dict(suite.HALVES)

    def tearDown(self):
        suite.HALVES.clear()
        suite.HALVES.update(self.saved)
        shutil.rmtree(self.folder)

    def half(self, name: str, body: str) -> str:
        path = os.path.join(self.folder, name + ".py")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(body)
        return path

    def run_suite(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with redirect_stdout(out):
            code = suite.main(list(argv))
        return code, out.getvalue()

    def test_skips_and_times_are_summed_up(self):
        suite.HALVES.clear()
        suite.HALVES["server"] = self.half("s", "print('SKIPPED: ledger: needs the archive')\n")
        suite.HALVES["client"] = self.half("c", "print('fine')\n")
        code, text = self.run_suite()
        self.assertEqual(code, 0, text)
        self.assertIn("  server: ok in", text)
        self.assertIn("    SKIPPED: ledger: needs the archive", text)
        self.assertIn("  client: ok in", text)
        self.assertTrue(text.rstrip().endswith("=== test: passed"))

    def test_a_failing_half_fails_the_run_and_the_other_still_runs(self):
        suite.HALVES.clear()
        suite.HALVES["server"] = self.half("s", "import sys; sys.exit(1)\n")
        suite.HALVES["client"] = self.half("c", "print('client ran')\n")
        code, text = self.run_suite()
        self.assertEqual(code, 1)
        self.assertIn("  server: FAILED", text)
        self.assertIn("client ran", text)
        self.assertTrue(text.rstrip().endswith("=== test: FAILED"))

    def test_a_missing_half_fails(self):
        suite.HALVES.clear()
        suite.HALVES["server"] = os.path.join(self.folder, "absent.py")
        code, text = self.run_suite()
        self.assertEqual(code, 1)
        self.assertIn("is not in this checkout", text)

    def test_only_and_its_options(self):
        suite.HALVES.clear()
        suite.HALVES["server"] = self.half("s", "import sys; sys.exit(1)\n")
        suite.HALVES["client"] = self.half("c", "import sys; print('args', sys.argv[1:])\n")
        code, text = self.run_suite("--only", "client", "--", "--web")
        self.assertEqual(code, 0, text)
        self.assertIn("args ['--web']", text)
        self.assertNotIn("server:", text)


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
