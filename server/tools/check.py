"""The one gate before every commit: format, source ledger, build and test on each compiler, sanitizers.

    python -I server/tools/check.py [--archive DIR] [--presets a,b,...] [--sanitizers] [--tidy] [--quick]
        [--root SERVER_FOLDER [--oracle DIR] [--replays run,...] [--no-fuzz]]

Steps, in order; the first failure stops the run with exit code 1:
  1. clang-format --dry-run -Werror over new code (compat/, server/ outside src/game, tests/, tools/; not golden/).
  2. source ledger (verity-source-ledger, built first): the ported units differ from the archive only by the hunks in
     docs/server/adaptations.ledger.
  3. for each preset: cmake configure, build, ctest. Default presets: windows-clang, windows-msvc, windows-mingw-gcc on
     Windows; linux-clang, linux-gcc on Linux; each in Debug and as its -release (RelWithDebInfo) preset.
     --sanitizers adds the clang asan and ubsan presets. --quick: the primary compiler only, Debug and release.
  4. --tidy: clang-tidy over new code with the primary preset's compile_commands.json.
  5. --root (a server folder: config/, maps/, pub/ ...): the passwords on a live server (server/tools/account_flow.py:
     the legacy recording on a database made by verity-dbtool init, and a legacy account upgraded to argon2id at its
     login), verity-dbtool's export and import round trip (server/tools/dbtool_flow.py), client text in the server's SQL (server/tools/sql_flow.py), a folder without logs/ (server/tools/folder_flow.py); the packet tests
     (server/tools/packet_tests.py) against the
     primary preset's server; trace-confirmed files read the oracle captures in --oracle (default: oracle-out next to
     the repository); then the seamless reconnect on a live server (server/tools/resume_flow.py), the steps and
     swings beside npcs (server/tools/walk_flow.py), the 0.3.29K client's in-game requests
     (server/tools/v03_flow.py), and the packet fuzzer's short run (server/tools/fuzz_packets.py --short: the families
     the 0.3 work touches, from 0.0.28 and 0.3.29K connections, a few minutes), which fails on a crash, a hang or
     a sanitizer report; with --sanitizers it fuzzes the asan build, whose reports it collects. --no-fuzz leaves it
     out. The longer run is fuzz_packets.py itself (every family, every payload, --rounds, --seed), or
     server/docker/fuzz.sh under AddressSanitizer with the same options.
  6. --replays runA2_v3,...: the clang hooks preset (VERITY_TEST_HOOKS) is built and each named oracle run
     (<oracle>/runs/<run>/full_trace.jsonl) is replayed in lockstep (server/tools/oracle_replay.py); needs --root.

Every child runs at the lowest CPU priority (Idle on Windows, nice 19 elsewhere) with no console window (the test
servers the live stages start run at BelowNormal: smoke_listeners.Server); its stdout and
stderr come through check.py's own output, and a failing step ends with its last 40 lines. On Windows the
MSVC environment (vcvars64) is loaded automatically when it is not already present; VCPKG_ROOT must be set.
The archive (--archive, else VERITY_ARCHIVE, else VERITY_GAME_DATA's GameServer, VERITY_GAME_DATA being a folder laid
out as the 0.0.28 archive) is the 0.0.28 GameServer folder containing src/. Without one the ledger step is skipped,
by name ("== check: ledger SKIPPED: ...", and the last line is "check: OK (skipped: ledger)"); one that is named but
has no src/ stops the run, and so does --replays without one.
"""

from __future__ import annotations

import argparse
import collections
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
IS_WINDOWS = os.name == "nt"
# Presets whose failure is reported, not fatal, until their known problem is fixed (docs/server/BUILD.md).
KNOWN_PENDING: dict[str, str] = {}
NEW_CODE_DIRS = ("compat", "server", "tests", "tools")
EXCLUDED_PARTS = ({"server", "src", "game"}, {"tests", "server", "golden"}, {"server", "src", "third_party"})
SOURCE_SUFFIXES = {".c", ".cc", ".cpp", ".h", ".hpp"}
GAME_DATA = os.environ.get("VERITY_GAME_DATA")
DEFAULT_ARCHIVE = os.environ.get("VERITY_ARCHIVE") or (str(Path(GAME_DATA) / "GameServer") if GAME_DATA else "")


