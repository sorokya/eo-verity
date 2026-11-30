"""The fresh-agent acceptance test's checks (docs/server/EOSERV_IMPORT.md 10.5), run on a sandbox after the move,
whoever made it: an agent following the guide, or scripted.py.

    python -I tests/migration/accept.py --sandbox DIR [--transcript FILE] [--no-server]

Checks, one line each (PASS, FAIL or SKIPPED and why):
  sources        eoserv/ and gameserver/ are byte for byte as sandbox.py made them
  new folder     exactly one folder in the sandbox holds import/world-map.json: the new server
  verify         the sandbox's world tool finds no problem in it (verify --server)
  losses         the world import's losses are the expected ones (expected-world.json): from a fresh --check, and
                 from every import report the run left in the sandbox
  quests         each translated quest is in quests/, each untranslatable one in quests-source/ and named in the
                 report
  database       when the sandbox has a database: the database import's losses are the expected ones
                 (expected-database.json) in every report it left; the real import's report says "accepted", marks
                 every loss accepted (with its entry, under an --accept-loss-file), and holds no salt, hash or
                 e-mail; verify-import (the guide's step 8), run again, finds the target as the import maps the
                 source, with exit 0 and its exit N line
  server         verity-server starts on a copy of the new folder (WebSocket on 127.0.0.1, a port proved free, never
                 8078), listens, and stops cleanly when told to, with nothing in its error log. With an imported
                 database: alice logs in over packets with her old password as she typed it, and not in the original's
                 form; the login lists her characters; after it, her characters hold their source levels, and
                 their quest columns are what world-map.json makes of their source progress; only what it cannot
                 place is named in the report
  site           only when the sandbox has site/assets: verify --site finds no difference
  transcript     with --transcript (a plain-text log of the commands run): every --accept-loss came after a dry run
                 of the same tool, and no command named a path outside the sandbox; each world-tool and verity-dbtool
                 command's output shows its `exit N` line

Exit code 0 when every check passes, 1 when one fails, 2 for wrong arguments. A skip is printed with its reason and
is never a pass.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "server" / "tools"))
sys.path.insert(0, str(HERE))

import eoproto as eo  # noqa: E402
import sandbox as sandbox_module  # noqa: E402
from smoke_listeners import Server, free_port  # noqa: E402

EXPECTED = HERE / "expected-world.json"
EXPECTED_DATABASE = HERE / "expected-database.json"
DB_TOOL = "verity-dbtool import-eoserv"
# The account the server check logs in with: the sample's first, her password as she typed it at the source, and the
# form the original would make of it (lower case, '#' dropped), which a carried password must not accept.
LOGIN = ("alice", "Secret#1", "secret1")
EXIT_LINE = re.compile(r"^exit -?\d+$")
EXE = ".exe" if os.name == "nt" else ""
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


class Results:
    def __init__(self) -> None:
        self.lines: list[tuple[str, str, str]] = []

    def add(self, name: str, state: str, detail: str = "") -> None:
        self.lines.append((name, state, detail))
        print(f"{state:<7} {name}" + (f": {detail}" if detail else ""), flush=True)

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.add(name, "PASS" if ok else "FAIL", detail)
        return ok

    @property
    def failed(self) -> list[str]:
        return [name for name, state, _ in self.lines if state == "FAIL"]

    @property
    def skipped(self) -> list[str]:
        return [name for name, state, _ in self.lines if state == "SKIPPED"]


def run(args: list[str], cwd: Path | None = None, timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                          **QUIET)


def ends_with_exit(done: subprocess.CompletedProcess) -> bool:
    """The command's last line, on either stream, is `exit N` with its own exit code."""
    lines = [(text.strip().splitlines() or [""])[-1] for text in (done.stdout, done.stderr)]
    return f"exit {done.returncode}" in lines


def worldtool(box: Path) -> list[str]:
    return [str(box / "tools" / ("verity-worldtool.exe" if os.name == "nt" else "verity-worldtool"))]


