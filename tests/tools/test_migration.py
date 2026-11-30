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

import accept  # noqa: E402
import subprocess  # noqa: E402
import sandbox  # noqa: E402
import scripted  # noqa: E402

GUIDE = (REPO / "docs" / "MIGRATING_FROM_EOSERV.md").read_text(encoding="utf-8")
EXE = ".exe" if sys.platform == "win32" else ""
# The lines verity-worldtool's command line parser stops with (server/src/tools/world/Cli.cpp): a wrong option.
PARSER_ERROR = (r"verity-worldtool: (argument |unrecognized arguments|the following arguments are required)|"
                r"not allowed with argument")


def tools_build() -> Path | None:
    """A build folder holding verity-worldtool (VERITY_TOOLS_BIN, else the release or debug preset's), or None."""
    import os  # noqa: PLC0415

    named = os.environ.get("VERITY_TOOLS_BIN")
    presets = ["windows-clang-release", "windows-clang"] if EXE else ["linux-gcc-release", "linux-gcc"]
    for build in ([Path(named)] if named else [REPO / "build" / p for p in presets]):
        if (build / "server" / "src" / "tools" / "world" / f"verity-worldtool{EXE}").is_file():
            return build
    return None


# The acceptance file's form (docs/server/accept-loss.schema.json), which verity_toollib's ReadAcceptedLosses reads
# for both tools (its own tests: tools/lib/tests).
ACCEPT_KEYS = {"code", "file", "table", "key", "field"}


def accept_file_problems(document: dict, tool: str) -> list[str]:
    problems = []
    if document.get("format") != 1 or type(document.get("format")) is not int:
        problems.append("format is not 1")
    if document.get("tool") != tool:
        problems.append(f"tool is not {tool}")
    for entry in document.get("accept", None) or []:
        if not isinstance(entry.get("code"), str) or set(entry) - ACCEPT_KEYS:
            problems.append(f"entry {entry}")
    return problems


