"""Parity of verity-worldtool's EOSERV and etheos import (server/src/tools/world: Eoserv, ImportRun) with the Python
world tool's (client/tools/verity_worldtool.py, worldimport/eoserv.py), for as long as both exist.

    python -I tests/tools/parity/import_parity.py PROBE [--work DIR] [--seed N] [--mutations N]

PROBE is the C++ build's world_import_probe. The cases are every EOSERV and etheos import the Python tool's own
tests run (tests/tools/test_worldtool.py, run here with each import's folder captured before it runs), and a seeded
corpus of broken sources of both kinds (cut short, bytes changed, bytes put in; MutationTest's files, and speech.ini
and the maps), each run as a real import, a check and a dry run, with and without --write-config. Each case is laid
out in the same folder for both tools in turn, and run with the same arguments; quests are always --quests skip (the
translation is the next step's), and --accept-loss-file is --accept-loss (the acceptance file is a later step's).

What must be identical, and what may differ (the stated exceptions, counted in the log):
- identical: the exit code; the report (on standard output and in --report-file), every member and value of it, in
  the same order; every "verify:" problem; the summary; every file and folder the run leaves, byte for byte, the
  source and base folders untouched;
- free text: why a source pub cannot be read (source_unreadable's detail: Python's errno text against the C++
  tool's own wording), the messages of a run that stops early, and the summary's "site" line (it names the C++
  assets tool); why a quest is not carried and the differences of an approximate one (the details of
  quest_not_carried and quest_approximate, but their count and the folder they name), and the problem of a
  translated quest in a verify line (the C++ tool quotes text its own way, where Python showed its repr());
- rules of the C++ tool's own, where Python's behaviour decided an output. A case that differs is run again on the
  Python side with the C++ rule put in; when that makes it identical, the case is a stated exception of that rule:
    fingerprint-order  the source fingerprint takes the files in the order of their path from the source with '/'
                       (Python sorted whole paths, which on Windows mixed '\\' and '/');
    plain-sum          chances are added one after another, as EOSERV adds them (Python 3.12's sum() compensates);
    ini-lines          the base's server.ini lines end at CR, LF or CRLF, as the original's TStringList reads them
                       (Python's splitlines() also ended them at \\v, \\f, \\x1c to \\x1e and \\x85);
    speech-round       a speech chance on an exact half percent rounds up, as etheos's inclusive roll puts it
                       (Python's round() went to the even one).

Exit 0 when everything else is identical, 1 with the first differences when not.
"""

import argparse
import contextlib
import hashlib
import io
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "client", "tools"))
sys.path.insert(0, os.path.join(REPO, "tests", "tools", "import_fixtures"))
sys.path.insert(0, os.path.join(REPO, "tests", "tools"))

import verity_worldtool  # noqa: E402
import world  # noqa: E402
from worldimport import eoserv  # noqa: E402

PATH_ARGS = ("--from", "--base", "--to", "--report-file", "--work-dir", "--accept-loss-file")
MUTATION_TARGETS = ["data/pub/dat001.eif", "data/pub/dtn001.enf", "data/pub/dsl001.esf", "data/pub/dat001.ecf",
                    "data/shops.ini", "data/skills.ini", "data/drops.ini", "data/home.ini", "data/news.txt",
                    "config.ini", "data/quests/00001.eqf", "data/quests/00002.eqf", "data/quests/00007.eqf",
                    "data/maps/00001.emf", "data/arenas.ini"]
ETHEOS_TARGETS = ["data/speech.ini"]
VARIANTS = [[], ["--check"], ["--dry-run"], ["--write-config"], ["--write-config", "--write-port"]]


# -- the cases --

def capture_suite(cases_dir):
    """Runs test_worldtool's tests, capturing each EOSERV or etheos import's folder and arguments before it runs."""
    import test_worldtool

    original = test_worldtool.run_tool
    cases = []

    def capturing(*args):
        args = [str(a) for a in args]
        if args[:1] == ["import"] and value_of(args, "--source") in ("eoserv", "etheos"):
            case = capture(cases_dir, len(cases), args)
            if case:
                cases.append(case)
        return original(*args)

    test_worldtool.run_tool = capturing
    try:
        suite = unittest.defaultTestLoader.loadTestsFromModule(test_worldtool)
        result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
    finally:
        test_worldtool.run_tool = original
    print(f"suite: {result.testsRun} tests, {len(result.failures)} failed, {len(result.errors)} errors; "
          f"{len(cases)} imports captured")
    return cases


