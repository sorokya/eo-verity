"""The release packages: what an operator downloads, one command from a clean tree.

Usage: python -I tools/release.py [--out DIR] [--no-build] [--no-linux] [--verify PACKAGE ...]

Builds, then packs, into out/release/ (or --out):
  eo-verity-VERSION-server-windows-x64.zip   verity-server.exe, verity-dbtool.exe (preset windows-clang-release)
  eo-verity-VERSION-server-linux-x64.tar.gz  verity-server, verity-dbtool (server/docker/Dockerfile, stage release-bin)
  eo-verity-VERSION-web.zip                  the operator release of the page (client/tools/build.py web --operator):
                                             site/ the 0.0.28 client's, site-0.3.29k/ the 0.3.29K client's
                                             (--client 0.3.29k), each a whole page
  eo-verity-VERSION-tools.zip                the asset step (client/tools/assets.py, egfpatch.py, soundfont.py,
                                             startup-assets.json, startup-assets-0.3.29k.json) with the
                                             client's faces drawn from freely licensed fonts
                                             (tools/release/fonts.py), and the world tool
                                             (verity_worldtool.py, worldimport/), for any OS with Python
  SHA256SUMS                                 the packages' SHA-256
Each package also holds QUICKSTART.md (tools/release/), CHANGELOG.md, VERSION, its example configs, and every
LICENSE*, NOTICE* and THIRD_PARTY_NOTICES* file at the repository's root at packing time. The presets/ folder's
per-version files (docs/VERSIONS_PLAN.md, 3.4) go where what they configure is: a preset's setup.ini and
verity-site.json in the web package, its verity.ini.fragment in the server packages. From 1.3.0 the server packages
and the tools package also hold the migration guide, docs/MIGRATING_FROM_EOSERV.md.

VERSION (the repository's VERSION file) is the one source of the version: the CMake projects read it, the server and
the dbtool print it, the page's verity-version.json carries it. Packing checks each build says the same.

--no-build   packs what is already built (build/windows-clang-release/server, build/client-web-release-operator,
             build/client-web-release-operator-0.3.29k, out/release-linux-bin,
             build/client-native-release/verity_fontgen.exe); the fonts are drawn again.
--no-linux   no Linux package (no Docker on this machine): the Windows server and the web packages only.
--verify     checks packages already made (the same checks as after packing) and builds nothing.

What may be in a package is an allow-list (PACKAGES): a file that matches none of its patterns, or a pattern a
required file is missing from, stops the packing. A deny-list (DENIED_*) stops it as well for anything that looks like
game data, fonts, sound banks, the TDx library, databases, keys or debug files, wherever it is. The one kind of
font file a package holds is the tools package's .eofont faces, and only the ones this run drew from the free fonts:
any other .eofont stops the packing too. Each package carries
MANIFEST.txt, the SHA-256 and the path of every other file in it; verify() unpacks a package and checks all three.
The archives are reproducible: entries sorted, one timestamp (SOURCE_DATE_EPOCH, else the last commit's time),
no owner names, fixed permissions, gzip without a name or a time.

Every child process runs at Idle priority with no console window. The builds need what the gates need: VCPKG_ROOT,
the LLVM toolchain on PATH, Visual Studio (its environment is loaded when missing), emsdk and, for Linux, Docker.
"""

from __future__ import annotations

import argparse
import fnmatch
import gzip
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

REPO = Path(__file__).resolve().parents[1]
IS_WINDOWS = os.name == "nt"
PROJECT = "eo-verity"
MANIFEST = "MANIFEST.txt"
WINDOWS_BUILD = REPO / "build" / "windows-clang-release" / "server"
WEB_BUILD = REPO / "build" / "client-web-release-operator"
WEB_BUILD_0329K = REPO / "build" / "client-web-release-operator-0.3.29k"
LINUX_BUILD = REPO / "out" / "release-linux-bin"
FONTGEN = REPO / "build" / "client-native-release" / "verity_fontgen.exe"
FREE_FONTS = REPO / "out" / "release-fonts"
DOCKER_JOBS = "2"
# The root files copied into every package when they exist (the licence and the notices).
ROOT_NOTICES = ("LICENSE*", "NOTICE*", "THIRD_PARTY_NOTICES*", "COPYING*")