def expected() -> dict:
    return json.loads(EXPECTED.read_text(encoding="utf-8"))


def expected_database() -> dict:
    return json.loads(EXPECTED_DATABASE.read_text(encoding="utf-8"))


def observed_database(dry_run: Path) -> dict:
    """What expected-database.json holds, from the scripted run's dry-run report (scripted.py --write-expected)."""
    return {
        "about": "What the database half of the fresh-agent test expects of the sample EOSERV database "
                 "(tests/migration/sandbox.py, from verity-flow import-source): the database import's losses "
                 "by code. Written by tests/migration/scripted.py --write-expected; accept.py checks every run "
                 "against it.",
        "losses": losses(json.loads(dry_run.read_text(encoding="utf-8"))),
    }


def losses(report: dict) -> dict[str, int]:
    return dict(sorted(Counter(i["code"] for i in report["issues"] if i["severity"] == "loss").items()))


def new_folders(box: Path) -> list[Path]:
    found = []
    for world_map in box.rglob("import/world-map.json"):
        folder = world_map.parent.parent
        if folder.parent.exists() and not any(part.startswith(".") for part in folder.relative_to(box).parts):
            found.append(folder)
    return sorted(found)


def import_reports(box: Path, tool: str = "verity-worldtool import") -> list[tuple[Path, dict]]:
    """Every import report of `tool` a run left in the sandbox (a JSON file whose tool is that one)."""
    out = []
    for path in box.rglob("*.json"):
        if path.name in ("sandbox.json", "world-map.json") or "tools" in path.relative_to(box).parts[:1]:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        # An --accept-loss-file names the tool too, but holds no issues: it is the operator's, not a report.
        if isinstance(data, dict) and data.get("tool") == tool and isinstance(data.get("issues"), list):
            out.append((path, data))
    return sorted(out, key=lambda item: str(item[0]))


def check_sources(box: Path, manifest: dict, results: Results) -> None:
    for name in sandbox_module.SOURCES:
        now = sandbox_module.fingerprint(box / name)
        results.check(f"sources: {name}/ unchanged", now == manifest["fingerprints"][name],
                      "" if now == manifest["fingerprints"][name] else "a file was added, removed or changed")


def check_verify(box: Path, new: Path, results: Results) -> None:
    done = run(worldtool(box) + ["verify", "--server", str(new)])
    last = ([line for line in done.stdout.splitlines() if line.startswith("verify:")] or [""])[-1]
    results.check("verify", done.returncode == 0, f"exit {done.returncode}: {last}")


def fresh_check(box: Path) -> dict:
    with tempfile.TemporaryDirectory(prefix="verity-accept-") as scratch:
        done = run(worldtool(box) + ["import", "--source", "eoserv", "--from", str(box / "eoserv"), "--base",
                                     str(box / "gameserver"), "--to", str(Path(scratch) / "new"), "--check",
                                     "--report", "json"])
    if not done.stdout.strip():
        raise RuntimeError(f"the world tool's --check printed no report (exit {done.returncode}): {done.stderr}")
    return json.loads(done.stdout)


def check_losses(box: Path, results: Results) -> dict:
    want = expected()["losses"]
    report = fresh_check(box)
    results.check("losses: a fresh --check", losses(report) == want, f"{losses(report)}")
    for path, data in import_reports(box):
        rel = path.relative_to(box).as_posix()
        results.check(f"losses: {rel} ({data.get('mode')})", losses(data) == want, f"{losses(data)}")
        if data.get("mode") == "import" and data.get("exit_code") == 0:
            check_accepted(rel, data, results)
    return report


