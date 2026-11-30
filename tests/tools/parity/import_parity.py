"""Parity of verity-worldtool (server/src/tools/world: its command line, the EOSERV, etheos and REOSERV imports,
verify and the acceptance file) with the Python world tool's (client/tools/verity_worldtool.py, worldimport/), for as
long as both exist.

    python -I tests/tools/parity/import_parity.py PROBE [--work DIR] [--seed N] [--parts suite,cli,...] [--shard I/N]

PROBE is the C++ build's world_import_probe, which runs verity-worldtool's command line (Cli.h). The cases are
every run of the tool the Python tool's own tests make (tests/tools/test_worldtool.py, run here with each run's folder
captured before it runs: imports, verify, wrong arguments), and seeded corpora: broken sources of every kind (cut
short, bytes changed, bytes put in; MutationTest's files, speech.ini, the maps, REOSERV's settings and JSON pubs),
each run as a real import, a check and a dry run, with and without --write-config; quests; and the command line
itself (cli): arguments missing, repeated, mistyped, shortened and joined with '=', acceptance files of every shape,
and verify on written worlds and sites with files missing, changed and extra. Each case is laid out in the same folder
for both tools in turn, and run with the same arguments.

What must be identical, and what may differ (the stated exceptions, counted in the log):
- identical: the exit code; the report (on standard output and in --report-file), every member and value of it, in
  the same order; every "verify:" problem; the summary; every file and folder the run leaves, byte for byte, the
  source and base folders untouched;
- free text: why a source pub cannot be read (source_unreadable's detail: Python's errno text against the C++
  tool's own wording), the messages of a run that stops early, and the summary's "site" line (it names the C++
  assets tool); why a quest is not carried and the differences of an approximate one (the details of
  quest_not_carried and quest_approximate, but their count and the folder they name, also where the summary lists
  what an acceptance file leaves out), the problem of a translated quest in a verify line, and the name in REOSERV's
  "new_character.home is ..." (the C++ tool quotes text its own way, where Python showed its repr()); the messages of
  wrong arguments (argparse's against the C++ tool's), but their exit code and "exit 2";
- rules of the C++ tool's own, where Python's behaviour decided an output. A case that differs is run again on the
  Python side with every C++ rule put in; when that makes it identical, the case is a stated exception of the first
  rule that alone does it, else of the rules combined:
    fingerprint-order  the source fingerprint takes the files in the order of their path from the source with '/'
                       (Python sorted whole paths, which on Windows mixed '\\' and '/');
    plain-sum          chances are added one after another, as EOSERV adds them (Python 3.12's sum() compensates);
    ini-lines          the base's server.ini lines end at CR, LF or CRLF, as the original's TStringList reads them
                       (Python's splitlines() also ended them at \\v, \\f, \\x1c to \\x1e and \\x85);
    speech-round       a speech chance on an exact half percent rounds up, as etheos's inclusive roll puts it
                       (Python's round() went to the even one);
    reoserv-settings   REOSERV's settings are config/Config.toml with config/Config.local.toml over it, each value
                       as REOSERV's config crate converts it for its field (Python read Config.toml alone, with
                       int() and str());
    eolib-numbers      REOSERV's own server pubs are read with eolib's decode_number (Python: the original's,
                       which ends a number at a 254 or a 0);
    reoserv-globs      REOSERV loads data/maps/*.emf and data/quests/*.eqf as glob matches them, in the case
                       written, and a map's name in ASCII digits (Python: any case, any Unicode digit);
    json-range         a JSON number past a double's range is not JSON to REOSERV (serde_json), where Python read
                       it as infinity or a big integer;
    whole-options      an option is named in full, as verity-dbtool's are (argparse also took any unambiguous
                       start of one, so a script's "--sour" broke when a later option shared it);
    accept-file        the --accept-loss-file is read as verity-dbtool reads it (verity_toollib's
                       ReadAcceptedLosses, docs/server/accept-loss.schema.json): format is the number 1, numbers are
                       whole and fit 64 bits, a member named twice is refused, and an issue's file, table, key or
                       field that it has none of is "" (Python: format 1.0 or true, any number, the last of a
                       repeated member, and an entry naming a field the issue lacks never covered it).

Exit 0 when everything else is identical, 1 with the first differences when not.
"""

import argparse
import contextlib
import hashlib
import io
import decimal
import json
import math
import os
import re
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
from worldimport import eo, eoserv, report, reoserv, reoserv_json, serverpubs  # noqa: E402