# Nothing licensed or private ever goes in a package, wherever it sits. Extensions: the 0.0.28 data files (graphics,
# maps, pub files, quests, sounds, music), fonts, sound banks, databases, certificates and keys, debug files.
DENIED_SUFFIXES = {
    ".egf", ".emf", ".eif", ".enf", ".esf", ".ecf", ".edf", ".eqf", ".ems", ".mid", ".midi", ".wav", ".mp3", ".ogg",
    ".dls", ".sf2", ".sf3", ".ttf", ".otf", ".ttc", ".fon", ".fnt", ".woff", ".woff2", ".bmp",
    ".sqlite", ".sqlite3", ".db", ".pem", ".key", ".crt", ".p12", ".pfx", ".pdb", ".ilk", ".idb", ".map", ".pw",
}
# Folder names the game data and the asset step use, and the TDx library's.
DENIED_FOLDERS = {"assets", "gfx", "sfx", "mfx", "jbox", "maps", "pub", "quests", "help", "screen", "data", "music",
                  "egf", "startup", "logs", "tdx"}
# File names, matched without case: the music bank and anything derived from it, the TDx library, a live server
# config (it can hold a database password), environment files.
DENIED_NAMES = ("*gm.dls*", "gm-*", "tdx*", "verity.ini", "server.ini", ".env*", "*.sqlite", "*.sqlite-*",
                "*.db-*")
# Text that has no business in a package.
DENIED_TEXT = (b"PRIVATE KEY-----",)


@dataclass(frozen=True)
class Package:
    name: str  # after eo-verity-VERSION-
    archive: str  # "zip" or "tar.gz"
    allowed: tuple[str, ...]  # fnmatch patterns, relative to the package's top folder
    required: tuple[str, ...]  # files that must be there
    # Files required from a version on, as (version, files): a package of an earlier version (1.0.0's, which
    # verify still checks) is complete without them.
    required_since: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def required_for(self, ver: str | None) -> tuple[str, ...]:
        files = self.required
        for since, added in self.required_since:
            if ver is None or version_key(ver) >= version_key(since):
                files += added
        return files


def version_key(ver: str) -> tuple[int, ...]:
    return tuple(int(part) for part in ver.split("."))


COMMON_ALLOWED = (MANIFEST, "QUICKSTART.md", "CHANGELOG.md", "VERSION", "LICENSE*", "NOTICE*",
                  "THIRD_PARTY_NOTICES*", "COPYING*")
# The licence and the third-party notices at the repository's root: a package without them is not packed.
COMMON_REQUIRED = (MANIFEST, "QUICKSTART.md", "CHANGELOG.md", "VERSION", "LICENSE", "THIRD_PARTY_NOTICES.md")
SERVER_EXTRAS = ("config/verity.example.ini", "sql/schema.sqlite.sql", "sql/schema.mysql.sql")
# The Wine face's corresponding source (LGPL 2.1 section 4) and the conversion programs, from tools/release/fonts.py.
FONT_SOURCE = tuple(f"fonts/source/{name}" for name in (
    "README.txt", "ms_sans_serif.sfd", "debian-fstype.patch", "genttf.ff", "sfnt2fon.c", "sfnt2fon-Makefile.in",
    "Wine-LICENSE", "Wine-AUTHORS", "verity-fonts.py", "verity-FontGen.cpp"))
TOOLS_FILES = ("assets.py", "soundfont.py", "startup-assets.json", "LICENSE-GeneralUser-GS.txt", "fonts/README.txt",
               "fonts/LICENSE-Wine-fonts.txt", "fonts/LICENSE-Liberation.txt") + FONT_SOURCE
WEB_SITE = ("site/index.html", "site/verity_client.js", "site/verity_client.wasm", "site/verity-loader.js",
            "site/verity-build.js", "site/verity-site.json", "site/verity-version.json")
# 1.1.0 (docs/VERSIONS_PLAN.md): the 0.3 graphics updates' module, 0.3.29K's start-up list, and the presets.
TOOLS_SINCE_1_1 = ("egfpatch.py", "startup-assets-0.3.29k.json")
# 1.3.0: the world tool (docs/server/EOSERV_IMPORT.md 8.1), its package of modules beside it.
WORLD_MODULES = ("__init__.py", "eo.py", "eoserv.py", "eoserv_config.py", "eqf.py", "owneronly.py", "pubs.py",
                 "quests.py", "report.py", "reoserv.py", "reoserv_json.py", "serverpubs.py")
