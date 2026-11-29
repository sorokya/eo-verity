#!/usr/bin/env python3
"""verity-worldtool: moves an EOSERV, etheos or REOSERV world (pubs, maps, shops, skills, drops, homes, news,
quests) into a new 0.0.28 GameServer folder, and checks a server folder as the original reads it.

  python3 verity_worldtool.py import --source eoserv|etheos|reoserv --from SOURCE_DIR --base GAMESERVER_DIR
                                     --to NEW_DIR [--quests translate|skip] [--write-config [--write-port]]
                                     [--check | --dry-run]
                                     [--report json] [--report-file FILE] [--work-dir DIR]
                                     [--accept-loss | --accept-loss-file FILE]
  python3 verity_worldtool.py verify --server DIR [--site ASSETS_DIR]

import reads the source server's folder (its config.ini and the files it names) and never writes into it. --to must
not exist, or be empty: it becomes a copy of --base (the operator's own 0.0.28 GameServer folder) with the converted
world laid over it, plus import/world-map.json (for verity-dbtool import-eoserv), import/server.ini.proposed and
client-overlay/ (the client pubs and maps again, for the site: assets.py --overlay NEW_DIR/client-overlay).
--quests translate (the default) writes each source quest the original's engine can run into quests/ in its
language, in place of the base's quests, and copies the rest (and every approximate one) to quests-source/;
--quests skip keeps the base's quests/ and copies every source quest there.
--check reads and converts, and writes nothing. --dry-run also writes the whole result to a scratch folder (in
--work-dir, else beside --report-file, else beside --to; never the system's temporary folder), runs verify on it and
deletes it, losses or not, so verify's result is known before any loss is accepted. Losses (what the original has no
place for) stop a real run with exit 3, before anything is written, unless --accept-loss, or unless every one of them
is in the operator's --accept-loss-file (the same format for verity-dbtool: {"format": 1, "accept":
[{"code": "quest_not_carried"}, {"code": "value_clamped", "key": "MaxShopBuy"}]}, optionally with "tool":
"verity-worldtool import"; an entry, of code and any of file, table, key and field, covers each loss whose fields
equal all of its own).

verify checks a server folder: the client pubs' parts as a mixed server's start-up does, and each server pub as the
original's loader reads it, and each quest the import translated through the original's tokenizer. With --site it
also compares the site's assets folder (pub/ and maps/) with the server's
client pubs and maps, byte for byte: a part or map the site lacks or has different is one every new browser would
download from the game server.

Exit codes (docs/server/EOSERV_IMPORT.md 8.6): 0 done, 1 a runtime failure (or verify found a problem), 2 wrong
arguments, 3 losses without --accept-loss, 4 --to is not empty, 5 the source is not one this tool reads.
The design and every issue code: docs/server/EOSERV_IMPORT.md. Standard library only.
"""

import argparse
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I leaves the script's folder off the path

from worldimport import pubs, quests, serverpubs  # noqa: E402
from worldimport.eoserv import OVERLAY, SourceError, WorldImport, overlay_files  # noqa: E402
from worldimport.reoserv import ReoservImport  # noqa: E402
from worldimport.report import (EXIT_ARGUMENTS, EXIT_OK, EXIT_RUNTIME, EXIT_SOURCE, EXIT_TARGET,  # noqa: E402
                                Acceptance, AcceptanceError, Report, dumps, write_private)


def tool_version() -> str:
    """VERSION beside the tool (the tools package) or at the repository's top."""
    here = os.path.dirname(os.path.abspath(__file__))
    for folder in (here, os.path.join(here, "..", "..")):
        path = os.path.join(folder, "VERSION")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as handle:
                return handle.read().strip()
    return "unknown"


class ArgumentError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ArgumentError(message)


