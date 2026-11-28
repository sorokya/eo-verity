"""The client's one gate: run before every commit. Exits non-zero on the first failing stage.

Stages, in order:
  format     clang-format --dry-run -Werror over new code (platform/, client/ outside client/game/, tests/client/)
  tools      the Python tool tests (tests/client/tools) and the release packages' (tests/release)
  inventory  client/tools/inventory.py finds no unclassified name in the archive source
  ledger     client/tools/source_diff.py: client/game/ differs from the archive only in recorded hunks
  native     clang-cl build + unit tests + the GDI oracle (Windows)
  sanitize   clang-cl build with ASan+UBSan + unit tests
  web        Emscripten build + the same unit tests under node
  web_sanitize  the Emscripten build with ASan+UBSan + the unit tests under node
  probe      the toolchain probe in headless Chrome (JSPI, wasm EH, SDL3, WebSocket)
  present    the Emscripten Release test build + tests/e2e/present.mjs --quick in headless Chrome: the scale, picture
             and input exact, the corner bar clear of the game and the layout regions, at 1920 x 1080, 800 x 600 and
             on the phone layouts; then tests/e2e/unsupported.mjs: a browser without JSPI is told it can't run the game
  tidy       clang-tidy over new code (added with the platform layer)

Usage: python -I client/tools/check.py [--archive <GameClient/src>] [--only stage,stage] [--skip stage,stage]
The archive's GameClient/src (for inventory and ledger) is --archive, else VERITY_ARCHIVE, else VERITY_GAME_DATA's
GameClient/src (VERITY_GAME_DATA: a folder laid out as the 0.0.28 archive); without any, those two stages stop with an
error.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
GAME_DATA = os.environ.get("VERITY_GAME_DATA")
ARCHIVE = os.environ.get("VERITY_ARCHIVE") or (os.path.join(GAME_DATA, "GameClient", "src") if GAME_DATA else None)
LLVM = os.environ.get("VERITY_LLVM", "C:/Tools/llvm-23.1.5")
EMSDK = os.environ.get("VERITY_EMSDK", "C:/Tools/emsdk")
IDLE_PRIORITY_CLASS = 0x00000040
CREATE_NO_WINDOW = 0x08000000
FORMAT_ROOTS = ["platform", "client", os.path.join("tests", "client")]
FORMAT_EXCLUDE = [os.path.join("client", "game")]
CXX_SUFFIXES = (".cpp", ".h", ".hpp")
STAGES = ["format", "tools", "inventory", "ledger", "native", "sanitize", "web", "web_sanitize", "probe", "present"]


def run(cmd: list[str], cwd: str = REPO, env: dict | None = None) -> int:
    print("+", " ".join(cmd), flush=True)
    flags = IDLE_PRIORITY_CLASS | CREATE_NO_WINDOW if os.name == "nt" else 0
    preexec = None if os.name == "nt" else (lambda: os.nice(19))
    result = subprocess.run(cmd, cwd=cwd, env=env, creationflags=flags, preexec_fn=preexec,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    sys.stdout.write(result.stdout)
    sys.stdout.flush()
    return result.returncode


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
    # The release packages' checks (tools/release.py): allow-list, deny-list, manifest, one version.
    return run([sys.executable, "-I", "-m", "unittest", "discover", "-s", os.path.join("tests", "release")])


def archive_of(args) -> str:
    if not args.archive or not os.path.isdir(args.archive):
        raise SystemExit(f"check: the archive's GameClient/src not found: {args.archive} (pass --archive, or set "
                         "VERITY_ARCHIVE or VERITY_GAME_DATA)")
    return args.archive


def stage_inventory(args) -> int:
    return run([sys.executable, "-I", os.path.join("client", "tools", "inventory.py"), archive_of(args), "--unclassified"])


def stage_ledger(args) -> int:
    return run([sys.executable, "-I", os.path.join("client", "tools", "source_diff.py"), "--archive", archive_of(args)])


# The unit test programs of a build (tests/client/CMakeLists.txt): the platform's, then the game units' own.
TEST_PROGRAMS = ("client_tests", "client_game_tests")


def build_and_test(platform: str, sanitize: bool) -> int:
    cmd = [sys.executable, "-I", os.path.join("client", "tools", "build.py"), platform]
    if sanitize:
        cmd.append("--sanitize")
    code = run(cmd)
    if code:
        return code
    suffix = "-san" if sanitize else ""
    build_dir = os.path.join(REPO, "build", f"client-{platform}-debug{suffix}")
    if platform == "native":
        env = dict(os.environ)
        # build.py lists the folders the tree's programs need on PATH (the ASan runtime DLL).
        with open(os.path.join(build_dir, "runtime_path.txt"), encoding="utf-8") as handle:
            extra = [line for line in handle.read().splitlines() if line]
        env["PATH"] = os.pathsep.join([*extra, env["PATH"]])
        for name in TEST_PROGRAMS:
            code = run([os.path.join(build_dir, "tests", name + (".exe" if os.name == "nt" else ""))], env=env)
            if code:
                return code
        if sanitize or os.name != "nt":
            return 0
        # The GDI rules against this machine's GDI (SEMANTICS.md #17, #23).
        return run([os.path.join(build_dir, "tests", "client_gdi_oracle.exe")], env=env)
    node = "node"
    # Node 24 (V8 13.6) ships JSPI behind a flag; browsers from Chrome 137 have it on.
    for name in TEST_PROGRAMS:
        code = run([node, "--experimental-wasm-jspi", os.path.join(build_dir, "tests", name + ".js")])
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


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--archive", default=ARCHIVE)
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
    print(f"== check passed: {', '.join(selected)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