def value_of(args, name):
    return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else None


def capture(cases_dir, number, args):
    """The case: the folder the run's paths share, copied as it is, and the arguments with those paths made
    relative to it ("@/..."), or kept when outside it."""
    paths = [os.path.abspath(value_of(args, name)) for name in ("--from", "--base", "--to") if value_of(args, name)]
    if len(paths) < 3:
        return None
    root = os.path.commonpath([paths[0], paths[1], os.path.dirname(paths[2])])
    if sum(len(files) for _, _, files in os.walk(root)) > 20000:
        print(f"case {number}: {root} is too large to copy; skipped")
        return None
    folder = os.path.join(cases_dir, f"suite-{number:04d}")
    shutil.copytree(root, os.path.join(folder, "root"), symlinks=True)
    out = []
    i = 0
    while i < len(args):
        a = args[i]
        out.append(a)
        if a in PATH_ARGS and i + 1 < len(args):
            path = os.path.abspath(args[i + 1])
            rel = os.path.relpath(path, root) if is_inside(path, root) else None
            out.append("@/" + rel.replace(os.sep, "/") if rel is not None else args[i + 1])
            i += 1
        i += 1
    return {"name": f"suite-{number:04d}", "folder": folder, "args": out}


def is_inside(path, folder):
    path, folder = os.path.normcase(path), os.path.normcase(folder)
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def mutate(rng, data):
    how = rng.choice(("truncate", "flip", "garbage"))
    if how == "truncate" and data:
        return how, data[:rng.randrange(len(data))]
    if how == "flip" and data:
        data = bytearray(data)
        for _ in range(rng.randint(1, 8)):
            data[rng.randrange(len(data))] = rng.randrange(256)
        return how, bytes(data)
    return "garbage", data + bytes(rng.randrange(256) for _ in range(rng.randint(1, 64)))


def mutation_cases(cases_dir, seed, count):
    rng = random.Random(seed)
    cases = []
    for kind in ("eoserv", "etheos"):
        pristine = os.path.join(cases_dir, f"pristine-{kind}")
        world.make_eoserv(os.path.join(pristine, "src"), kind)
        world.make_base(os.path.join(pristine, "base"))
        targets = MUTATION_TARGETS + (ETHEOS_TARGETS if kind == "etheos" else [])
        for run in range(count):
            name = f"mut-{kind}-{run:04d}"
            folder = os.path.join(cases_dir, name)
            shutil.copytree(pristine, os.path.join(folder, "root"))
            rel = rng.choice(targets)
            path = os.path.join(folder, "root", "src", *rel.split("/"))
            with open(path, "rb") as handle:
                how, data = mutate(rng, handle.read())
            with open(path, "wb") as handle:
                handle.write(data)
            variant = VARIANTS[run % len(VARIANTS)] + (["--quests", "skip"] if run % 4 == 1 else [])
            args = ["import", "--source", kind, "--from", "@/src", "--base", "@/base", "--to", "@/out",
                    "--report", "json", "--accept-loss", *variant]
            if run % 7 == 3:
                args += ["--report-file", "@/reports/report.json"]
            cases.append({"name": f"{name} ({how} {rel})", "folder": folder, "args": args})
        shutil.rmtree(pristine)
    return cases


QUEST_VENDORS = (1, 2, 3, 4, 6, 7)  # the fixture world's quest NPCs (import_fixtures/world.py NPCS)
QUEST_STATES = ("begin", "end", "done", "talk", "kill", "reward", "questname", "state", "version", "desc", "s2")
QUEST_LATIN1_TARGETS = ("\xc9ND", "T\xc0LK", "D\xd6NE", "\xe9nd")  # lowered A to Z only, they name no state
QUEST_TEXTS = ("Hello there", ")", "say \"hi\"", "desc", "99999999999", "12", "", "a,b;c", "{", "x\\y",
               "line\\\nbreak", "caf\xe9", "goto", "state", "  spaced  ", "(", "Main")
QUEST_ACTIONS = ("AddNpcText", "AddNpcInput", "AddNpcChat", "ShowHint", "PlaySound", "Quake", "GiveExp", "GiveItem",
                 "RemoveItem", "GiveKarma", "RemoveKarma", "SetClass", "SetMap", "SetCoord", "SetState", "End",
                 "Reset", "ResetDaily", "StartQuest", "SetRace", "Roll", "QuakeWorld", "SetStat", "Bogus")
