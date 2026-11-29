"""Asset step: puts the user's own 0.0.28 data and the GDI fonts into the gitignored assets/ folder.

Usage: python -I client/tools/assets.py [--from DIR] [--out DIR] [--fonts DIR]
                                       [--text-quality nonantialiased|antialiased|cleartype]
                                       [--server HOST:PORT | --site-server HOST:PORT] [--fonts-only]
                                       [--manifest-only] [--map-index DIR] [--music-bank FILE]
                                       [--overlay DIR]

It is also the operator's asset step: the release's tools package (tools/release.py) holds this script, soundfont.py,
startup-assets.json and a fonts/ folder, and runs on Windows, Linux or macOS with Python 3.10+ alone.

--from        the folder holding the original client's data folders (default: VERITY_GAME_DATA's GameClient/src,
              VERITY_GAME_DATA being a folder laid out as the 0.0.28 archive; one of the two is required).
              The files are copied unchanged: FileController::VerifyFiles checks them at start-up.
--out DIR     the assets folder to fill (default: the repository's assets/); a site serves it as assets/ beside
              index.html.
--fonts DIR   copies the faces in DIR (.eofont files, with their licences) instead of drawing them with
              verity_fontgen. The default is the fonts/ folder beside this script when there is one (the tools
              package's: the client's faces drawn from freely licensed fonts, tools/release/fonts.py); otherwise the
              fonts are drawn from this machine's own (Windows only).
--text-quality  GDI's lfQuality for the TrueType faces (docs/client/SEMANTICS.md #18); default nonantialiased.
--server      rewrites only the Host= and Port= lines of assets/config/setup.ini, for the local verity-server
              (the shipped file points at the official server). HOST:PORT is the server's WebSocket listener,
              ws_bind:ws_port in its config/verity.ini: the browser build opens ws://HOST:PORT/PATH (wss:// on an https
              page; PATH from verity-site.json, "/" shipped, the server's ws_path),
              the native build a TCP socket to the same pair (tcp_port then). Loopback only; never port 8078.
              The e2e harness (tests/e2e/client.mjs --server) serves its own copy and leaves this file alone.
--site-server HOST:PORT  the same two lines for an operator's site: HOST a DNS name or an IPv4 address, PORT the
              one the page dials (443 behind an https proxy, or the server's ws_port); never port 8078.

--manifest-only  only the manifest and the compressed copies (after the data changed).
--version     the archived client the assets are for: 0.0.28 (the default, everything as in 1.0.0) or 0.3.29k
              (docs/VERSIONS_PLAN.md), whose default --out is the repository's assets-0.3.29k/.
--update DIR  with --version 0.3.29k: the 0.3.29K release folder (default VERITY_GAME_DATA_03). The 0.3 releases
              shipped no graphics libraries: --from gives the 0.0.28 data they update, and DIR adds the release's own
              files (gfx/gfx026.egf and gfx/themes/, data/dat013.edf, the sfx/client, ctrl, effect and instr
              folders) and its gfx-update/LLL-IIIII.bmp bitmaps, which are written into the copied libraries
              (client/tools/egfpatch.py) as the release's updater did. No program of the release is run. Each
              release's set holds every earlier one's bitmaps (0.3.29K's holds all of 0.3X's, four of them redrawn),
              so the K folder alone is enough; --update may still be given more than once, applied in order.
--map-index DIR  writes assets/verity/map-index.json from the server's map files in DIR (its maps/ folder; the
              client ships only a few maps, the server sends the rest when a player first warps there): per map, the
              maps its warps lead to and the bitmaps its tiles draw, by graphics library. The page fetches the
              bitmaps of the maps the current one warps to at low priority (docs/client/ADAPTATIONS.md, A013), so
              most warps find them already here. A hint only: a map the server has changed since costs a fetch.
--overlay DIR  a world's client pubs and maps, laid over the copied data (the world import's client-overlay/ folder,
              verity_worldtool.py import; docs/server/EOSERV_IMPORT.md 4.3): DIR/pub/'s parts and DIR/maps/'s maps
              replace the client's. A pub kind the overlay has keeps only the overlay's parts, and maps/ keeps only
              the overlay's maps, so the site carries the server's world byte for byte and no browser downloads it
              from the game server (`verity_worldtool.py verify --server SERVER --site ASSETS` checks that). Without
              --map-index, the map index is made from DIR/maps/.
--music-bank FILE  a local copy of the music's SoundFont, GeneralUser GS at the commit client/tools/soundfont.py
              pins (checked by its SHA-256); without it the bank is downloaded once. Either way it is cut to the
              presets and keys the game's .mid files can reach and written, with its licence, to assets/verity/music/
              (lazy: fetched when the music first plays; docs/client/ADAPTATIONS.md, DirectMusic).

The manifest (assets/verity/manifest.json) lists every file with its size and content hash, and marks the ones the
platform fetches on first use ("lazy": graphics, sounds, music) instead of at start-up
(docs/client/ARCHITECTURE.md, asset loading). Each file that compresses gets FILE.br and FILE.gz beside it, which
a static server sends for Accept-Encoding br or gzip (Content-Encoding); they are rewritten only when older than
the file. Brotli needs the `brotli` Python package; without it only .gz is written.

Start-up packs: client/tools/startup-assets.json (written by client/tools/learn_startup.py from a measured
session) lists, per stage ("menu": before the menu is up; "game": from the menu into the game), the bitmaps and lazy
files the original asks for, in order. Each stage becomes one file, assets/verity/startup/STAGE.pack (each bitmap's
bitmap and each lazy file), so the page fetches a stage's whole set in one
request instead of one round trip per read; the manifest's "startup" says where each item is. A start-up pack
holds the items' plain bytes and is sent compressed whole (brotli at its best quality: a fifth smaller than the
items compressed one by one).

In the repository the fonts come from verity_fontgen (built by `build.py native`), which draws every glyph through
GDI on this machine; nothing here is committed. Runs at Idle priority, like build.py.
"""

