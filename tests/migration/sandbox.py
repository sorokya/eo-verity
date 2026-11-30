"""Makes the sandbox of the fresh-agent acceptance test (docs/server/EOSERV_IMPORT.md 10.5): the release's tools and
server, a sample EOSERV install, a stand-in 0.0.28 GameServer folder, and the documents an agent may read. Nothing in
it comes from the licensed game data: the world is the world tool's test fixtures (tests/tools/import_fixtures/).

    python -I tests/migration/sandbox.py --out DIR [--tools-package ZIP | --tools-bin BUILD]
                                         [--server-package ZIP | --server-bin DIR]

  DIR/AGENTS.md, DIR/docs/          the only instructions: the migration guide and the documents it links to
  DIR/eoserv/                       the sample EOSERV install: its world, and database.sdb, its SQLite database
                                    (`verity-flow import-source`'s synthetic rows, its passwords made with the
                                    install's own PasswordSalt); without --tools-bin the sandbox has the world only
  DIR/gameserver/                   the stand-in 0.0.28 GameServer folder, with a config/verity.ini whose WebSocket
                                    listener is on 127.0.0.1 and a port proved free when the sandbox was made, and no
                                    TCP listener: a server started in the sandbox never listens beyond this machine
  DIR/tools/                        the tools package (unpacked from --tools-package, or the same files: the
                                    programs from --tools-bin, a build folder such as build/windows-clang-release,
                                    and the rest from this checkout)
  DIR/server/                       the server package (unpacked from --server-package, or the two programs from
                                    --server-bin and the package's other files from this checkout); left out when
                                    neither is given
  DIR/sandbox.json                  for accept.py: what the sandbox holds and the sources' fingerprints

DIR must not exist, or be empty. Exit code 0 when the sandbox is made, 2 for wrong arguments.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "tools" / "import_fixtures"))
sys.path.insert(0, str(REPO / "server" / "tools"))

import world  # noqa: E402
from smoke_listeners import free_port  # noqa: E402

FORMAT = 1
# The documents an agent may read: the guide, what it links to, and AGENTS.md.
DOCS = ("docs/MIGRATING_FROM_EOSERV.md", "docs/OPERATING.md", "docs/server/EOSERV_IMPORT.md", "docs/server/CONFIG.md")
TOOLS_FROM_CHECKOUT = ("startup-assets.json", "startup-assets-0.3.29k.json")
# The tools package's programs (tools/release: kToolPrograms), found in the --tools-bin build.
TOOL_PROGRAMS = ("verity-worldtool", "verity-assets", "verity-soundfont", "verity-egfpatch")
# The source database's accounts and the passwords their players type (tools/flows/ImportSource.cpp, kPasswords): the
# sandbox stores each as EOSERV does under the install's own salt.
PASSWORDS = {"alice": "Secret#1", "bob": "hunter22", "carol": "Pa55word", "dave": "dave1234", "erin": "x(y)z=w"}
SOURCES = ("eoserv", "gameserver")
DATABASE = "eoserv/database.sdb"  # where EOSERV's sqlite driver keeps it by default, as the guide's step 6 names it
SCHEMA = "eoserv-0.7.0"


def fingerprint(folder: Path) -> str:
    """SHA-256 over every file's relative path and bytes, in path order: accept.py checks the sources are unchanged."""
    digest = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        digest.update(path.relative_to(folder).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def unpack(archive: Path, into: Path) -> None:
    """A release package's files, without its top folder (eo-verity-VERSION-NAME/)."""
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                parts = Path(info.filename).parts
                if info.is_dir() or len(parts) < 2 or ".." in parts:
                    continue
                target = into.joinpath(*parts[1:])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(info))
    else:
        raise SystemExit(f"sandbox: {archive}: only the .zip packages are unpacked here")


def built(build: Path, name: str) -> Path:
    """The one program `name` (.exe on Windows) under the build folder."""
    exe = name + (".exe" if os.name == "nt" else "")
    found = [p for p in build.rglob(exe) if p.is_file() and "CMakeFiles" not in p.parts]
    if len(found) != 1:
        raise SystemExit(f"sandbox: {exe}: {'not built' if not found else 'built more than once'} in {build}")
    return found[0]


def tools_from_checkout(into: Path, build: Path) -> None:
    source = REPO / "client" / "tools"
    for name in TOOLS_FROM_CHECKOUT:
        shutil.copyfile(source / name, into / name)
    for name in TOOL_PROGRAMS:
        program = built(build, name)
        shutil.copy2(program, into / program.name)
    shutil.copyfile(REPO / "docs" / "MIGRATING_FROM_EOSERV.md", into / "MIGRATING_FROM_EOSERV.md")
    shutil.copyfile(REPO / "VERSION", into / "VERSION")