QUEST_RULES = ("TalkedToNpc", "InputNpc", "Always", "DoneDaily", "EnterMap", "EnterCoord", "LeaveMap", "GotItems",
               "LostItems", "KilledNpcs", "KilledPlayers", "IsClass", "StatIs", "UsedItem", "LeaveCoord", "Nonsense")


def quest_text(rng):
    """A quest in EOSERV's language, mostly well formed, drawn from the words and shapes the translation handles."""
    def text():
        value = rng.choice(QUEST_TEXTS)  # as eqf writes it: a backslash before \, " and a line end
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\\n") + '"'

    def arg():
        pick = rng.random()
        if pick < 0.55:
            return str(rng.choice((0, 1, 2, 3, 5, 7, 9, 80, 81, 250, 2147483647, 99999999999)))
        return text()

    def call(names):
        name = rng.choice(names)
        if name == "SetState" and rng.random() < 0.5:
            return "goto " + rng.choice(QUEST_STATES)
        if name == "SetState":
            if rng.random() < 0.05:
                return f'SetState("{rng.choice(QUEST_LATIN1_TARGETS)}")'
            return f'SetState("{rng.choice(QUEST_STATES).upper() if rng.random() < 0.3 else rng.choice(QUEST_STATES)}")'
        count = rng.choice((0, 1, 1, 2, 2, 3, 4))
        return name + "(" + ", ".join(arg() for _ in range(count)) + ")"

    def dialog():
        npc = rng.choice((1, 2, 3))
        if rng.random() < 0.6:
            return f"AddNpcText({npc}, {text()})"
        return f"AddNpcInput({npc}, {rng.randint(1, 3)}, {text()})"

    lines = ["main", "{", f"  questname {text()}"]
    if rng.random() < 0.9:
        lines.append(f"  version {rng.choice(('1', '2', '0', '3.1', '1.0', '65535.65535'))}")
    for flag in ("hidden", "hidden_end", "disabled"):
        if rng.random() < 0.05:
            lines.append("  " + flag)
    lines.append("}")
    names = ["begin"] + rng.sample(QUEST_STATES[1:], rng.randint(0, 4))
    if rng.random() < 0.05:
        names.remove("begin")
    rng.shuffle(names)
    for name in names:
        lines += ["", f"state {name}", "{"]
        if rng.random() < 0.6:
            lines.append(f"  desc {text()}")
        for _ in range(rng.randint(0, 4)):
            pick = rng.random()
            if name == "begin" and pick < 0.5:
                lines.append(f"  action {dialog()};")
            elif pick < 0.55:
                lines.append(f"  action {call(QUEST_ACTIONS)};")
            elif pick < 0.97:
                lines.append(f"  rule {call(QUEST_RULES)} {call(('SetState', 'SetState', 'End', 'Reset', 'GiveExp'))}")
            else:
                lines.append(f"  {rng.choice(('if', 'elseif', 'goal'))} {call(QUEST_RULES)} goto "
                             f"{rng.choice(names)}")
        lines.append("}")
    if rng.random() < 0.05:
        lines.insert(rng.randrange(len(lines)), rng.choice(("// a comment", ";", "@", '"open', "state begin {}")))
    return "\n".join(lines) + "\n"


def quest_cases(cases_dir, seed, count):
    rng = random.Random(seed)
    cases = []
    pristine = os.path.join(cases_dir, "pristine-quests")
    world.make_eoserv(os.path.join(pristine, "src"), "eoserv")
    world.make_base(os.path.join(pristine, "base"))
    for run in range(count):
        name = f"quest-{run:04d}"
        folder = os.path.join(cases_dir, name)
        shutil.copytree(pristine, os.path.join(folder, "root"))
        quests = os.path.join(folder, "root", "src", "data", "quests")
        for _ in range(rng.randint(1, 3)):
            vendor = rng.choice(QUEST_VENDORS)
            with open(os.path.join(quests, f"{vendor:05d}.eqf"), "wb") as handle:
                handle.write(quest_text(rng).encode("latin-1"))
        args = ["import", "--source", "eoserv", "--from", "@/src", "--base", "@/base", "--to", "@/out",
                "--report", "json", "--accept-loss"]
        cases.append({"name": name, "folder": folder, "args": args})
    shutil.rmtree(pristine)
    return cases


SPEECH_CHANCES = ("12.5%", "0.5%", "50%", "0.125", "2.5%", "-2.5%", "99.5%", "100.5%", "0.005", "33.333%", "1",
                  "7.5%", "62.5%", "abc", "")