PATH_ARGS = ("--from", "--base", "--to", "--report-file", "--work-dir", "--accept-loss-file", "--server", "--site")
MUTATION_TARGETS = ["data/pub/dat001.eif", "data/pub/dtn001.enf", "data/pub/dsl001.esf", "data/pub/dat001.ecf",
                    "data/shops.ini", "data/skills.ini", "data/drops.ini", "data/home.ini", "data/news.txt",
                    "config.ini", "data/quests/00001.eqf", "data/quests/00002.eqf", "data/quests/00007.eqf",
                    "data/maps/00001.emf", "data/arenas.ini"]
ETHEOS_TARGETS = ["data/speech.ini"]
VARIANTS = [[], ["--check"], ["--dry-run"], ["--write-config"], ["--write-config", "--write-port"]]


# -- the cases --

def capture_suite(cases_dir):
    """Runs test_worldtool's tests, capturing each run's folder and arguments before it runs."""
    import test_worldtool

    original = test_worldtool.run_tool
    cases = []

    def capturing(*args):
        args = [str(a) for a in args]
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
          f"{len(cases)} runs captured")
    return cases


def value_of(args, name):
    return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else None


def capture(cases_dir, number, args):
    """The case: the folder the run's paths share, copied as it is, and the arguments with those paths made
    relative to it ("@/..."), or kept when outside it. A run that names none of them (wrong arguments) keeps its
    arguments, with an empty folder."""
    folder = os.path.join(cases_dir, f"suite-{number:04d}")
    anchors = [os.path.abspath(value_of(args, name)) for name in ("--from", "--base") if value_of(args, name)]
    anchors += [os.path.dirname(os.path.abspath(value_of(args, name))) for name in ("--to", "--server", "--site")
                if value_of(args, name)]
    if not anchors:
        os.makedirs(os.path.join(folder, "root"))
        return {"name": f"suite-{number:04d}", "folder": folder, "args": list(args)}
    try:
        root = os.path.commonpath(anchors)
    except ValueError:  # on two drives
        return None
    if len(root.rstrip(os.sep).split(os.sep)) < 3 or not os.path.isdir(root):
        print(f"case {number}: {root} is not a test's own folder; skipped")
        return None
    if sum(len(files) for _, _, files in os.walk(root)) > 20000:
        print(f"case {number}: {root} is too large to copy; skipped")
        return None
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


REOSERV_TARGETS = ["config/Config.toml", "data/pub/dat001.eif", "data/pub/dtn001.enf", "data/pub/dsl001.esf",
                   "data/pub/dat001.ecf", "data/pub/dts001.esf", "data/pub/dsm001.emf", "data/pub/din001.eid",
                   "data/pub/dtd001.edf", "data/pub/ttd001.etf", "data/news.txt", "data/quests/00001.eqf",
                   "data/quests/7.eqf", "data/maps/00001.emf"]
REOSERV_SERVER_PUBS = ("data/pub/dts001.esf", "data/pub/dsm001.emf", "data/pub/din001.eid", "data/pub/dtd001.edf",
                       "data/pub/ttd001.etf")
# Config.toml settings the import reads, and values that test how REOSERV's config crate takes them.
REOSERV_SETTINGS = {
    ("server", "port"): ('"8077"', '8077', '"+8077"', '" 8077"', '"70000"', '"-1"', 'true', '80.5', '"abc"'),
    ("server", "max_players"): ('120', '"120"', '12.5', '-2.5', '"yes"', 'false', '99999999999', '"1_000"', '[1, 2]'),
    ("server", "generate_pub"): ('false', '0', '"no"', '"off"', '0.0', '"maybe"'),
    ("server", "max_version"): ('"0.3.29"', '"0.0.28"', '0.3', '3', 'true'),
    ("sln", "server_name"): ('"Caf\\u00e9 Reo"', '"\\u2605 Star"', '42', '1.5', 'false', '1e21'),
    ("new_character", "spawn_map"): ('2', '"2"', '0', '"0"', '2.5', '0.49999999999999994', '99999999999', 'true',
                                     '"x"', '[2]'),
    ("new_character", "spawn_x"): ('6', '300', '-1', '6.5', '"6"'),
    ("new_character", "home"): ('"Wanderer"', '"Nobody"', '42', 'true', '1.0', '"Caf\\u00e9"'),
    ("jail", "map"): ('2', '"2"', '1.5', 'false'),
}
REOSERV_NAMES = {"data/maps": ("3.EMF", "٣.emf", "0004.emf", "00000.emf", "99999999999.emf", ".emf"),
                 "data/quests": ("8.EQF", "+9.eqf", "-3.eqf", "0010.eqf", "x.eqf", "99999999999.eqf")}
JSON_VALUES = ("1e400", "-1", "253", "254", "64009", '"text"', "true", "null", "1.5", "18446744073709551616",
               "123456789012345678901234567890", "[]", "{}")


