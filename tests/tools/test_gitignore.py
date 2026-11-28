""".gitignore: no tracked file matches its rules, and it keeps out what must never be public (databases, secrets,
logs, game data, release output), without hiding a source folder that shares a name with one of them.

Needs a git checkout; skipped in an exported tree.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", REPO, *args], capture_output=True, text=True, check=False)


def checkout() -> bool:
    return shutil.which("git") is not None and git("rev-parse", "--show-toplevel").returncode == 0 and \
        os.path.normcase(os.path.abspath(git("rev-parse", "--show-toplevel").stdout.strip())) == os.path.normcase(REPO)


def ignored(path: str) -> bool:
    return git("check-ignore", "-q", "--no-index", path).returncode == 0


@unittest.skipUnless(checkout(), "needs a git checkout of this repository (an exported tree has no .git)")
class GitIgnore(unittest.TestCase):
    def test_no_tracked_file_is_ignored(self):
        result = git("ls-files", "-ci", "--exclude-standard")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")

    def test_what_must_never_be_public_is_ignored(self):
        for path in ("data/endless_db.sqlite", "x.sqlite-wal", "x.db", "server/config/verity.ini", ".env",
                     ".env.production", "tls/key.pem", "site.crt", "logs/boot.txt", "GameServer/logs/error.txt",
                     "server.log", "crash.dmp", "core.1234", "gfx/gfx001.egf", "pub/dat001.eif", "maps/00001.emf",
                     "quests/00001.eqf", "anywhere/gm.dls", "bank.sf2", "rel110-out/SHA256SUMS", "dist/a.txt",
                     "eo-verity-1.1.0-web.zip", "CMakeUserPresets.json", ".vscode/settings.json",
                     ".claude/settings.local.json", "presets.local.json"):
            with self.subTest(path=path):
                self.assertTrue(ignored(path), f"{path} is not ignored")

    def test_source_folders_of_the_same_names_are_not(self):
        for path in ("platform/include/verity/gfx/Blit.h", "server/config/verity.example.ini", "compat/core/x.h",
                     "client/game/data/x.cpp", "tests/server/pub/x.cpp", "server/src/maps/x.cpp"):
            with self.subTest(path=path):
                self.assertFalse(ignored(path), f"{path} is ignored")


if __name__ == "__main__":
    unittest.main()