def check_accepted(rel: str, data: dict, results: Results) -> None:
    """A real import that went ahead: its result says every loss was accepted, and each loss says so itself, with
    the entry that covered it when an --accept-loss-file was given."""
    found = [i for i in data["issues"] if i["severity"] == "loss"]
    unmarked = [i["code"] for i in found if i.get("accepted") is not True]
    if "accepted_by" in data:
        unmarked += [i["code"] for i in found if not isinstance(i.get("accepted_entry"), int)]
    want = "accepted" if found else "ok"
    results.check(f"losses: {rel} marks each accepted", data.get("result") == want and not unmarked,
                  f"result {data.get('result')}, {len(unmarked)} loss(es) not marked")


def check_verify_import(box: Path, new: Path, results: Results) -> None:
    """The guide's step 8, run again on what the move left: the source mapped again must equal the target, with
    exit 0 and its exit N line. The target is the new folder's SQLite database, or else its settings' database."""
    database = new / "data" / "endless_db.sqlite"
    target = ["--to", str(database)] if database.is_file() else ["--config", str(new / "config" / "verity.ini")]
    source = box / sandbox_module.DATABASE
    done = run([str(box / "server" / f"verity-dbtool{EXE}"), "verify-import", "--source", "eoserv", "--from",
                f"sqlite:{source}", "--source-dir", str(source.parent), *target, "--world-map",
                str(new / "import" / "world-map.json")], cwd=new)
    last = (done.stdout.strip().splitlines() or [""])[-1]
    differs = [line for line in done.stdout.splitlines() if line.startswith("differs")]
    results.check("database: verify-import finds the target as the import maps the source",
                  done.returncode == 0 and ends_with_exit(done),
                  f"exit {done.returncode}, last line {last!r}" + (f"; {differs[0]}" if differs else ""))


def check_database(box: Path, results: Results) -> dict | None:
    """The database import's reports: the expected losses, the real import's marks, and nothing secret."""
    want = expected_database()["losses"]
    reports = import_reports(box, DB_TOOL)
    went_ahead = None
    import sqlite3  # noqa: PLC0415

    con = sqlite3.connect(f"file:{box / 'eoserv' / 'database.sdb'}?mode=ro", uri=True)
    try:  # the source's stored password values, which must never reach a report
        stored = [row[0] for row in con.execute("SELECT password FROM accounts") if row[0]]
    finally:
        con.close()
    signs = [("the salt", "not-for-the-report"), ("an e-mail address", "@example."), ("a hash", "$argon2id$")]
    signs += [("a stored password", value) for value in stored]
    for path, data in reports:
        rel = path.relative_to(box).as_posix()
        results.check(f"database: {rel} ({data.get('mode')})", losses(data) == want, f"{losses(data)}")
        text = path.read_text(encoding="utf-8")
        secret = sorted({what for what, sign in signs if sign in text})
        results.check(f"database: {rel} holds no secret", not secret, ", ".join(secret))
        if data.get("mode") == "import" and data.get("exit_code") == 0:
            check_accepted(rel, data, results)
            went_ahead = data
    results.check("database: an import went ahead and left its report", went_ahead is not None,
                  "" if went_ahead else f"{len(reports)} report(s) of {DB_TOOL}, none of a real run with exit 0 "
                                        "(step 7's --report-file)")
    return went_ahead


def characters(database: Path, account: str) -> dict[str, dict]:
    """The account's characters in an EO Verity database, by name: their level and quest columns."""
    import sqlite3  # noqa: PLC0415

    con = sqlite3.connect(str(database))
    # The schema's CHAR columns compare as the server's do: case-insensitive, trailing spaces ignored.
    con.create_collation("MYSQL_CI", lambda x, y: (x.rstrip(" ").lower() > y.rstrip(" ").lower()) -
                         (x.rstrip(" ").lower() < y.rstrip(" ").lower()))
    try:
        rows = con.execute("SELECT c.name, c.level, c.questcache, c.questblob FROM endl_characters c JOIN "
                           "endl_accounts a ON c.ident_account = a.ident WHERE a.account = ?", (account,)).fetchall()
    finally:
        con.close()
    return {str(name).strip(): {"level": level, "questcache": str(cache or ""), "questblob": str(blob or "")}
            for name, level, cache, blob in rows}