import argparse
import gzip
import hashlib
import json
import os
import re
import struct
import zlib
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I leaves the script's folder off the path
import soundfont  # noqa: E402  (the music bank: client/tools/soundfont.py)

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ASSETS = os.path.join(REPO, "assets")
# The client's data folders when --from is not given: VERITY_GAME_DATA/GameClient/src (the 0.0.28 archive's layout).
GAME_DATA = os.environ.get("VERITY_GAME_DATA")
DEFAULT_SOURCE = os.path.join(GAME_DATA, "GameClient", "src") if GAME_DATA else None
DATA_FOLDERS = ["gfx", "sfx", "mfx", "jbox", "data", "pub", "maps", "help", "screen", "config"]
FONT_FOLDER = os.path.join(ASSETS, "verity", "fonts")
# The tools package's faces, beside this script (tools/release.py); absent in the repository.
PACKAGED_FONTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
MANIFEST_PATH = "verity/manifest.json"
# The browser never downloads a graphics library itself: each bitmap is compressed on its own (deflate-raw, which
# browsers inflate with DecompressionStream) into the library's pack, and the index says where each lies, so the
# page fetches one bitmap with an HTTP Range request, or the whole pack (docs/client/ARCHITECTURE.md, asset loading).
EGF_INDEX_PATH = "verity/egf-index.json"
STARTUP_LIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "startup-assets.json")
# The archived clients the assets can be made for (docs/VERSIONS_PLAN.md); 0.0.28 is the default and 1.0.0's.
VERSIONS = ("0.0.28", "0.3.29k")
# What a 0.3 release folder adds to the 0.0.28 data, besides its graphics updates.
UPDATE_FOLDERS = ("gfx", "data", "sfx")
UPDATE_BITMAPS = "gfx-update"
UPDATE_SOURCE = os.environ.get("VERITY_GAME_DATA_03")
STARTUP_FOLDER = "verity/startup"
MAP_INDEX_PATH = "verity/map-index.json"
# A map file's tile layers in file order (MapController::LoadMap), each with the graphics library its graphics come
# from (GfxLibrary_*: 3 map tiles, 4 objects, 5 masks, 6 walls, 7 tops, 22 shadows); a graphic's bitmap is its id + 100.
MAP_LAYER_LIBRARIES = [3, 4, 5, 6, 6, 7, 3, 22, 5]
MAP_TILE_LIBRARY = 3
PACK_FOLDER = "verity/egf"
RT_BITMAP = 2
FONTGEN = os.path.join(REPO, "build", "client-native-debug", "verity_fontgen.exe")
FORBIDDEN_PORT = 8078
# Fetched by the platform the first time the game opens them (LoadLibrary, the sound and music loaders); everything
# else is downloaded before main starts: what the game itself reads with the C library, and the fonts, which the
# platform reads all at start-up (one request each would cost a round trip each).
LAZY_FOLDERS = ("gfx/", "sfx/", "mfx/", "jbox/", "verity/music/")
COMPRESSED_SUFFIXES = (".br", ".gz")
MIN_COMPRESS_BYTES = 1024
MIN_SAVING = 0.10  # a copy that saves less than this is not written
LOOPBACK = {"127.0.0.1", "localhost"}
# A site's host: a DNS name (labels of letters, digits and inner hyphens) or a dotted IPv4 address.
SITE_HOST = re.compile(r"^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}"
                       r"[A-Za-z0-9])?)*$")


