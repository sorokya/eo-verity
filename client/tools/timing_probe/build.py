"""Builds TimingProbe.exe with C++Builder 5's command-line compiler and linker, using the flags, start-up objects and
libraries of the original client's project (GameClient/src/Endless.mak): -O2 -vi -tWM, NO_STRICT, static VCL 5
(vcl50.lib), cp32mt.lib, import32.lib, linked with c0w32.obj memmgr.lib sysinit.obj and -Tpe -aa -c -Gn (the
makefile's -v, debug information, is left out; -j is its library path, given here with -L).

Usage: python -I client/tools/timing_probe/build.py [--bcb C:/Borland/CBuilder5UP1] [--out out/timing_probe]
Every process runs at Idle priority with no console window. Nothing is installed or registered.
"""

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
IDLE = 0x00000040  # IDLE_PRIORITY_CLASS
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW


def run(command, cwd):
    print("+ " + (command if isinstance(command, str) else " ".join(command)), flush=True)
    result = subprocess.run(command, cwd=cwd, creationflags=IDLE | NO_WINDOW, capture_output=True, text=True,
                            errors="replace")
    sys.stdout.write(result.stdout)
    sys.stdout.write(result.stderr)
    if result.returncode != 0:
        raise SystemExit(f"command failed with exit code {result.returncode}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bcb", default="C:/Borland/CBuilder5UP1")
    parser.add_argument("--out", default=os.path.join(REPO, "out", "timing_probe"))
    args = parser.parse_args()
    bcb = os.path.normpath(args.bcb)
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    include = ";".join([os.path.join(bcb, "include"), os.path.join(bcb, "include", "vcl")])
    libpath = ";".join([os.path.join(bcb, "lib", "obj"), os.path.join(bcb, "lib"), os.path.join(bcb, "lib", "release")])
    source = os.path.join(HERE, "TimingProbe.cpp")
    run([os.path.join(bcb, "bin", "bcc32.exe"), "-O2", "-vi", "-tWM", "-c", "-DNO_STRICT", "-w-8057", f"-I{include}",
         f"-n{out}", source], cwd=out)
    # ilink32 reads one line: objects, exe, map, libraries, def, resources (comma separated, as make passes it).
    ilink = os.path.join(bcb, "bin", "ilink32.exe")
    run(f'"{ilink}" -Tpe -aa -c -Gn -L{libpath} c0w32.obj memmgr.lib sysinit.obj TimingProbe.obj, '
        f'TimingProbe.exe, TimingProbe.map, vcl50.lib cp32mt.lib import32.lib, , ', cwd=out)
    print(os.path.join(out, "TimingProbe.exe"))


if __name__ == "__main__":
    main()