TOOLS_SINCE_1_3 = ("verity_worldtool.py",) + tuple(f"worldimport/{name}" for name in WORLD_MODULES)
# 1.3.0: the migration guide (docs/MIGRATING_FROM_EOSERV.md), in the tools package and in both server packages: an
# operator moving a server starts from either.
GUIDE = "MIGRATING_FROM_EOSERV.md"
GUIDE_SINCE_1_3 = (GUIDE,)
# 1.3.0: the Compose stack that runs a release's Linux programs (docs/server/DOCKER.md, lane A's), copied
# unchanged from server/docker/ into the Linux tarball, as {path in the package: file in server/docker/}. The one
# list to change. compose.release.yml builds with the package folder as its context, so the folder's .dockerignore
# keeps docker/secrets/ out of the build.
DOCKER_SOURCE = REPO / "server" / "docker"
DOCKER_LAYOUT = {
    ".dockerignore": "release-root.dockerignore",
    "docker/compose.yml": "compose.yml",
    "docker/compose.release.yml": "compose.release.yml",
    "docker/Dockerfile.release": "Dockerfile.release",
    "docker/Dockerfile.release.dockerignore": "Dockerfile.release.dockerignore",
}
DOCKER_SINCE_1_3 = tuple(DOCKER_LAYOUT)
# 1.1.0: the 0.3.29K client's page beside the 0.0.28 one (VERSIONS_PLAN 4.3), a whole page of its own: one page serves
# one client (3.3), and each page's verity-version.json is its own build's.
SITE_0329K = "site-0.3.29k"
WEB_SITE_0329K = tuple(f"{SITE_0329K}/{name}" for name in (
    "index.html", "verity_client-0.3.29k.js", "verity_client-0.3.29k.wasm", "verity-loader.js", "verity-build.js",
    "verity-site.json", "verity-version.json"))
# 1.3.0: each page's icons and web app manifest (branding/README.md), as client/web holds them.
PAGE_ICONS = ("verity.webmanifest", "icons/favicon.svg", "icons/favicon-16.png", "icons/favicon-32.png",
              "icons/apple-touch-icon-180.png", "icons/icon-192.png", "icons/icon-512.png",
              "icons/icon-maskable-512.png")
WEB_ICONS_SINCE_1_3 = tuple(f"{folder}/{name}" for folder in ("site", SITE_0329K) for name in PAGE_ICONS)
PRESETS = REPO / "presets"
PRESET_VERSIONS = ("0.0.28", "0.3.29k", "0.3.29k-extended")
# 1.2.0: the 0.3.29K client with its fixes on and the server's 0.3 extras (presets/0.3.29k-extended/README.txt).
PRESETS_SINCE_1_2 = ("0.3.29k-extended",)
PRESET_SITE = ("setup.ini", "verity-site.json")
PRESET_SERVER = ("verity.ini.fragment",)
# Each preset's README (what the preset is and how to use it) goes in every package that ships the preset.
PRESET_README = "README.txt"
WEB_PRESETS = tuple(f"presets/{v}/{name}" for v in PRESET_VERSIONS if v not in PRESETS_SINCE_1_2
                    for name in PRESET_SITE)
SERVER_PRESETS = tuple(f"presets/{v}/{name}" for v in PRESET_VERSIONS if v not in PRESETS_SINCE_1_2
                       for name in PRESET_SERVER + (PRESET_README,))
WEB_PRESETS_1_2 = tuple(f"presets/{v}/{name}" for v in PRESETS_SINCE_1_2 for name in PRESET_SITE)
SERVER_PRESETS_1_2 = tuple(f"presets/{v}/{name}" for v in PRESETS_SINCE_1_2
                           for name in PRESET_SERVER + (PRESET_README,))

