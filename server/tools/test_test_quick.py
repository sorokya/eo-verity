"""test_quick.py's skip lines and its exclusions. Run: python -I server/tools/test_test_quick.py"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_quick  # noqa: E402

# Two tests interleaved as ctest -V -j prints them: 3 skips with a reason, 7 passes.
CTEST = """\
3: [ RUN      ] FaultTranslator.Translates
7: [ RUN      ] Database.Opens/mysql
3: C:\\src\\seh_test.cpp(45): Skipped
7: C:\\src\\database_test.cpp(90): Skipped
3: ASan owns hardware faults in this build
7: VERITY_TEST_MYSQL=host:port is not set
7:
3: [  SKIPPED ] FaultTranslator.Translates (0 ms)
7: [  SKIPPED ] Database.Opens/mysql (0 ms)
5: [ RUN      ] Settings.Loads
5: [       OK ] Settings.Loads (1 ms)
"""


class SkipLines(unittest.TestCase):
    def test_each_skip_names_what_it_needs(self):
        self.assertEqual(test_quick.skipped_lines(CTEST), [
            "SKIPPED: FaultTranslator.Translates: needs another build (ASan owns hardware faults in this build)",
            "SKIPPED: Database.Opens/mysql: needs VERITY_TEST_MYSQL=host:port",
        ])

    def test_a_pass_is_not_a_skip(self):
        self.assertEqual(test_quick.skipped_lines("5: [ RUN      ] A.B\n5: [       OK ] A.B (1 ms)\n"), [])

    def test_skips_that_need_the_same_input_are_one_line(self):
        self.assertEqual(test_quick.grouped([
            "SKIPPED: A.x/mysql: needs VERITY_TEST_MYSQL=host:port",
            "SKIPPED: A.y/mysql: needs VERITY_TEST_MYSQL=host:port",
            "SKIPPED: B.z: needs another build (MSVC only)",
        ]), [
            "SKIPPED: 2 tests (first: A.x/mysql): needs VERITY_TEST_MYSQL=host:port",
            "SKIPPED: B.z: needs another build (MSVC only)",
        ])

    def test_a_reason_that_says_needs_is_kept(self):
        self.assertEqual(test_quick.needs("needs the oracle captures"), "needs the oracle captures")


class Exclusions(unittest.TestCase):
    def test_the_socket_and_process_suites_are_left_out(self):
        regex = test_quick.excluded_regex()
        for suite in ("Listeners", "Proxies", "SocketFixture", "ConsoleDeathTest"):
            self.assertRegex(f"{suite}.Something", regex)
        self.assertNotRegex("ProxyProtocol.Parses", regex)
        self.assertNotRegex("WorldInit.Works", regex)


if __name__ == "__main__":
    unittest.main()
