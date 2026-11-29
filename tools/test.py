"""The developer suite: every deterministic test of the server and the client, with one summary.

Usage: python -I tools/test.py [--only client|server] [--fresh] [-- options for the halves]

It needs no game data, browser or network: what needs those is a release gate (AGENTS.md, "Done means"). The halves:
  server  server/tools/test_quick.py
  client  client/tools/test_quick.py
Each runs as its own process at the lowest CPU priority, its output passed through. Each prints a line
"SKIPPED: <what>: <why>" for anything it left out, and the summary lists those lines, each half's time and
its result. The exit code is 1 when a half fails (or is missing from the checkout), else 0. Run tools/doctor.py first
on a new machine.

Before anything is configured, the tools the chosen halves need are checked as tools/doctor.py checks them (clang-cl
on PATH for the server presets, among others): a missing one stops the run with the doctor's fix, so no configure
step leaves a half-made build folder. A build folder whose CMakeCache.txt names a compiler that does not resolve
(a bare name, from a configure that stopped, or a path that is gone) also stops the run, never reused as it is:
--fresh removes those folders' CMakeCache.txt and CMakeFiles/ so the next configure starts clean (cmake --fresh).
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO, "tools"))
import doctor  # noqa: E402

HALVES = {"server": os.path.join("server", "tools", "test_quick.py"),
          "client": os.path.join("client", "tools", "test_quick.py")}
IDLE_PRIORITY_CLASS = 0x00000040
CREATE_NO_WINDOW = 0x08000000
# What each half needs (tools/doctor.py's parts) and the build folders it configures: the server's preset
# (server/tools/test_quick.py) and the client's test builds (client/tools/test_quick.py).
HALF_PARTS = {"server": ("server",), "client": ("client-native",) if doctor.WINDOWS else ("client-web",)}
HALF_BUILDS = {"server": ("windows-clang" if doctor.WINDOWS else "linux-clang",),
               "client": ("client-native-debug-both-tests", "client-web-debug-both-tests")}
BUILD_ROOT = os.path.join(REPO, "build")
PROBE = doctor.Probe  # the tests replace it with a made-up machine


def preflight(chosen: list[str], fresh: bool, probe: doctor.Probe) -> bool:
    """The chosen halves' tools present and their build folders' caches usable; else says why and returns False."""
    parts = [part for half in chosen for part in HALF_PARTS[half]]
    missing = doctor.missing_for(probe, parts)
    for result in missing:
        print(f"test: MISS {result.name}: {result.found}\n      how: {result.hint}", flush=True)
    if missing:
        print(f"test: stopped before configuring anything: {len(missing)} required tool(s) missing or the wrong "
              f"version (python -I tools/doctor.py lists them all)", flush=True)
        return False
    folders = [os.path.join(BUILD_ROOT, name) for half in chosen for name in HALF_BUILDS[half]]
    stale = doctor.stale_caches(probe, folders)
    if stale and not fresh:
        for folder, entry, why in stale:
            print(f"test: {os.path.join(folder, 'CMakeCache.txt')} names {entry}: {why}", flush=True)
        print("test: stopped: that cache cannot configure again as it is. Rerun with --fresh (python -I tools/test.py "
              "--fresh) to remove its CMakeCache.txt and CMakeFiles/ and configure from the start", flush=True)
        return False
    for folder in sorted({folder for folder, _entry, _why in stale}):
        print(f"test: --fresh: removing {folder}'s CMakeCache.txt and CMakeFiles/", flush=True)
        try:
            os.remove(os.path.join(folder, "CMakeCache.txt"))
        except FileNotFoundError:
            pass
        shutil.rmtree(os.path.join(folder, "CMakeFiles"), ignore_errors=True)
    return True


def run_half(script: str, extra: list[str]) -> tuple[int, list[str]]:
    """Runs one half, passing its output through; returns its exit code and its SKIPPED lines."""
    flags = IDLE_PRIORITY_CLASS | CREATE_NO_WINDOW if os.name == "nt" else 0
    preexec = None if os.name == "nt" else (lambda: os.nice(19))
    child = subprocess.Popen([sys.executable, "-I", script, *extra], cwd=REPO, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, errors="replace", creationflags=flags,
                             preexec_fn=preexec)
    skips = []
    for line in child.stdout:
        sys.stdout.write(line)
        if line.startswith("SKIPPED: "):
            skips.append(line.rstrip("\n"))
    return child.wait(), skips


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", choices=sorted(HALVES), help="run one half")
    parser.add_argument("--fresh", action="store_true",
                        help="remove a build folder's cache whose compiler no longer resolves, and configure anew")
    parser.add_argument("extra", nargs="*", help="after --: options passed to the half chosen with --only")
    args = parser.parse_args(argv)
    if args.extra and not args.only:
        parser.error("options for a half need --only")
    chosen = [args.only] if args.only else list(HALVES)
    if not preflight(chosen, args.fresh, PROBE()):
        print("=== test: FAILED (nothing was run)", flush=True)
        return 1
    started = time.monotonic()
    results = []
    for half in chosen:
        script = HALVES[half]
        print(f"=== test: {half} ({script})", flush=True)
        began = time.monotonic()
        if not os.path.exists(os.path.join(REPO, script)):
            results.append((half, 1, 0.0, [f"{script} is not in this checkout"]))
            continue
        code, skips = run_half(script, args.extra)
        results.append((half, code, time.monotonic() - began, skips))
    print(f"=== test summary ({time.monotonic() - started:.0f} s)", flush=True)
    failed = False
    for half, code, seconds, notes in results:
        failed |= code != 0
        print(f"  {half}: {'ok' if code == 0 else 'FAILED'} in {seconds:.0f} s", flush=True)
        for note in notes:
            print(f"    {note}", flush=True)
    print("=== test: " + ("FAILED" if failed else "passed"), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
