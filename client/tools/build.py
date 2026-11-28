"""Configure and build the client for one platform, every process at Idle priority.

Usage: python -I client/tools/build.py web|native [--config Debug|Release] [--sanitize] [--target T] [--opt O3|Os|Oz]

Tool locations (all user-level, outside the repository) come from the environment or the defaults below:
  VERITY_EMSDK   emsdk 7.0.1 checkout          default C:/Tools/emsdk
  VERITY_LLVM    LLVM 23.1.5 (clang-cl, sanitizers, clang-format, clang-tidy)  default C:/Tools/llvm-23.1.5
Build trees go to build/client-<platform>-<config>[-san] (gitignored).

--operator is the operator release, the build a private server's site serves (docs/OPERATING.md, "Site configuration"):
web Release only, its connection guard dials any well-formed host the site's setup.ini names (never port 8078), no
test hooks; build dir build/client-web-release-operator.

Native builds target 32-bit x86 (i686-pc-windows-msvc), the original's Win32 data model and the same ILP32 model
as wasm32: the game stores handles and pointers in int (SEMANTICS.md #21). Each native build tree gets a
runtime_path.txt listing the folders its programs need on PATH.

--sanitize builds with UBSan (every check but `function`, which the MSVC toolset's i386 runtime predates), linked
with the static i386 UBSan runtime. ASan is not in it: the i386 ASan runtime the MSVC toolset ships (14.37) fails to
initialise on this Windows (the process ends with STATUS_DLL_INIT_FAILED before main), and LLVM's Windows package has
the x86_64 runtime only. VERITY_NATIVE_SANITIZE overrides the list ("address;undefined") for a toolset that works.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
EMSDK = os.environ.get("VERITY_EMSDK", "C:/Tools/emsdk")
LLVM = os.environ.get("VERITY_LLVM", "C:/Tools/llvm-23.1.5")
IDLE_PRIORITY_CLASS = 0x00000040
CREATE_NO_WINDOW = 0x08000000
# The web Release build's optimisation level: -Oz (21% less wasm, 10% less with brotli, than -O3; the frame costs in
# play measured the same: docs/client/ARCHITECTURE.md, build).
WEB_RELEASE_OPT = "Oz"


def run(cmd: list[str], env: dict | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    flags = IDLE_PRIORITY_CLASS | CREATE_NO_WINDOW if os.name == "nt" else 0
    preexec = None if os.name == "nt" else (lambda: os.nice(19))
    # The output comes through as it is written, so a long build shows its progress.
    child = subprocess.Popen(cmd, env=env, creationflags=flags, preexec_fn=preexec, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, errors="replace")
    for line in child.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
    code = child.wait()
    if code != 0:
        raise SystemExit(f"command failed with exit code {code}: {cmd[0]}")


def web_env() -> dict:
    env = dict(os.environ)
    upstream = os.path.join(EMSDK, "upstream", "emscripten")
    node_dirs = [os.path.join(EMSDK, "node", d, "bin") for d in os.listdir(os.path.join(EMSDK, "node"))]
    env["EMSDK"] = EMSDK
    env["EM_CONFIG"] = os.path.join(EMSDK, ".emscripten")
    # Port downloads (SDL3) through the system curl: emsdk's bundled Python has no access to the Windows
    # certificate store, so its urllib fails certificate checks on this machine. The port's SHA-512 is still checked.
    env.setdefault("EMCC_USE_CURL", "1")
    env["PATH"] = os.pathsep.join([upstream, *node_dirs, env["PATH"]])
    return env


VCVARS_CANDIDATES = [
    "C:/Program Files/Microsoft Visual Studio/18/Community/VC/Auxiliary/Build/vcvars32.bat",
    "C:/Program Files/Microsoft Visual Studio/2022/Community/VC/Auxiliary/Build/vcvars32.bat",
]
NATIVE_TARGET = "i686-pc-windows-msvc"
ASAN_DLL = "clang_rt.asan_dynamic-i386.dll"
NATIVE_SANITIZE = os.environ.get("VERITY_NATIVE_SANITIZE", "undefined")


def vcvars_environment(vcvars: str) -> dict:
    flags = CREATE_NO_WINDOW if os.name == "nt" else 0
    output = subprocess.run(f'cmd /d /s /c ""{vcvars}" >nul && set"', capture_output=True, text=True, check=True,
                            creationflags=flags, shell=False).stdout
    env = {}
    for line in output.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            env[key.upper()] = value
    return env


def has_asan_stl(env: dict) -> bool:
    """True when the MSVC toolset has its AddressSanitizer component (stl_asan.lib), which ASan links."""
    return any(os.path.isfile(os.path.join(d, "stl_asan.lib")) for d in env.get("LIB", "").split(os.pathsep) if d)


def msvc_environment(need_asan: bool) -> dict:
    """The environment vcvars32.bat sets up (MSVC headers and libraries for clang-cl). A sanitizer build takes the
    first installed toolset that has the ASan component."""
    explicit = os.environ.get("VERITY_VCVARS")
    candidates = [explicit] if explicit else [p for p in VCVARS_CANDIDATES if os.path.isfile(p)]
    if not candidates:
        raise SystemExit("no vcvars32.bat found; set VERITY_VCVARS")
    for vcvars in candidates:
        env = vcvars_environment(vcvars)
        if not need_asan or has_asan_stl(env):
            return env
    raise SystemExit("no MSVC toolset with the AddressSanitizer component (stl_asan.lib); install it or set "
                     "VERITY_VCVARS")


def runtime_dirs(env: dict, sanitize: bool) -> list[str]:
    """Folders a native program of this build needs on PATH: the x86 ASan runtime DLL, which the MSVC toolset
    ships (LLVM's Windows package has the x86_64 one only)."""
    if not sanitize or "address" not in NATIVE_SANITIZE:
        return []
    for folder in env.get("PATH", "").split(os.pathsep):
        if folder and os.path.isfile(os.path.join(folder, ASAN_DLL)):
            return [folder]
    raise SystemExit(f"{ASAN_DLL} not found on the MSVC toolset's PATH")


def native_env(need_asan: bool = False) -> dict:
    env = msvc_environment(need_asan) if os.name == "nt" else dict(os.environ)
    env["PATH"] = os.pathsep.join([os.path.join(LLVM, "bin"), env["PATH"]])
    return env


def lower_own_priority() -> None:
    """Runs this script itself at Idle priority too, not only the tools it starts."""
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        # The pseudo-handle is pointer-sized: ctypes' default int would truncate it on a 64-bit Python.
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), IDLE_PRIORITY_CLASS)
    else:
        os.nice(19)


