"""Check the prerequisites for building and testing EO Verity, and say how to get what is missing.

Usage: python -I tools/doctor.py [--for part,part]

Parts: server, client-native (Windows only), client-web, e2e, release, or all. The default is what tools/test.py
builds: server and client-native on Windows, server and client-web elsewhere (tools/test.py --web adds
client-web); the browser flows (e2e) and the packages (release) are asked for by name.
Each tool is looked for only where the build itself looks: PATH, the variable the build reads (VERITY_LLVM,
VERITY_EMSDK, VCPKG_ROOT, VERITY_BROWSER) and that variable's documented default. Nothing is downloaded, installed
or searched for. The exit code is 1 when a tool a chosen part needs is missing or too old, else 0.

It also lists the inputs from outside the repository (an operator's own game data, the archived source, the 1.0.0
packages), whether each is set, and what runs without it: those never make the exit code 1.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Callable

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
WINDOWS = os.name == "nt"
PARTS = ("server", "client-native", "client-web", "e2e", "release")
MAX_REPO_PATH = 80
# The browsers tests/e2e/lib/browser.mjs tries when VERITY_BROWSER is not set.
BROWSER_CANDIDATES = (
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
)
# The vcvars32.bat files client/tools/build.py tries when VERITY_VCVARS is not set.
VCVARS_CANDIDATES = (
    "C:/Program Files/Microsoft Visual Studio/18/Community/VC/Auxiliary/Build/vcvars32.bat",
    "C:/Program Files/Microsoft Visual Studio/2022/Community/VC/Auxiliary/Build/vcvars32.bat",
)


@dataclass
class Probe:
    """What the checks may look at; the tests replace it."""
    env: dict = field(default_factory=lambda: dict(os.environ))
    which: Callable[[str], str | None] = shutil.which
    exists: Callable[[str], bool] = os.path.exists
    read: Callable[[str], str] = lambda path: open(path, encoding="utf-8", errors="replace").read()
    python: tuple = tuple(sys.version_info[:3])
    repo: str = REPO

    def output(self, cmd: list[str]) -> str:
        try:
            flags = 0x08000000 if WINDOWS else 0  # CREATE_NO_WINDOW
            done = subprocess.run(cmd, capture_output=True, text=True, timeout=30, creationflags=flags)
            return done.stdout + done.stderr
        except (OSError, subprocess.SubprocessError):
            return ""


@dataclass
class Result:
    name: str
    parts: tuple
    ok: bool
    found: str
    hint: str
    optional: bool = False


def version_of(text: str) -> tuple | None:
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text)
    return tuple(int(g or 0) for g in match.groups()) if match else None


def show(version: tuple | None) -> str:
    return ".".join(map(str, version)) if version else "unknown version"


def tool(p: Probe, name: str, parts: tuple, exe: str, minimum: tuple, args: list[str], hint: str,
         exact: bool = False, optional: bool = False) -> Result:
    path = p.which(exe)
    if not path:
        return Result(name, parts, False, f"{exe} not on PATH", hint, optional)
    version = version_of(p.output([path, *args]))
    good = version is not None and (version[:len(minimum)] == minimum if exact else version >= minimum)
    need = ("exactly " if exact else "at least ") + show(minimum)
    return Result(name, parts, good, f"{show(version)} at {path}" + ("" if good else f" (needs {need})"), hint,
                  optional)


def clang_cl_hint(llvm: str) -> str:
    """The exact fix for a clang-cl the server presets cannot find: LLVM 20 or newer, the client's 23.1.5 at best."""
    bin_dir = os.path.join(llvm, "bin").replace("\\", "/")
    bash_dir = f"/{bin_dir[0].lower()}{bin_dir[2:]}" if re.match(r"^[A-Za-z]:/", bin_dir) else bin_dir
    return (f"put the bin folder of LLVM 20 or newer first on PATH; the client's LLVM 23.1.5 (VERITY_LLVM, default "
            f"C:/Tools/llvm-23.1.5) will do. PowerShell: $env:PATH = \"{bin_dir};$env:PATH\"   Git Bash: export "
            f"PATH=\"{bash_dir}:$PATH\"   For good: add {bin_dir} to the user PATH. The server presets name the "
            f"compiler clang-cl and find it on PATH only (CMakePresets.json; docs/server/BUILD.md)")