class GuideCommandsTest(unittest.TestCase):
    def test_each_step_has_the_commands_scripted_runs(self) -> None:
        steps = scripted.guide_commands(GUIDE)
        self.assertEqual(len(steps[3]), 1)
        self.assertEqual(len(steps[4]), 2)
        self.assertEqual(steps[5][0][:2], ["SERVER/verity-dbtool", "setup"])
        self.assertIn("--dry-run", steps[4][0])
        self.assertIn("--accept-loss", steps[4][1])
        self.assertNotIn("--accept-loss", steps[4][0])
        self.assertEqual([len(steps[6]), len(steps[7]), len(steps[8])], [2, 1, 1])
        self.assertEqual(steps[8][0][:2], ["SERVER/verity-dbtool", "verify-import"])

    def test_step_8_verifies_what_step_7_imported(self) -> None:
        def flags(command: list[str]) -> dict[str, str]:
            return {w: command[i + 1] for i, w in enumerate(command[:-1]) if w.startswith("--")}

        steps = scripted.guide_commands(GUIDE)
        imported, verify = flags(steps[7][0]), flags(steps[8][0])
        for flag in ("--source", "--from", "--source-dir", "--to", "--world-map"):
            with self.subTest(flag=flag):
                self.assertEqual(verify.get(flag), imported.get(flag))
        self.assertFalse({"--accept-loss", "--report", "--report-file"} & set(verify))  # flags it does not take

    def test_a_second_server_merges_with_step_6_and_7s_flags(self) -> None:
        section = GUIDE.split("## Adding a second server\n", 1)[1].split("\n## ", 1)[0]
        commands = scripted.guide_commands("## Step 99. the section\n" + section).get(99, [])
        self.assertEqual(len(commands), 3)
        steps = scripted.guide_commands(GUIDE)
        # step 8 of the merge: verify-import --merge with the merge's own source, salt and target flags
        verify, merge = commands[2], commands[1]
        self.assertEqual(verify[:2], ["SERVER/verity-dbtool", "verify-import"])
        self.assertIn("--merge", verify)
        for flag in ("--source", "--from", "--source-dir", "--to"):
            self.assertEqual(verify[verify.index(flag) + 1], merge[merge.index(flag) + 1], flag)
        self.assertEqual("--world-map" in verify, "--world-map" in merge)
        self.assertFalse({"--accept-loss", "--report", "--report-file", "--dry-run"} & set(verify))
        pairs = ((commands[0], steps[6][1], "--dry-run"), (commands[1], steps[7][0], "--accept-loss"))
        for command, step, mode in pairs:
            with self.subTest(mode=mode):
                self.assertEqual(command[:2], ["SERVER/verity-dbtool", "import-eoserv"])
                self.assertIn("--merge", command)
                self.assertIn(mode, command)
                self.assertNotIn("--world-map", command)  # the commands are for another world: the safe default
                self.assertNotIn("--replace", command)
                for flag in ("--source", "--from", "--source-dir", "--to"):
                    self.assertEqual(command[command.index(flag) + 1], step[step.index(flag) + 1], flag)
                # its own report file, so the first import's stays
                self.assertNotEqual(command[command.index("--report-file") + 1], step[step.index("--report-file") + 1])
        # The one case for the map: the same world as the first. The guide names step 7's own map for it, and says
        # how to tell whether the worlds match.
        same_world = section.split("**The same world as the first**", 1)[1].split("\n- ", 1)[0]
        world_map = steps[7][0][steps[7][0].index("--world-map") + 1]
        self.assertIn(f"`--world-map {world_map}`", same_world)
        self.assertIn("sha256sum", section)
        self.assertIn("**Any other world:** leave `--world-map` out", section)

    def test_step_2_exports_sql_server_as_the_csv_reader_takes_it(self) -> None:
        step_2 = GUIDE.split("## Step 2. ", 1)[1].split("\n## ", 1)[0]
        blocks = re.findall(r"^ *```powershell\n(.*?)^ *```", step_2, re.MULTILINE | re.DOTALL)
        self.assertEqual(len(blocks), 1)
        lines = [line.strip() for line in blocks[0].splitlines()]
        self.assertEqual(len(lines), 3)  # the culture line, then one command over two lines
        self.assertEqual(lines[0], "[System.Threading.Thread]::CurrentThread.CurrentCulture = "
                                   "[cultureinfo]::InvariantCulture")
        export = " ".join(lines[1:]).split()
        self.assertEqual(export[0], "Invoke-Sqlcmd")
        self.assertEqual(export[export.index("-MaxCharLength") + 1], "2147483647")  # VARCHAR(MAX), not 4000
        self.assertIn('"SELECT * FROM [accounts]"', " ".join(lines[1:]))
        at = export.index("Export-Csv")
        self.assertEqual(export[at + 1], "accounts.csv")  # the table's own name, which the reader matches
        self.assertEqual(export[export.index("-Encoding") + 1], "utf8BOM")  # the mark says UTF-8
        self.assertEqual(export[export.index("-UseQuotes") + 1], "AsNeeded")
        self.assertIn("-NoTypeInformation", export)
        self.assertIn("PowerShell 7", step_2)
        # step 6 reads the folder step 2 fills
        self.assertIn("`WORK_DIR/source-csv`", step_2)
        step_6 = GUIDE.split("## Step 6. ", 1)[1].split("\n## ", 1)[0]
        self.assertIn("`csv:WORK_DIR/source-csv`, with `--source etheos`", step_6)

    def test_no_step_is_a_placeholder(self) -> None:
        self.assertNotIn("Placeholder", GUIDE)
        self.assertNotIn("placeholders", GUIDE)
        self.assertEqual(re.findall(r"^## Step (\d+)\.", GUIDE, re.MULTILINE), [str(n) for n in range(1, 13)])

    def test_every_world_tool_command_in_the_guide_parses(self) -> None:
        build = tools_build()
        if build is None:
            self.skipTest("no verity-worldtool built (VERITY_TOOLS_BIN)")
        program = build / "server" / "src" / "tools" / "world" / f"verity-worldtool{EXE}"
        commands = [c for cs in scripted.guide_commands(GUIDE).values() for c in cs
                    if any(w.endswith("verity-worldtool") for w in c)]
        self.assertGreaterEqual(len(commands), 4)
        with tempfile.TemporaryDirectory() as scratch:
            for command in commands:
                at = next(i for i, w in enumerate(command) if w.endswith("verity-worldtool"))
                # every folder and file a name the guide gives, none of them there: the run stops on the first
                # missing folder, after the options parsed, so no line of the command line parser's may come out
                args = [re.sub(r"\b[A-Z_]+_DIR\b", lambda m: str(Path(scratch) / m.group(0)), w)
                        for w in command[at + 1:]]
                done = subprocess.run([str(program), *args], capture_output=True, text=True, timeout=60,
                                      stdin=subprocess.DEVNULL)
                with self.subTest(command=" ".join(command)):
                    self.assertIsNone(re.search(PARSER_ERROR, done.stdout + done.stderr), done.stdout + done.stderr)

    def test_the_guides_acceptance_file_is_one_the_tool_takes(self) -> None:
        examples = re.findall(r"^```json\n(.*?)^```", GUIDE, re.MULTILINE | re.DOTALL)
        self.assertEqual(len(examples), 1)
        document = json.loads(examples[0])
        self.assertEqual(accept_file_problems(document, "verity-worldtool import"), [])
        entries = document["accept"]

        def covered(issue: dict) -> bool:  # AcceptedLoss::covers: the code, and every member the entry names
            return any(all(issue.get(k, "") == v for k, v in e.items()) for e in entries)

        self.assertTrue(covered({"code": "quest_not_carried", "file": "data/quests/00003.eqf"}))
        self.assertTrue(covered({"code": "value_clamped", "key": "MaxShopBuy", "file": "config.ini"}))
        self.assertFalse(covered({"code": "value_clamped", "key": "3.trade"}))

    def test_the_names_become_the_sandboxs_paths(self) -> None:
        box = Path("/box")
        paths = {name: box / name.lower() for name in scripted.PLACEHOLDERS}
        out = scripted.substitute(["TOOLS/verity-worldtool", "--to", "NEW_DIR", "--report-file",
                                   "WORK_DIR/world.json"], paths)
        self.assertEqual(out, [f"/box/tools/verity-worldtool{EXE}", "--to", "/box/new_dir", "--report-file",
                               "/box/work_dir/world.json"])