def main(argv: list[str]) -> int:
    lower_own_priority()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("platform", choices=["web", "native"])
    parser.add_argument("--config", default="Debug", choices=["Debug", "Release", "RelWithDebInfo"])
    parser.add_argument("--sanitize", action="store_true")
    parser.add_argument("--target", action="append", default=None, help="repeatable")
    parser.add_argument("--play-lan", action="store_true",
                        help="play build: the guard also dials private LAN literals; no test hooks (dir suffix -play)")
    parser.add_argument("--operator", action="store_true",
                        help="operator release: the guard dials any host the site configures, never port 8078; "
                             "no test hooks; web Release only (dir suffix -operator)")
    parser.add_argument("--client", choices=["0.0.28", "0.3.29k", "both"], default="0.0.28",
                        help="the archived client to build: 0.0.28 (client/game) or 0.3.29k (client/game-0.3.29k, "
                             "dir suffix -0.3.29k; docs/VERSIONS_PLAN.md), or both in one tree (dir suffix -both: "
                             "the platform built once, as the quick suite's tests use it)")
    parser.add_argument("--tests-only", action="store_true",
                        help="the unit test programs only (dir suffix -tests): no SDL3 is fetched or configured "
                             "(VERITY_SDL3=OFF), and the game's executables cannot be built in that tree")
    parser.add_argument("--jobs", type=int, default=int(os.environ.get("VERITY_BUILD_JOBS", "0")) or os.cpu_count(),
                        help="parallel compile jobs (default VERITY_BUILD_JOBS, else every core: every job runs at "
                             "the lowest priority)")
    parser.add_argument("--keep-going", action="store_true", help="build every unit even after errors")
    parser.add_argument("--probe", nargs="?", const="both", default=None, choices=["stack", "heap", "both"],
                        help="the uninitialised-memory probe, never for players: locals 0xAA (stack), new 0xA5 "
                             "(heap), or both, the default (VERITY_UNINIT_PROBE; build dir suffix -probe, "
                             "-probe-stack or -probe-heap)")
    parser.add_argument("--opt", choices=["O3", "Os", "Oz"], default=None,
                        help="Release only: the optimisation level (compile and link). A web Release build is "
                             f"-{WEB_RELEASE_OPT} by default (smaller and as fast in play: docs/client/ARCHITECTURE.md, "
                             "build); another level adds the build dir suffix -o3/-os/-oz")
    args = parser.parse_args(argv)
    if args.opt and args.config != "Release":
        parser.error("--opt is for --config Release")
    if args.probe and args.play_lan:
        parser.error("--probe is never a play build")
    if args.operator and (args.platform != "web" or args.config != "Release"):
        parser.error("--operator is a web Release build")
    if args.operator and (args.play_lan or args.probe or args.sanitize):
        parser.error("--operator is its own build: no --play-lan, --probe or --sanitize")
    default_opt = WEB_RELEASE_OPT if args.platform == "web" and args.config == "Release" else None
    opt = args.opt or default_opt
    suffix = ("-san" if args.sanitize else "") + ("-play" if args.play_lan else "") + (
        "-operator" if args.operator else "") + (
        f"-{opt.lower()}" if opt and opt != default_opt else "") + (
        "" if not args.probe else "-probe" if args.probe == "both" else f"-probe-{args.probe}") + (
        "" if args.client == "0.0.28" else f"-{args.client}") + ("-tests" if args.tests_only else "")
    build_dir = os.path.join(REPO, "build", f"client-{args.platform}-{args.config.lower()}{suffix}")
    source = os.path.join(REPO, "client")
    configure = ["cmake", "-S", source, "-B", build_dir, "-G", "Ninja", f"-DCMAKE_BUILD_TYPE={args.config}"]
    if args.platform == "web":
        env = web_env()
        toolchain = os.path.join(EMSDK, "upstream", "emscripten", "cmake", "Modules", "Platform", "Emscripten.cmake")
        configure.append(f"-DCMAKE_TOOLCHAIN_FILE={toolchain}")
        if args.sanitize:
            configure.append("-DVERITY_SANITIZE=address;undefined")
    else:
        env = native_env(need_asan=args.sanitize)
        configure += ["-DCMAKE_C_COMPILER=clang-cl", "-DCMAKE_CXX_COMPILER=clang-cl",
                      f"-DCMAKE_C_COMPILER_TARGET={NATIVE_TARGET}", f"-DCMAKE_CXX_COMPILER_TARGET={NATIVE_TARGET}"]
        if args.sanitize:
            configure.append(f"-DVERITY_SANITIZE={NATIVE_SANITIZE}")
    probe = {"both": "stack;heap", "stack": "stack", "heap": "heap"}.get(args.probe, "")
    configure.append(f"-DVERITY_UNINIT_PROBE={probe}")
    configure.append(f"-DVERITY_GUARD_ALLOW_LAN={'ON' if args.play_lan else 'OFF'}")
    configure.append(f"-DVERITY_OPERATOR_BUILD={'ON' if args.operator else 'OFF'}")
    # The play and operator builds keep no test hooks (the logs and stats only the e2e tests read).
    configure.append(f"-DVERITY_TEST_HOOKS={'OFF' if args.play_lan or args.operator else 'ON'}")
    # Which game tree the build makes (client/CMakeLists.txt): 0.0.28's by default, as every 1.0.0 build did.
    game_0028 = args.client in ("0.0.28", "both")
    game_0329k = args.client in ("0.3.29k", "both")
    configure.append(f"-DVERITY_CLIENT_GAME={'ON' if game_0028 else 'OFF'}")
    configure.append(f"-DVERITY_CLIENT_GAME_0329K={'ON' if game_0329k else 'OFF'}")
    configure.append(f"-DVERITY_SDL3={'OFF' if args.tests_only else 'ON'}")
    if opt:
        # CMake passes the configuration's flags to the link step too, where emcc runs wasm-opt at the same level.
        configure += [f"-DCMAKE_C_FLAGS_RELEASE=-{opt} -DNDEBUG",
                      f"-DCMAKE_CXX_FLAGS_RELEASE=-{opt} -DNDEBUG"]
    # Configure every time: cheap on a configured tree, and it picks up new CMakeLists before a targeted build.
    run(configure, env)
    build = ["cmake", "--build", build_dir, "--parallel", str(max(1, args.jobs))]
    if args.target:
        build += ["--target", *args.target]
    if args.keep_going:
        build += ["--", "-k", "0"]
    run(build, env)
    if args.platform == "native":
        with open(os.path.join(build_dir, "runtime_path.txt"), "w", encoding="utf-8") as handle:
            handle.write("\n".join(runtime_dirs(env, args.sanitize)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