def server_from_build(binaries: Path, into: Path) -> None:
    suffix = ".exe" if os.name == "nt" else ""
    for name in ("verity-server", "verity-dbtool"):
        shutil.copy2(binaries / f"{name}{suffix}", into / f"{name}{suffix}")
    (into / "config").mkdir()
    shutil.copyfile(REPO / "server" / "config" / "verity.example.ini", into / "config" / "verity.example.ini")
    (into / "sql").mkdir()
    for schema in ("schema.sqlite.sql", "schema.mysql.sql"):
        shutil.copyfile(REPO / "server" / "sql" / schema, into / "sql" / schema)
    shutil.copyfile(REPO / "docs" / "MIGRATING_FROM_EOSERV.md", into / "MIGRATING_FROM_EOSERV.md")


def make_database(eoserv: Path, build: Path | None) -> Path | None:
    """The sample install's database: `verity-flow import-source`'s rows, each password as EOSERV stores it under this
    install's own PasswordSalt (its config/server.ini), so the import reads the salt where an operator's server keeps
    it. None without a build to run verity-flow from."""
    if build is None:
        return None
    found = (re.search(r"^PasswordSalt\s*=\s*(.*?)\s*$", ini.read_text(encoding="utf-8"), re.MULTILINE)
             for ini in sorted(eoserv.rglob("*.ini")))
    salt = next(m.group(1) for m in found if m)
    with tempfile.TemporaryDirectory(prefix="verity-sandbox-db-") as scratch:
        done = subprocess.run([str(built(build, "verity-flow")), "import-source", "--out", scratch, "--schema", SCHEMA],
                              cwd=REPO, capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False,
                              creationflags=0x40 | 0x08000000 if os.name == "nt" else 0)
        if done.returncode != 0:
            raise SystemExit(f"sandbox: verity-flow import-source failed: {done.stdout}{done.stderr}")
        path = eoserv / "database.sdb"
        shutil.copyfile(Path(scratch) / f"{SCHEMA}.sdb", path)
    con = sqlite3.connect(str(path))
    try:
        for name, password in PASSWORDS.items():
            value = hashlib.sha256((salt + name + password).encode("latin-1")).hexdigest()  # World::LoginCheck
            con.execute("UPDATE accounts SET password = ? WHERE username = ?", (value, name))
        con.commit()
    finally:
        con.close()
    return path


def sandbox_ini(port: int) -> str:
    """The stand-in GameServer folder's settings: loopback only, the port proved free, argon2id as the import needs."""
    return ("; The sandbox's settings (tests/migration/sandbox.py): the game listens on this machine only.\n"
            "[network]\ntcp_enabled = off\nws_enabled = on\nws_bind = 127.0.0.1\n"
            f"ws_port = {port}\nws_path = /\nforbid_ports = 8078\n"
            "[database]\nbackend = sqlite\nsqlite_path = ./data/endless_db.sqlite\n"
            "[security]\npassword_hash = argon2id\n")


def make(out: Path, tools_package: Path | None = None, server_package: Path | None = None,
         server_bin: Path | None = None, tools_bin: Path | None = None) -> dict:
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"sandbox: {out} is not empty")
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REPO / "AGENTS.md", out / "AGENTS.md")
    for rel in DOCS:
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, out / rel)
    world.make_eoserv(str(out / "eoserv"))
    world.make_base(str(out / "gameserver"))
    database = make_database(out / "eoserv", tools_bin)
    port = free_port({8078, 43401})  # never the author's ports
    (out / "gameserver" / "config" / "verity.ini").write_text(sandbox_ini(port), encoding="utf-8", newline="\n")
    (out / "tools").mkdir()
    if tools_package:
        unpack(tools_package, out / "tools")
    else:
        tools_from_checkout(out / "tools", tools_bin)
    has_server = bool(server_package or server_bin)
    if has_server:
        (out / "server").mkdir()
        if server_package:
            unpack(server_package, out / "server")
        else:
            server_from_build(server_bin, out / "server")
    manifest = {
        "format": FORMAT,
        "source": "eoserv",
        "tools": "package" if tools_package else "checkout",
        "server": "package" if server_package else "build" if server_bin else None,
        "port": port,
        "database": DATABASE if database else None,
        "fingerprints": {name: fingerprint(out / name) for name in SOURCES},
    }
    (out / "sandbox.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    return manifest


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, type=Path)
    tools = parser.add_mutually_exclusive_group(required=True)
    tools.add_argument("--tools-package", type=Path)
    tools.add_argument("--tools-bin", type=Path, help="a build folder holding the tools package's programs and "
                       "verity-flow (build/windows-clang-release)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--server-package", type=Path)
    group.add_argument("--server-bin", type=Path, help="a build folder holding verity-server and verity-dbtool")
    args = parser.parse_args(argv)
    for path in (args.tools_package, args.tools_bin, args.server_package, args.server_bin):
        if path is not None and not path.exists():
            print(f"sandbox: {path} does not exist", file=sys.stderr)
            return 2
    manifest = make(args.out, args.tools_package, args.server_package, args.server_bin, args.tools_bin)
    print(f"sandbox: {args.out} (tools from the {manifest['tools']}, server: {manifest['server'] or 'none'}, "
          f"database: {manifest['database'] or 'none (no --tools-bin for verity-flow)'}, "
          f"WebSocket port {manifest['port']})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