def build_parser() -> argparse.ArgumentParser:
    parser = Parser(prog="verity_worldtool.py", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True, parser_class=Parser)
    imp = commands.add_parser("import", help="convert a source world into a new GameServer folder")
    imp.add_argument("--source", required=True, choices=("eoserv", "etheos", "reoserv"))
    imp.add_argument("--from", dest="source_dir", required=True, metavar="SOURCE_DIR")
    imp.add_argument("--base", required=True, metavar="GAMESERVER_DIR")
    imp.add_argument("--to", required=True, metavar="NEW_DIR")
    imp.add_argument("--quests", choices=("translate", "skip"), default="translate",
                     help="translate (the default): each quest the original can run replaces the base's quests/, the "
                          "rest go to quests-source/; skip: quests/ stays as --base has it, and every source quest "
                          "goes to quests-source/")
    imp.add_argument("--write-config", action="store_true",
                     help="write the proposed keys into the new folder's config/server.ini, all but port")
    imp.add_argument("--write-port", action="store_true",
                     help="with --write-config, write the source's port too (the TCP port, should TCP be turned on)")
    mode = imp.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    imp.add_argument("--report", choices=("json",))
    imp.add_argument("--report-file")
    imp.add_argument("--accept-loss", action="store_true", help="go ahead with every loss the report lists")
    imp.add_argument("--accept-loss-file", metavar="FILE",
                     help="go ahead only with the losses FILE lists (written by the operator): any other stops the "
                          "run with exit 3")
    imp.add_argument("--work-dir", metavar="DIR",
                     help="where --dry-run writes its scratch copy (default: beside --report-file, else beside --to)")
    ver = commands.add_parser("verify", help="check a server folder as the original reads it")
    ver.add_argument("--server", required=True, metavar="DIR")
    ver.add_argument("--site", metavar="ASSETS_DIR", help="the site's assets folder, compared with the server's")
    return parser


def is_empty_or_missing(path: str) -> bool:
    return not os.path.exists(path) or (os.path.isdir(path) and not os.listdir(path))


def work_folder(args, to: str) -> str:
    """Where a dry run writes its scratch copy: --work-dir, else beside --report-file, else beside --to. Never the
    system's temporary folder, so the run writes only where its operator pointed it."""
    if args.work_dir:
        return os.path.abspath(args.work_dir)
    if args.report_file:
        return os.path.dirname(os.path.abspath(args.report_file))
    return os.path.dirname(to)


