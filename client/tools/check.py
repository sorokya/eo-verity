"""The client's one gate: run before every commit. Exits non-zero on the first failing stage.

Stages, in order:
  format     clang-format --dry-run -Werror over new code (platform/, client/ outside client/game/, tests/client/)
  tools      the Python tool tests (tests/client/tools, tests/tools) and the release packages' (tests/release)
  inventory  client/tools/inventory.py finds no unclassified name in either archived client's source
  ledger     client/tools/source_diff.py: client/game/ and client/game-0.3.29k/ differ from their archived clients
             only in recorded hunks
  native     clang-cl build + unit tests + the GDI oracle (Windows), for each game tree (0.0.28, 0.3.29K)
  sanitize   clang-cl build with ASan+UBSan + unit tests
  web        Emscripten build + the same unit tests under node
  web_sanitize  the Emscripten build with ASan+UBSan + the unit tests under node
  probe      the toolchain probe in headless Chrome (JSPI, wasm EH, SDL3, WebSocket)
  present    the Emscripten Release test build + tests/e2e/present.mjs --quick in headless Chrome: the scale, picture
             and input exact, the corner bar clear of the game and the layout regions, at 1920 x 1080, 800 x 600 and
             on the phone layouts; then tests/e2e/unsupported.mjs: a browser without JSPI is told it can't run the game
  compat     tests/e2e/compat-1.0.0.mjs on the Release test build: the 1.0.0 release's packages (--release-1.0.0, else
             VERITY_RELEASE_1_0_0: the folder holding eo-verity-1.0.0-*.zip and SHA256SUMS) set up a site and server
             with no edits, which this page and server run (docs/VERSIONS_PLAN.md 4.4, item 1); the server is
             VERITY_SERVER_BIN, else build/windows-clang/server
  tidy       clang-tidy over new code (added with the platform layer)

Usage: python -I client/tools/check.py [--archive <GameClient/src>] [--archive-03 <GameClient/src>]
                                       [--release-1.0.0 <folder>] [--only stage,stage] [--skip stage,stage]
The archive's GameClient/src (for inventory and ledger) is --archive, else VERITY_ARCHIVE, else VERITY_GAME_DATA's
GameClient/src (VERITY_GAME_DATA: a folder laid out as the 0.0.28 archive). The 0.3.29K client's is --archive-03,
else VERITY_ARCHIVE_03, else the archive's own 0.3.x/GameClient/src beside 0.0.x/0.0.28 (endless-online-archive's
layout). These and the 1.0.0 packages come from outside the repository: without one, the stage (or its half) that
needs it is skipped, said so in its output and in the last line, and the run goes on (exit 0 if the rest pass). A
path that is given but does not exist fails the run.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
GAME_DATA = os.environ.get("VERITY_GAME_DATA")
ARCHIVE = os.environ.get("VERITY_ARCHIVE") or (os.path.join(GAME_DATA, "GameClient", "src") if GAME_DATA else None)
LLVM = os.environ.get("VERITY_LLVM", "C:/Tools/llvm-23.1.5")
EMSDK = os.environ.get("VERITY_EMSDK", "C:/Tools/emsdk")
IDLE_PRIORITY_CLASS = 0x00000040
CREATE_NO_WINDOW = 0x08000000
FORMAT_ROOTS = ["platform", "client", os.path.join("tests", "client")]
FORMAT_EXCLUDE = [os.path.join("client", "game"), os.path.join("client", "game-0.3.29k")]
CXX_SUFFIXES = (".cpp", ".h", ".hpp")
STAGES = ["format", "tools", "inventory", "ledger", "native", "sanitize", "web", "web_sanitize", "probe", "present",
          "compat"]


# Every run()'s output, line by line, for a caller that reads it (test_quick.py's skip lines).
ALL_OUTPUT: list[str] = []


def run(cmd: list[str], cwd: str = REPO, env: dict | None = None) -> int:
    """Runs cmd at the lowest priority, passing its output through as it comes (a long build shows its progress)."""
    print("+", " ".join(cmd), flush=True)
    flags = IDLE_PRIORITY_CLASS | CREATE_NO_WINDOW if os.name == "nt" else 0
    preexec = None if os.name == "nt" else (lambda: os.nice(19))
    child = subprocess.Popen(cmd, cwd=cwd, env=env, creationflags=flags, preexec_fn=preexec, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, errors="replace")
    ALL_OUTPUT.append(f"+ {' '.join(cmd)}\n")
    for line in child.stdout:
        ALL_OUTPUT.append(line)
        sys.stdout.write(line)
        sys.stdout.flush()
    return child.wait()


def new_code_files() -> list[str]:
    files = []
    for root in FORMAT_ROOTS:
        for folder, _dirs, names in os.walk(os.path.join(REPO, root)):
            rel = os.path.relpath(folder, REPO)
            if any(rel == e or rel.startswith(e + os.sep) for e in FORMAT_EXCLUDE):
                continue
            files += [os.path.join(folder, n) for n in names if n.endswith(CXX_SUFFIXES)]
    return sorted(files)


def stage_format(_args) -> int:
    clang_format = os.path.join(LLVM, "bin", "clang-format")
    return run([clang_format, "--dry-run", "-Werror", *new_code_files()])


def stage_tools(_args) -> int:
    code = run([sys.executable, "-I", "-m", "unittest", "discover", "-s", os.path.join("tests", "client", "tools")])
    if code:
        return code
    # The repository's own Python tests: its docs, the suite, the migration harness and the world tool.
    code = run([sys.executable, "-I", "-m", "unittest", "discover", "-s", os.path.join("tests", "tools")])
    if code:
        return code
    # The tools package's asset step as verity-release lays it out (the packages' own checks are tools/release/tests).
    return run([sys.executable, "-I", "-m", "unittest", "discover", "-s", os.path.join("tests", "release")])


# What a stage needs from outside the repository and could not have: the stage (or that half of it) is skipped, said so
# in its output and in the last line, and the run goes on. A path that was given (an option or a variable) but does
# not exist fails instead, so a typo never turns into a skip.
SKIPPED: list[str] = []
NEEDS_ARCHIVE = "the archived 0.0.28 client's source (--archive, VERITY_ARCHIVE or VERITY_GAME_DATA)"
NEEDS_ARCHIVE_03 = "the archived 0.3.29K client's source (--archive-03 or VERITY_ARCHIVE_03)"
NEEDS_RELEASE = "the 1.0.0 release's packages (--release-1.0.0 or VERITY_RELEASE_1_0_0)"


def skip(what: str, needs: str) -> int:
    print(f"== check: {what} SKIPPED: needs {needs}", flush=True)
    SKIPPED.append(what)
    return 0


def archive_of(args) -> str | None:
    if not args.archive:
        return None
    if not os.path.isdir(args.archive):
        raise SystemExit(f"check: the archive's GameClient/src not found: {args.archive} (from --archive, "
                         "VERITY_ARCHIVE or VERITY_GAME_DATA)")
    return args.archive


def archive_03_of(args) -> str | None:
    if args.archive_03:
        if not os.path.isdir(args.archive_03):
            raise SystemExit(f"check: the 0.3.29K client's GameClient/src not found: {args.archive_03} (from "
                             "--archive-03 or VERITY_ARCHIVE_03)")
        return os.path.normpath(args.archive_03)
    if args.archive:
        # endless-online-archive's layout: 0.0.x/0.0.28/GameClient/src beside 0.3.x/GameClient/src
        archive = os.path.join(args.archive, "..", "..", "..", "..", "0.3.x", "GameClient", "src")
        if os.path.isdir(archive):
            return os.path.normpath(archive)
    return None


def stage_inventory(args) -> int:
    inventory = os.path.join("client", "tools", "inventory.py")
    archive = archive_of(args)
    if archive is None:
        skip("inventory (0.0.28)", NEEDS_ARCHIVE)
    else:
        code = run([sys.executable, "-I", inventory, archive, "--unclassified"])
        if code:
            return code
    archive_03 = archive_03_of(args)
    if archive_03 is None:
        return skip("inventory (0.3.29K)", NEEDS_ARCHIVE_03)
    return run([sys.executable, "-I", inventory, archive_03, "--unclassified"])


def stage_ledger(args) -> int:
    source_diff = os.path.join("client", "tools", "source_diff.py")
    archive = archive_of(args)
    if archive is None:
        skip("ledger (0.0.28)", NEEDS_ARCHIVE)
    else:
        code = run([sys.executable, "-I", source_diff, "--archive", archive])
        if code:
            return code
    archive_03 = archive_03_of(args)
    if archive_03 is None:
        return skip("ledger (0.3.29K)", NEEDS_ARCHIVE_03)
    return run([sys.executable, "-I", source_diff, "--tree", "game-0.3.29k", "--archive", archive_03])


# The unit test programs of each game tree's build (tests/client/CMakeLists.txt): the platform's, then the game units'
# own. The 0.3.29K tree is its own build (build.py --client 0.3.29k), with its own game-unit tests.
TEST_PROGRAMS = {"0.0.28": ("client_tests", "client_game_tests"), "0.3.29k": ("client_game_tests_0329k",)}


def build_and_test(platform: str, sanitize: bool) -> int:
    for client, programs in TEST_PROGRAMS.items():
        code = build_and_test_client(platform, sanitize, client, programs)
        if code:
            return code
    return 0


def build_and_test_client(platform: str, sanitize: bool, client: str, programs: tuple) -> int:
    cmd = [sys.executable, "-I", os.path.join("client", "tools", "build.py"), platform, "--client", client]
    if sanitize:
        cmd.append("--sanitize")
    code = run(cmd)
    if code:
        return code
    suffix = ("-san" if sanitize else "") + ("" if client == "0.0.28" else f"-{client}")
    build_dir = os.path.join(REPO, "build", f"client-{platform}-debug{suffix}")
    # The game-unit tests write the folders the game writes (pub/, data/) where they run: a folder of their own, so
    # nothing lands in the repository, and what they leave is named.
    work = tempfile.mkdtemp(prefix="verity-client-tests-")
    try:
        return run_tests(platform, sanitize, client, programs, build_dir, work)
    finally:
        left = sorted(os.listdir(work))
        if left:
            print(f"check: the game-unit tests wrote {', '.join(left)} in their working folder, as the game does "
                  "(removed)", flush=True)
        shutil.rmtree(work, ignore_errors=True)


def run_tests(platform: str, sanitize: bool, client: str, programs: tuple, build_dir: str, work: str) -> int:
    if platform == "native":
        env = dict(os.environ)
        # build.py lists the folders the tree's programs need on PATH (the ASan runtime DLL).
        with open(os.path.join(build_dir, "runtime_path.txt"), encoding="utf-8") as handle:
            extra = [line for line in handle.read().splitlines() if line]
        env["PATH"] = os.pathsep.join([*extra, env["PATH"]])
        for name in programs:
            code = run([os.path.join(build_dir, "tests", name + (".exe" if os.name == "nt" else ""))], cwd=work,
                       env=env)
            if code:
                return code
        if sanitize or os.name != "nt" or client != "0.0.28":
            return 0
        # The GDI rules against this machine's GDI (SEMANTICS.md #17, #23).
        return run([os.path.join(build_dir, "tests", "client_gdi_oracle.exe")], cwd=work, env=env)
    node = "node"
    # Node 24 (V8 13.6) ships JSPI behind a flag; browsers from Chrome 137 have it on.
    for name in programs:
        code = run([node, "--experimental-wasm-jspi", os.path.join(build_dir, "tests", name + ".js")], cwd=work)
        if code:
            return code
    return 0


def stage_native(_args) -> int:
    return build_and_test("native", False)


def stage_sanitize(_args) -> int:
    return build_and_test("native", True)


def stage_web(_args) -> int:
    return build_and_test("web", False)


def stage_web_sanitize(_args) -> int:
    return build_and_test("web", True)


def stage_probe(_args) -> int:
    return run(["node", "probe.mjs", os.path.join(REPO, "build", "client-web-debug")],
               cwd=os.path.join(REPO, "tests", "e2e"))


def stage_present(_args) -> int:
    # The Release test build, the page as shipped: the Debug build's runtime assertions refuse the iPhone's Safari
    # user agent before the game starts.
    code = run([sys.executable, "-I", os.path.join("client", "tools", "build.py"), "web", "--config", "Release"])
    if code:
        return code
    code = run(["node", "present.mjs", os.path.join(REPO, "build", "client-web-release"), "--quick", "--out",
                os.path.join(REPO, "out", "check-present")], cwd=os.path.join(REPO, "tests", "e2e"))
    if code:
        return code
    code = run(["node", "unsupported.mjs", os.path.join(REPO, "build", "client-web-release")],
               cwd=os.path.join(REPO, "tests", "e2e"))
    if code:
        return code
    # A browser from before the EO Verity rename: its storage moves to the new names (ADAPTATIONS.md).
    return run(["node", "storage-rename.mjs", os.path.join(REPO, "build", "client-web-release")],
               cwd=os.path.join(REPO, "tests", "e2e"))


def stage_compat(args) -> int:
    if not args.release_1_0_0:
        return skip("compat", NEEDS_RELEASE)
    if not os.path.isdir(args.release_1_0_0):
        print(f"compat: the 1.0.0 release's packages not found: {args.release_1_0_0}", flush=True)
        return 2
    code = run([sys.executable, "-I", os.path.join("client", "tools", "build.py"), "web", "--config", "Release"])
    if code:
        return code
    return run(["node", "compat-1.0.0.mjs", os.path.join(REPO, "build", "client-web-release"), "--release",
                args.release_1_0_0, "--out", os.path.join(REPO, "out", "check-compat")],
               cwd=os.path.join(REPO, "tests", "e2e"))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--archive", default=ARCHIVE)
    parser.add_argument("--archive-03", default=os.environ.get("VERITY_ARCHIVE_03"))
    parser.add_argument("--release-1.0.0", dest="release_1_0_0", default=os.environ.get("VERITY_RELEASE_1_0_0"))
    parser.add_argument("--only", default="")
    parser.add_argument("--skip", default="")
    args = parser.parse_args(argv)
    only = [s for s in args.only.split(",") if s]
    skip = [s for s in args.skip.split(",") if s]
    selected = [s for s in STAGES if (not only or s in only) and s not in skip]
    for stage in selected:
        print(f"== check: {stage}", flush=True)
        code = globals()[f"stage_{stage}"](args)
        if code:
            print(f"== check FAILED at {stage} (exit {code})", flush=True)
            return 1
    if SKIPPED:
        print(f"== check passed, except what was SKIPPED for want of an input from outside the repository: "
              f"{', '.join(SKIPPED)}", flush=True)
        return 0
    print(f"== check passed: {', '.join(selected)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