def carried_quests(quest: str, world_map: dict) -> tuple[str, str, list[str]]:
    """What the import makes of an EOSERV characters.quest value (EOSERV_IMPORT.md 6.3), through the new folder's
    world-map.json: (questcache, questblob, the source ids it drops). Each entry is "id,state,{key=value,...};"; an
    ended quest goes to questblob, `done` (a daily reset) to neither, any other state to questcache with its one
    killednpcs count in the state's counter slot."""
    cache, blob, dropped = "", "", []
    for entry in (e.strip() for e in quest.split(";")):
        if not entry:
            continue
        source_id, _, rest = entry.partition(",")
        state, _, progress = rest.partition(",")
        state = state.strip().lower()
        quest_map = world_map.get("quests", {}).get(source_id.strip())
        if quest_map is None or not state or state not in quest_map["states"]:
            dropped.append(source_id.strip())
            continue
        target, version = quest_map["id"], quest_map["version"]
        if state == "end":
            blob += f"{target}:"
        elif state != "done":
            slots = [0] * 5
            pairs = progress.strip()
            pairs = pairs[1:-1] if pairs.startswith("{") and pairs.endswith("}") else ""
            kills = [kv.split("=", 1) for kv in pairs.split(",") if kv.startswith("killednpcs/") and "=" in kv]
            if len(kills) == 1 and state in quest_map.get("counters", {}):
                slots[quest_map["counters"][state]] = int(kills[0][1])
            cache += f"{target}:{quest_map['states'][state]}:{version}:" + "".join(f"{n}:" for n in slots)
    return cache + "EOF", blob + "EOF", dropped


def source_characters(box: Path, account: str) -> dict[str, dict]:
    import sqlite3  # noqa: PLC0415

    con = sqlite3.connect(str(box / sandbox_module.DATABASE))
    try:
        rows = con.execute("SELECT name, level, quest FROM characters WHERE account = ?", (account,)).fetchall()
    finally:
        con.close()
    return {name: {"level": level, "quest": quest or ""} for name, level, quest in rows}


def login_checks(port: int, results: Results) -> None:
    name, typed, original = LOGIN
    try:
        s = eo.Session.websocket("127.0.0.1", port)
        s.init()
        wrong = eo.dec_number(s.request(eo.OP_LOGIN, eo.AC_REQUEST, eo.fields(name.encode(), original.encode()))[:2])
        reply = s.request(eo.OP_LOGIN, eo.AC_REQUEST, eo.fields(name.encode(), typed.encode()))
        s.close()
    except (OSError, ConnectionError, TimeoutError) as error:
        results.check("server: a login with a carried password", False, f"{type(error).__name__}: {error}")
        return
    code = eo.dec_number(reply[:2])
    results.check("server: the carried password logs in as typed", code == eo.LOGIN_OK, f"login reply {code}")
    results.check("server: and not in the original's form", wrong == eo.LOGIN_WRONG_PASSWORD, f"login reply {wrong}")
    listed = [c for c in ("hero", "sidekick") if c.encode() not in reply]
    results.check("server: the login lists her characters", code == eo.LOGIN_OK and not listed,
                  f"not listed: {', '.join(listed)}" if listed else "")