def inside(path: str, folder: str) -> bool:
    path, folder = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(folder))
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def run_import(args) -> int:
    mode = "check" if args.check else "dry-run" if args.dry_run else "import"
    report = Report("verity-worldtool import", tool_version(), mode)
    to = os.path.abspath(args.to)
    report.target = {"path": args.to}
    if not os.path.isdir(args.source_dir):
        print(f"verity-worldtool: --from {args.source_dir} is not a folder", file=sys.stderr)
        return EXIT_ARGUMENTS
    if not os.path.isfile(os.path.join(args.base, "config", "server.ini")) or not os.path.isdir(
            os.path.join(args.base, "pub")):
        print(f"verity-worldtool: --base {args.base} is not a 0.0.28 GameServer folder (config/server.ini, pub/)",
              file=sys.stderr)
        return EXIT_ARGUMENTS
    if args.write_port and not args.write_config:
        print("verity-worldtool: --write-port goes with --write-config", file=sys.stderr)
        return EXIT_ARGUMENTS
    if args.accept_loss and args.accept_loss_file:
        print("verity-worldtool: give --accept-loss or --accept-loss-file, not both", file=sys.stderr)
        return EXIT_ARGUMENTS
    accept = bool(args.accept_loss)
    if args.accept_loss_file:
        try:
            accept = Acceptance(args.accept_loss_file, report.tool)
        except AcceptanceError as error:
            print(f"verity-worldtool: --accept-loss-file {error}", file=sys.stderr)
            return EXIT_ARGUMENTS
    work = work_folder(args, to)
    if mode == "dry-run":
        if args.work_dir and not os.path.isdir(work):
            print(f"verity-worldtool: --work-dir {args.work_dir} is not a folder", file=sys.stderr)
            return EXIT_ARGUMENTS
        if inside(work, to):
            print("verity-worldtool: the dry run's scratch folder must not be inside --to (--work-dir)",
                  file=sys.stderr)
            return EXIT_ARGUMENTS
    if not is_empty_or_missing(to):
        print(f"verity-worldtool: --to {args.to} is not empty; the tool never writes into an existing folder",
              file=sys.stderr)
        return EXIT_TARGET
    kind = ReoservImport if args.source == "reoserv" else WorldImport
    world = kind(args.source, args.source_dir, args.base, report, args.quests, args.write_config)
    world.write_port = args.write_port
    try:
        world.convert()
    except SourceError as error:
        print(f"verity-worldtool: {error}", file=sys.stderr)
        return EXIT_SOURCE
    code = report.exit_code(accept)
    errors = report.summary()["error"]
    # A dry run writes and verifies the whole world whatever its losses: the operator sees verify's result before
    # accepting anything. A real run writes nothing while a loss is not accepted.
    if not errors and (mode == "dry-run" or (mode == "import" and code == EXIT_OK)):
        existed = os.path.isdir(to)
        scratch = None
        try:
            if mode == "dry-run":
                os.makedirs(work, exist_ok=True)
                scratch = tempfile.mkdtemp(prefix="verity-worldtool-dry-run-", dir=work)
                target = os.path.join(scratch, "out")
            else:
                target = to
            world.write(target)
            problems = verify_folder(target)
            for problem in problems:
                print(f"verify: {problem}", file=sys.stderr)
            if problems:
                code = EXIT_RUNTIME
            elif mode == "dry-run":
                report.notes.append(f"dry run  written to a scratch folder in {work} and checked: verify found "
                                    "0 problems; the folder is removed")
            else:
                world_map = os.path.join(args.to, "import", "world-map.json")
                report.notes.append(f"written  {args.to}; world map {world_map}")
                if not args.write_config:
                    report.notes.append("config   maxmaps and maxquests are written into config/server.ini; the "
                                        "other proposed keys are in import/server.ini.proposed (--write-config "
                                        "writes them)")
                report.notes.append(f"site     assets.py --overlay {os.path.join(args.to, OVERLAY)} puts the world's "
                                    "client pubs and maps on the site")
        except OSError as error:
            print(f"verity-worldtool: {error}", file=sys.stderr)
            code = EXIT_RUNTIME
        finally:
            if scratch:
                shutil.rmtree(scratch, ignore_errors=True)
            elif code != EXIT_OK:  # never leave a half-written or unverified world: --to goes back to how it was
                shutil.rmtree(to, ignore_errors=True)
                if existed:
                    os.makedirs(to, exist_ok=True)
    envelope = report.envelope(accept, code)
    args.summarized = True  # the summary's last line is exit N
    if args.report_file:
        try:
            write_private(args.report_file, dumps(envelope))
        except OSError as error:
            print(f"verity-worldtool: the report could not be written to {args.report_file}: {error}",
                  file=sys.stderr)
            code = EXIT_RUNTIME if code == EXIT_OK else code
            envelope["exit_code"] = code
    if args.report == "json":
        sys.stdout.write(dumps(envelope))
        print(report.human(accept, code), file=sys.stderr)
    else:
        print(report.human(accept, code))
    return code