class TranscriptTest(unittest.TestCase):
    def test_accept_loss_only_after_a_dry_run(self) -> None:
        box = Path(tempfile.gettempdir()) / "box"
        tool = "tools/verity-worldtool import"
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


class DatabaseHalfPartsTest(unittest.TestCase):
    """The database half's parts that need no server: the operator's acceptance file, step 7's command with it, the
    exit N lines, and the marks a real import's report must carry."""

    REPORT = {"tool": "verity-dbtool import-eoserv", "issues": [
        {"code": "blob_overflow", "severity": "loss", "table": "characters", "key": "name=sidekick", "field": "bank",
         "detail": "61 entries"},
        {"code": "blob_overflow", "severity": "loss", "table": "characters", "key": "name=sidekick", "field": "bank",
         "detail": "the same place again"},
        {"code": "level_clamped", "severity": "loss", "table": "characters", "key": "name=veteran", "field": "level",
         "detail": "300"},
        {"code": "home_unknown", "severity": "warning", "table": "characters", "key": "name=wanderer",
         "detail": "Nowhere"}]}

    def test_the_operators_file_lists_each_loss_once_by_its_place(self) -> None:
        made = scripted.accept_file(self.REPORT)
        self.assertEqual(made["format"], 1)
        self.assertEqual(made["tool"], "verity-dbtool import-eoserv")
        self.assertEqual(made["accept"], [
            {"code": "blob_overflow", "table": "characters", "key": "name=sidekick", "field": "bank"},
            {"code": "level_clamped", "table": "characters", "key": "name=veteran", "field": "level"}])
        self.assertEqual(accept_file_problems(made, "verity-dbtool import-eoserv"), [])  # the form both tools take

    def test_step_7_takes_the_file_in_place_of_accept_loss(self) -> None:
        command = scripted.guide_commands(GUIDE)[7][0]
        self.assertIn("--accept-loss", command)
        changed = scripted.with_accept_file(command)
        self.assertNotIn("--accept-loss", changed)
        at = changed.index("--accept-loss-file")
        self.assertEqual(changed[at + 1], f"WORK_DIR/{scripted.ACCEPT_FILE}")
        self.assertEqual(len(changed), len(command) + 1)

    def test_a_command_must_end_with_its_exit_line(self) -> None:
        def done(code: int, out: str, err: str) -> subprocess.CompletedProcess:
            return subprocess.CompletedProcess([], code, out, err)

        self.assertTrue(accept.ends_with_exit(done(0, "made data/x.sqlite\nexit 0\n", "")))
        self.assertTrue(accept.ends_with_exit(done(3, '{"result": "loss"}\n', "loss 4\nexit 3\n")))  # --report json
        self.assertFalse(accept.ends_with_exit(done(3, "exit 0\n", "")))  # another code
        self.assertFalse(accept.ends_with_exit(done(0, "exit 0\ndone\n", "")))  # not the last line

    def test_a_transcript_shows_each_tool_commands_exit_line(self) -> None:
        text = ("$ SERVER/verity-dbtool setup --sqlite data/endless_db.sqlite\nmade it\nexit 0\n"
                "$ ls work\ndb.json\n"
                "$ SERVER/verity-dbtool.exe import-eoserv --check | head -3\nsource eoserv\n"
                "$ tools/verity-worldtool verify --server new\nverify: 0 problem(s)\nexit 0\n"
                "$ SERVER/verity-dbtool --version\n1.3.0\n")  # the one command without the line
        problems = accept.exit_line_problems(text)
        self.assertEqual(len(problems), 1)
        self.assertIn("line 6: no exit N line after SERVER/verity-dbtool.exe import-eoserv", problems[0])

    def test_quest_progress_goes_where_the_world_map_puts_it(self) -> None:
        world_map = {"quests": {"1": {"id": 31, "version": 3, "states": {"begin": 0, "hunt": 1, "end": 2, "done": 3},
                                      "counters": {"hunt": 2}}}}
        self.assertEqual(accept.carried_quests("1,begin,{};", world_map), ("31:0:3:0:0:0:0:0:EOF", "EOF", []))
        self.assertEqual(accept.carried_quests("1,Hunt,{killednpcs/7=4};", world_map),
                         ("31:1:3:0:0:4:0:0:EOF", "EOF", []))  # the state matched in lower case; its one count
        self.assertEqual(accept.carried_quests("1,end,{};", world_map), ("EOF", "31:EOF", []))
        self.assertEqual(accept.carried_quests("1,done,{};", world_map), ("EOF", "EOF", []))  # a daily reset
        self.assertEqual(accept.carried_quests("1,lost,{};2,begin,{};", world_map), ("EOF", "EOF", ["1", "2"]))

    def test_a_real_imports_report_marks_every_loss(self) -> None:
        def failed(data: dict) -> list[str]:
            results = accept.Results()
            with redirect_stdout(io.StringIO()):
                accept.check_accepted("db.json", data, results)
            return results.failed

        losses = [i for i in self.REPORT["issues"] if i["severity"] == "loss"]
        marked = [dict(i, accepted=True, accepted_entry=0) for i in losses]
        self.assertEqual(failed({"result": "accepted", "accepted_by": "a.json", "issues": marked}), [])
        self.assertEqual(failed({"result": "accepted", "issues": [dict(i, accepted=True) for i in losses]}), [])
        self.assertEqual(failed({"result": "loss", "accepted_by": "a.json", "issues": marked}),
                         ["losses: db.json marks each accepted"])  # the result says otherwise
        unmarked = [dict(i, accepted=True) for i in losses]  # a file was given, but no entry is named
        self.assertEqual(failed({"result": "accepted", "accepted_by": "a.json", "issues": unmarked}),
                         ["losses: db.json marks each accepted"])
        self.assertEqual(failed({"result": "ok", "issues": []}), [])


class ScriptedWorldHalfTest(unittest.TestCase):
    """One sandbox (the programs from a build, no server), the guide's world steps, then each check made to fail."""

    @classmethod
    def setUpClass(cls) -> None:
        build = tools_build()
        if build is None:
            raise unittest.SkipTest("no verity-worldtool built (VERITY_TOOLS_BIN)")
        cls.scratch = tempfile.TemporaryDirectory(prefix="verity-migration-test-")
        cls.box = Path(cls.scratch.name) / "box"
        with redirect_stdout(io.StringIO()):
            sandbox.make(cls.box, tools_bin=build)
        out = io.StringIO()
        with redirect_stdout(out):
            cls.code = scripted.scripted(cls.box, server=False, half="world")
        cls.output = out.getvalue()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.scratch.cleanup()

    def accept(self) -> accept.Results:
        with redirect_stdout(io.StringIO()):
            return accept.accept(self.box, None, server=False)

    def test_the_scripted_world_half_passes(self) -> None:
        self.assertEqual(self.code, 0, self.output)
        self.assertIn("scripted: OK (skipped: database, server, site, transcript)", self.output)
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