def use_folder(folder):
    """Every step writes under `folder` instead of the repository's assets/."""
    global ASSETS, FONT_FOLDER
    ASSETS = os.path.abspath(folder)
    FONT_FOLDER = os.path.join(ASSETS, "verity", "fonts")
    soundfont.ASSETS = ASSETS
    soundfont.OUT = os.path.join(ASSETS, "verity", "music")


def lower_own_priority():
    if os.name == "nt":
        import ctypes
        idle_priority_class = 0x40
        kernel32 = ctypes.windll.kernel32
        # The pseudo-handle is pointer-sized: ctypes' default int would truncate it on a 64-bit Python.
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), idle_priority_class)
    else:
        os.nice(19)


def copy_data(source):
    copied = 0
    for folder in DATA_FOLDERS:
        src = os.path.join(source, folder)
        if not os.path.isdir(src):
            sys.exit(f"missing data folder: {src}")
        dst = os.path.join(ASSETS, folder)
        for root, _dirs, files in os.walk(src):
            rel = os.path.relpath(root, src)
            out = os.path.normpath(os.path.join(dst, rel))
            os.makedirs(out, exist_ok=True)
            for name in files:
                target = os.path.join(out, name)
                origin = os.path.join(root, name)
                if os.path.exists(target) and os.path.getsize(target) == os.path.getsize(origin) and \
                        os.path.getmtime(target) >= os.path.getmtime(origin):
                    continue
                shutil.copy2(origin, target)
                copied += 1
    print(f"data: {copied} files copied into {ASSETS}")


def apply_update(update):
    """A 0.3 release folder over the copied 0.0.28 data: its own files copied in, then its graphics updates written
    into the copied libraries (egfpatch.py). Only files are read from the folder; nothing in it is run."""
    import egfpatch  # noqa: PLC0415  (client/tools/egfpatch.py; only a 0.3 run needs it)

    if not os.path.isdir(os.path.join(update, UPDATE_BITMAPS)):
        sys.exit(f"not a 0.3 release folder (no {UPDATE_BITMAPS}/): {update}")
    copied = 0
    for folder in UPDATE_FOLDERS:
        src = os.path.join(update, folder)
        if not os.path.isdir(src):
            continue
        for root, _dirs, files in os.walk(src):
            out = os.path.normpath(os.path.join(ASSETS, folder, os.path.relpath(root, src)))
            os.makedirs(out, exist_ok=True)
            for name in files:
                if name.lower().endswith((".exe", ".dll")):
                    continue
                shutil.copy2(os.path.join(root, name), os.path.join(out, name))
                copied += 1
    patched = 0
    for library, bitmaps in sorted(egfpatch.updates_in(os.path.join(update, UPDATE_BITMAPS)).items()):
        path = os.path.join(ASSETS, "gfx", f"gfx{library:03d}.egf")
        if not os.path.exists(path):
            sys.exit(f"the update writes into gfx{library:03d}.egf, which --from does not have")
        with open(path, "rb") as handle:
            data = egfpatch.patch_library(handle.read(), bitmaps)
        with open(path, "wb") as handle:
            handle.write(data)
        patched += len(bitmaps)
    print(f"update: {copied} files copied, {patched} bitmaps written into the libraries")


