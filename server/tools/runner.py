"""The child-process helpers the remaining Python tools share (test_quick.py, test_programs.py), moved here from
check.py when the gate became verity-check (tools/check). It goes when the last of those tools is ported to C++.

Every child runs at the lowest CPU priority (Idle on Windows, nice 19 elsewhere) with no console window; run() passes
its stdout and stderr through and ends a failure with its last lines. On Windows the MSVC environment (vcvars64) is
loaded when it is not already present.
"""

from __future__ import annotations

import collections
import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
IS_WINDOWS = os.name == "nt"
FAILURE_TAIL_LINES = 40


def low_priority_kwargs() -> dict:
    if IS_WINDOWS:
        idle = getattr(subprocess, "IDLE_PRIORITY_CLASS", 0x40)
        no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        return {"creationflags": idle | no_window}
    return {"preexec_fn": lambda: os.nice(19)}  # noqa: PLW1509 - nice before exec is the point


def shown(cmd: list[str]) -> str:
    """The command as printed: long argument lists are cut."""
    text = " ".join(cmd)
    return text if len(text) <= 400 else f"{text[:300]} ... ({len(cmd)} arguments)"


def run(cmd: list[str], env: dict[str, str], cwd: Path = REPO) -> None:
    """Runs one step with its stdout and stderr piped through this process. A failure ends with the step's last
    lines."""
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
        print(f"the last {len(tail)} line(s) of the failing step:", flush=True)
        for line in tail:
            print("  | " + line, flush=True)
        raise SystemExit(f"FAILED ({code}): {shown(cmd)}")


def msvc_environment(env: dict[str, str]) -> dict[str, str]:
    if not IS_WINDOWS or "VCINSTALLDIR" in env:
        return env
    vswhere = Path(env.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Microsoft Visual Studio/Installer/vswhere.exe"
    if not vswhere.exists():
        raise SystemExit("Visual Studio not found (vswhere.exe missing)")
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
