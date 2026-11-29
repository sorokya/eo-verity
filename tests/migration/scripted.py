"""The scripted run of the fresh-agent acceptance test: the migration guide's own commands, taken from its text
(docs/MIGRATING_FROM_EOSERV.md, as the sandbox holds it), run in a sandbox in the guide's order, then accept.py.
What a fresh agent is asked to do by reading the guide, this does by running it word for word: a command the guide
gets wrong fails here first.

    python -I tests/migration/scripted.py --sandbox DIR [--half world|whole] [--no-server] [--write-expected]

The world half runs steps 3 and 4 (the world tool's --check, --dry-run and import), step 5's SQLite database and
step 9's start (when the sandbox has server/). Until verity-dbtool has `setup`, step 5 uses `init`, which the design
makes the same for SQLite (docs/server/EOSERV_IMPORT.md 9.1), and says so. The whole move (the default when the
sandbox has a database and server/) adds steps 6 and 7: the database import's --check and --dry-run, then the import
with an --accept-loss-file that the run writes as the operator would, from the dry run's report, listing each loss
by its code and place. accept.py then logs in with a carried password. Each command's exit code must be the one its
step gives for this sample (3 for a check or dry run that finds losses, 0 for an import whose losses are accepted),
and each of the two tools' commands must end with its `exit N` line.

--write-expected writes tests/migration/expected-world.json and expected-database.json from this run instead of
checking them (only for a change made on purpose). Exit code 0 when every step and every check passes, 1 when one
fails, 2 for wrong arguments.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import accept  # noqa: E402

ACCEPT_FILE = "db-accept.json"  # the operator's --accept-loss-file, in WORK_DIR
PLACEHOLDERS = ("TOOLS", "SERVER", "SOURCE_DIR", "BASE_DIR", "NEW_DIR", "WORK_DIR", "CLIENT_DIR", "ASSETS_DIR")
NEW_NAME = "new-server"


def guide_commands(text: str) -> dict[int, list[list[str]]]:
    """Each step's fenced commands, by step number: continuation lines joined, the fence's indent removed. A fence
    that names a language (```json) holds a file, not commands, and is left out."""
    steps: dict[int, list[list[str]]] = {}
    step = None
    fence: list[str] | None = None
    commands = False
    for line in text.splitlines():
        heading = re.match(r"## Step (\d+)\.", line)
        if heading:
            step = int(heading.group(1))
            continue
        if line.startswith("## "):
            step = None
        if line.strip().startswith("```"):
            if fence is None:
                fence = []
                commands = line.strip() == "```"
            else:
                if step is not None and commands:
                    for command in _join(fence):
                        if command.strip():
                            steps.setdefault(step, []).append(shlex.split(command))
                fence = None
            continue
        if fence is not None:
            fence.append(line.strip())
    return steps


def _join(lines: list[str]) -> list[str]:
    out: list[str] = []
    pending = ""
    for line in lines:
        if line.endswith("\\"):
            pending += line[:-1].rstrip() + " "
        else:
            out.append(pending + line)
            pending = ""
    if pending:
        out.append(pending.strip())
    return out


def substitute(command: list[str], paths: dict[str, Path]) -> list[str]:
    """The guide's names (TOOLS, NEW_DIR, ...) as this sandbox's paths; python3 as this Python; .exe on Windows."""
    out = []
    for word in command:
        if word == "python3":
            out.append(sys.executable)
            continue
        for name in PLACEHOLDERS:
            word = re.sub(rf"\b{name}\b", lambda _m, n=name: paths[n].as_posix(), word)
        if os.name == "nt" and re.search(r"/verity-(server|dbtool)$", word):
            word += ".exe"
        out.append(word)
    return out


def accept_file(report: dict) -> dict:
    """What an operator writes after reading the dry run's report: one entry per loss, by its code and the place the
    report gives it (EOSERV_IMPORT.md 8.5, "Accepting losses")."""
    entries = []
    for issue in report["issues"]:
        if issue["severity"] != "loss":
            continue
        entry = {k: issue[k] for k in ("code", "file", "table", "key", "field") if k in issue}
        if entry not in entries:
            entries.append(entry)
    return {"format": 1, "tool": report["tool"], "accept": entries}


def with_accept_file(command: list[str]) -> list[str]:
    """Step 7's command with the operator's file in place of --accept-loss (the guide's "accepting ahead")."""
    out = []
    for word in command:
        out += ["--accept-loss-file", f"WORK_DIR/{ACCEPT_FILE}"] if word == "--accept-loss" else [word]
    return out


def scripted(box: Path, server: bool = True, write_expected: bool = False, half: str | None = None) -> int:
    paths = {"TOOLS": box / "tools", "SERVER": box / "server", "SOURCE_DIR": box / "eoserv",
             "BASE_DIR": box / "gameserver", "NEW_DIR": box / NEW_NAME, "WORK_DIR": box / "work",
             "CLIENT_DIR": box / "client", "ASSETS_DIR": box / "site" / "assets"}
    paths["WORK_DIR"].mkdir(exist_ok=True)
    steps = guide_commands((box / "docs" / "MIGRATING_FROM_EOSERV.md").read_text(encoding="utf-8"))
    failed = []

    def step(label: str, command: list[str], want: int, cwd: Path = box) -> bool:
        done = accept.run(substitute(command, paths), cwd=cwd)
        last = (done.stderr.strip().splitlines() or done.stdout.strip().splitlines() or [""])[-1]
        ok = done.returncode == want
        print(f"{'PASS' if ok else 'FAIL':<7} {label}: exit {done.returncode} (the guide's step gives {want}): {last}",
              flush=True)
        if not ok:
            failed.append(label)
            print(done.stdout[-2000:] + done.stderr[-2000:], flush=True)
        said = accept.ends_with_exit(done)
        print(f"{'PASS' if said else 'FAIL':<7} {label}: its last line is exit {done.returncode}", flush=True)
        if not said:
            failed.append(f"{label}: no exit line")
        return ok

    world_losses = 3 if write_expected or accept.expected()["losses"] else 0
    if len(steps.get(3, [])) != 1 or len(steps.get(4, [])) != 2:
        print("FAIL    the guide: step 3 must hold one command and step 4 two (dry run, import)")
        return 1
    step("step 3, --check", steps[3][0], world_losses)
    step("step 4, --dry-run", steps[4][0], world_losses)
    if not step("step 4, import", steps[4][1], 0):
        return 1
    new = paths["NEW_DIR"]
    for folder in ("data", "logs"):
        (new / folder).mkdir(exist_ok=True)
    has_server = server and (box / "server").is_dir()
    database = json.loads((box / "sandbox.json").read_text(encoding="utf-8")).get("database")
    whole = (half or ("whole" if database and has_server else "world")) == "whole"
    if whole and not (database and has_server):
        print("FAIL    the whole move needs a sandbox with a database and server/ (sandbox.py --server-bin, with "
              "tests/tools/import_fixtures/db.py)")
        return 1
    if has_server:
        setup = steps[5][0]
        done = accept.run(substitute(setup, paths), cwd=new)
        if done.returncode == 2 and "setup" not in done.stdout + done.stderr:
            print("NOTE    step 5: this verity-dbtool has no setup yet; init makes the same SQLite database",
                  flush=True)
            setup = [setup[0], "init"] + setup[3:]
        else:
            print(f"{'PASS' if done.returncode == 0 else 'FAIL':<7} step 5, setup: exit {done.returncode}", flush=True)
            if done.returncode != 0:
                failed.append("step 5")
            said = accept.ends_with_exit(done)
            print(f"{'PASS' if said else 'FAIL':<7} step 5, setup: its last line is exit {done.returncode}", flush=True)
            if not said:
                failed.append("step 5, setup: no exit line")
            setup = None
        if setup:
            step("step 5, the database", setup, 0, cwd=new)
    if whole:
        if len(steps.get(6, [])) != 2 or len(steps.get(7, [])) != 1:
            print("FAIL    the guide: step 6 must hold two commands (--check, --dry-run) and step 7 one")
            return 1
        db_losses = 3 if write_expected or accept.expected_database()["losses"] else 0
        step("step 6, --check", steps[6][0], db_losses, cwd=new)
        step("step 6, --dry-run", steps[6][1], db_losses, cwd=new)
        dry = json.loads((paths["WORK_DIR"] / "db-dry-run.json").read_text(encoding="utf-8"))
        (paths["WORK_DIR"] / ACCEPT_FILE).write_text(json.dumps(accept_file(dry), indent=2) + "\n",
                                                     encoding="utf-8", newline="\n")
        if not step("step 7, import with the operator's --accept-loss-file", with_accept_file(steps[7][0]), 0,
                    cwd=new):
            return 1
    if write_expected:
        data = accept.observed(box, new)
        accept.EXPECTED.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {accept.EXPECTED}")
        if whole:
            data = accept.observed_database(paths["WORK_DIR"] / "db-dry-run.json")
            accept.EXPECTED_DATABASE.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
            print(f"wrote {accept.EXPECTED_DATABASE}")
        return 1 if failed else 0
    results = accept.accept(box, None, server, whole)
    failed += results.failed
    skipped = f" (skipped: {', '.join(results.skipped)})" if results.skipped else ""
    print(f"scripted: {'FAIL (' + ', '.join(failed) + ')' if failed else 'OK'}{skipped}")
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sandbox", required=True, type=Path)
    parser.add_argument("--half", choices=("world", "whole"),
                        help="whole (the default with a database and server/) or world")
    parser.add_argument("--no-server", action="store_true")
    parser.add_argument("--write-expected", action="store_true")
    args = parser.parse_args(argv)
    box = args.sandbox.resolve()
    if not (box / "sandbox.json").is_file():
        print(f"scripted: {box} is not a sandbox (no sandbox.json)", file=sys.stderr)
        return 2
    if (box / NEW_NAME).exists():
        print(f"scripted: {box / NEW_NAME} exists: use a new sandbox", file=sys.stderr)
        return 2
    return scripted(box, not args.no_server, args.write_expected, args.half)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