# The client pubs' part files (pub/dat001.eif, dtn001.enf, dsl001.esf, dat001.ecf and their later parts), by kind.
PUB_PART = re.compile(r"^(dat|dtn|dsl)(\d{3})\.(eif|enf|esf|ecf)$", re.IGNORECASE)
PUB_KINDS = {("dat", "eif"), ("dtn", "enf"), ("dsl", "esf"), ("dat", "ecf")}


def pub_kind(name):
    match = PUB_PART.match(name)
    if not match or (match.group(1).lower(), match.group(3).lower()) not in PUB_KINDS:
        return None
    return match.group(3).lower()


def remove_with_copies(path):
    """A file and the compressed copies beside it (write_manifest writes FILE.br and FILE.gz)."""
    for each in (path,) + tuple(path + suffix for suffix in COMPRESSED_SUFFIXES):
        if os.path.exists(each):
            os.remove(each)


def apply_overlay(overlay):
    """The world's client pubs and maps over the copied data (--overlay). Each file is copied with a new time, so the
    compressed copies are written again; a part of a kind the overlay has, or a map, that the overlay lacks is
    removed with its copies."""
    pub_src, maps_src = os.path.join(overlay, "pub"), os.path.join(overlay, "maps")
    if not os.path.isdir(pub_src) and not os.path.isdir(maps_src):
        sys.exit(f"not a client overlay (no pub/ or maps/): {overlay}")
    copied = removed = 0
    for folder, wanted in (("pub", pub_kind), ("maps", lambda name: "emf" if name.lower().endswith(".emf") else None)):
        src = os.path.join(overlay, folder)
        names = sorted(n for n in os.listdir(src) if wanted(n)) if os.path.isdir(src) else []
        kinds = {wanted(n) for n in names}
        dst = os.path.join(ASSETS, folder)
        os.makedirs(dst, exist_ok=True)
        keep = {n.lower() for n in names}
        for name in sorted(os.listdir(dst)):
            if wanted(name) in kinds and name not in names:  # not in the overlay, or another spelling of its name
                remove_with_copies(os.path.join(dst, name))
                removed += name.lower() not in keep
        for name in names:
            target = os.path.join(dst, name)
            remove_with_copies(target)
            shutil.copyfile(os.path.join(src, name), target)
            copied += 1
    print(f"overlay: {copied} files laid over the data, {removed} removed")


def make_fonts(quality):
    if not os.path.isfile(FONTGEN):
        sys.exit(f"{FONTGEN} not found: run `python -I client/tools/build.py native --target verity_fontgen` first")
    flags = (subprocess.CREATE_NO_WINDOW | 0x40) if os.name == "nt" else 0  # 0x40: IDLE_PRIORITY_CLASS
    result = subprocess.run([FONTGEN, FONT_FOLDER, quality], capture_output=True, text=True, creationflags=flags,
                            check=False)
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    if result.returncode != 0:
        sys.exit(f"verity_fontgen failed with exit code {result.returncode}")


def copy_fonts(folder):
    """The faces in `folder` (.eofont files and their licences) in place of the ones drawn here."""
    names = sorted(os.listdir(folder))
    if not any(name.endswith(".eofont") for name in names):
        sys.exit(f"{folder}: no .eofont files")
    os.makedirs(FONT_FOLDER, exist_ok=True)
    for name in os.listdir(FONT_FOLDER):
        if not name.endswith(COMPRESSED_SUFFIXES):
            os.remove(os.path.join(FONT_FOLDER, name))
    for name in names:
        if os.path.isfile(os.path.join(folder, name)):
            shutil.copyfile(os.path.join(folder, name), os.path.join(FONT_FOLDER, name))
    print(f"fonts: {sum(name.endswith('.eofont') for name in names)} faces copied from {folder}")


def site_address(server):
    host, _, port_text = server.rpartition(":")
    if not SITE_HOST.match(host) or not port_text.isdigit():
        sys.exit("--site-server must be HOST:PORT, HOST a DNS name or an IPv4 address")
    port = int(port_text)
    if port == FORBIDDEN_PORT or not 1 <= port <= 65535:
        sys.exit(f"--site-server: the port must be 1-65535 and not {FORBIDDEN_PORT}")
    return host, port


