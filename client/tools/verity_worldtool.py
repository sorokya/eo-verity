#!/usr/bin/env python3
"""verity-worldtool: moves an EOSERV or etheos world (pubs, maps, shops, skills, drops, homes, news) into a new
0.0.28 GameServer folder, and checks a server folder as the original reads it.

  python3 verity_worldtool.py import --source eoserv|etheos --from SOURCE_DIR --base GAMESERVER_DIR --to NEW_DIR
                                     [--quests skip] [--write-config] [--check | --dry-run]
                                     [--report json] [--report-file FILE] [--accept-loss]
  python3 verity_worldtool.py verify --server DIR

import reads the source server's folder (its config.ini and the files it names) and never writes into it. --to must
not exist, or be empty: it becomes a copy of --base (the operator's own 0.0.28 GameServer folder) with the converted
world laid over it, plus import/world-map.json (for verity-dbtool import-eoserv) and import/server.ini.proposed.
--check reads and converts, and writes nothing. --dry-run also writes the result to a temporary folder, runs verify
on it, and deletes it. Losses (what the original has no place for) stop the run with exit 3 unless --accept-loss.

verify checks a server folder: the client pubs' parts as a mixed server's start-up does, and each server pub as the
original's loader reads it.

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

from worldimport import pubs, serverpubs  # noqa: E402
from worldimport.eoserv import SourceError, WorldImport  # noqa: E402
from worldimport.report import (EXIT_ARGUMENTS, EXIT_OK, EXIT_RUNTIME, EXIT_SOURCE, EXIT_TARGET,  # noqa: E402
                                Report, dumps, write_private)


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
    imp.add_argument("--source", required=True, choices=("eoserv", "etheos"))
    imp.add_argument("--from", dest="source_dir", required=True, metavar="SOURCE_DIR")
    imp.add_argument("--base", required=True, metavar="GAMESERVER_DIR")
    imp.add_argument("--to", required=True, metavar="NEW_DIR")
    imp.add_argument("--quests", choices=("skip",), default="skip",
                     help="skip: quests/ stays as --base has it; every source quest goes to quests-source/")
    imp.add_argument("--write-config", action="store_true",
                     help="write the proposed keys into the new folder's config/server.ini")
    mode = imp.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    imp.add_argument("--report", choices=("json",))
    imp.add_argument("--report-file")
    imp.add_argument("--accept-loss", action="store_true")
    ver = commands.add_parser("verify", help="check a server folder as the original reads it")
    ver.add_argument("--server", required=True, metavar="DIR")
    return parser


def is_empty_or_missing(path: str) -> bool:
    return not os.path.exists(path) or (os.path.isdir(path) and not os.listdir(path))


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
    if not is_empty_or_missing(to):
        print(f"verity-worldtool: --to {args.to} is not empty; the tool never writes into an existing folder",
              file=sys.stderr)
        return EXIT_TARGET
    world = WorldImport(args.source, args.source_dir, args.base, report, args.quests, args.write_config)
    try:
        world.convert()
    except SourceError as error:
        print(f"verity-worldtool: {error}", file=sys.stderr)
        return EXIT_SOURCE
    code = report.exit_code(args.accept_loss)
    if code == EXIT_OK and mode != "check":
        target = tempfile.mkdtemp(prefix="verity-worldtool-") if mode == "dry-run" else to
        existed = os.path.isdir(to)
        try:
            if mode == "dry-run":
                target = os.path.join(target, "out")
            world.write(target)
            problems = verify_folder(target)
            for problem in problems:
                print(f"verify: {problem}", file=sys.stderr)
            if problems:
                code = EXIT_RUNTIME
            elif mode == "import":
                world_map = os.path.join(args.to, "import", "world-map.json")
                report.notes.append(f"written  {args.to}; world map {world_map}")
                if not args.write_config:
                    report.notes.append("config   the proposed server.ini keys are in import/server.ini.proposed "
                                        "(--write-config writes them)")
        except OSError as error:
            print(f"verity-worldtool: {error}", file=sys.stderr)
            code = EXIT_RUNTIME
        finally:
            if mode == "dry-run":
                shutil.rmtree(os.path.dirname(target), ignore_errors=True)
            elif code != EXIT_OK:  # never leave a half-written or unverified world: --to goes back to how it was
                shutil.rmtree(to, ignore_errors=True)
                if existed:
                    os.makedirs(to, exist_ok=True)
    envelope = report.envelope(args.accept_loss, code)
    if args.report_file:
        write_private(args.report_file, dumps(envelope))
    if args.report == "json":
        sys.stdout.write(dumps(envelope))
        print(report.human(args.accept_loss, code), file=sys.stderr)
    else:
        print(report.human(args.accept_loss, code))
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
    return problems


def run_verify(args) -> int:
    if not os.path.isdir(args.server):
        print(f"verity-worldtool: --server {args.server} is not a folder", file=sys.stderr)
        return EXIT_ARGUMENTS
    problems = verify_folder(args.server)
    for problem in problems:
        print(problem)
    print(f"verify: {len(problems)} problem(s) in {args.server}")
    return EXIT_RUNTIME if problems else EXIT_OK


def main(argv=None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except ArgumentError as error:
        print(f"verity-worldtool: {error}", file=sys.stderr)
        return EXIT_ARGUMENTS
    if args.command == "import":
        return run_import(args)
    return run_verify(args)


if __name__ == "__main__":
    sys.exit(main())