def set_toml(text, section, key, value):
    """`text` with section.key set to the TOML literal `value` (added to the section when it has none)."""
    lines, current, done = text.split("\n"), None, False
    for i, line in enumerate(lines):
        if line.startswith("["):
            if current == section and not done:
                lines.insert(i, f"{key} = {value}")
                done = True
                break
            current = line.strip("[]")
        elif current == section and line.split("=")[0].strip() == key:
            lines[i] = f"{key} = {value}"
            done = True
            break
    if not done:
        lines += [f"{key} = {value}"] if current == section else [f"[{section}]", f"{key} = {value}"]
    return "\n".join(lines)


def reoserv_cases(cases_dir, seed, count):
    """REOSERV worlds, half of them as JSON pubs: broken files, settings in every type, Config.local.toml, and
    file names REOSERV's globs take or not."""
    rng = random.Random(seed)
    cases = []
    for json_pubs in (False, True):
        pristine = os.path.join(cases_dir, f"pristine-reoserv-{int(json_pubs)}")
        world.make_reoserv(os.path.join(pristine, "src"), json_pubs)
        world.make_base(os.path.join(pristine, "base"))
        for run in range(count):
            name = f"reo-{'json' if json_pubs else 'bin'}-{run:04d}"
            folder = os.path.join(cases_dir, name)
            shutil.copytree(pristine, os.path.join(folder, "root"))
            src = os.path.join(folder, "root", "src")
            done = []
            config = os.path.join(src, "config", "Config.toml")
            if rng.random() < 0.5:
                with open(config, encoding="utf-8") as handle:
                    text = handle.read()
                for section, key in rng.sample(sorted(REOSERV_SETTINGS), rng.randint(1, 3)):
                    value = rng.choice(REOSERV_SETTINGS[(section, key)])
                    if json_pubs and key == "generate_pub":
                        continue
                    text = set_toml(text, section, key, value)
                    done.append(f"{section}.{key}={value}")
                with open(config, "w", encoding="utf-8", newline="") as handle:
                    handle.write(text)
            if rng.random() < 0.3:
                local = ""
                for section, key in rng.sample(sorted(REOSERV_SETTINGS), rng.randint(1, 2)):
                    if key != "generate_pub":
                        local = set_toml(local, section, key, rng.choice(REOSERV_SETTINGS[(section, key)]))
                world.write_text(os.path.join(src, "config", "Config.local.toml"), local.strip("\n") + "\n")
                done.append("local")
            if rng.random() < 0.3:
                where = rng.choice(sorted(REOSERV_NAMES))
                new = rng.choice(REOSERV_NAMES[where])
                first = sorted(os.listdir(os.path.join(src, *where.split("/"))))[1]
                shutil.copyfile(os.path.join(src, *where.split("/"), first), os.path.join(src, *where.split("/"), new))
                done.append(f"{where}/{new}")
            if json_pubs and rng.random() < 0.5:
                kinds = sorted(os.listdir(os.path.join(src, "data", "pub")))
                kind = rng.choice(kinds)
                files = sorted(os.listdir(os.path.join(src, "data", "pub", kind)))
                target = os.path.join(src, "data", "pub", kind, rng.choice(files))
                with open(target, encoding="utf-8") as handle:
                    value = json.load(handle)
                keys = sorted(value) if isinstance(value, dict) else []
                if keys:
                    key = rng.choice(keys)
                    value[key] = "@@VALUE@@"
                    raw = rng.choice(JSON_VALUES)
                    with open(target, "w", encoding="utf-8", newline="") as handle:
                        handle.write(json.dumps(value, indent=2).replace('"@@VALUE@@"', raw))
                    done.append(f"{kind}.{key}={raw}")
            if rng.random() < 0.4 or not done:
                targets = [t for t in REOSERV_TARGETS if os.path.isfile(os.path.join(src, *t.split("/")))]
                rel = rng.choice(targets)
                path = os.path.join(src, *rel.split("/"))
                with open(path, "rb") as handle:
                    data = handle.read()
                if rel in REOSERV_SERVER_PUBS and len(data) > 3 and rng.random() < 0.5:
                    # eolib reads a 254 or a 0 as a 0 digit and goes on, where the original ends the number there.
                    how, data = "pad", bytearray(data)
                    for _ in range(rng.randint(1, 4)):
                        data[rng.randrange(3, len(data))] = rng.choice((0, 254))
                    data = bytes(data)
                else:
                    how, data = mutate(rng, data)
                with open(path, "wb") as handle:
                    handle.write(data)
                done.append(f"{how} {rel}")
            variant = VARIANTS[run % len(VARIANTS)] + (["--quests", "skip"] if run % 4 == 1 else [])
            args = ["import", "--source", "reoserv", "--from", "@/src", "--base", "@/base", "--to", "@/out",
                    "--report", "json", "--accept-loss", *variant]
            cases.append({"name": f"{name} ({'; '.join(done)})", "folder": folder, "args": args})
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