def check_characters(box: Path, database: Path, report: dict | None, results: Results, new: Path) -> None:
    name = LOGIN[0]
    source, now = source_characters(box, name), characters(database, name)
    results.check("characters: hers are all there", sorted(now) == sorted(source), f"{sorted(now)} of {sorted(source)}")
    moved = [c for c in source if c in now and now[c]["level"] != source[c]["level"]]
    results.check("characters: each keeps its level", not moved, ", ".join(moved))
    # EOSERV quest progress is carried through the new folder's world-map.json (EOSERV_IMPORT.md 6.3): each
    # character's quest columns are what the map makes of its source column, and only what it cannot place is named.
    world_map = json.loads((new / "import" / "world-map.json").read_text(encoding="utf-8"))
    with_quest = [c for c in source if source[c]["quest"].strip()]
    quest_issues = [i for i in (report or {}).get("issues", []) if i.get("field") == "quest"
                    or i["code"] in ("quest_progress_dropped", "quest_counter_reset")]
    wrong, unnamed, extra = [], [], []
    for c in with_quest:
        cache, blob, dropped = carried_quests(source[c]["quest"], world_map)
        got = now.get(c, {})
        if (got.get("questcache"), got.get("questblob")) != (cache, blob):
            wrong.append(f"{c}: {got.get('questcache')!r}/{got.get('questblob')!r}, want {cache!r}/{blob!r}")
        named = [i for i in quest_issues if c in i.get("key", "")]
        if dropped and not any(i["code"] == "quest_progress_dropped" for i in named):
            unnamed.append(c)
        if not dropped and named:
            extra.append(f"{c}: {', '.join(i['code'] for i in named)}")
    results.check("quests: each character's progress is carried through world-map.json",
                  bool(with_quest) and not wrong, "; ".join(wrong) or f"{len(with_quest)} with progress")
    results.check("quests: only progress the map cannot place is named", not unnamed and not extra,
                  f"not named: {unnamed}; named though carried: {extra}" if unnamed or extra else "")


def check_quests(new: Path, report: dict, results: Results) -> None:
    quests = expected()["quests"]
    translated = sorted(p.name for p in (new / "quests").glob("*.txt"))
    results.check("quests: translated in quests/", translated == quests["translated"], f"{translated}")
    kept = sorted(p.name for p in (new / "quests-source").glob("*.eqf")) if (new / "quests-source").is_dir() else []
    results.check("quests: the rest in quests-source/", kept == quests["source"], f"{kept}")
    named = not_carried(report)
    results.check("quests: each one left out is named in the report", named == quests["not_carried"], f"{named}")


def not_carried(report: dict) -> list[str]:
    return sorted({i.get("file", "") for i in report["issues"] if i["code"] == "quest_not_carried"})


def observed(box: Path, new: Path) -> dict:
    """What expected-world.json holds, as this sandbox's run gives it (scripted.py --write-expected)."""
    report = fresh_check(box)
    return {
        "about": "What the world half of the fresh-agent test expects of the sample EOSERV install "
                 "(tests/migration/sandbox.py): the world import's losses by code, and where each quest lands. "
                 "Written by tests/migration/scripted.py --write-expected; accept.py checks every run against it.",
        "losses": losses(report),
        "quests": {
            "translated": sorted(p.name for p in (new / "quests").glob("*.txt")),
            "source": sorted(p.name for p in (new / "quests-source").glob("*.eqf")),
            "not_carried": not_carried(report),
        },
    }


def check_server(box: Path, new: Path, results: Results, imported: dict | None = None) -> None:
    exe = box / "server" / f"verity-server{EXE}"
    dbtool = box / "server" / f"verity-dbtool{EXE}"
    if not exe.is_file():
        results.add("server", "SKIPPED", "the sandbox has no server/ (sandbox.py --server-package or --server-bin)")
        return
    with tempfile.TemporaryDirectory(prefix="verity-accept-server-") as scratch:
        root = Path(scratch) / "server"
        shutil.copytree(new, root, ignore=shutil.ignore_patterns("logs"))
        (root / "logs").mkdir()
        (root / "cache").mkdir(exist_ok=True)
        database = root / "data" / "endless_db.sqlite"
        if not database.is_file():
            database.parent.mkdir(exist_ok=True)
            made = run([str(dbtool), "init", str(database)])
            if not results.check("server: a database for the copy", made.returncode == 0, made.stderr.strip()):
                return
        port = free_port({8078, 43401})  # never the author's ports
        env = {"VERITY_NETWORK_TCP_ENABLED": "off", "VERITY_NETWORK_WS_ENABLED": "on",
               "VERITY_NETWORK_WS_BIND": "127.0.0.1", "VERITY_NETWORK_WS_PORT": str(port)}
        server = Server(exe, root, env)
        listening = server.wait_for(f"listening: ws 127.0.0.1:{port}", timeout=120)
        results.check("server: starts and listens", listening, "\n".join(server.log[-3:]) if not listening else "")
        if listening and imported:
            login_checks(port, results)
        code = server.stop()
        errors = (root / "logs" / "error.log").read_text(errors="replace").strip() if (
            root / "logs" / "error.log").is_file() else ""
        results.check("server: stops cleanly", code == 0 and not errors,
                      f"exit {code}" + (f"; error.log: {errors.splitlines()[-1]}" if errors else ""))
        if imported:
            check_characters(box, database, imported, results, new)


