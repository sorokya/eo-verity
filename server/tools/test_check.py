"""check.py's ledger step without the archive: skipped by name when none is named, a stop when one is named but
missing. Run: python -I server/tools/test_check.py"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check  # noqa: E402


class LedgerArchive(unittest.TestCase):
    def test_none_named_skips(self):
        self.assertIsNone(check.ledger_archive(""))

    def test_a_named_folder_without_src_stops(self):
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(SystemExit) as stop:
                check.ledger_archive(empty)
            self.assertIn("archive GameServer folder not found", str(stop.exception))

    def test_a_folder_with_src_is_used(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "src").mkdir()
            self.assertEqual(check.ledger_archive(folder), Path(folder))

    def test_the_skip_line_names_what_it_needs(self):
        self.assertEqual(check.LEDGER_NEEDS,
                         "needs the 0.0.28 GameServer source (--archive, VERITY_ARCHIVE or VERITY_GAME_DATA)")


if __name__ == "__main__":
    unittest.main()