def verify_folder(folder: str) -> list:
    """The problems the original would have with a server folder: the client pubs' parts (a mixed server's start-up
    check), and each server pub read as its loader reads it, which must give back the file's own bytes."""
    problems = pubs.check_parts(os.path.join(folder, "pub"))
    checks = ((serverpubs.SHOPS, serverpubs.read_shops, serverpubs.write_shops),
              (serverpubs.MASTERS, serverpubs.read_masters, serverpubs.write_masters),
              (serverpubs.INNS, serverpubs.read_inns, serverpubs.write_inns),
              (serverpubs.DROPS, serverpubs.read_drops, serverpubs.write_drops),
              (serverpubs.TALK, serverpubs.read_talk, serverpubs.write_talk))
    for name, read, write in checks:
        path = os.path.join(folder, "pub", name)
        if not os.path.isfile(path):
            problems.append(f"pub/{name}: missing")
            continue
        with open(path, "rb") as handle:
            data = handle.read()
        loaded = read(data)
        if loaded is None:
            problems.append(f"pub/{name}: does not start {name[-3:].upper()}; the original loads nothing from it")
            continue
        if len(data) > 3 and write(loaded) != data:
            problems.append(f"pub/{name}: the original reads it differently from how it is laid out (a record runs "
                            "past the end, or bytes follow the last record it reads)")
    maps = os.path.join(folder, "maps")
    for name in sorted(os.listdir(maps)) if os.path.isdir(maps) else []:
        if name.lower().endswith(".emf"):
            with open(os.path.join(maps, name), "rb") as handle:
                if handle.read(3) != b"EMF":
                    problems.append(f"maps/{name}: does not start EMF")
    folder_quests = os.path.join(folder, "quests")
    for name in sorted(os.listdir(folder_quests)) if os.path.isdir(folder_quests) else []:
        if name.lower().endswith(".txt"):
            with open(os.path.join(folder_quests, name), "rb") as handle:
                data = handle.read()
            if quests.is_translated(data):  # the import's own; the base's quests are the operator's
                problems += [f"quests/{name}: {problem}" for problem in quests.original_problems(data)]
    overlay = os.path.join(folder, OVERLAY)
    if os.path.isdir(overlay):
        problems += [f"{OVERLAY}: {problem}" for problem in compare_site(folder, overlay)]
    return problems


def _site_files(site: str) -> dict:
    """The site's client pub parts and maps, by the same names overlay_files gives (pub/..., maps/...), any case."""
    found = {}
    pub = os.path.join(site, "pub")
    for kind in pubs.KINDS.values():
        for path in pubs.part_files(kind, pub):
            found["pub/" + os.path.basename(path).lower()] = path
    maps = os.path.join(site, "maps")
    for name in sorted(os.listdir(maps)) if os.path.isdir(maps) else []:
        if name.lower().endswith(".emf"):
            found["maps/" + name.lower()] = os.path.join(maps, name)
    return found


def compare_site(server: str, site: str) -> list:
    """Where the site's pub/ and maps/ differ from the server's client pubs and maps (EOSERV_IMPORT.md 4.3): every
    server file must be on the site with the same bytes, and the site must have no part or map the server lacks."""
    problems = []
    wanted = {rel.lower(): path for rel, path in overlay_files(server).items()}
    have = _site_files(site)
    for rel in sorted(wanted):
        if rel not in have:
            problems.append(f"{rel}: the site does not have it; every new browser downloads it from the game server")
            continue
        with open(wanted[rel], "rb") as mine, open(have[rel], "rb") as theirs:
            if mine.read() != theirs.read():
                problems.append(f"{rel}: the site's copy differs from the server's; every new browser downloads it "
                                "from the game server")
    for rel in sorted(set(have) - set(wanted)):
        problems.append(f"{rel}: on the site but not on the server (the client reads it, the server has no such "
                        "file)")
    return problems


def run_verify(args) -> int:
    if not os.path.isdir(args.server):
        print(f"verity-worldtool: --server {args.server} is not a folder", file=sys.stderr)
        return EXIT_ARGUMENTS
    problems = verify_folder(args.server)
    if args.site:
        if not os.path.isdir(args.site):
            print(f"verity-worldtool: --site {args.site} is not a folder", file=sys.stderr)
            return EXIT_ARGUMENTS
        problems += [f"site: {problem}" for problem in compare_site(args.server, args.site)]
    for problem in problems:
        print(problem)
    print(f"verify: {len(problems)} problem(s) in {args.server}")
    return EXIT_RUNTIME if problems else EXIT_OK


def main(argv=None) -> int:
    """Every command's last line is `exit N`: verify's on standard output, below its problems; import's in its
    summary, or after the message of a run that stopped before converting."""
    try:
        args = build_parser().parse_args(argv)
    except ArgumentError as error:
        print(f"verity-worldtool: {error}", file=sys.stderr)
        print(f"exit {EXIT_ARGUMENTS}", file=sys.stderr)
        return EXIT_ARGUMENTS
    if args.command == "import":
        code = run_import(args)
        if not getattr(args, "summarized", False):
            print(f"exit {code}", file=sys.stderr)
        return code
    code = run_verify(args)
    print(f"exit {code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
