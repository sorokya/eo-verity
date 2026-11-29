"""The server presets' fragments. presets/0.3.29k is the authentic 0.3.29K server and stays byte for byte as 1.1.0
shipped it: none of the later opt-in [v03] keys (show_others_tp) is in it, so each keeps its default, the original's
behaviour. Run: python -I server/tools/test_presets.py"""
import hashlib
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PRESETS = REPO / "presets"
# presets/0.3.29k/verity.ini.fragment as in 1.1.0 (98ed262), line endings as LF.
BASE_0329K_SHA256 = "e710c9af54d4d8e7bbcb0c77bef3458ec8fc0641928ee5edd2b026bd6008b007"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


class BasePreset(unittest.TestCase):
    def test_the_0329k_fragment_is_1_1_0s(self):
        self.assertEqual(digest(PRESETS / "0.3.29k" / "verity.ini.fragment"), BASE_0329K_SHA256)

    def test_it_sets_no_later_opt_in_key(self):
        text = (PRESETS / "0.3.29k" / "verity.ini.fragment").read_text(encoding="utf-8")
        self.assertNotIn("show_others_tp", text)


class ExtendedPreset(unittest.TestCase):
    """presets/0.3.29k-extended is the 0.3.29K preset with its opt-in keys on: the base fragment, unchanged, then
    show_others_tp at the end of its [v03] section and a [server] section with activity_log, each key with its
    comment. settings_test (SettingsFile, The0329kExtendedPresetFragmentAddsItsKeys) loads both and checks every
    other setting is the same."""

    def test_it_is_the_base_fragment_then_its_keys_on(self):
        def read(name):
            return (PRESETS / name / "verity.ini.fragment").read_bytes().replace(b"\r\n", b"\n").decode()

        base, extended = read("0.3.29k"), read("0.3.29k-extended")
        self.assertTrue(base.rstrip("\n").endswith("hotswap = on"), "[v03] is no longer the base's last section")
        self.assertTrue(extended.startswith(base))
        added = extended[len(base):].splitlines()
        keys = [line for line in added if line and not line.startswith(";")]
        self.assertEqual(keys, ["show_others_tp = on", "[server]", "activity_log = on"])
        for key in ("show_others_tp = on", "activity_log = on"):
            self.assertTrue(added[added.index(key) - 1].startswith("; "), key + " has no comment line")


if __name__ == "__main__":
    sys.exit(unittest.main())
