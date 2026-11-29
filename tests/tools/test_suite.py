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
sys.path.insert(0, HERE)
from test_doctor import full_machine  # noqa: E402

# The compiler the server presets need, which a machine without it lacks.
SERVER_COMPILER = "clang-cl" if suite.doctor.WINDOWS else "g++"


class Halves(unittest.TestCase):
    """The halves are small scripts here, on a made-up machine with every tool (test_doctor.full_machine) and a
    scratch build folder: nothing real is configured or built."""

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="verity-test-suite-")
        self.saved = dict(suite.HALVES)
        self.saved_probe, self.saved_root = suite.PROBE, suite.BUILD_ROOT
        suite.BUILD_ROOT = os.path.join(self.folder, "build")
        self.machine = full_machine()
        suite.PROBE = lambda: self.machine

    def tearDown(self):
        suite.HALVES.clear()
        suite.HALVES.update(self.saved)
        suite.PROBE, suite.BUILD_ROOT = self.saved_probe, self.saved_root
        shutil.rmtree(self.folder)

    def with_real_build_folder(self, machine):
        """The machine sees the scratch build folder as it is on disk."""
        root = suite.BUILD_ROOT
        made_up_exists, made_up_read = machine.exists, machine.read
        machine.exists = lambda path: os.path.exists(path) if path.startswith(root) else made_up_exists(path)
        def read(path):
            if not path.startswith(root):
                return made_up_read(path)
            with open(path, encoding="utf-8") as handle:
                return handle.read()

        machine.read = read
        return machine

    def stale_server_cache(self, compiler_line: str) -> str:
        folder = os.path.join(suite.BUILD_ROOT, suite.HALF_BUILDS["server"][0])
        os.makedirs(os.path.join(folder, "CMakeFiles"))
        with open(os.path.join(folder, "CMakeCache.txt"), "w", encoding="utf-8") as handle:
            handle.write(f"CMAKE_BUILD_TYPE:STRING=Debug\n{compiler_line}\n")
        return folder

    def test_a_missing_compiler_stops_the_run_before_any_half_configures(self):
        suite.HALVES.clear()
        marker = os.path.join(self.folder, "ran")
        suite.HALVES["server"] = self.half("s", f"open({marker!r}, 'w').close()\n")
        suite.HALVES["client"] = self.half("c", f"open({marker!r}, 'w').close()\n")
        self.machine = full_machine(without=(SERVER_COMPILER,))
        code, text = self.run_suite()
        self.assertEqual(code, 1, text)
        self.assertFalse(os.path.exists(marker), "a half ran")
        self.assertIn("test: MISS ", text)
        self.assertIn(f"{SERVER_COMPILER} not on PATH", text)
        self.assertIn("how: ", text)
        self.assertIn("stopped before configuring anything", text)
        if suite.doctor.WINDOWS:
            self.assertIn("LLVM 23.1.5", text)
            self.assertIn('PowerShell: $env:PATH = "/tools/llvm/bin;$env:PATH"', text)
        # The client half alone does not need the server's compiler.
        code, text = self.run_suite("--only", "client")
        self.assertEqual(code, 0, text)

    def test_a_cache_whose_compiler_does_not_resolve_stops_the_run_until_fresh(self):
        suite.HALVES.clear()
        marker = os.path.join(self.folder, "ran")
        suite.HALVES["server"] = self.half("s", f"open({marker!r}, 'w').close()\n")
        suite.HALVES["client"] = self.half("c", "print('client ran')\n")
        self.machine = self.with_real_build_folder(full_machine())
        folder = self.stale_server_cache("CMAKE_C_COMPILER:STRING=clang-cl")
        code, text = self.run_suite()
        self.assertEqual(code, 1, text)
        self.assertFalse(os.path.exists(marker), "the server half ran on the broken cache")
        self.assertIn("names CMAKE_C_COMPILER = clang-cl: a bare name", text)
        self.assertIn("--fresh", text)
        self.assertTrue(os.path.exists(os.path.join(folder, "CMakeCache.txt")), "the cache was touched without --fresh")
        code, text = self.run_suite("--fresh")
        self.assertEqual(code, 0, text)
        self.assertIn("--fresh: removing", text)
        self.assertFalse(os.path.exists(os.path.join(folder, "CMakeCache.txt")))
        self.assertFalse(os.path.exists(os.path.join(folder, "CMakeFiles")))
        self.assertTrue(os.path.exists(marker))

    def test_a_cache_whose_compiler_file_is_gone_is_stale_and_a_present_one_is_not(self):
        suite.HALVES.clear()
        suite.HALVES["server"] = self.half("s", "print('server ran')\n")
        self.machine = self.with_real_build_folder(full_machine())
        self.stale_server_cache("CMAKE_CXX_COMPILER:FILEPATH=/gone/llvm/bin/clang-cl.exe")
        code, text = self.run_suite("--only", "server")
        self.assertEqual(code, 1, text)
        self.assertIn("names CMAKE_CXX_COMPILER = /gone/llvm/bin/clang-cl.exe: that file is gone", text)
        present = os.path.join(self.folder, "clang-cl.exe")
        open(present, "w").close()
        shutil.rmtree(os.path.join(suite.BUILD_ROOT))
        self.machine = self.with_real_build_folder(full_machine())
        made_up_exists = self.machine.exists
        self.machine.exists = lambda path: path == present or made_up_exists(path)
        self.stale_server_cache(f"CMAKE_CXX_COMPILER:FILEPATH={present}")
        code, text = self.run_suite("--only", "server")
        self.assertEqual(code, 0, text)
        self.assertIn("server ran", text)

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
