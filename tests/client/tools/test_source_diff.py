"""Tests for client/tools/source_diff.py (run: python -I -m unittest discover -s tests/client/tools)."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "..", "..", "client", "tools", "source_diff.py")
spec = importlib.util.spec_from_file_location("source_diff", TOOL)
source_diff = importlib.util.module_from_spec(spec)
sys.modules["source_diff"] = source_diff
spec.loader.exec_module(source_diff)

ORIGINAL = "int main()\r\n{\r\n    return 0;\r\n}\r\n"
PORTED = "int main()\n{\n    return 1;\n}\n"


class SourceDiffTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        self.archive = os.path.join(root, "archive")
        self.repo = os.path.join(root, "repo")
        os.makedirs(self.archive)
        os.makedirs(os.path.join(self.repo, "client", "game"))
        os.makedirs(os.path.join(self.repo, "docs", "client"))
        self.write(os.path.join(self.archive, "Unit.cpp"), ORIGINAL)

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def write(path, text):
        with open(path, "w", encoding="latin-1", newline="") as handle:
            handle.write(text)

    def port(self, text):
        self.write(os.path.join(self.repo, "client", "game", "Unit.cpp"), text)

    def ledger(self, entries):
        self.write(os.path.join(self.repo, "client", "game", "adaptations.json"), json.dumps({"hunks": entries}))

    def doc(self, ids):
        rows = "".join(f"| {i} | Unit.cpp | x | y | z |\n" for i in ids)
        self.write(os.path.join(self.repo, "docs", "client", "ADAPTATIONS.md"), rows)

    def entry(self, ident="A001"):
        return {"id": ident, "file": "Unit.cpp",
                "removed_sha256": source_diff.digest(("    return 0;",)),
                "added_sha256": source_diff.digest(("    return 1;",))}

    def test_identical_copy_passes_line_endings_ignored(self):
        self.port(ORIGINAL.replace("\r\n", "\n"))
        self.assertEqual(source_diff.check(self.archive, self.repo), [])

    def test_unrecorded_hunk_fails(self):
        self.port(PORTED)
        errors = source_diff.check(self.archive, self.repo)
        self.assertEqual(len(errors), 1)
        self.assertIn("unrecorded hunk", errors[0])

    def test_recorded_and_documented_hunk_passes(self):
        self.port(PORTED)
        self.ledger([self.entry()])
        self.doc(["A001"])
        self.assertEqual(source_diff.check(self.archive, self.repo), [])

    def test_recorded_but_undocumented_hunk_fails(self):
        self.port(PORTED)
        self.ledger([self.entry()])
        self.doc([])
        self.assertTrue(any("no row" in e for e in source_diff.check(self.archive, self.repo)))

    def test_stale_entry_fails(self):
        self.port(ORIGINAL)
        self.ledger([self.entry()])
        self.doc(["A001"])
        self.assertTrue(any("stale" in e for e in source_diff.check(self.archive, self.repo)))

    def git_add_unit(self):
        game = os.path.join(self.repo, "client", "game", "Unit.cpp")
        subprocess.run(["git", "-C", self.repo, "init", "-q"], check=True, timeout=60)
        subprocess.run(["git", "-C", self.repo, "add", game], check=True, timeout=60)

    def test_ledger_spelling_must_match_git_case(self):
        # The committed file is Unit.cpp; an entry spelled UNIT.cpp fails even where the file system ignores case.
        self.port(PORTED)
        self.git_add_unit()
        entry = self.entry()
        entry["file"] = "UNIT.cpp"
        self.ledger([entry])
        self.doc(["A001"])
        errors = source_diff.check(self.archive, self.repo)
        self.assertTrue(any("Unit.cpp" in e and "unrecorded hunk" in e for e in errors), errors)
        self.assertTrue(any("UNIT.cpp" in e and "stale" in e for e in errors), errors)

    def test_archive_original_found_ignoring_case(self):
        os.rename(os.path.join(self.archive, "Unit.cpp"), os.path.join(self.archive, "unit.tmp"))
        os.rename(os.path.join(self.archive, "unit.tmp"), os.path.join(self.archive, "UNIT.cpp"))
        self.port(PORTED)
        self.git_add_unit()
        self.ledger([self.entry()])
        self.doc(["A001"])
        self.assertEqual(source_diff.check(self.archive, self.repo), [])

    def test_file_without_original_fails(self):
        self.write(os.path.join(self.repo, "client", "game", "New.cpp"), "x\n")
        self.assertTrue(any("no archive original" in e for e in source_diff.check(self.archive, self.repo)))

    def test_each_tree_has_its_own_ledger(self):
        # The 0.3.29K tree is checked against its own archive with its own adaptations.json; the shared doc's ids.
        tree = os.path.join("client", "game-0.3.29k")
        os.makedirs(os.path.join(self.repo, tree))
        self.write(os.path.join(self.repo, tree, "Unit.cpp"), PORTED)
        self.port(ORIGINAL)
        self.doc(["A001"])
        errors = source_diff.check(self.archive, self.repo, tree)
        self.assertTrue(any("unrecorded hunk" in e for e in errors))
        self.write(os.path.join(self.repo, tree, "adaptations.json"), json.dumps({"hunks": [self.entry()]}))
        self.assertEqual(source_diff.check(self.archive, self.repo, tree), [])
        # The 0.0.28 tree's ledger is untouched by it: its copy is identical, so it has no hunk.
        self.assertEqual(source_diff.check(self.archive, self.repo), [])


if __name__ == "__main__":
    unittest.main()