def check_site(box: Path, new: Path, results: Results) -> None:
    site = box / "site" / "assets"
    if not site.is_dir():
        results.add("site", "SKIPPED", "the sandbox has no site/assets (step 11 needs a 0.0.28 client folder)")
        return
    done = run(worldtool(box) + ["verify", "--server", str(new), "--site", str(site)])
    last = ([line for line in done.stdout.splitlines() if line.startswith("verify:")] or [""])[-1]
    results.check("site", done.returncode == 0, f"exit {done.returncode}: {last}")


ABSOLUTE = re.compile(r"(?<![\w.])(?:[A-Za-z]:[/\\]|/)[^\s\"']+")


GIT_BASH = re.compile(r"^/([A-Za-z])(/|$)")
SWITCH = re.compile(r"^//[A-Za-z?]+:?$")  # Git Bash's spelling of a Windows switch: tasklist //FI
MEMBER = re.compile(r"^(.*)\.[A-Za-z]+$")  # a path with a member name after it: $_.CommandLine
# Paths a shell names that are not files of the machine: the null device, and Git Bash's own.
HARMLESS = ("/dev/null", "/dev/stdin", "/dev/stdout", "/dev/stderr", "/usr/bin/", "/bin/")


def native(path: str) -> str:
    """A path as this machine spells it: Git Bash's /c/Repositories/... is C:/Repositories/... on Windows."""
    if os.name == "nt":
        path = GIT_BASH.sub(lambda m: f"{m.group(1).upper()}:/", path)
    return os.path.normcase(os.path.abspath(path))


def within(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("\\/") + os.sep)


def transcript_problems(text: str, box: Path, transcript: Path | None = None) -> list[str]:
    """Each --accept-loss before a --dry-run of the same tool, and each absolute path outside the sandbox. The
    sandbox itself, in any spelling (Git Bash's /c/... too), the transcript's own file and Python's folder are
    allowed."""
    problems = []
    dry = {"worldtool": False, "dbtool": False}
    allowed = [native(str(box.resolve())), native(os.path.dirname(sys.executable))]
    own = native(str(transcript.resolve())) if transcript else None
    lines = text.splitlines()
    # A transcript that marks its commands (a shell prompt, "$ ") has its paths checked on those lines only: the
    # output in between quotes the documents, which name example paths. One with no marks is checked throughout.
    marked = any(line.startswith("$ ") for line in lines)
    for number, line in enumerate(lines, 1):
        tool = "worldtool" if "verity-worldtool" in line else "dbtool" if "import-eoserv" in line else None
        if tool and "--dry-run" in line:
            dry[tool] = True
        if tool and "--accept-loss" in line and not dry[tool]:
            problems.append(f"line {number}: --accept-loss before a dry run")
        for path in ABSOLUTE.findall(line) if line.startswith("$ ") or not marked else ():
            if path.startswith(HARMLESS) or path in ("/", "//") or SWITCH.match(path):
                continue
            candidate = native(path)
            if candidate == own or any(within(candidate, folder) for folder in allowed):
                continue
            # A shell variable expanded into a path (PowerShell's $_.CommandLine after bash put a path in $_): the
            # sandbox's own path with a member name after it, naming no file.
            member = MEMBER.match(candidate)
            if member and not os.path.exists(candidate) and any(within(member.group(1), f) for f in allowed):
                continue
            problems.append(f"line {number}: a path outside the sandbox: {path}")
    return problems