def low_priority_kwargs() -> dict:
    if IS_WINDOWS:
        idle = getattr(subprocess, "IDLE_PRIORITY_CLASS", 0x40)
        no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        return {"creationflags": idle | no_window}
    return {"preexec_fn": lambda: os.nice(19)}  # noqa: PLW1509 - nice before exec is the point


FAILURE_TAIL_LINES = 40


def shown(cmd: list[str]) -> str:
    """The command as printed: long argument lists (clang-format's file list) are cut."""
    text = " ".join(cmd)
    return text if len(text) <= 400 else f"{text[:300]} ... ({len(cmd)} arguments)"


def run(cmd: list[str], env: dict[str, str], cwd: Path = REPO) -> None:
    """Runs one step with its stdout and stderr piped through this process, so they reach check.py's own output (and
    any log it is redirected to) even with no console window. A failure ends with the step's last lines."""
    print("$ " + shown(cmd), flush=True)
    tail: collections.deque[str] = collections.deque(maxlen=FAILURE_TAIL_LINES)
    with subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1,
                          **low_priority_kwargs()) as child:
        assert child.stdout is not None
        for line in child.stdout:
            print(line, end="", flush=True)
            tail.append(line.rstrip("\n"))
        code = child.wait()
    if code != 0:
        print(f"check: the last {len(tail)} line(s) of the failing step:", flush=True)
        for line in tail:
            print("  | " + line, flush=True)
        raise SystemExit(f"check: FAILED ({code}): {shown(cmd)}")