CLI_IMPORT = ["import", "--source", "eoserv", "--from", "@/src", "--base", "@/base", "--to", "@/new", "--check",
              "--report", "json"]
CLI_VERIFY = ["verify", "--server", "@/out"]
CLI_CHOICES = {"--source": ("eoserv", "etheos", "reoserv", "seose", "EOSERV", ""),
               "--quests": ("translate", "skip", "all", ""), "--report": ("json", "xml", "")}
CLI_VALUES = ("-5", "-", "--check", "-x", "-a b", "", "-1.5", "--to=@/new")
CLI_SHORT = {"--source": "--sour", "--from": "--fr", "--base": "--ba", "--to": "--to", "--quests": "--que",
             "--report": "--report", "--check": "--che", "--dry-run": "--dry", "--server": "--serv", "--site": "--si",
             "--write-config": "--write-c", "--accept-loss": "--accept-loss"}
ACCEPT_BROKEN = (
    b'{"format": 2, "accept": []}', b'{"format": true, "accept": []}', b'{"format": 1.0, "accept": []}',
    b'{"format": "1", "accept": []}', b'{"accept": []}', b'{"format": 1}', b'{"format": 1, "accept": {}}',
    b'{"format": 1, "accept": [], "note": "x"}', b'{"format": 1, "format": 1, "accept": []}',
    b'{"format": 1, "accept": [{"code": "defaulted"}]}', b'{"format": 1, "accept": [{"code": "no_such_code"}]}',
    b'{"format": 1, "accept": [{"code": "value_clamped", "detail": "x"}]}',
    b'{"format": 1, "accept": [{"code": "value_clamped", "key": [1]}]}',
    b'{"format": 1, "accept": [{"code": "value_clamped", "key": true}]}',
    b'{"format": 1, "accept": [{"code": "value_clamped", "key": null}]}',
    b'{"format": 1, "accept": [{"code": "value_clamped", "key": 1.5}]}',
    b'{"format": 1, "accept": [{"code": "value_clamped", "key": NaN}]}',
    b'{"format": 1, "accept": [{"code": "value_clamped", "key": 123456789012345678901234567890}]}',
    b'{"format": 1, "accept": [{"code": "value_clamped", "code": "quest_not_carried"}]}',
    b'{"format": 1, "accept": [{"key": "x"}]}', b'{"format": 1, "accept": [7]}', b'{"format": 1, "accept": [{}]}',
    b'{"format": 1, "tool": "verity-dbtool import-eoserv", "accept": []}', b'{"format": 1, "tool": 1, "accept": []}',
    b'\xef\xbb\xbf{"format": 1, "accept": []}', b"not json", b"", b'{"format": 1, "accept": [{"code": "caf\xe9"}]}',
    b'[]', b'{"format": 1, "accept": []} x')


def cli_variation(rng, args):
    """One change to a run's arguments: an option left out, shortened, joined with '=', repeated, given a wrong
    value, or an argument the tool does not take."""
    args = list(args)
    options = [i for i, a in enumerate(args) if a.startswith("--")]
    how = rng.choice(("drop", "short", "join", "repeat", "choice", "value", "unknown", "both", "port", "flag=",
                      "command", "empty"))
    if how == "drop" and options:
        i = rng.choice(options)
        valued = i + 1 < len(args) and not args[i + 1].startswith("--")
        del args[i:i + (2 if valued else 1)]
    elif how == "short" and options:
        i = rng.choice(options)
        args[i] = CLI_SHORT.get(args[i], args[i])
    elif how == "join":
        valued = [i for i in options if i + 1 < len(args) and not args[i + 1].startswith("--")]
        if valued:
            i = rng.choice(valued)
            args[i:i + 2] = [args[i] + "=" + args[i + 1]]
    elif how == "repeat" and options:
        i = rng.choice(options)
        valued = i + 1 < len(args) and not args[i + 1].startswith("--")
        args += args[i:i + (2 if valued else 1)]
    elif how == "choice":
        name = rng.choice(sorted(CLI_CHOICES))  # for verify, an option it does not take
        args += [name, rng.choice(CLI_CHOICES[name])]
    elif how == "value":
        name = rng.choice([n for n in ("--source", "--quests", "--report", "--from", "--base", "--server", "--site")
                           if args[:1] == ["import"] or n in ("--server", "--site")])
        args += [name, rng.choice(CLI_VALUES)]
    elif how == "unknown":
        args.insert(rng.randrange(1, len(args) + 1), rng.choice(("--bogus", "extra", "-x", "--check x", "--")))
    elif how == "empty":
        args += [rng.choice(("--site", "--report-file", "--work-dir", "--accept-loss-file")), ""]
    elif how == "both":
        args += ["--check", "--dry-run"] if args[:1] == ["import"] else ["--to", "@/new"]
    elif how == "port":
        args += ["--write-port"]
    elif how == "flag=":
        args += [rng.choice(("--check=1", "--accept-loss=yes", "--write-config="))]
    elif how == "command":
        args[0] = rng.choice(("convert", "Import", "verify" if args[0] == "import" else "import"))
    return how, args