def speech_cases(cases_dir, seed, count):
    """etheos worlds whose speech.ini holds chances on and near a half percent."""
    rng = random.Random(seed)
    cases = []
    pristine = os.path.join(cases_dir, "pristine-speech")
    world.make_eoserv(os.path.join(pristine, "src"), "etheos")
    world.make_base(os.path.join(pristine, "base"))
    for run in range(count):
        name = f"speech-{run:04d}"
        folder = os.path.join(cases_dir, name)
        shutil.copytree(pristine, os.path.join(folder, "root"))
        lines = []
        for npc in rng.sample(range(1, 15), rng.randint(1, 4)):
            lines.append(f"{npc}.chance = {rng.choice(SPEECH_CHANCES)}")
            lines += [f"{npc}.speech.{n} = phrase {n}" for n in range(1, rng.randint(1, 3) + 1)]
        world.write_text(os.path.join(folder, "root", "src", "data", "speech.ini"), "\n".join(lines) + "\n")
        args = ["import", "--source", "etheos", "--from", "@/src", "--base", "@/base", "--to", "@/out",
                "--report", "json", "--accept-loss", "--quests", "skip"]
        cases.append({"name": name, "folder": folder, "args": args})
    shutil.rmtree(pristine)
    return cases


def replay_args(args, run_root):
    """The arguments for the run folder: paths re-rooted, --accept-loss for an acceptance file."""
    out = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--accept-loss-file" and i + 1 < len(args):
            if "--accept-loss" not in args:
                out.append("--accept-loss")
            i += 2
            continue
        out.append(a)
        if a in PATH_ARGS and i + 1 < len(args):
            value = args[i + 1]
            out.append(os.path.join(run_root, *value[2:].split("/")) if value.startswith("@/") else value)
            i += 1
        i += 1
    return out


# -- the runs --

def plain_sum(values, start=0):
    total = start
    for value in values:
        total = total + value
    return total


def fingerprint_by_rel(self):
    digest = hashlib.sha256()
    names = {}
    for path in self.used:
        names.setdefault(os.path.relpath(path, self.source).replace(os.sep, "/"), path)
    for name in sorted(names):
        digest.update(name.encode("utf-8") + b"\0")
        with open(names[name], "rb") as handle:
            digest.update(handle.read())
    digest.update(f"\0{self.report.version}\0{self.kind}\0{self.quests_mode}\0{self.write_config}"
                  f"\0{self.write_port}".encode())
    return digest.hexdigest()


def tstringlist_lines(text):
    lines, start, i = [], 0, 0
    while i < len(text):
        if text[i] in "\r\n":
            lines.append(text[start:i])
            if text[i] == "\r" and i + 1 < len(text) and text[i + 1] == "\n":
                i += 1
            start = i + 1
        i += 1
    if start < len(text):
        lines.append(text[start:])
    return lines


def write_server_ini_tstringlist(path, values):
    try:
        with open(path, "rb") as handle:
            lines = tstringlist_lines(handle.read().decode("latin-1"))
    except OSError:
        lines = []
    done = set()
    for i, line in enumerate(lines):
        name = line.split("=", 1)[0].replace(" ", "").lower() if "=" in line else None
        if name in values and name not in done:
            lines[i] = f"{name}={values[name]}"
            done.add(name)
    lines += [f"{key}={value}" for key, value in values.items() if key not in done]
    with open(path, "wb") as handle:
        handle.write(("\r\n".join(lines) + "\r\n").encode("latin-1"))


def round_speech_half_up(value, digits=None):
    """round() as the C++ tool rounds a speech chance: a half up. Every other round() stays Python's."""
    if digits is None and sys._getframe(1).f_code.co_name == "convert_speech":
        whole = math.floor(value)
        return int(whole + 1) if value - whole >= 0.5 else int(whole)
    return round(value) if digits is None else round(value, digits)


RULES = {
    "speech-round": (eoserv, "round", round_speech_half_up),
    "fingerprint-order": (eoserv.WorldImport, "fingerprint", fingerprint_by_rel),
    "plain-sum": (eoserv, "sum", plain_sum),
    "ini-lines": (eoserv, "write_server_ini", write_server_ini_tstringlist),
}