PACKAGES = {
    "windows": Package("server-windows-x64", "zip",
                       COMMON_ALLOWED + SERVER_EXTRAS + ("verity-server.exe", "verity-dbtool.exe",
                                                         "presets/*/verity.ini.fragment", "presets/*/README.txt",
                                                         GUIDE),
                       COMMON_REQUIRED + SERVER_EXTRAS + ("verity-server.exe", "verity-dbtool.exe"),
                       (("1.1.0", SERVER_PRESETS), ("1.2.0", SERVER_PRESETS_1_2), ("1.3.0", GUIDE_SINCE_1_3))),
    "linux": Package("server-linux-x64", "tar.gz",
                     COMMON_ALLOWED + SERVER_EXTRAS + ("verity-server", "verity-dbtool",
                                                       "presets/*/verity.ini.fragment", "presets/*/README.txt",
                                                       GUIDE) + DOCKER_SINCE_1_3,
                     COMMON_REQUIRED + SERVER_EXTRAS + ("verity-server", "verity-dbtool"),
                     (("1.1.0", SERVER_PRESETS), ("1.2.0", SERVER_PRESETS_1_2),
                      ("1.3.0", GUIDE_SINCE_1_3 + DOCKER_SINCE_1_3))),
    "web": Package("web", "zip",
                   COMMON_ALLOWED + WEB_SITE + WEB_SITE_0329K + WEB_ICONS_SINCE_1_3
                   + ("site/verity-*.js", f"{SITE_0329K}/verity-*.js", "examples/setup.ini", "presets/*/setup.ini",
                      "presets/*/verity-site.json", "presets/*/README.txt"),
                   COMMON_REQUIRED + WEB_SITE + ("examples/setup.ini",),
                   (("1.1.0", WEB_PRESETS + WEB_SITE_0329K), ("1.2.0", WEB_PRESETS_1_2),
                    ("1.3.0", WEB_ICONS_SINCE_1_3))),
    "tools": Package("tools", "zip",
                     COMMON_ALLOWED + TOOLS_FILES + TOOLS_SINCE_1_1 + TOOLS_SINCE_1_3 + GUIDE_SINCE_1_3
                     + ("fonts/MS_Sans_Serif-*.eofont", "fonts/Arial-*.eofont"),
                     COMMON_REQUIRED + TOOLS_FILES + ("fonts/MS_Sans_Serif-8.eofont", "fonts/Arial-7.eofont"),
                     (("1.1.0", TOOLS_SINCE_1_1), ("1.3.0", TOOLS_SINCE_1_3 + GUIDE_SINCE_1_3))),
}


class ReleaseError(Exception):
    pass


def version() -> str:
    text = (REPO / "VERSION").read_text(encoding="utf-8").strip()
    parts = text.split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        raise ReleaseError(f"VERSION is {text!r}, not MAJOR.MINOR.PATCH")
    return text


def package_stem(ver: str, package: Package) -> str:
    return f"{PROJECT}-{ver}-{package.name}"


def package_file(ver: str, package: Package) -> str:
    return f"{package_stem(ver, package)}.{package.archive}"


# --- the checks ---------------------------------------------------------------------------------------------------

def denied_reason(path: str, data: bytes | None = None) -> str | None:
    """Why `path` (relative, with /) may not be in any package, or None."""
    pure = PurePosixPath(path)
    name = pure.name.lower()
    if pure.suffix.lower() in DENIED_SUFFIXES:
        return f"its type ({pure.suffix}) is game data, a font, a sound bank, a database, a key or a debug file"
    for folder in pure.parts[:-1]:
        if folder.lower() in DENIED_FOLDERS or folder.lower().startswith("tdx"):
            return f"it is under {folder}/, a game data or library folder"
    for pattern in DENIED_NAMES:
        if fnmatch.fnmatchcase(name, pattern):
            return f"its name matches {pattern}"
    if data is not None:
        for text in DENIED_TEXT:
            if text in data:
                return f"it contains {text.decode()}"
    return None


def check_files(package: Package, files: dict[str, bytes], ver: str | None = None) -> list[str]:
    """Every problem with a package's files (relative path -> bytes): denied, not allowed, required and missing.
    `ver`: the package's version, for the files required from a version on (None: all of them)."""
    problems = []
    for path in sorted(files):
        reason = denied_reason(path, files[path])
        if reason:
            problems.append(f"{path}: denied: {reason}")
        elif not any(fnmatch.fnmatchcase(path, pattern) for pattern in package.allowed):
            problems.append(f"{path}: not on the {package.name} allow-list")
    for path in package.required_for(ver):
        if path not in files:
            problems.append(f"{path}: required and missing")
    return problems


def manifest_text(files: dict[str, bytes]) -> str:
    lines = [f"{hashlib.sha256(files[path]).hexdigest()}  {path}" for path in sorted(files) if path != MANIFEST]
    return "\n".join(lines) + "\n"


