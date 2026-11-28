"""0.3.29K never draws with Forte (docs/VERSIONS_PLAN.md 3.6, item 2): the source pins it.

Fonts::DrawString, TextWidth and TextHeight map face 2 to "Forte", but every assignment of a face in the 0.3.29K units
is 0 (Arial) or 1 (MS Sans Serif), and the Fonts constructor leaves `face` to the zero-filled heap (Arial). If a new
face value ever appears, the release would need the face it names (run: python -I -m unittest discover -s
tests/client/tools).
"""

from __future__ import annotations

import os
import re
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
TREE = os.path.join(REPO, "client", "game-0.3.29k")
FACE_ASSIGNMENT = re.compile(r"\bface\s*=\s*([^;=][^;]*);")


def source_files():
    for name in sorted(os.listdir(TREE)):
        if name.endswith((".cpp", ".h")):
            with open(os.path.join(TREE, name), encoding="latin-1") as handle:
                yield name, handle.read()


class KFontFacesTest(unittest.TestCase):
    def test_every_face_assignment_is_arial_or_ms_sans_serif(self):
        values = {}
        for name, text in source_files():
            for match in FACE_ASSIGNMENT.finditer(text):
                values.setdefault(match.group(1).strip(), []).append(name)
        self.assertTrue(values, "no face assignment found: the pattern no longer matches the source")
        self.assertEqual(set(values), {"0", "1"}, values)

    def test_the_constructor_leaves_face_to_the_zero_filled_heap(self):
        text = dict(source_files())["Fonts.cpp"]
        constructor = re.search(r"Fonts::Fonts\(char enabled\)\s*\{(.*?)\n\}", text, re.S)
        self.assertIsNotNone(constructor)
        self.assertNotIn("face", constructor.group(1))

    def test_forte_is_named_only_in_the_face_mapping(self):
        for name, text in source_files():
            for line in text.splitlines():
                if "Forte" in line:
                    self.assertEqual(name, "Fonts.cpp")
                    self.assertEqual(line.strip(), 'canvas->Font->Name = "Forte";')


if __name__ == "__main__":
    unittest.main()