def point_at_server(server, site=False):
    if site:
        host, port = site_address(server)
    else:
        host, _, port_text = server.rpartition(":")
        port = int(port_text)
        if host not in LOOPBACK or port == FORBIDDEN_PORT or not 1024 <= port <= 65535:
            sys.exit(f"--server must be a loopback host and a high port other than {FORBIDDEN_PORT}")
    path = os.path.join(ASSETS, "config", "setup.ini")
    with open(path, "rb") as file:
        lines = file.read().split(b"\n")
    for i, line in enumerate(lines):
        ending = b"\r" if line.endswith(b"\r") else b""
        if line.startswith(b"Host="):
            lines[i] = b"Host=" + host.encode("ascii") + ending
        elif line.startswith(b"Port="):
            lines[i] = b"Port=" + str(port).encode("ascii") + ending
    with open(path, "wb") as file:
        file.write(b"\n".join(lines))
    print(f"config/setup.ini: Host={host} Port={port}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="source", default=DEFAULT_SOURCE)
    parser.add_argument("--out", default=None)
    parser.add_argument("--fonts", default=None)
    parser.add_argument("--text-quality", default="nonantialiased",
                        choices=["nonantialiased", "antialiased", "cleartype"])
    server = parser.add_mutually_exclusive_group()
    server.add_argument("--server", default=None)
    server.add_argument("--site-server", default=None)
    parser.add_argument("--fonts-only", action="store_true")
    parser.add_argument("--manifest-only", action="store_true")
    parser.add_argument("--map-index", default=None)
    parser.add_argument("--music-bank", default=None)
    parser.add_argument("--version", choices=VERSIONS, default="0.0.28")
    parser.add_argument("--update", action="append", default=None)
    parser.add_argument("--overlay", default=None)
    args = parser.parse_args()
    if args.version == "0.0.28" and args.update is not None:
        sys.exit("--update is for --version 0.3.29k")
    if args.update is None and UPDATE_SOURCE:
        args.update = [UPDATE_SOURCE]
    if args.version != "0.0.28":
        if not (args.update or args.fonts_only or args.manifest_only):
            sys.exit("--version 0.3.29k needs --update <the 0.3.29K release folder> (or VERITY_GAME_DATA_03)")
        args.out = args.out or os.path.join(REPO, f"assets-{args.version}")
        # Each version's start-up list is learned from its own client (learn_startup.py); none yet means no packs.
        global STARTUP_LIST  # noqa: PLW0603
        STARTUP_LIST = os.path.join(os.path.dirname(STARTUP_LIST), f"startup-assets-{args.version}.json")
    if args.site_server:
        site_address(args.site_server)  # a wrong address stops the run before anything is copied
    if args.source is None and not (args.fonts_only or args.manifest_only):
        sys.exit("pass --from <the 0.0.28 client folder> (or set VERITY_GAME_DATA to a folder laid out as the 0.0.28 "
                 "archive)")
    if args.out:
        use_folder(args.out)
    fonts = args.fonts or (PACKAGED_FONTS if os.path.isdir(PACKAGED_FONTS) else None)
    lower_own_priority()
    if args.overlay and not os.path.isdir(args.overlay):
        sys.exit(f"--overlay {args.overlay} is not a folder")
    map_index = args.map_index or (os.path.join(args.overlay, "maps") if args.overlay else None)
    if map_index:
        write_map_index(map_index)
    if args.manifest_only:
        write_manifest()
        return
    if not args.fonts_only:
        copy_data(args.source)
        if args.version != "0.0.28":
            for update in args.update:
                apply_update(update)
        if args.overlay:
            apply_overlay(args.overlay)
        soundfont.make_bank(args.music_bank, soundfont.OUT)
    if fonts:
        copy_fonts(fonts)
    else:
        make_fonts(args.text_quality)
    if args.server:
        point_at_server(args.server)
    elif args.site_server:
        point_at_server(args.site_server, site=True)
    write_manifest()


def write_compressed(path, data, best=False):
    """FILE.br and FILE.gz beside FILE when they save enough; stale or useless copies are removed. best: brotli at
    quality 11 with a 16 MB window (for the start-up packs, sent at the start of every first visit)."""
    try:
        import brotli  # type: ignore
    except ImportError:
        brotli = None
    encoders = {".gz": lambda raw: gzip.compress(raw, 9, mtime=0)}
    if brotli:
        encoders[".br"] = lambda raw: brotli.compress(raw, quality=11, lgwin=24) if best else brotli.compress(
            raw, quality=9)
    written = {}
    for suffix in COMPRESSED_SUFFIXES:
        target = path + suffix
        encode = encoders.get(suffix)
        if not encode or len(data) < MIN_COMPRESS_BYTES:
            if os.path.exists(target):
                os.remove(target)
            continue
        if os.path.exists(target) and os.path.getmtime(target) >= os.path.getmtime(path):
            written[suffix] = os.path.getsize(target)
            continue
        packed = encode(data)
        if len(packed) > len(data) * (1 - MIN_SAVING):
            if os.path.exists(target):
                os.remove(target)
            continue
        with open(target, "wb") as handle:
            handle.write(packed)
        written[suffix] = len(packed)
    return written


def bitmap_resources(data):
    """[(id, file offset, size)] of a PE file's RT_BITMAP resources, the first language of each, as FindResource
    picks them (platform/src/res/PeResources.cpp reads the same directory)."""
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    sections = struct.unpack_from("<H", data, pe + 6)[0]
    optional_size = struct.unpack_from("<H", data, pe + 20)[0]
    optional = pe + 24
    magic = struct.unpack_from("<H", data, optional)[0]
    directories = optional + (96 if magic == 0x10B else 112)
    resource_rva = struct.unpack_from("<I", data, directories + 2 * 8)[0]
    table = []
    for index in range(sections):
        at = pe + 24 + optional_size + index * 40
        virtual_size, virtual_address, raw_size, raw_offset = struct.unpack_from("<IIII", data, at + 8)
        table.append((virtual_address, max(virtual_size, raw_size), raw_offset))

    def offset_of(rva):
        for virtual_address, size, raw_offset in table:
            if virtual_address <= rva < virtual_address + size:
                return rva - virtual_address + raw_offset
        raise ValueError(f"rva {rva:#x} in no section")

    base = offset_of(resource_rva)

    def entries(directory):
        named, numbered = struct.unpack_from("<HH", data, directory + 12)
        for index in range(named + numbered):
            yield struct.unpack_from("<II", data, directory + 16 + index * 8)

    found = []
    for type_id, type_target in entries(base):
        if type_id != RT_BITMAP or not type_target & 0x80000000:
            continue
        for resource_id, id_target in entries(base + (type_target & 0x7FFFFFFF)):
            if resource_id & 0x80000000 or not id_target & 0x80000000:
                continue
            for _language, data_target in entries(base + (id_target & 0x7FFFFFFF)):
                data_rva, size = struct.unpack_from("<II", data, base + data_target)
                found.append((resource_id, offset_of(data_rva), size))
                break
    return found


def deflate_raw(data):
    packer = zlib.compressobj(9, zlib.DEFLATED, -15)
    return packer.compress(data) + packer.flush()


def write_egf_packs():
    """assets/verity/egf/gfxNNN.pack per library, and assets/verity/egf-index.json:
    { "gfx/gfxNNN.egf": { "pack": "verity/egf/gfxNNN.pack", "bitmaps": [id, offset, size, raw size, ...] } }."""
    index = {}
    folder = os.path.join(ASSETS, "gfx")
    os.makedirs(os.path.join(ASSETS, PACK_FOLDER), exist_ok=True)
    raw_total = packed_total = 0
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not name.lower().endswith(".egf"):
            continue
        source = os.path.join(folder, name)
        pack_rel = f"{PACK_FOLDER}/{name.rsplit('.', 1)[0]}.pack"
        pack_path = os.path.join(ASSETS, pack_rel)
        with open(source, "rb") as handle:
            data = handle.read()
        flat = []
        chunks = []
        offset = 0
        for resource_id, start, size in bitmap_resources(data):
            packed = deflate_raw(data[start:start + size])
            flat += [resource_id, offset, len(packed), size]
            chunks.append(packed)
            offset += len(packed)
            raw_total += size
        packed_total += offset
        if not (os.path.exists(pack_path) and os.path.getmtime(pack_path) >= os.path.getmtime(source)):
            with open(pack_path, "wb") as handle:
                handle.write(b"".join(chunks))
        index[f"gfx/{name}"] = {"pack": pack_rel, "bitmaps": flat}
    with open(os.path.join(ASSETS, EGF_INDEX_PATH), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(index, handle, separators=(",", ":"))
    print(f"egf packs: {len(index)} libraries, {sum(len(v['bitmaps']) // 4 for v in index.values())} bitmaps, "
          f"{raw_total} bytes as {packed_total}")
    return {entry["pack"] for entry in index.values()}, set(index)


def write_startup_packs(index):
    """assets/verity/startup/STAGE.pack for each stage of the learned list (the items' plain bytes); returns the
    manifest's "startup": { STAGE: { "pack": path, "entries": [[path, bitmap id or -1, offset, size], ...] } }."""
    if not os.path.exists(STARTUP_LIST):
        return {}
    with open(STARTUP_LIST, encoding="utf-8") as handle:
        stages = json.load(handle)["stages"]
    os.makedirs(os.path.join(ASSETS, STARTUP_FOLDER), exist_ok=True)
    pack_bytes = {}
    startup = {}
    for stage, items in stages.items():
        chunks = []
        entries = []
        offset = 0
        for path, bitmap_id in items:
            if bitmap_id is None:
                source = os.path.join(ASSETS, path)
                if not os.path.exists(source):
                    continue
                with open(source, "rb") as handle:
                    raw = handle.read()
                packed = raw
                entries.append([path, -1, offset, len(raw)])
            else:
                library = index.get(path)
                if not library:
                    continue
                flat = library["bitmaps"]
                found = next((i for i in range(0, len(flat), 4) if flat[i] == bitmap_id), None)
                if found is None:
                    continue
                if library["pack"] not in pack_bytes:
                    with open(os.path.join(ASSETS, library["pack"]), "rb") as handle:
                        pack_bytes[library["pack"]] = handle.read()
                start, size, raw_size = flat[found + 1], flat[found + 2], flat[found + 3]
                packed = zlib.decompress(pack_bytes[library["pack"]][start:start + size], -15)
                assert len(packed) == raw_size, (path, bitmap_id)
                entries.append([path, bitmap_id, offset, raw_size])
            chunks.append(packed)
            offset += len(packed)
        rel = f"{STARTUP_FOLDER}/{stage}.pack"
        data = b"".join(chunks)
        target = os.path.join(ASSETS, rel)
        if not (os.path.exists(target) and open(target, "rb").read() == data):
            with open(target, "wb") as handle:
                handle.write(data)
        startup[stage] = {"pack": rel, "entries": entries}
        print(f"startup pack {stage}: {len(entries)} items, {offset} bytes")
    return startup


def decode_number(data):
    """The original's number encoding (Classvalues.h DEFINE_DECODE_NUMBER): low byte first, each byte less 1 a digit
    in base 253, a byte of 254 ends the number."""
    value, scale = 0, 1
    for byte in data:
        if byte == 254:
            break
        value += (byte - 1) * scale
        scale *= 253
    return value


def read_map(data):
    """The maps a map file's warps lead to and its bitmaps by library, as MapController::LoadMap reads the file."""
    if data[:3] != b"EMF":
        return None
    bitmaps = {}

    def add(library, graphic):
        if graphic > 0:
            bitmaps.setdefault(library, set()).add(graphic + 100)

    add(MAP_TILE_LIBRARY, decode_number(data[39:41]))  # the fill tile
    at = 46
    at += 8 * decode_number(data[at:at + 1]) + 1  # a skipped block
    at += 4 * decode_number(data[at:at + 1]) + 1  # doors
    at += 12 * decode_number(data[at:at + 1]) + 1  # chests
    rows = decode_number(data[at:at + 1])  # tile specs
    at += 1
    for _ in range(rows):
        at += 2 + 2 * decode_number(data[at + 1:at + 2])
    warps = set()
    rows = decode_number(data[at:at + 1])
    at += 1
    for _ in range(rows):
        count = decode_number(data[at + 1:at + 2])
        at += 2
        for _ in range(count):
            target = decode_number(data[at + 1:at + 3])
            if target > 0:
                warps.add(target)
            at += 8
    for library in MAP_LAYER_LIBRARIES:
        rows = decode_number(data[at:at + 1])
        at += 1
        for _ in range(rows):
            count = decode_number(data[at + 1:at + 2])
            at += 2
            for _ in range(count):
                add(library, decode_number(data[at + 1:at + 3]))
                at += 3
    return warps, bitmaps


def write_map_index(maps_dir):
    """assets/verity/map-index.json: { map id: { "warps": [map ids], "bitmaps": { library: [bitmap ids] } } }."""
    index = {}
    for name in sorted(os.listdir(maps_dir)):
        stem, ext = os.path.splitext(name)
        if ext.lower() != ".emf" or not stem.isdigit():
            continue
        with open(os.path.join(maps_dir, name), "rb") as handle:
            read = read_map(handle.read())
        if read is None:
            continue
        warps, bitmaps = read
        index[str(int(stem))] = {"warps": sorted(warps),
                                 "bitmaps": {str(lib): sorted(ids) for lib, ids in sorted(bitmaps.items())}}
    os.makedirs(os.path.dirname(os.path.join(ASSETS, MAP_INDEX_PATH)), exist_ok=True)  # a fresh clone has no assets/
    with open(os.path.join(ASSETS, MAP_INDEX_PATH), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(index, handle, separators=(",", ":"))
    print(f"map index: {len(index)} maps from {maps_dir}")


def write_manifest():
    """assets/verity/manifest.json: every file of /game with its size, content hash and whether it is fetched on
    first use (client/web/verity-loader.js), and the compressed copies a static server sends."""
    packs, packed_libraries = write_egf_packs()
    with open(os.path.join(ASSETS, EGF_INDEX_PATH), encoding="utf-8") as handle:
        startup = write_startup_packs(json.load(handle))
    startup_packs = {stage["pack"] for stage in startup.values()}
    files = []
    totals = {"raw": 0, ".br": 0, ".gz": 0}
    for root, _dirs, names in os.walk(ASSETS):
        for name in names:
            path = os.path.join(root, name)
            rel = os.path.relpath(path, ASSETS).replace(os.sep, "/")
            if rel == MANIFEST_PATH or rel.endswith(COMPRESSED_SUFFIXES):
                continue
            with open(path, "rb") as handle:
                data = handle.read()
            entry = {"path": rel, "size": len(data), "hash": hashlib.sha256(data).hexdigest()[:16]}
            if rel.startswith(LAZY_FOLDERS) and not name.startswith("."):
                entry["lazy"] = True
            if rel in packs or rel in startup_packs:
                entry["pack"] = True  # fetched by its bitmaps or whole, never a file in /game
            if rel == MAP_INDEX_PATH:
                entry["index"] = True  # read by the page only, when it is in game (never a file in /game)
            # A packed library is never sent itself (its pack is), and a pack is compressed already.
            written = write_compressed(path, data if rel not in packed_libraries and rel not in packs else b"",
                                       best=rel in startup_packs)
            if rel not in packed_libraries:  # what a browser can be sent: everything but the packed libraries
                totals["raw"] += len(data)
                for suffix in COMPRESSED_SUFFIXES:
                    totals[suffix] += written.get(suffix, len(data))
            files.append(entry)
    files.sort(key=lambda entry: entry["path"])
    with open(os.path.join(ASSETS, MANIFEST_PATH), "w", encoding="utf-8", newline="\n") as handle:
        json.dump({"files": files, "startup": startup}, handle, separators=(",", ":"))
    lazy = sum(f["size"] for f in files if f.get("lazy"))
    print(f"manifest: {len(files)} files, {lazy} bytes of them fetched on first use; a browser can be sent "
          f"{totals['raw']} bytes, as brotli {totals['.br']}, gzip {totals['.gz']}")


if __name__ == "__main__":
    main()