def check_manifest(files: dict[str, bytes]) -> list[str]:
    if MANIFEST not in files:
        return [f"{MANIFEST}: missing"]
    listed = {}
    for line in files[MANIFEST].decode("utf-8").splitlines():
        digest, _, path = line.partition("  ")
        listed[path] = digest
    problems = [f"{path}: in the package, not in {MANIFEST}" for path in sorted(set(files) - set(listed) - {MANIFEST})]
    problems += [f"{path}: in {MANIFEST}, not in the package" for path in sorted(set(listed) - set(files))]
    for path in sorted(set(listed) & set(files)):
        if hashlib.sha256(files[path]).hexdigest() != listed[path]:
            problems.append(f"{path}: its SHA-256 differs from {MANIFEST}")
    return problems


# --- reading and writing the archives -----------------------------------------------------------------------------

def source_date() -> int:
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch:
        return int(epoch)
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%ct"], cwd=REPO, capture_output=True, text=True,
                             check=True, **quiet()).stdout.strip()
        return int(out)
    except (OSError, subprocess.CalledProcessError, ValueError):
        return 315532800  # 1980-01-01, the earliest time a zip holds


def is_executable(path: str) -> bool:
    return "/" not in path and path in ("verity-server", "verity-dbtool")


def write_archive(target: Path, stem: str, kind: str, files: dict[str, bytes], when: int) -> None:
    """`files` under the folder `stem`, sorted, with one timestamp and fixed permissions."""
    if kind == "zip":
        stamp = time.gmtime(max(when, 315532800))[:6]
        with zipfile.ZipFile(target, "w") as archive:
            for path in sorted(files):
                info = zipfile.ZipInfo(f"{stem}/{path}", date_time=stamp)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3  # unix, so the permissions below are read
                info.external_attr = (0o100644 << 16)
                archive.writestr(info, files[path], compresslevel=9)
        return
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as archive:
        folders = sorted({str(PurePosixPath(stem, path).parent) for path in files} | {stem})
        for folder in folders:
            info = tarfile.TarInfo(folder)
            info.type, info.mode, info.mtime = tarfile.DIRTYPE, 0o755, when
            archive.addfile(info)
        for path in sorted(files):
            info = tarfile.TarInfo(f"{stem}/{path}")
            info.size, info.mtime = len(files[path]), when
            info.mode = 0o755 if is_executable(path) else 0o644
            archive.addfile(info, io.BytesIO(files[path]))
    with open(target, "wb") as out, gzip.GzipFile(filename="", mode="wb", fileobj=out, mtime=0,
                                                  compresslevel=9) as packed:
        packed.write(raw.getvalue())


def read_archive(path: Path, stem: str, scratch: Path) -> dict[str, bytes]:
    """Unpacks `path` into `scratch` (a new, empty folder) and reads every file back, relative to the top folder.
    An entry outside the top folder, a link or a device is a problem, not something to follow."""
    if path.name.endswith(".zip"):
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                check_entry(name, stem)
            archive.extractall(scratch)
    else:
        with tarfile.open(path, "r:gz") as archive:
            for member in archive.getmembers():
                check_entry(member.name, stem)
                if not (member.isfile() or member.isdir()):
                    raise ReleaseError(f"{path.name}: {member.name} is not a plain file or folder")
            archive.extractall(scratch, filter="data")
    top = scratch / stem
    files = {}
    for file in sorted(top.rglob("*")):
        if file.is_file():
            files[file.relative_to(top).as_posix()] = file.read_bytes()
    return files


def check_entry(name: str, stem: str) -> None:
    pure = PurePosixPath(name)
    if pure.is_absolute() or ".." in pure.parts or pure.parts[0] != stem:
        raise ReleaseError(f"{name}: outside the package's folder {stem}/")


def verify(path: Path, package: Package, ver: str) -> list[str]:
    """Unpacks a package into a scratch folder and checks its name, its allow-list and deny-list, its manifest, and
    that its VERSION is `ver`."""
    expected = package_file(ver, package)
    if path.name != expected:
        return [f"{path.name}: expected the name {expected}"]
    with tempfile.TemporaryDirectory(prefix="verity-release-") as scratch:
        files = read_archive(path, package_stem(ver, package), Path(scratch))
    problems = check_files(package, files, ver) + check_manifest(files)
    if files.get("VERSION", b"").decode("utf-8").strip() != ver:
        problems.append(f"VERSION: not {ver}")
    return [f"{path.name}: {problem}" for problem in problems]


# --- building --------------------------------------------------------------------------------------------------------