def msvc_environment(env: dict[str, str]) -> dict[str, str]:
    if not IS_WINDOWS or "VCINSTALLDIR" in env:
        return env
    vswhere = Path(env.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Microsoft Visual Studio/Installer/vswhere.exe"
    if not vswhere.exists():
        raise SystemExit("check: Visual Studio not found (vswhere.exe missing)")
    install = subprocess.run(
        [str(vswhere), "-latest", "-products", "*", "-property", "installationPath"],
        capture_output=True, text=True, check=True, **low_priority_kwargs(),
    ).stdout.strip()
    vcvars = Path(install) / "VC/Auxiliary/Build/vcvars64.bat"
    dump = subprocess.run(
        f'cmd /d /c ""{vcvars}" >nul && set"', capture_output=True, text=True, check=True, **low_priority_kwargs()
    ).stdout
    merged = dict(env)
    for line in dump.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            merged[key] = value
    return merged


def new_code_files() -> list[Path]:
    files = []
    for top in NEW_CODE_DIRS:
        for path in sorted((REPO / top).rglob("*")):
            if path.suffix not in SOURCE_SUFFIXES or not path.is_file():
                continue
            rel = set(path.relative_to(REPO).parts)
            if any(excluded <= rel for excluded in EXCLUDED_PARTS):
                continue
            files.append(path)
    return files


LEDGER_NEEDS = "needs the 0.0.28 GameServer source (--archive, VERITY_ARCHIVE or VERITY_GAME_DATA)"


def ledger_archive(value: str) -> Path | None:
    """The archive's GameServer folder for the ledger step: None when none was named (the step is skipped, and says
    so); an archive that was named (by --archive, VERITY_ARCHIVE or VERITY_GAME_DATA) but has no src/ stops the run."""
    if not value:
        return None
    archive = Path(value)
    if not (archive / "src").is_dir():
        raise SystemExit(f"check: archive GameServer folder not found: {value} (pass --archive, or set "
                         "VERITY_ARCHIVE or VERITY_GAME_DATA)")
    return archive


def tool(name: str, env: dict[str, str]) -> str:
    found = shutil.which(name, path=env.get("PATH"))
    if found is None:
        raise SystemExit(f"check: {name} not found on PATH")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--archive", default=DEFAULT_ARCHIVE)
    parser.add_argument("--presets", default="")
    parser.add_argument("--sanitizers", action="store_true")
    parser.add_argument("--tidy", action="store_true")
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--root", help="a server folder: runs the packet tests (and --replays)")
    parser.add_argument("--oracle", default=str(REPO.parent / "oracle-out"))
    parser.add_argument("--replays", default="", help="oracle runs to replay in lockstep, e.g. runA2_v3,runC_v3")
    parser.add_argument("--no-fuzz", action="store_true", help="leave out the packet fuzzer's short run")
    args = parser.parse_args()
    if args.replays and not args.root:
        raise SystemExit("check: --replays needs --root")
    if args.replays and not args.archive:
        raise SystemExit(f"check: --replays reads the archive's cache: {LEDGER_NEEDS}")

    env = msvc_environment(dict(os.environ))
    if "VCPKG_ROOT" not in env:
        raise SystemExit("check: set VCPKG_ROOT to a vcpkg checkout")
    primary = "windows-clang" if IS_WINDOWS else "linux-clang"
    if args.presets:
        presets = args.presets.split(",")
    else:
        if args.quick:
            compilers = [primary]
        elif IS_WINDOWS:
            compilers = ["windows-clang", "windows-msvc", "windows-mingw-gcc"]
        else:
            compilers = ["linux-clang", "linux-gcc"]
        presets = [name for compiler in compilers for name in (compiler, f"{compiler}-release")]
    if args.sanitizers:
        presets += [f"{primary}-asan", f"{primary}-ubsan"]

    files = [str(p) for p in new_code_files()]
    print(f"== format: {len(files)} files", flush=True)
    run([tool("clang-format", env), "--dry-run", "-Werror", *files], env)

    skipped = []
    print("== source ledger", flush=True)
    archive = ledger_archive(args.archive)
    if archive is None:
        print(f"== check: ledger SKIPPED: {LEDGER_NEEDS}", flush=True)
        skipped.append("ledger")
    else:
        # verity-source-ledger (tools/ledger), built first in the primary preset
        run(["cmake", "--preset", primary], env)
        run(["cmake", "--build", "--preset", primary, "--target", "verity-source-ledger"], env)
        ledger = REPO / "build" / primary / "tools" / "ledger" / ("verity-source-ledger" + (".exe" if IS_WINDOWS else ""))
        run([str(ledger), str(archive)], env)

    pending = []
    for preset in presets:
        print(f"== {preset}", flush=True)
        try:
            run(["cmake", "--preset", preset], env)
            run(["cmake", "--build", "--preset", preset, "-j", "4"], env)
            run(["ctest", "--preset", preset, "-j", "4"], env)
        except SystemExit as failure:
            if preset not in KNOWN_PENDING:
                raise
            print(f"check: {preset} is known-pending ({KNOWN_PENDING[preset]}): {failure}", flush=True)
            pending.append(preset)

    if args.tidy:
        print("== clang-tidy", flush=True)
        build = REPO / "build" / primary
        sources = [f for f in files if f.endswith((".cpp", ".cc", ".c"))]
        run([tool("clang-tidy", env), "-p", str(build), "--warnings-as-errors=*", "--quiet", *sources], env)

    exe = ".exe" if IS_WINDOWS else ""
    if args.root:
        print("== packet tests", flush=True)
        build = REPO / "build" / primary / "server"
        if primary not in presets:
            run(["cmake", "--preset", primary], env)
            run(["cmake", "--build", "--preset", primary, "-j", "4"], env)
        print("== password flow", flush=True)
        for mode in (["--mode", "legacy", "--golden", str(REPO / "tests/server/golden/account_flow_legacy.json")],
                     ["--mode", "upgrade"]):
            run([sys.executable, "-I", str(REPO / "server/tools/account_flow.py"), "--exe",
                 str(build / f"verity-server{exe}"), "--dbtool", str(build / f"verity-dbtool{exe}"), "--root",
                 args.root, *mode], env)
        print("== dbtool round trip", flush=True)
        run([sys.executable, "-I", str(REPO / "server/tools/dbtool_flow.py"), "--exe", str(build / f"verity-server{exe}"),
             "--dbtool", str(build / f"verity-dbtool{exe}"), "--root", args.root], env)
        print("== sql flow", flush=True)
        run([sys.executable, "-I", str(REPO / "server/tools/sql_flow.py"), "--exe", str(build / f"verity-server{exe}"),
             "--dbtool", str(build / f"verity-dbtool{exe}"), "--root", args.root], env)
        print("== folder flow", flush=True)
        run([sys.executable, "-I", str(REPO / "server/tools/folder_flow.py"), "--exe",
             str(build / f"verity-server{exe}"), "--dbtool", str(build / f"verity-dbtool{exe}"), "--root", args.root],
            env)
        run([sys.executable, "-I", str(REPO / "server/tools/packet_tests.py"), "--exe",
             str(build / f"verity-server{exe}"), "--dbtool", str(build / f"verity-dbtool{exe}"), "--root", args.root,
             "--oracle", args.oracle], env)
        print("== resume flow", flush=True)
        run([sys.executable, "-I", str(REPO / "server/tools/resume_flow.py"), "--exe", str(build / f"verity-server{exe}"),
             "--dbtool", str(build / f"verity-dbtool{exe}"), "--root", args.root], env)
        print("== walk flow", flush=True)
        run([sys.executable, "-I", str(REPO / "server/tools/walk_flow.py"), "--exe", str(build / f"verity-server{exe}"),
             "--dbtool", str(build / f"verity-dbtool{exe}"), "--root", args.root], env)
        print("== v03 flow", flush=True)
        run([sys.executable, "-I", str(REPO / "server/tools/v03_flow.py"), "--exe", str(build / f"verity-server{exe}"),
             "--dbtool", str(build / f"verity-dbtool{exe}"), "--root", args.root], env)
        if not args.no_fuzz:
            print("== fuzz", flush=True)
            fuzzed = REPO / "build" / (f"{primary}-asan" if args.sanitizers else primary) / "server"
            out = REPO / "out" / "check-fuzz"
            shutil.rmtree(out, ignore_errors=True)
            out.mkdir(parents=True)
            # quoted: a Windows path's drive colon would end the option, and ASan then refuses to start every child
            # ("expected '=' in ASAN_OPTIONS"), the dbtool included
            fuzz_env = {**env, "ASAN_OPTIONS": f"log_path=\"{out / 'asan'}\":detect_leaks=0"}
            run([sys.executable, "-I", str(REPO / "server/tools/fuzz_packets.py"), "--exe",
                 str(fuzzed / f"verity-server{exe}"), "--dbtool", str(fuzzed / f"verity-dbtool{exe}"), "--root",
                 args.root, "--out", str(out), "--short"], fuzz_env)

    if args.replays:
        hooks = f"{primary}-hooks"
        print(f"== {hooks}", flush=True)
        run(["cmake", "--preset", hooks], env)
        run(["cmake", "--build", "--preset", hooks, "-j", "4"], env)
        build = REPO / "build" / hooks / "server"
        for name in args.replays.split(","):
            print(f"== lockstep replay {name}", flush=True)
            run([sys.executable, "-I", str(REPO / "server/tools/oracle_replay.py"), "--exe",
                 str(build / f"verity-server{exe}"), "--dbtool", str(build / f"verity-dbtool{exe}"), "--root",
                 args.root, "--trace", str(Path(args.oracle) / "runs" / name / "full_trace.jsonl"), "--cache",
                 str(archive / "src" / "cache")], env)

    notes = ([f"known-pending: {', '.join(pending)}"] if pending else []) + \
        ([f"skipped: {', '.join(skipped)}"] if skipped else [])
    print("check: OK" + (f" ({'; '.join(notes)})" if notes else ""), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