def cli_accept_file(rng, losses):
    """An acceptance file: one naming some of the losses a check finds (by code, or by one of a loss's own fields),
    or a broken one."""
    if rng.random() < 0.35:
        return "broken", rng.choice(ACCEPT_BROKEN)
    codes = sorted({i["code"] for i in losses})
    entries = []
    for code in rng.sample(codes, rng.randint(0, len(codes))):
        same = [i for i in losses if i["code"] == code]
        if rng.random() < 0.5:
            entries.append({"code": code})
            continue
        issue = rng.choice(same)
        fields = [k for k in ("file", "table", "key", "field") if k in issue]
        entry = {"code": code}
        for k in rng.sample(fields, rng.randint(0, len(fields))):
            entry[k] = issue[k] if rng.random() < 0.8 else issue[k] + "x"
        if rng.random() < 0.15:
            entry[rng.choice(("file", "table", "key", "field"))] = ""  # a field the issue may not have
        entries.append(entry)
    data = {"format": 1, "accept": entries}
    if rng.random() < 0.3:
        data = {"tool": "verity-worldtool import", **data}
    return f"{len(entries)} entries", json.dumps(data).encode("utf-8")


def cli_site(rng, root):
    """A change to the written world or to its site copy: a file gone, changed or extra, or a name's case."""
    out, site = os.path.join(root, "out"), os.path.join(root, "site")
    folder = rng.choice((out, site, site, os.path.join(out, "client-overlay")))
    files = sorted(os.path.join(d, f) for d, _, names in os.walk(folder) for f in names)
    how = rng.choice(("delete", "flip", "extra", "case", "magic"))
    if not files:
        return "none"
    path = rng.choice(files)
    rel = os.path.relpath(path, root).replace(os.sep, "/")
    if how == "delete":
        os.remove(path)
    elif how == "flip":
        with open(path, "rb") as handle:
            data = bytearray(handle.read())
        if data:
            data[rng.randrange(len(data))] ^= 0x5A
        with open(path, "wb") as handle:
            handle.write(bytes(data))
    elif how == "extra":
        name = rng.choice(("pub/dat099.eif", "maps/00099.emf", "maps/notes.txt", "pub/DAT002.EIF"))
        target = os.path.join(folder, *name.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.normcase(os.path.abspath(target)) == os.path.normcase(os.path.abspath(path)):
            return "none"
        shutil.copyfile(path, target)
        rel = os.path.relpath(target, root).replace(os.sep, "/")
    elif how == "case":
        os.rename(path, os.path.join(os.path.dirname(path), os.path.basename(path).upper()))
    elif how == "magic":
        with open(path, "r+b") as handle:
            handle.write(b"XYZ")
    return f"{how} {rel}"


def cli_cases(cases_dir, seed, count):
    """The command line: arguments changed one or two ways, acceptance files of every shape, and verify on a written
    world and its site with files missing, changed or extra."""
    rng = random.Random(seed)
    cases = []
    pristine = os.path.join(cases_dir, "pristine-cli")
    src, base = os.path.join(pristine, "src"), os.path.join(pristine, "base")
    world.make_eoserv(src, "eoserv")
    world.make_base(base)
    common = ["import", "--source", "eoserv", "--from", src, "--base", base, "--report", "json"]
    _, out, _ = run_python(common + ["--to", os.path.join(pristine, "new"), "--check"])
    losses = [i for i in json.loads(out.decode("utf-8"))["issues"] if i["severity"] == "loss"]
    code, _, err = run_python(common + ["--to", os.path.join(pristine, "out"), "--accept-loss"])
    if code != 0:
        raise SystemExit(f"cli: the fixture world does not import ({code}): {err.decode()[-400:]}")
    shutil.copytree(os.path.join(pristine, "out", "client-overlay"), os.path.join(pristine, "site"))
    for run in range(count):
        name = f"cli-{run:04d}"
        folder = os.path.join(cases_dir, name)
        shutil.copytree(pristine, os.path.join(folder, "root"))
        root = os.path.join(folder, "root")
        kind = ("args", "accept", "verify")[run % 3]
        done = []
        if kind == "args":
            args = list(rng.choice((CLI_IMPORT, CLI_VERIFY, CLI_VERIFY + ["--site", "@/site"])))
            for _ in range(rng.randint(1, 2)):
                how, args = cli_variation(rng, args)
                done.append(how)
        elif kind == "accept":
            how, data = cli_accept_file(rng, losses)
            with open(os.path.join(root, "accept.json"), "wb") as handle:
                handle.write(data)
            mode = rng.choice((["--check"], ["--dry-run"], [], ["--report-file", "@/reports/report.json"]))
            args = ["import", "--source", "eoserv", "--from", "@/src", "--base", "@/base", "--to", "@/new", *mode,
                    "--accept-loss-file", "@/accept.json"]
            if rng.random() < 0.7:
                args += ["--report", "json"]
            if rng.random() < 0.05:
                args.append("--accept-loss")
            done.append(how)
        else:
            args = CLI_VERIFY + (["--site", "@/site"] if rng.random() < 0.7 else [])
            for _ in range(rng.randint(0, 2)):
                done.append(cli_site(rng, root))
            if rng.random() < 0.1:
                args = ["verify", "--server", rng.choice(("@/nowhere", "@/out")), "--site", "@/nowhere"]
                done.append("nowhere")
        cases.append({"name": f"{name} ({kind}: {'; '.join(done) or 'as written'})", "folder": folder,
                      "args": args})
    shutil.rmtree(pristine)
    return cases


def replay_args(args, run_root):
    """The arguments for the run folder: paths re-rooted, also in "--name=@/...". """
    out = []
    i = 0
    while i < len(args):
        a = args[i]
        name, equals, value = a.partition("=")
        if equals and name in PATH_ARGS and value.startswith("@/"):
            a = name + "=" + os.path.join(run_root, *value[2:].split("/"))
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


# -- REOSERV's rules --

def eolib_decode(data):
    """eolib's decode_number: each of the first four bytes a digit, 0 and 254 both 0, in i32."""
    value = 0
    for i, scale in enumerate((1, 253, 253 ** 2, 253 ** 3)):
        digit = data[i] if i < len(data) and data[i] != 0 else 254
        value += (1 if digit == 254 else digit) * scale - scale
    value &= 0xFFFFFFFF
    return value - 2 ** 32 if value >= 2 ** 31 else value


class _EolibEo:
    """The eo module with eolib's decode: REOSERV's own files, read as REOSERV reads them."""

    decode = staticmethod(eolib_decode)

    def __getattr__(self, name):
        return getattr(eo, name)


ORIGINAL_SERVER_PUB = reoserv.ReoservImport.server_pub


def server_pub_eolib(self, what, name, read, read_epf):
    saved = reoserv.eo, serverpubs.eo
    reoserv.eo = serverpubs.eo = _EolibEo()
    try:
        return ORIGINAL_SERVER_PUB(self, what, name, read, read_epf)
    finally:
        reoserv.eo, serverpubs.eo = saved


def rust_i64(text):
    if not re.fullmatch(r"[+-]?[0-9]+", text, re.ASCII):
        return None
    value = int(text)
    return value if -2 ** 63 <= value < 2 ** 63 else None


def config_int(value):
    """config-rs's into_int (config 0.15 src/value.rs); None where it refuses."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isnan(value):
            return 0
        if math.isinf(value):
            return 2 ** 63 - 1 if value > 0 else -2 ** 63
        whole = int(decimal.Decimal(value).to_integral_value(rounding=decimal.ROUND_HALF_UP))
        return max(min(whole, 2 ** 63 - 1), -2 ** 63)
    if isinstance(value, str):
        if value.lower() in ("true", "on", "yes"):
            return 1
        if value.lower() in ("false", "off", "no"):
            return 0
        return rust_i64(value)
    return None


def config_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        if value.lower() in ("1", "true", "on", "yes"):
            return True
        if value.lower() in ("0", "false", "off", "no"):
            return False
    return None


def rust_float(value):
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    return format(decimal.Decimal(repr(value)).normalize(), "f")


def config_str(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return rust_float(value)
    if isinstance(value, (int, str)):
        return str(value)
    return None


def in_i32(value):
    return value is not None and -2 ** 31 <= value < 2 ** 31


def as_reoserv_takes(key, value):
    """A setting as REOSERV's config crate gives it to its typed field, in the form the Python import's own
    handling then reads the same way: a number it cannot take reads as no number ("x", or "0" where only its being
    there counts), text and flags as config-rs converts them."""
    if key == "server.port":
        text = config_str(value)
        port = rust_i64(text) if text is not None else None
        return port if port is not None and 0 <= port <= 65535 and not text.startswith("-") else "x"
    if key in ("server.max_players", "server.max_connections"):
        number = config_int(value)
        return number if in_i32(number) else "x"
    if key in ("new_character.spawn_map", "new_character.spawn_x", "new_character.spawn_y", "jail.map", "jail.x",
               "jail.y"):
        number = config_int(value)
        return number if in_i32(number) else 0 if number is None or number == 0 else "0"
    if key == "server.generate_pub":
        return config_bool(value) is True
    if key in ("new_character.home", "server.max_version", "sln.server_name"):
        text = config_str(value)
        return "" if text is None else text
    return value


ORIGINAL_CONVERT = reoserv.ReoservImport.convert
ORIGINAL_FLATTEN = reoserv.flatten
CONVERTING = []


def convert_reoserv_settings(self):
    CONVERTING.append(self)
    try:
        return ORIGINAL_CONVERT(self)
    finally:
        CONVERTING.pop()


def flatten_reoserv_settings(table, prefix=""):
    """Config.toml, then Config.local.toml over it key by key, as REOSERV reads its settings, each as REOSERV's
    config crate converts it."""
    out = ORIGINAL_FLATTEN(table, prefix)
    if prefix or not CONVERTING:
        return out
    self = CONVERTING[-1]
    local = os.path.join(self.source, "config", "Config.local.toml")
    if os.path.isfile(local):
        self.used.add(local)
        with open(local, "rb") as handle:
            out.update(ORIGINAL_FLATTEN(reoserv.tomllib.loads(handle.read().decode("utf-8"))))
    return {key: as_reoserv_takes(key, value) for key, value in out.items()}


ORIGINAL_CONVERT_MAPS = reoserv.ReoservImport.convert_maps
ORIGINAL_QUEST_FILES = reoserv.ReoservImport.quest_files


def convert_maps_globs(self):
    """convert_maps with glob's case (".emf" as written) and ASCII digits, as load_maps.rs takes a name."""
    folder = self._path("MapDir")
    hidden = [n for n in (os.listdir(folder) if os.path.isdir(folder) else [])
              if not n.endswith(".emf") or not (n.split(".")[0].isascii() and n.split(".")[0].isdigit())]
    real_listdir = os.listdir
    os.listdir = lambda path: [n for n in real_listdir(path) if n not in hidden] \
        if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(folder)) else real_listdir(path)
    try:
        return ORIGINAL_CONVERT_MAPS(self)
    finally:
        os.listdir = real_listdir