# A completed configure stores each compiler as the full path it found; a bare name means the last configure never
# got that far (CMake drops a cache whose compiler changes, then stops when the new one is not found).
COMPILER_ENTRY = re.compile(r"^CMAKE_(C|CXX)_COMPILER:[A-Z]+=(.*)$")


def stale_caches(p: Probe, build_dirs: list[str]) -> list[tuple[str, str, str]]:
    """Each build folder whose CMakeCache.txt names a compiler that does not resolve now: (folder, entry, why)."""
    found = []
    for folder in build_dirs:
        cache = os.path.join(folder, "CMakeCache.txt")
        if not p.exists(cache):
            continue
        for line in p.read(cache).splitlines():
            match = COMPILER_ENTRY.match(line.strip())
            if not match or not match.group(2).strip():
                continue
            value = match.group(2).strip()
            entry = f"CMAKE_{match.group(1)}_COMPILER = {value}"
            if not (os.path.isabs(value) or value.startswith("/")):
                found.append((folder, entry, "a bare name: the last configure stopped before it found the compiler"))
            elif not p.exists(value):
                found.append((folder, entry, "that file is gone"))
    return found


def missing_for(p: Probe, parts: list[str]) -> list[Result]:
    """The required tools that the given parts need and that are missing or the wrong version."""
    return [r for r in checks(p) if not r.ok and not r.optional and any(part in parts for part in r.parts)]


