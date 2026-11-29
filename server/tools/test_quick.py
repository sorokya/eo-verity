"""The server's quick developer suite: one build, then every deterministic test, in a few minutes.

    python -I server/tools/test_quick.py [--preset NAME] [--jobs N] [--list]

What it runs (docs/server/BUILD.md "The developer suite"):
  1. cmake configure and build of one preset (windows-clang on Windows, linux-clang elsewhere).
  2. ctest on that build, without the tests that open a socket or start a process (QUICK_EXCLUDED below; they stay in
     verity-check's gate): the compat runtime against the C++Builder 5 measurements, the server's new code, the original
     units' rules, and world_tests, the whole server in the test process driven through its packets on authored data.
  3. the Python tools' own unit tests (test_*.py next to this file), with VERITY_DBTOOL and VERITY_SERVER naming the
     build's programs for test_programs.py (verity-dbtool and verity-server on temporary folders, no port).
Nothing here needs the game data, the archive, a network or a port, and no process but the build's own programs is
started. A test that needs an input it
does not have says so: each such test is printed as "SKIPPED: <what>: needs <input>". The last line is
"test_quick: OK (<seconds> s)" with exit code 0, or "test_quick: FAILED: <step>" with exit code 1.

The long gates (verity-check: every compiler, the sanitizers, the live flows, the fuzzer, the replays) stay as the
release gates; this suite is what a fresh clone runs before every commit.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner  # noqa: E402  (the shared child-process helpers)

REPO = runner.REPO
TOOLS = Path(__file__).resolve().parent
# Test suites left out because they open a socket or start a process: the listeners, the socket stand-ins and the
# console's child process. verity-check's gate runs them on every preset.
QUICK_EXCLUDED = ("Listeners", "Proxies", "SocketFixture", "ConsoleDeathTest")
# gtest's skip line: "[  SKIPPED ] Suite.Name" followed (in the test's output) by the reason it gave.
SKIP_REASON = re.compile(r"^.*: Skipped\s*$")


def excluded_regex() -> str:
    return "^(" + "|".join(QUICK_EXCLUDED) + r")\."


def needs(reason: str) -> str:
    """The skip's reason as what it needs: "X is not set" needs X; a reason about the build (a platform, a compiler,
    a build type) needs another build, which verity-check's presets are."""
    reason = reason.strip() or "no reason given"
    if reason.startswith("needs "):
        return reason
    if reason.endswith(" is not set"):
        return "needs " + reason[: -len(" is not set")]
    return f"needs another build ({reason})"


def skipped_lines(ctest_output: str) -> list[str]:
    """One "SKIPPED: <test>: needs <input>" line per gtest test that skipped, with the reason its GTEST_SKIP gave.
    ctest -V prefixes each test's lines with its number ("12: "), and with -j they interleave, so each number is
    followed on its own."""
    state: dict[str, dict] = {}
    lines = []
    for raw in ctest_output.splitlines():
        prefixed = re.match(r"^(\d+): (.*)$", raw)
        if not prefixed:
            continue
        key, line = prefixed.groups()
        s = state.setdefault(key, {"test": None, "skip": False, "reason": []})
        start = re.match(r"^\[ RUN      \] (\S+)", line)
        done = re.match(r"^\[  SKIPPED \] (\S+)", line)
        if start:
            s.update(test=start.group(1), skip=False, reason=[])
        elif SKIP_REASON.match(line) and s["test"]:
            s["skip"] = True
        elif done and s["test"] == done.group(1):
            lines.append(f"SKIPPED: {s['test']}: {needs(' '.join(s['reason']))}")
            s.update(test=None, skip=False, reason=[])
        elif s["skip"] and line.strip():
            s["reason"].append(line.strip())
    return lines


def grouped(lines: list[str]) -> list[str]:
    """Skips that need the same input as one line: "SKIPPED: 15 tests (first: X): needs Y"."""
    by_need: dict[str, list[str]] = {}
    for line in lines:
        what, _, need = line[len("SKIPPED: "):].rpartition(": needs ")
        by_need.setdefault(need, []).append(what)
    return [f"SKIPPED: {tests[0]}: needs {need}" if len(tests) == 1 else
            f"SKIPPED: {len(tests)} tests (first: {tests[0]}): needs {need}" for need, tests in by_need.items()]


def run_captured(cmd: list[str], env: dict[str, str]) -> str:
    """runner.run's behaviour (lowest priority, no window, the failing step's tail), keeping the output for the skip
    lines."""
    print("$ " + runner.shown(cmd), flush=True)
    done = subprocess.run(cmd, cwd=REPO, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", **runner.low_priority_kwargs())
    output = done.stdout + done.stderr
    if done.returncode != 0:
        tail = output.splitlines()[-runner.FAILURE_TAIL_LINES:]
        print(f"test_quick: the last {len(tail)} line(s) of the failing step:", flush=True)
        for line in tail:
            print("  | " + line, flush=True)
        raise SystemExit(f"test_quick: FAILED: {runner.shown(cmd)}")
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--preset", default="windows-clang" if runner.IS_WINDOWS else "linux-clang")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--list", action="store_true", help="print what would run and stop")
    args = parser.parse_args()
    started = time.monotonic()

    python_tests = sorted(p for p in TOOLS.glob("test_*.py") if p.name != Path(__file__).name)
    if args.list:
        print(f"build: cmake --preset {args.preset}; cmake --build --preset {args.preset}")
        print(f"ctest --preset {args.preset} -E '{excluded_regex()}'")
        for p in python_tests:
            print(f"python -I {p.relative_to(REPO).as_posix()}")
        return 0

    env = runner.msvc_environment(dict(os.environ))
    if "VCPKG_ROOT" not in env:
        print("SKIPPED: the C++ build and its tests: needs VCPKG_ROOT (a vcpkg checkout)", flush=True)
        print("test_quick: FAILED: no build", flush=True)
        return 1
    try:
        print(f"== build {args.preset}", flush=True)
        runner.run(["cmake", "--preset", args.preset], env)
        runner.run(["cmake", "--build", "--preset", args.preset, "-j", str(args.jobs)], env)
        print("== ctest", flush=True)
        output = run_captured(["ctest", "--preset", args.preset, "-j", str(args.jobs), "-E", excluded_regex(), "-V"],
                              {**env, "ASAN_OPTIONS": "detect_leaks=0"})
        summary = [line for line in output.splitlines() if "tests passed" in line or "Total Test time" in line]
        for line in summary:
            print(line, flush=True)
        for line in grouped(skipped_lines(output)):
            print(line, flush=True)
        print("== python tools", flush=True)
        programs = REPO / "build" / args.preset / "server"
        exe = ".exe" if runner.IS_WINDOWS else ""
        tools_env = {**env, "VERITY_DBTOOL": str(programs / f"verity-dbtool{exe}"),
                     "VERITY_SERVER": str(programs / f"verity-server{exe}")}
        for test in python_tests:
            runner.run([sys.executable, "-I", str(test)], tools_env)
    except SystemExit as failure:
        print(str(failure), flush=True)
        return 1
    print(f"test_quick: OK ({time.monotonic() - started:.0f} s)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