def quiet() -> dict:
    if IS_WINDOWS:
        return {"creationflags": getattr(subprocess, "IDLE_PRIORITY_CLASS", 0x40)
                | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {"preexec_fn": lambda: os.nice(19)}  # noqa: PLW1509 - nice before exec is the point


def run(cmd: list[str], env: dict | None = None) -> None:
    print("$ " + " ".join(cmd), flush=True)
    code = subprocess.run(cmd, cwd=REPO, env=env, stdin=subprocess.DEVNULL, **quiet()).returncode
    if code:
        raise ReleaseError(f"failed ({code}): {' '.join(cmd)}")


def msvc_environment() -> dict:
    env = dict(os.environ)
    if not IS_WINDOWS or "VCINSTALLDIR" in env:
        return env
    program_files = Path(env.get("ProgramFiles(x86)", "C:/Program Files (x86)"))
    vswhere = program_files / "Microsoft Visual Studio/Installer/vswhere.exe"
    if not vswhere.exists():
        raise ReleaseError("Visual Studio not found (vswhere.exe missing)")
    install = subprocess.run([str(vswhere), "-latest", "-products", "*", "-property", "installationPath"],
                             capture_output=True, text=True, check=True, **quiet()).stdout.strip()
    vcvars = Path(install) / "VC/Auxiliary/Build/vcvars64.bat"
    dump = subprocess.run(f'cmd /d /c ""{vcvars}" >nul && set"', capture_output=True, text=True, check=True,
                          **quiet()).stdout
    for line in dump.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            env[key] = value
    return env


def build_windows() -> None:
    env = msvc_environment()
    run(["cmake", "--preset", "windows-clang-release"], env)
    run(["cmake", "--build", "--preset", "windows-clang-release", "--target", "verity-server", "verity-dbtool"], env)


def build_web() -> None:
    for client in ("0.0.28", "0.3.29k"):
        run([sys.executable, "-I", str(REPO / "client" / "tools" / "build.py"), "web", "--config", "Release",
             "--operator", "--client", client])


def build_fontgen() -> None:
    run([sys.executable, "-I", str(REPO / "client" / "tools" / "build.py"), "native", "--config", "Release",
         "--target", "verity_fontgen"])


def draw_fonts() -> dict[str, bytes]:
    """The client's faces from the free fonts (tools/release/fonts.py), drawn afresh into out/release-fonts."""
    run([sys.executable, "-I", str(REPO / "tools" / "release" / "fonts.py"), str(FREE_FONTS), "--fontgen",
         str(FONTGEN)])
    return {f"fonts/{path.relative_to(FREE_FONTS).as_posix()}": path.read_bytes()
            for path in sorted(FREE_FONTS.rglob("*")) if path.is_file()}


def music_licence() -> bytes:
    """The music bank's licence text at soundfont.py's pinned commit (kept in out/release-cache), so the tools
    package's asset step needs no download for it."""
    sys.path.insert(0, str(REPO / "client" / "tools"))
    import soundfont  # noqa: PLC0415 - the asset step's own module, for its pins

    cached = REPO / "out" / "release-cache" / soundfont.LICENSE_NAME
    if cached.is_file() and hashlib.sha256(cached.read_bytes()).hexdigest() == soundfont.LICENSE_SHA256:
        return cached.read_bytes()
    data = soundfont.fetch(soundfont.LICENSE_URL, soundfont.LICENSE_SHA256)
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(data)
    return data


def tools_files(ver: str, fonts: dict[str, bytes]) -> dict[str, bytes]:
    files = common_files(ver, REPO / "tools" / "release" / "tools" / "QUICKSTART.md")
    for name in ("assets.py", "egfpatch.py", "soundfont.py", "startup-assets.json", "startup-assets-0.3.29k.json"):
        files[name] = read(REPO / "client" / "tools" / name)
    for name in TOOLS_SINCE_1_3:
        files[name] = read(REPO / "client" / "tools" / name)
    files[GUIDE] = read(REPO / "docs" / GUIDE)
    files["LICENSE-GeneralUser-GS.txt"] = music_licence()
    files.update(fonts)
    return files


def check_fonts(files: dict[str, bytes], drawn: dict[str, bytes]) -> list[str]:
    """Every .eofont in a package must be one this run drew from the free fonts, byte for byte."""
    return [f"{path}: a font this run did not draw from the free fonts" for path, data in sorted(files.items())
            if path.endswith(".eofont") and drawn.get(path) != data]


def build_linux() -> None:
    if shutil.which("docker") is None:
        raise ReleaseError("docker not found: install Docker for the Linux package, or pass --no-linux")
    if LINUX_BUILD.exists():
        shutil.rmtree(LINUX_BUILD)
    run(["docker", "build", "-f", "server/docker/Dockerfile", "--build-arg", f"JOBS={DOCKER_JOBS}", "--target",
         "release-bin", "--output", f"type=local,dest={LINUX_BUILD}", "."])


# --- staging ---------------------------------------------------------------------------------------------------------

def read(path: Path) -> bytes:
    if not path.is_file():
        raise ReleaseError(f"{path}: not built (run without --no-build)")
    return path.read_bytes()


def common_files(ver: str, quickstart: Path) -> dict[str, bytes]:
    files = {"QUICKSTART.md": read(quickstart), "CHANGELOG.md": read(REPO / "CHANGELOG.md"),
             "VERSION": f"{ver}\n".encode()}
    for pattern in ROOT_NOTICES:
        for notice in sorted(REPO.glob(pattern)):
            if notice.is_file():
                files[notice.name] = notice.read_bytes()
    return files


def changelog_has(ver: str) -> bool:
    text = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    return any(line.strip() == f"## {ver}" for line in text.splitlines())


def preset_files(names: tuple[str, ...]) -> dict[str, bytes]:
    """The presets' files of these names (presets/VERSION/NAME), those that exist."""
    files = {}
    for ver in PRESET_VERSIONS:
        for name in names:
            path = PRESETS / ver / name
            if path.is_file():
                files[f"presets/{ver}/{name}"] = path.read_bytes()
    return files


def server_files(ver: str, binaries: dict[str, Path], docker: bool = False) -> dict[str, bytes]:
    """`docker`: the Linux tarball, which from 1.3.0 also holds the Compose stack for its programs (DOCKER_LAYOUT)."""
    files = common_files(ver, REPO / "tools" / "release" / "server" / "QUICKSTART.md")
    if docker and version_key(ver) >= version_key("1.3.0"):
        for packed, name in DOCKER_LAYOUT.items():
            path = DOCKER_SOURCE / name
            if not path.is_file():
                raise ReleaseError(f"{path}: missing (the Linux tarball's Docker files come from server/docker/)")
            files[packed] = path.read_bytes()
    files.update(preset_files(PRESET_SERVER + (PRESET_README,)))
    files[GUIDE] = read(REPO / "docs" / GUIDE)
    files["config/verity.example.ini"] = read(REPO / "server" / "config" / "verity.example.ini")
    for schema in ("schema.sqlite.sql", "schema.mysql.sql"):
        files[f"sql/{schema}"] = read(REPO / "server" / "sql" / schema)
    for name, path in binaries.items():
        files[name] = read(path)
    return files


def check_windows_version(ver: str) -> None:
    """The built server and dbtool print VERSION (they read it at configure time)."""
    for exe in ("verity-server.exe", "verity-dbtool.exe"):
        out = subprocess.run([str(WINDOWS_BUILD / exe), "--version"], capture_output=True, text=True, timeout=60,
                             stdin=subprocess.DEVNULL, **quiet()).stdout.strip()
        if out != f"{exe[:-4]} {ver}":
            raise ReleaseError(f"{exe} --version printed {out!r}, not {exe[:-4]} {ver}: rebuild it")


def check_linux_version(ver: str) -> None:
    for name in ("verity-server", "verity-dbtool"):
        if f"{ver}".encode() + b"\0" not in read(LINUX_BUILD / name):
            raise ReleaseError(f"{name} (Linux) does not carry the version {ver}: rebuild it")


def web_files(ver: str) -> dict[str, bytes]:
    files = common_files(ver, REPO / "tools" / "release" / "web" / "QUICKSTART.md")
    files["examples/setup.ini"] = read(REPO / "tools" / "release" / "web" / "setup.ini")
    files.update(preset_files(PRESET_SITE + (PRESET_README,)))
    files.update(site_files(ver, "site", WEB_BUILD, "verity_client", "0.0.28"))
    files.update(site_files(ver, SITE_0329K, WEB_BUILD_0329K, "verity_client-0.3.29k", "0.3.29k"))
    return files


def site_files(ver: str, folder: str, build: Path, program: str, client: str) -> dict[str, bytes]:
    """One client's page from its operator build, as the package's FOLDER/: checked to be that build of VERSION, of
    that client (its verity-site.json), and without test hooks."""
    names = ["index.html", f"{program}.js", f"{program}.wasm", "verity-site.json", "verity-version.json"]
    names += sorted(path.name for path in build.glob("verity-*.js"))
    if version_key(ver) >= version_key("1.3.0"):
        names += PAGE_ICONS
    files = {f"{folder}/{name}": read(build / name) for name in names}
    stamped = json.loads(files[f"{folder}/verity-version.json"])
    if stamped.get("version") != ver:
        raise ReleaseError(f"{folder}'s verity-version.json says {stamped.get('version')!r}, not {ver}: rebuild it")
    if b"verityTestHooks = false" not in files[f"{folder}/verity-build.js"]:
        raise ReleaseError(f"{folder} is not the operator release (verity-build.js keeps test hooks)")
    site = json.loads(files[f"{folder}/verity-site.json"])
    if site.get("client", {}).get("version", "0.0.28") != client:
        raise ReleaseError(f"{folder}'s verity-site.json does not load the {client} client")
    return files


def pack(out: Path, ver: str, key: str, files: dict[str, bytes], when: int,
         fonts: dict[str, bytes] | None = None) -> Path:
    """`fonts`: the faces this run drew; any other .eofont stops the packing."""
    package = PACKAGES[key]
    files = {path: data for path, data in files.items() if path != MANIFEST}
    files[MANIFEST] = manifest_text(files).encode()
    problems = check_files(package, files, ver) + check_fonts(files, fonts or {})
    if problems:
        raise ReleaseError(f"{package.name}: refusing to pack:\n  " + "\n  ".join(problems))
    target = out / package_file(ver, package)
    write_archive(target, package_stem(ver, package), package.archive, files, when)
    problems = verify(target, package, ver)
    if problems:
        target.unlink()
        raise ReleaseError("the package failed its own check:\n  " + "\n  ".join(problems))
    print(f"packed {target.name}: {len(files)} files, {target.stat().st_size} bytes", flush=True)
    return target


def write_sums(out: Path, targets: list[Path]) -> None:
    lines = [f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}" for path in sorted(targets)]
    (out / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def package_for(path: Path, ver: str) -> Package:
    for package in PACKAGES.values():
        if path.name == package_file(ver, package):
            return package
    raise ReleaseError(f"{path.name}: not a {PROJECT} {ver} package name")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=REPO / "out" / "release")
    parser.add_argument("--no-build", action="store_true")
    parser.add_argument("--no-linux", action="store_true")
    parser.add_argument("--verify", nargs="+", type=Path)
    args = parser.parse_args(argv)
    try:
        ver = version()
        if args.verify:
            problems = [problem for path in args.verify for problem in verify(path, package_for(path, ver), ver)]
            for problem in problems:
                print(problem)
            print("release: verify FAILED" if problems else f"release: {len(args.verify)} package(s) verified")
            return 1 if problems else 0
        if not changelog_has(ver):
            raise ReleaseError(f"CHANGELOG.md has no '## {ver}' entry")
        if not args.no_build:
            build_windows()
            build_web()
            build_fontgen()
            if not args.no_linux:
                build_linux()
        check_windows_version(ver)
        if not args.no_linux:
            check_linux_version(ver)
        when = source_date()
        args.out.mkdir(parents=True, exist_ok=True)
        for stale in args.out.glob(f"{PROJECT}-*"):
            stale.unlink()
        targets = [pack(args.out, ver, "windows", server_files(ver, {
            "verity-server.exe": WINDOWS_BUILD / "verity-server.exe",
            "verity-dbtool.exe": WINDOWS_BUILD / "verity-dbtool.exe"}), when)]
        if not args.no_linux:
            targets.append(pack(args.out, ver, "linux", server_files(ver, {
                "verity-server": LINUX_BUILD / "verity-server", "verity-dbtool": LINUX_BUILD / "verity-dbtool"},
                docker=True), when))
        targets.append(pack(args.out, ver, "web", web_files(ver), when))
        fonts = draw_fonts()
        targets.append(pack(args.out, ver, "tools", tools_files(ver, fonts), when, fonts))
        write_sums(args.out, targets)
        print(f"release: {ver} in {args.out}" + (" (no Linux package: --no-linux)" if args.no_linux else ""))
        return 0
    except ReleaseError as error:
        print(f"release: FAILED: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