def checks(p: Probe) -> list[Result]:
    win = WINDOWS
    results = [Result("Python", PARTS, p.python >= (3, 10), show(p.python) + ("" if p.python >= (3, 10) else
                      " (needs at least 3.10)"), "winget install Python.Python.3.12" if win else
                      "your package manager's python3 (3.10 or newer)")]
    # The world tool reads REOSERV's Config.toml with tomllib (3.11); the rest of the repository needs 3.10.
    results.append(Result("Python 3.11 for verity_worldtool.py import --source reoserv", PARTS, p.python >= (3, 11),
                          show(p.python) + ("" if p.python >= (3, 11) else " (REOSERV's Config.toml is read with "
                                            "tomllib, from 3.11; every other import runs on 3.10)"),
                          "winget install Python.Python.3.12" if win else "your package manager's python3 (3.11 or "
                          "newer)", optional=True))
    results.append(tool(p, "CMake", ("server", "client-native", "client-web", "release"), "cmake", (3, 28),
                        ["--version"], "winget install Kitware.CMake" if win else
                        "your package manager's cmake (3.28 or newer), or: python3 -m pip install --user cmake"))
    results.append(tool(p, "Ninja", ("server", "client-native", "client-web", "release"), "ninja", (1, 10),
                        ["--version"], "winget install Ninja-build.Ninja" if win else
                        "your package manager's ninja-build"))
    # The server: vcpkg and a compiler of its presets (CMakePresets.json).
    vcpkg_root = p.env.get("VCPKG_ROOT", "")
    vcpkg_exe = os.path.join(vcpkg_root, "vcpkg.exe" if win else "vcpkg") if vcpkg_root else ""
    results.append(Result("vcpkg (VCPKG_ROOT)", ("server", "release"), bool(vcpkg_exe) and p.exists(vcpkg_exe),
                          vcpkg_exe if vcpkg_exe and p.exists(vcpkg_exe) else
                          ("VCPKG_ROOT is not set" if not vcpkg_root else f"no vcpkg in {vcpkg_root}"),
                          ("git clone https://github.com/microsoft/vcpkg C:/vcpkg && C:/vcpkg/bootstrap-vcpkg.bat, "
                           "then set VCPKG_ROOT=C:/vcpkg" if win else
                           "git clone https://github.com/microsoft/vcpkg ~/vcpkg && ~/vcpkg/bootstrap-vcpkg.sh, then "
                           "export VCPKG_ROOT=~/vcpkg") + " (the server's Boost, SQLite, libsodium, spdlog, OpenSSL "
                          "and GoogleTest come through it; its binary cache makes a later clone's first build a "
                          "restore)"))
    llvm = p.env.get("VERITY_LLVM", "C:/Tools/llvm-23.1.5")
    if win:
        # The server presets name the compiler "clang-cl" (CMakePresets.json), so CMake finds it on PATH alone.
        results.append(tool(p, "clang-cl (server presets)", ("server", "release"), "clang-cl", (20,),
                            ["--version"], clang_cl_hint(llvm)))
        # SDL3's object paths under build/ are long: a 130-character checkout fails the native build (MAX_PATH).
        short = len(p.repo) <= MAX_REPO_PATH
        results.append(Result("checkout path length", ("client-native",), short,
                              f"{len(p.repo)} characters" + ("" if short else f" (at most {MAX_REPO_PATH})"),
                              "clone or move the repository to a shorter path, such as C:/src/eo-verity"))
    else:
        results.append(tool(p, "g++ (server presets)", ("server",), "g++", (11,), ["--version"],
                            "your package manager's g++, and autoconf autoconf-archive automake libtool for vcpkg's "
                            "libsodium (docs/server/BUILD.md)"))
    # The client: LLVM 23.1.5 and Visual Studio for the native build, emsdk 7.0.1 for the web build.
    clang = os.path.join(llvm, "bin", "clang.exe" if win else "clang")
    llvm_hint = ("the LLVM 23.1.5 release's clang+llvm-23.1.5-x86_64-pc-windows-msvc.tar.xz, extracted to "
                 "C:/Tools/llvm-23.1.5 or to the folder VERITY_LLVM names (client/README.md)")
    if p.exists(clang):
        version = version_of(p.output([clang, "--version"]))
        good = version == (23, 1, 5)
        results.append(Result("LLVM (VERITY_LLVM)", ("client-native",), good,
                              f"{show(version)} at {llvm}" + ("" if good else " (needs 23.1.5)"), llvm_hint))
    else:
        results.append(Result("LLVM (VERITY_LLVM)", ("client-native",), False, f"no clang in {llvm}", llvm_hint))
    if win:
        vcvars = p.env.get("VERITY_VCVARS")
        found = vcvars if vcvars and p.exists(vcvars) else next((c for c in VCVARS_CANDIDATES if p.exists(c)), None)
        results.append(Result("Visual Studio (vcvars32.bat)", ("client-native",), found is not None,
                              found or "no vcvars32.bat at Visual Studio 18 or 2022 Community's path",
                              "Visual Studio 2022 or 18 with the C++ workload, or VERITY_VCVARS naming its "
                              "vcvars32.bat"))
    emsdk = p.env.get("VERITY_EMSDK", "C:/Tools/emsdk")
    stamp = os.path.join(emsdk, "upstream", "emscripten", "emscripten-version.txt")
    em_hint = ("git clone https://github.com/emscripten-core/emsdk, then in it: git checkout 7.0.1, python emsdk.py "
               "install 7.0.1, python emsdk.py activate 7.0.1; at C:/Tools/emsdk or the folder VERITY_EMSDK names")
    if p.exists(stamp):
        version = version_of(p.read(stamp))
        good = version == (7, 0, 1)
        results.append(Result("Emscripten (VERITY_EMSDK)", ("client-web", "release"), good,
                              f"{show(version)} at {emsdk}" + ("" if good else " (needs 7.0.1)"), em_hint))
    else:
        results.append(Result("Emscripten (VERITY_EMSDK)", ("client-web", "release"), False,
                              f"no emsdk 7.0.1 in {emsdk}", em_hint))
    # The browser tests.
    results.append(tool(p, "Node.js", ("client-native", "client-web", "e2e"), "node", (22,), ["--version"],
                        "winget install OpenJS.NodeJS" if win else "Node.js 22 or newer (nodejs.org)"))
    modules = os.path.join(REPO, "tests", "e2e", "node_modules", "playwright-core")
    results.append(Result("tests/e2e packages", ("e2e",), p.exists(modules),
                          "installed" if p.exists(modules) else "tests/e2e/node_modules has no playwright-core",
                          "cd tests/e2e && npm ci"))
    browser = p.env.get("VERITY_BROWSER") or next((c for c in BROWSER_CANDIDATES if p.exists(c)), None)
    results.append(Result("Chrome or Edge", ("e2e",), bool(browser) and p.exists(browser),
                          browser or "none at the standard paths and VERITY_BROWSER is not set",
                          "install Google Chrome or Microsoft Edge, or set VERITY_BROWSER to its executable"))
    results.append(tool(p, "Docker (the Linux package)", ("release",), "docker", (20,), ["--version"],
                        "Docker Desktop or Docker Engine; without it: tools/release.py --no-linux", optional=True))
    return results