def quest_files_globs(self, folder):
    """quest_files with glob's case: ".eqf" as written."""
    loaded, ignored = ORIGINAL_QUEST_FILES(self, folder)
    loaded = [(i, n) for i, n in loaded if n.endswith(".eqf")]
    ignored = [(n, why) for n, why in ignored if n.endswith(".eqf")]
    return loaded, ignored


class _SerdeJson:
    """json with serde_json's numbers: one past a double's range is an error."""

    @staticmethod
    def loads(text, **kwargs):
        def real(digits):
            value = float(digits)
            if math.isinf(value):
                raise ValueError("number out of range")
            return value

        def whole(digits):
            try:
                float(int(digits))
            except OverflowError:
                raise ValueError("number out of range") from None
            return int(digits)

        return json.loads(text, parse_float=real, parse_int=whole, **kwargs)


class WholeOptionParser(verity_worldtool.Parser):
    """argparse without its shortened options."""

    def __init__(self, *args, **kwargs):
        kwargs["allow_abbrev"] = False
        super().__init__(*args, **kwargs)


ORIGINAL_ACCEPTANCE_INIT = report.Acceptance.__init__


def _no_repeats(pairs):
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError("a member named twice")
    return dict(pairs)


def _whole_only(text):
    raise ValueError(f"{text}: not a whole number")


