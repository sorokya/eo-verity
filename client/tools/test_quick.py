"""The client's quick suite: every deterministic client test, with no game data, browser or network.

Usage: python -I client/tools/test_quick.py [--web] [--no-native]

Steps, in order (the first failure stops the run with exit code 1):
  tools    the Python tests: tests/client/tools, tests/tools, tests/release
  page     the page scripts' unit tests under node (tests/e2e/unit/*.test.mjs: fake clock and page, no browser)
  native   one native Debug build of both game trees' test programs (build.py --client both --tests-only: the
           platform built once, no SDL3, no game executables), and their unit tests (Windows: i686-pc-windows-msvc)
  web      the same unit tests built with Emscripten and run under node: with --web, and always where there is no
           native build. They are the native tests compiled for wasm, so nothing runs only there; the client gate
           (check.py's web stage) and the release run them every time

Builds reuse build/client-*-debug-both-tests, so a second run builds only what changed. A step that needs a tool
doctor.py lists (LLVM, Visual Studio, emsdk, node) fails when it is missing; nothing is skipped for want of a tool,
only for want of a platform (native off Windows) or by the options above, each named in a "SKIPPED: <what>: <why>"
line. Every child gets a private temporary folder (TMP, TEMP, TMPDIR) that is removed at the end; what a test left in
it is listed, so a leak shows.
"""

from __future__ import annotations

import argparse
import glob
import os
import re
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check  # noqa: E402  (the gate's runner and build steps)

REPO = check.REPO


def private_temp() -> str:
    # Inside the checkout's gitignored out/, so a run writes nothing outside the repository.
    out = os.path.join(REPO, "out")
    os.makedirs(out, exist_ok=True)
    folder = tempfile.mkdtemp(prefix="verity-test-quick-", dir=out)
    for name in ("TMP", "TEMP", "TMPDIR"):
        os.environ[name] = folder
    tempfile.tempdir = None  # tempfile re-reads the variables
    return folder


def remove_temp(folder: str, out=sys.stdout) -> list[str]:
    left = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    if left:
        print(f"test_quick: the tests left {len(left)} entries in their temporary folder (removed): "
              f"{', '.join(left[:10])}{' ...' if len(left) > 10 else ''}", file=out, flush=True)
    shutil.rmtree(folder, ignore_errors=True)
    return left


def step_tools(_args) -> int:
    for folder in (("tests", "client", "tools"), ("tests", "tools"), ("tests", "release")):
        # -v: each skipped test prints its reason, which the summary carries.
        code = check.run([sys.executable, "-I", "-m", "unittest", "discover", "-v", "-s", os.path.join(*folder)])
        if code:
            return code
    return 0


# unittest -v: "test_x (module.Class.test_x) ... skipped 'why'", the name on the line before when it has a docstring.
UNITTEST_SKIP = re.compile(r"\.\.\. skipped '(.*)'$")
UNITTEST_NAME = re.compile(r"\(([\w.]+)\)")
DOCTEST_COUNT = re.compile(r"\[doctest\] test cases:.*\|\s*(\d+) skipped")


def skips_in(lines: list[str]) -> list[str]:
    """The tests a step's output says it skipped: unittest's reasons, and doctest's counts per program."""
    found, program, previous = [], "", ""
    for line in lines:
        line = line.rstrip("\n")
        if line.startswith("+ "):
            program = os.path.splitext(os.path.basename(line[2:].split()[-1]))[0]
        match = UNITTEST_SKIP.search(line)
        if match:
            name = UNITTEST_NAME.search(line) or UNITTEST_NAME.search(previous)
            found.append(f"SKIPPED: {name.group(1) if name else 'a Python test'}: {match.group(1)}")
        match = DOCTEST_COUNT.search(line)
        if match and int(match.group(1)):
            found.append(f"SKIPPED: {match.group(1)} case(s) in {program}: each needs an input from outside the "
                         "repository, such as VERITY_ASSETS (a folder with your own 0.0.28 data)")
        previous = line
    return found


def step_page(_args) -> int:
    files = sorted(glob.glob(os.path.join(REPO, "tests", "e2e", "unit", "*.test.mjs")))
    return check.run(["node", "--test", *files])


# The test programs of the two-tree build (tests/client/CMakeLists.txt), and the GDI oracle on Windows.
TEST_TARGETS = ("client_tests", "client_game_tests", "client_game_tests_0329k")


def build_and_test(platform: str) -> int:
    targets = TEST_TARGETS + (("client_gdi_oracle",) if platform == "native" and os.name == "nt" else ())
    cmd = [sys.executable, "-I", os.path.join("client", "tools", "build.py"), platform, "--client", "both",
           "--tests-only"]
    for target in targets:
        cmd += ["--target", target]
    code = check.run(cmd)
    if code:
        return code
    build_dir = os.path.join(REPO, "build", f"client-{platform}-debug-both-tests")
    work = tempfile.mkdtemp(prefix="verity-client-tests-")
    try:
        # client "0.0.28" also runs the GDI oracle after the programs (native, Windows).
        return check.run_tests(platform, False, "0.0.28", TEST_TARGETS, build_dir, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def native_available() -> bool:
    return os.name == "nt"


def step_native(args) -> int:
    if args.no_native:
        return skipped("native", "left out by --no-native")
    if not native_available():
        return skipped("native", "needs Windows (the native build targets i686-pc-windows-msvc); the web step runs "
                       "the same tests")
    return build_and_test("native")


def step_web(args) -> int:
    if not args.web and native_available() and not args.no_native:
        return skipped("web", "the native tests again, built for wasm (none runs only there): run with --web")
    return build_and_test("web")


SKIPS: list[str] = []


def skipped(what: str, why: str) -> int:
    line = f"SKIPPED: {what}: {why}"
    print(line, flush=True)
    SKIPS.append(line)
    return 0


STEPS = (("tools", step_tools), ("page", step_page), ("native", step_native), ("web", step_web))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--web", action="store_true", help="also build the tests with Emscripten and run them")
    parser.add_argument("--no-native", action="store_true", help="leave out the native build and its tests")
    args = parser.parse_args(argv)
    temp = private_temp()
    started = time.monotonic()
    failed = None
    try:
        for name, step in STEPS:
            began = time.monotonic()
            print(f"== test_quick: {name}", flush=True)
            first = len(check.ALL_OUTPUT)
            code = step(args)
            for line in skips_in(check.ALL_OUTPUT[first:]):
                print(line, flush=True)
                SKIPS.append(line)
            if code:
                failed = name
                break
            print(f"== test_quick: {name} done in {time.monotonic() - began:.0f} s", flush=True)
    finally:
        remove_temp(temp)
    total = time.monotonic() - started
    if failed:
        print(f"== test_quick FAILED at {failed} after {total:.0f} s", flush=True)
        return 1
    print(f"== test_quick passed in {total:.0f} s" + (f" ({len(SKIPS)} skipped)" if SKIPS else ""), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
