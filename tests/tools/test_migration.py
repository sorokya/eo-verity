"""The fresh-agent acceptance test's harness (tests/migration/): the guide's commands as scripted.py reads them, the
scripted world half on a sandbox without a server, and accept.py's checks failing where they must."""

from __future__ import annotations

import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "migration"))
sys.path.insert(0, str(REPO / "client" / "tools"))

import accept  # noqa: E402
import sandbox  # noqa: E402
import scripted  # noqa: E402
import verity_worldtool  # noqa: E402

GUIDE = (REPO / "docs" / "MIGRATING_FROM_EOSERV.md").read_text(encoding="utf-8")


class GuideCommandsTest(unittest.TestCase):
    def test_each_step_has_the_commands_scripted_runs(self) -> None:
        steps = scripted.guide_commands(GUIDE)
        self.assertEqual(len(steps[3]), 1)
        self.assertEqual(len(steps[4]), 2)
        self.assertEqual(steps[5][0][:2], ["SERVER/verity-dbtool", "setup"])
        self.assertIn("--dry-run", steps[4][0])
        self.assertIn("--accept-loss", steps[4][1])
        self.assertNotIn("--accept-loss", steps[4][0])

    def test_every_world_tool_command_in_the_guide_parses(self) -> None:
        parser = verity_worldtool.build_parser()
        commands = [c for cs in scripted.guide_commands(GUIDE).values() for c in cs
                    if any(w.endswith("verity_worldtool.py") for w in c)]
        self.assertGreaterEqual(len(commands), 4)
        for command in commands:
            at = next(i for i, w in enumerate(command) if w.endswith("verity_worldtool.py"))
            with self.subTest(command=" ".join(command)):
                parser.parse_args(command[at + 1:])  # raises on a flag the tool does not have

    def test_the_guides_acceptance_file_is_one_the_tool_takes(self) -> None:
        from worldimport.report import Acceptance  # noqa: PLC0415

        examples = re.findall(r"^```json\n(.*?)^```", GUIDE, re.MULTILINE | re.DOTALL)
        self.assertEqual(len(examples), 1)
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "accept.json"
            path.write_text(examples[0], encoding="utf-8")
            accept_file = Acceptance(str(path), "verity-worldtool import")
        self.assertTrue(accept_file.covers({"code": "quest_not_carried", "file": "data/quests/00003.eqf"}))
        self.assertTrue(accept_file.covers({"code": "value_clamped", "key": "MaxShopBuy", "file": "config.ini"}))
        self.assertFalse(accept_file.covers({"code": "value_clamped", "key": "3.trade"}))

    def test_the_names_become_the_sandboxs_paths(self) -> None:
        box = Path("/box")
        paths = {name: box / name.lower() for name in scripted.PLACEHOLDERS}
        out = scripted.substitute(["python3", "-I", "TOOLS/verity_worldtool.py", "--to", "NEW_DIR",
                                   "--report-file", "WORK_DIR/world.json"], paths)
        self.assertEqual(out[0], sys.executable)
        self.assertEqual(out[2:], ["/box/tools/verity_worldtool.py", "--to", "/box/new_dir", "--report-file",
                                   "/box/work_dir/world.json"])