def _int64(text):
    value = int(text)
    if not -2 ** 63 <= value < 2 ** 63:
        raise ValueError(f"{text}: past 64 bits")
    return value


def _no_constant(text):
    raise ValueError(f"{text}: not JSON")


def acceptance_as_dbtool(self, path, tool):
    """verity_toollib's ReadAcceptedLosses: ParseJson's strict reading, and format the number 1."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.loads(handle.read(), object_pairs_hook=_no_repeats, parse_float=_whole_only,
                              parse_int=_int64, parse_constant=_no_constant)
    except (OSError, ValueError) as error:
        raise report.AcceptanceError(f"{path}: {error}")
    if isinstance(data, dict) and isinstance(data.get("format"), bool):
        raise report.AcceptanceError(f"{path}: format is not a number")
    ORIGINAL_ACCEPTANCE_INIT(self, path, tool)


def acceptance_entry_blank(self, issue):
    """AcceptedLoss::covers: a field the issue does not have is ""."""
    for index, entry in enumerate(self.entries):
        if all(str(issue.get(k, "")) == str(v) for k, v in entry.items()):
            return index
    return None


RULES = {
    "speech-round": (eoserv, "round", round_speech_half_up),
    "fingerprint-order": (eoserv.WorldImport, "fingerprint", fingerprint_by_rel),
    "plain-sum": (eoserv, "sum", plain_sum),
    "ini-lines": (eoserv, "write_server_ini", write_server_ini_tstringlist),
    "reoserv-settings": [(reoserv.ReoservImport, "convert", convert_reoserv_settings),
                         (reoserv, "flatten", flatten_reoserv_settings)],
    "eolib-numbers": (reoserv.ReoservImport, "server_pub", server_pub_eolib),
    "reoserv-globs": [(reoserv.ReoservImport, "convert_maps", convert_maps_globs),
                      (reoserv.ReoservImport, "quest_files", quest_files_globs)],
    "json-range": (reoserv_json, "json", _SerdeJson()),
    "whole-options": (verity_worldtool, "Parser", WholeOptionParser),
    "accept-file": [(report.Acceptance, "__init__", acceptance_as_dbtool),
                    (report.Acceptance, "entry", acceptance_entry_blank)],
}


@contextlib.contextmanager
def rules(names):
    saved = []
    for name in names:
        patches = RULES[name] if isinstance(RULES[name], list) else [RULES[name]]
        for owner, attr, value in patches:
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
    if code == "defaulted" and detail.startswith("new_character.home is "):
        return "new_character.home is <free text>" + detail[detail.rfind(", which no inn is"):]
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
    """A verify line with a translated quest's problem set aside: "verify: quests/NAME: <free text>" (an import's)
    or "quests/NAME: <free text>" (verify's own)."""
    for start in ("verify: quests/", "quests/"):
        if line.startswith(start):
            return line[:line.find(": ", len(start))] + ": <free text>"
    return line


def free_human(line):
    """A summary line naming a loss an acceptance file leaves out, its detail's free text set aside as in the
    report (free_detail)."""
    if line.startswith("  quest_not_carried"):
        at = line.find(": ", len("  quest_not_carried"))
        detail = free_detail({"code": "quest_not_carried", "detail": line[at + 2:]})
        if at >= 0 and detail is not None:
            return line[:at + 2] + detail
    return line


def summary_lines(err, json_mode):
    """The summary (from "source   " to "exit N") and the verify problems, its "site" line set aside."""
    lines = err.decode("utf-8", "replace").replace("\r\n", "\n").split("\n")
    kept = [free_verify(line) for line in lines if line.startswith("verify: ")]
    if json_mode:
        start = next((i for i, line in enumerate(lines) if line.startswith("source   ")), None)
        if start is not None:
            kept += [free_human(line) for line in lines[start:] if not line.startswith("site     ")]
    exits = [line for line in lines if line.startswith("exit ")]
    return kept + exits[-1:]


def outcome(code, out, err, root, report_files, json_mode):
    files = tree(root)
    for name in report_files:
        if files.get(name):
            files[name] = free_report(files[name])
    stdout = free_report(out) if json_mode else "\n".join(
        free_verify(free_human(line)) for line in out.decode("utf-8", "replace").replace("\r\n", "\n").split("\n")
        if not line.startswith("site     ")).encode("utf-8")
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
    parser.add_argument("--reoserv", type=int, default=50, help="REOSERV cases of each kind (binary, JSON)")
    parser.add_argument("--cli", type=int, default=150, help="command-line cases (arguments, acceptance, verify)")
    parser.add_argument("--shard", default="0/1", metavar="I/N",
                        help="run only the cases whose number is I modulo N, so a part can be split in N runs")
    parser.add_argument("--parts", default="suite,mutations,quests,speech,reoserv,cli",
                        help="which cases to run, so that one run stays short: suite, mutations, quests, speech, "
                             "reoserv, cli")
    options = parser.parse_args(argv)
    parts = set(options.parts.split(","))
    known = {"suite", "mutations", "quests", "speech", "reoserv", "cli"}
    if not parts <= known:
        parser.error(f"unknown parts: {', '.join(sorted(parts - known))}")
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
             (speech_cases(cases_dir, options.seed + 2, options.speech) if "speech" in parts else []) +
             (reoserv_cases(cases_dir, options.seed + 3, options.reoserv) if "reoserv" in parts else []) +
             (cli_cases(cases_dir, options.seed + 4, options.cli) if "cli" in parts else []))
    shard, shards = (int(x) for x in options.shard.split("/"))
    cases = [case for n, case in enumerate(cases) if n % shards == shard]
    run_root = os.path.join(work, "run")
    stated = {name: 0 for name in RULES}
    stated["combined"] = 0
    failures = []
    codes = {}
    for number, case in enumerate(cases):
        if number % 50 == 0:
            print(f"case {number} of {len(cases)}", flush=True)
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
        alone = None  # the first rule that alone makes it identical
        for name in RULES:
            lay_out(case, run_root)
            one = outcome(*run_python(args, [name]), run_root, report_files, json_mode)
            if not differences(one, cpp):
                alone = name
                break
        stated[alone or "combined"] += 1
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