# The inputs no clone has: what each is, who supplies it, and what runs without it.
INPUTS = (
    ("VERITY_GAME_DATA", "a folder laid out as the 0.0.28 archive: GameClient/src (the client's data and source) and "
     "GameServer/src (the server's data and source), your own copy",
     "the client and server source ledgers and the inventory are skipped by the gates; assets.py needs --from; the "
     "browser flows and the server's live stages need the game data"),
    ("VERITY_ARCHIVE_03", "the archived 0.3.29K client's GameClient/src, your own copy",
     "the 0.3.29K halves of the client's inventory and ledger stages are skipped"),
    ("VERITY_GAME_DATA_03", "the 0.3.29K release's files, your own copy (assets.py --update)",
     "no 0.3.29K site can be built: assets.py --version 0.3.29k needs --update"),
    ("VERITY_RELEASE_1_0_0", "the folder holding the EO Verity 1.0.0 release's packages and SHA256SUMS",
     "the client gate's compat stage is skipped"),
    ("VERITY_TEST_MYSQL", "host:port of a throwaway MariaDB or MySQL server (with VERITY_TEST_MYSQL_USER and "
     "VERITY_TEST_MYSQL_PASSWORD); each test makes and drops its own database",
     "the database suite's mysql half is skipped"),
    ("VERITY_ASSETS", "a folder with your own 0.0.28 client data (gfx/)",
     "the client test that parses every bitmap of the real .egf files is skipped"),
)


def main(argv: list[str], probe: Probe | None = None, out=sys.stdout) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--for", dest="parts", default="",
                        help="comma-separated parts: " + ", ".join(PARTS) +
                        ", or all (default: what tools/test.py builds)")
    args = parser.parse_args(argv)
    probe = probe or Probe()
    built = [p for p in PARTS if WINDOWS or p != "client-native"]
    default = ["server", "client-native" if WINDOWS else "client-web"]
    chosen = [p for p in args.parts.split(",") if p] or default
    if chosen == ["all"]:
        chosen = built
    unknown = [p for p in chosen if p not in PARTS]
    if unknown:
        parser.error(f"unknown part {', '.join(unknown)}: choose from {', '.join(PARTS)}")
    missing = 0
    print(f"EO Verity doctor, for: {', '.join(chosen)}", file=out)
    for r in checks(probe):
        used = [p for p in r.parts if p in chosen]
        if not used:
            continue
        mark = "ok  " if r.ok else ("opt " if r.optional else "MISS")
        print(f"  {mark} {r.name}: {r.found}  [{', '.join(used)}]", file=out)
        if not r.ok:
            print(f"       how: {r.hint}", file=out)
            missing += 0 if r.optional else 1
    print("Network: the first build fetches pinned, hash-checked sources (vcpkg's packages, SDL3, doctest, emsdk's "
          "SDL3 port); after that no step uses it.", file=out)
    print("Inputs from outside the repository (supply your own; never needed for the unit tests):", file=out)
    for name, what, without in INPUTS:
        value = probe.env.get(name)
        state = ("set: " + value) if value and probe.exists(value) else (f"set but missing: {value}" if value else
                                                                         "not set")
        print(f"  {name}: {state}\n       what: {what}", file=out)
        if not (value and probe.exists(value)):
            print(f"       without it: {without}", file=out)
    if missing:
        print(f"doctor: {missing} required tool(s) missing or the wrong version", file=out)
        return 1
    print("doctor: every required tool is present", file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