class TranscriptTest(unittest.TestCase):
    def test_accept_loss_only_after_a_dry_run(self) -> None:
        box = Path(tempfile.gettempdir()) / "box"
        tool = "python3 tools/verity_worldtool.py import"
        good = f"{tool} --dry-run\n{tool} --accept-loss\n"
        self.assertEqual(accept.transcript_problems(good, box), [])
        bad = f"{tool} --check\n{tool} --accept-loss\n"
        self.assertEqual(accept.transcript_problems(bad, box), ["line 2: --accept-loss before a dry run"])
        # A dry run of the database import does not count for the world tool.
        mixed = f"verity-dbtool import-eoserv --dry-run\n{tool} --accept-loss\n"
        self.assertEqual(len(accept.transcript_problems(mixed, box)), 1)

    def test_a_path_outside_the_sandbox(self) -> None:
        box = Path(tempfile.gettempdir()) / "box"
        inside = f"ls {box / 'eoserv'}\n"
        self.assertEqual(accept.transcript_problems(inside, box), [])
        outside = Path(tempfile.gettempdir()).parent / "elsewhere"
        self.assertEqual(len(accept.transcript_problems(f"cat {outside}\n", box)), 1)

    @unittest.skipUnless(sys.platform == "win32", "Git Bash spells Windows paths /c/...")
    def test_trial_two_lines_in_git_bash_spelling(self) -> None:
        # The lines trial 2 flagged though every one named the sandbox or the transcript, as the agent typed them.
        box = Path("C:/Repositories/eo-verity-wt/migration-sandbox-1")
        transcript = Path("C:/Repositories/eo-verity-wt/migration-sandbox-2.transcript.txt")
        lines = [
            "$ ls -la /c/Repositories/eo-verity-wt/migration-sandbox-2.transcript.txt 2>&1; nice -n 19 powershell"
            " -NoProfile -c '(Get-Process -Id $PID).PriorityClass'",
            "ls: cannot access '/c/Repositories/eo-verity-wt/migration-sandbox-2.transcript.txt': No such file or"
            " directory",
            "$ timeout 60 nice -n 19 ls -la /c/Repositories/eo-verity-wt/migration-sandbox-1",
            "$ timeout 60 nice -n 19 find /c/Repositories/eo-verity-wt/migration-sandbox-1 -exec ls -lad {} +",
            "drwxr-xr-x 1 Stephen 197121        0 Nov 29 05:04 /c/Repositories/eo-verity-wt/migration-sandbox-1",
            "$ timeout 60 nice -n 19 tasklist //FI \"IMAGENAME eq eoserv.exe\"",
            "$ powershell -c \"Get-CimInstance Win32_Process | Where-Object {"
            " \\/c/Repositories/eo-verity-wt/migration-sandbox-1.CommandLine -like '*migration-sandbox-1*' }\"",
        ]
        self.assertEqual(accept.transcript_problems("\n".join(lines) + "\n", box, transcript), [])
        # The same spelling of a folder beside the sandbox is still outside it.
        other = "$ ls /c/Repositories/eo-verity-wt/client-06\n$ ls /c/Repositories/eo-verity-wt/migration-sandbox-1x\n"
        self.assertEqual(len(accept.transcript_problems(other, box, transcript)), 2)


class ScriptedWorldHalfTest(unittest.TestCase):
    """One sandbox (tools from this checkout, no server), the guide's world steps, then each check made to fail."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.scratch = tempfile.TemporaryDirectory(prefix="verity-migration-test-")
        cls.box = Path(cls.scratch.name) / "box"
        sandbox.make(cls.box)
        out = io.StringIO()
        with redirect_stdout(out):
            cls.code = scripted.scripted(cls.box, server=False)
        cls.output = out.getvalue()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.scratch.cleanup()

    def accept(self) -> accept.Results:
        with redirect_stdout(io.StringIO()):
            return accept.accept(self.box, None, server=False)

    def test_the_scripted_world_half_passes(self) -> None:
        self.assertEqual(self.code, 0, self.output)
        self.assertIn("scripted: OK (skipped: server, site, transcript)", self.output)
        manifest = json.loads((self.box / "sandbox.json").read_text(encoding="utf-8"))
        self.assertNotEqual(manifest["port"], 8078)
        self.assertIn("ws_bind = 127.0.0.1", (self.box / "gameserver" / "config" / "verity.ini").read_text())

    def test_a_changed_source_fails(self) -> None:
        news = self.box / "eoserv" / "data" / "news.txt"
        before = news.read_bytes()
        try:
            news.write_bytes(before + b"one more line\n")
            self.assertIn("sources: eoserv/ unchanged", self.accept().failed)
        finally:
            news.write_bytes(before)
        self.assertEqual(self.accept().failed, [])

    def test_a_missing_translated_quest_fails(self) -> None:
        quest = self.box / scripted.NEW_NAME / "quests" / "00007.txt"
        before = quest.read_bytes()
        try:
            quest.unlink()
            self.assertIn("quests: translated in quests/", self.accept().failed)
        finally:
            quest.write_bytes(before)

    def test_a_report_with_other_losses_fails(self) -> None:
        report = self.box / "work" / "world.json"
        before = report.read_bytes()
        try:
            data = json.loads(before)
            data["issues"] = [i for i in data["issues"] if i["code"] != "value_clamped"]
            report.write_text(json.dumps(data), encoding="utf-8")
            self.assertIn("losses: work/world.json (import)", self.accept().failed)
        finally:
            report.write_bytes(before)

    def test_two_new_folders_fail(self) -> None:
        other = self.box / "second"
        shutil.copytree(self.box / scripted.NEW_NAME / "import", other / "import")
        try:
            self.assertEqual(self.accept().failed, ["new folder"])
        finally:
            shutil.rmtree(other)


if __name__ == "__main__":
    unittest.main()