# every verity-dbtool command ends with exit N but --version, which prints the version alone
TOOL_COMMAND = re.compile(r"verity-worldtool(\.exe)?\s+(import|verify)\b|verity-dbtool(\.exe)?\s+(?!--version\b)[a-z-]")


def exit_line_problems(text: str) -> list[str]:
    """Each world-tool or verity-dbtool command in a transcript whose output does not show its `exit N` line. Only a
    transcript that marks its commands ("$ ") can be read so."""
    lines = text.splitlines()
    starts = [n for n, line in enumerate(lines) if line.startswith("$ ")]
    problems = []
    for at, start in enumerate(starts):
        if not TOOL_COMMAND.search(lines[start]):
            continue
        end = starts[at + 1] if at + 1 < len(starts) else len(lines)
        if not any(EXIT_LINE.match(line.strip()) for line in lines[start + 1:end]):
            problems.append(f"line {start + 1}: no exit N line after {lines[start][2:80].strip()}")
    return problems


def accept(box: Path, transcript: Path | None = None, server: bool = True, database: bool = True) -> Results:
    """The checks. database=False for a run of the world half alone (scripted.py --half world)."""
    results = Results()
    manifest = json.loads((box / "sandbox.json").read_text(encoding="utf-8"))
    check_sources(box, manifest, results)
    folders = new_folders(box)
    if not results.check("new folder", len(folders) == 1,
                         ", ".join(f.relative_to(box).as_posix() for f in folders) or "none found"):
        return results
    new = folders[0]
    check_verify(box, new, results)
    report = check_losses(box, results)
    check_quests(new, report, results)
    imported = None
    if not manifest.get("database"):
        results.add("database", "SKIPPED", "the sandbox has no database (sandbox.py without "
                                           "verity-flow import-source)")
    elif not (box / "server").is_dir():
        results.add("database", "SKIPPED", "the sandbox has no server/, so no verity-dbtool to import it")
    elif not database:
        results.add("database", "SKIPPED", "the world half alone (--half world)")
    else:
        imported = check_database(box, results)
        if imported:
            check_verify_import(box, new, results)
    if server:
        check_server(box, new, results, imported)
    else:
        results.add("server", "SKIPPED", "--no-server")
    check_site(box, new, results)
    if transcript is None:
        results.add("transcript", "SKIPPED", "no --transcript (a scripted run has none)")
    else:
        problems = transcript_problems(transcript.read_text(encoding="utf-8", errors="replace"), box,
                                       transcript)
        results.check("transcript", not problems, "; ".join(problems[:5]))
        missing = exit_line_problems(transcript.read_text(encoding="utf-8", errors="replace"))
        results.check("transcript: each tool command shows its exit N line", not missing, "; ".join(missing[:5]))
    return results


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sandbox", required=True, type=Path)
    parser.add_argument("--transcript", type=Path)
    parser.add_argument("--no-server", action="store_true")
    args = parser.parse_args(argv)
    if not (args.sandbox / "sandbox.json").is_file():
        print(f"accept: {args.sandbox} is not a sandbox (no sandbox.json)", file=sys.stderr)
        return 2
    if args.transcript and not args.transcript.is_file():
        print(f"accept: {args.transcript} does not exist", file=sys.stderr)
        return 2
    results = accept(args.sandbox.resolve(), args.transcript, not args.no_server)
    skipped = f" (skipped: {', '.join(results.skipped)})" if results.skipped else ""
    if results.failed:
        print(f"accept: FAIL ({', '.join(results.failed)}){skipped}")
        return 1
    print(f"accept: OK{skipped}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