@contextlib.contextmanager
def rules(names):
    saved = []
    for name in names:
        owner, attr, value = RULES[name]
        saved.append((owner, attr, owner.__dict__.get(attr, None), attr in owner.__dict__))
        setattr(owner, attr, value)
    try:
        yield
    finally:
        for owner, attr, old, had in reversed(saved):
            if had:
                setattr(owner, attr, old)
            else:
                delattr(owner, attr)


def lay_out(case, run_root):
    if os.path.exists(run_root):
        shutil.rmtree(run_root)
    shutil.copytree(os.path.join(case["folder"], "root"), run_root, symlinks=True)


def run_python(args, rule_names=()):
    out, err = io.StringIO(), io.StringIO()
    with rules(rule_names), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = verity_worldtool.main(args)
        except Exception as error:  # noqa: BLE001 - a crash is exit 1, as the interpreter gives it
            print(f"crash: {error!r}", file=err)
            code = 1
    return code, out.getvalue().encode("utf-8"), err.getvalue().encode("utf-8")


def run_probe(probe, version, args):
    done = subprocess.run([probe, "--version", version] + args, capture_output=True, timeout=300)
    return done.returncode, done.stdout, done.stderr


def tree(root):
    found = {}
    for folder, dirs, files in os.walk(root):
        for name in dirs:
            found[os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/") + "/"] = None
        for name in files:
            path = os.path.join(folder, name)
            with open(path, "rb") as handle:
                found[os.path.relpath(path, root).replace(os.sep, "/")] = handle.read()
    return found


def free_detail(issue):
    """An issue's detail with its free text set aside, or None when the detail has none."""
    code, detail = issue.get("code"), issue.get("detail", "")
    if code == "source_unreadable":
        return "<free text>"
    if code == "quest_not_carried" and not detail.startswith("not translated (--quests skip)"):
        return "<free text>" + detail[detail.rfind("; copied to "):]
    if code == "quest_approximate":
        return detail[:detail.find(": ")] + ": <free text>" + detail[detail.rfind("; the source is in "):]
    return None


def free_report(data):
    """A report with its free text set aside (see free_detail); the bytes as they are when it has none."""
    try:
        envelope = json.loads(data.decode("utf-8"))
    except ValueError:
        return data
    changed = False
    for issue in envelope.get("issues", []):
        detail = free_detail(issue)
        if detail is not None:
            issue["detail"] = detail
            changed = True
    if not changed:
        return data
    return json.dumps(envelope, indent=2, ensure_ascii=False).encode("utf-8")


def free_verify(line):
    """A verify line with a translated quest's problem set aside: "verify: quests/NAME: <free text>"."""
    if line.startswith("verify: quests/"):
        return line[:line.find(": ", len("verify: "))] + ": <free text>"
    return line


def summary_lines(err, json_mode):
    """The summary (from "source   " to "exit N") and the verify problems, its "site" line set aside."""
    lines = err.decode("utf-8", "replace").replace("\r\n", "\n").split("\n")
    kept = [free_verify(line) for line in lines if line.startswith("verify: ")]
    if json_mode:
        start = next((i for i, line in enumerate(lines) if line.startswith("source   ")), None)
        if start is not None:
            kept += [line for line in lines[start:] if not line.startswith("site     ")]
    exits = [line for line in lines if line.startswith("exit ")]
    return kept + exits[-1:]


def outcome(code, out, err, root, report_files, json_mode):
    files = tree(root)
    for name in report_files:
        if files.get(name):
            files[name] = free_report(files[name])
    stdout = free_report(out) if json_mode else b"\n".join(
        line for line in out.replace(b"\r\n", b"\n").split(b"\n") if not line.startswith(b"site     "))
    return {"code": code, "stdout": stdout, "stderr": summary_lines(err, json_mode), "files": files}


def differences(a, b):
    found = []
    if a["code"] != b["code"]:
        found.append(f"exit {a['code']} against {b['code']}")
    if a["stdout"] != b["stdout"]:
        found.append("standard output differs:\n" + first_difference(a["stdout"], b["stdout"]))
    if a["stderr"] != b["stderr"]:
        found.append(f"summary or verify lines differ:\n  py  {a['stderr']}\n  c++ {b['stderr']}")
    names = sorted(set(a["files"]) | set(b["files"]))
    for name in names:
        if a["files"].get(name, "missing") != b["files"].get(name, "missing"):
            left, right = a["files"].get(name, "missing"), b["files"].get(name, "missing")
            if isinstance(left, bytes) and isinstance(right, bytes):
                found.append(f"{name} differs:\n" + first_difference(left, right))
            else:
                found.append(f"{name}: {'present' if name in a['files'] else 'missing'} for Python, "
                             f"{'present' if name in b['files'] else 'missing'} for C++")
    return found


def first_difference(a, b):
    a_lines = a.decode("utf-8", "replace").split("\n")
    b_lines = b.decode("utf-8", "replace").split("\n")
    for i in range(max(len(a_lines), len(b_lines))):
        left = a_lines[i] if i < len(a_lines) else "<end>"
        right = b_lines[i] if i < len(b_lines) else "<end>"
        if left != right:
            return f"  line {i + 1}\n  py  {left[:300]}\n  c++ {right[:300]}"
    return "  (same lines, different bytes)"


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("probe")
    parser.add_argument("--work")
    parser.add_argument("--seed", type=int, default=1300)
    parser.add_argument("--mutations", type=int, default=150)
    parser.add_argument("--quests", type=int, default=100)
    parser.add_argument("--speech", type=int, default=40)
    parser.add_argument("--parts", default="suite,mutations,quests,speech",
                        help="which cases to run, so that one run stays short: suite, mutations, quests, speech")
    options = parser.parse_args(argv)
    parts = set(options.parts.split(","))
    if not parts <= {"suite", "mutations", "quests", "speech"}:
        parser.error(f"unknown parts: {', '.join(sorted(parts - {'suite', 'mutations', 'quests', 'speech'}))}")
    probe = os.path.abspath(options.probe)
    version = verity_worldtool.tool_version()
    work = os.path.abspath(options.work) if options.work else tempfile.mkdtemp(prefix="import-parity-")
    os.makedirs(work, exist_ok=True)
    cases_dir = os.path.join(work, "cases")
    if os.path.exists(cases_dir):
        shutil.rmtree(cases_dir)
    os.makedirs(cases_dir)
    cases = ((capture_suite(cases_dir) if "suite" in parts else []) +
             (mutation_cases(cases_dir, options.seed, options.mutations) if "mutations" in parts else []) +
             (quest_cases(cases_dir, options.seed + 1, options.quests) if "quests" in parts else []) +
             (speech_cases(cases_dir, options.seed + 2, options.speech) if "speech" in parts else []))
    run_root = os.path.join(work, "run")
    stated = {name: 0 for name in RULES}
    stated["combined"] = 0
    failures = []
    codes = {}
    for case in cases:
        args = replay_args(case["args"], run_root)
        json_mode = value_of(args, "--report") == "json"
        report_file = value_of(args, "--report-file")
        report_files = []
        if report_file and is_inside(os.path.abspath(report_file), run_root):
            report_files.append(os.path.relpath(os.path.abspath(report_file), run_root).replace(os.sep, "/"))
        lay_out(case, run_root)
        before = tree(run_root)
        py = outcome(*run_python(args), run_root, report_files, json_mode)
        lay_out(case, run_root)
        cpp = outcome(*run_probe(probe, version, args), run_root, report_files, json_mode)
        for name in ("src/", "base/"):
            for rel, data in before.items():
                if rel.startswith(name) and cpp["files"].get(rel) != data:
                    failures.append((case["name"], [f"C++ changed {rel}"]))
        codes[cpp["code"]] = codes.get(cpp["code"], 0) + 1
        found = differences(py, cpp)
        if not found:
            continue
        lay_out(case, run_root)
        ruled = outcome(*run_python(args, list(RULES)), run_root, report_files, json_mode)
        if differences(ruled, cpp):
            failures.append((case["name"], found))
            continue
        alone = []
        for name in RULES:
            lay_out(case, run_root)
            one = outcome(*run_python(args, [name]), run_root, report_files, json_mode)
            if not differences(one, cpp):
                alone.append(name)
        for name in alone or ["combined"]:
            stated[name] += 1
    if os.path.exists(run_root):
        shutil.rmtree(run_root)
    print(f"cases: {len(cases)}; C++ exit codes: " + ", ".join(f"{c}: {n}" for c, n in sorted(codes.items())))
    print("stated exceptions (cases identical once the C++ rule is put into Python): " +
          ", ".join(f"{name} {count}" for name, count in stated.items()))
    if failures:
        print(f"DIFFERENT: {len(failures)} case(s)")
        for name, found in failures[:15]:
            print(f"- {name}")
            for line in found[:6]:
                print("    " + line.replace("\n", "\n    "))
        return 1
    print("IDENTICAL: every exit code, report, summary, verify line and file")
    shutil.rmtree(cases_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
