"""The developer suite: every deterministic test of the server and the client, with one summary.

Usage: python -I tools/test.py [--only client|server] [-- options for the halves]

It needs no game data, browser or network: what needs those is a release gate (AGENTS.md, "Done means"). The halves:
  server  server/tools/test_quick.py
  client  client/tools/test_quick.py
Each runs as its own process at the lowest CPU priority, its output passed through. Each prints a line
"SKIPPED: <what>: <why>" for anything it left out, and the summary lists those lines, each half's time and
its result. The exit code is 1 when a half fails (or is missing from the checkout), else 0. Run tools/doctor.py first
on a new machine.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
HALVES = {"server": os.path.join("server", "tools", "test_quick.py"),
          "client": os.path.join("client", "tools", "test_quick.py")}
IDLE_PRIORITY_CLASS = 0x00000040
CREATE_NO_WINDOW = 0x08000000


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
    parser.add_argument("extra", nargs="*", help="after --: options passed to the half chosen with --only")
    args = parser.parse_args(argv)
    if args.extra and not args.only:
        parser.error("options for a half need --only")
    chosen = [args.only] if args.only else list(HALVES)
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
