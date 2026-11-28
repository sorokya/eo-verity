"""tools/release.py: the packages' allow-list, deny-list and manifest, the archives' reproducibility, and the one
version. Each package test packs a small stand-in package into a scratch folder, unpacks it again (release.verify)
and checks what came out; the packages tools/release.py last made (out/release/) are verified the same way.

Usage: python -I -m unittest discover -s tests/release
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))
import release  # noqa: E402

VER = "1.2.3"
WHEN = 1_700_000_000


def common() -> dict[str, bytes]:
    return {"QUICKSTART.md": b"# start\n", "CHANGELOG.md": b"## 1.2.3\n", "VERSION": f"{VER}\n".encode(),
            "LICENSE": b"licence text\n", "THIRD_PARTY_NOTICES.md": b"# notices\n"}


def server(binaries: tuple[str, str]) -> dict[str, bytes]:
    files = common()
    files.update({"config/verity.example.ini": b"[server]\n", "sql/schema.sqlite.sql": b"CREATE TABLE a(b);\n",
                  "sql/schema.mysql.sql": b"CREATE TABLE a(b INT);\n"})
    for name in binaries:
        files[name] = b"\x7fELF binary " + name.encode()
    return files


def web() -> dict[str, bytes]:
    files = common()
    files["examples/setup.ini"] = b"[CONNECTION]\nHost=eo.example.org\nPort=443\n"
    for path in release.WEB_SITE + ("site/verity-present.js",):
        files[path] = f"// {path}\n".encode()
    return files


def tools() -> dict[str, bytes]:
    files = common()
    for path in release.TOOLS_FILES:
        files[path] = f"# {path}\n".encode()
    files.update(drawn_fonts())
    return files


def drawn_fonts() -> dict[str, bytes]:
    """Stand-ins for the faces a run drew from the free fonts."""
    return {"fonts/MS_Sans_Serif-8.eofont": b"EOFN sans 8", "fonts/Arial-7.eofont": b"EOFN arial 7"}


STAND_INS = {
    "windows": lambda: server(("verity-server.exe", "verity-dbtool.exe")),
    "linux": lambda: server(("verity-server", "verity-dbtool")),
    "web": web,
    "tools": tools,
}


class PackTest(unittest.TestCase):
    def setUp(self) -> None:
        self.scratch = tempfile.TemporaryDirectory(prefix="verity-release-test-")
        self.out = Path(self.scratch.name)

    def tearDown(self) -> None:
        self.scratch.cleanup()

    def pack(self, key: str, files: dict[str, bytes]) -> Path:
        return release.pack(self.out, VER, key, files, WHEN, drawn_fonts())

    def test_each_package_unpacks_to_its_manifest(self) -> None:
        for key, make in STAND_INS.items():
            with self.subTest(package=key):
                files = make()
                target = self.pack(key, files)
                self.assertEqual(target.name, f"eo-verity-{VER}-{release.PACKAGES[key].name}."
                                              f"{release.PACKAGES[key].archive}")
                self.assertEqual(release.verify(target, release.PACKAGES[key], VER), [])
                unpacked = self.out / f"unpacked-{key}"
                unpacked.mkdir()
                got = release.read_archive(target, release.package_stem(VER, release.PACKAGES[key]), unpacked)
                self.assertEqual(set(got), set(files) | {release.MANIFEST})
                listed = dict(reversed(line.split("  ", 1)) for line in got[release.MANIFEST].decode().splitlines())
                self.assertEqual(set(listed), set(files))
                for path, data in files.items():
                    self.assertEqual(got[path], data)
                    self.assertEqual(listed[path], hashlib.sha256(data).hexdigest())

    def test_the_same_files_make_the_same_bytes(self) -> None:
        for key, make in STAND_INS.items():
            with self.subTest(package=key):
                first = self.pack(key, make()).read_bytes()
                second = self.pack(key, dict(reversed(list(make().items())))).read_bytes()
                self.assertEqual(hashlib.sha256(first).hexdigest(), hashlib.sha256(second).hexdigest())

    def test_the_linux_binaries_are_executable_and_owned_by_nobody(self) -> None:
        target = self.pack("linux", STAND_INS["linux"]())
        with tarfile.open(target, "r:gz") as archive:
            members = {member.name.split("/", 1)[-1]: member for member in archive.getmembers() if member.isfile()}
        self.assertEqual(members["verity-server"].mode, 0o755)
        self.assertEqual(members["VERSION"].mode, 0o644)
        self.assertTrue(all(m.uid == 0 and m.gid == 0 and not m.uname and m.mtime == WHEN for m in members.values()))
        with open(target, "rb") as raw:
            header = raw.read(10)
        self.assertEqual(header[4:8], b"\0\0\0\0")  # gzip without a time

    def test_denied_files_stop_the_packing(self) -> None:
        cases = {
            "gm.dls": b"bank",
            "site/gm.dls.sf2": b"bank",
            "site/assets/gfx/gfx001.egf": b"data",
            "site/verity-fonts.ttf": b"font",
            "maps/00001.emf": b"map",
            "pub/dat001.eif": b"pub",
            "sfx/sfx001.wav": b"sound",
            "jbox/jbox001.mid": b"music",
            "TDx/TDxCore.dll": b"library",
            "tdx-runtime.dll": b"library",
            "config/verity.ini": b"[database]\npassword = x\n",
            "data/endless_db.sqlite": b"db",
            "verity-server.pdb": b"debug",
            "notes.txt": b"-----BEGIN RSA PRIVATE KEY-----\n",
        }
        for path, data in cases.items():
            with self.subTest(path=path):
                files = STAND_INS["web"]()
                files[path] = data
                with self.assertRaises(release.ReleaseError) as raised:
                    self.pack("web", files)
                self.assertIn(f"{path}: denied", str(raised.exception))
                self.assertEqual(list(self.out.glob("eo-verity-*")), [])

    def test_only_the_fonts_this_run_drew_are_packed(self) -> None:
        files = STAND_INS["tools"]()
        files["fonts/Arial-9.eofont"] = b"EOFN drawn from some other font"
        with self.assertRaises(release.ReleaseError) as raised:
            self.pack("tools", files)
        self.assertIn("fonts/Arial-9.eofont: a font this run did not draw from the free fonts", str(raised.exception))
        files = STAND_INS["tools"]()
        files["fonts/Arial-7.eofont"] = b"EOFN changed"
        with self.assertRaises(release.ReleaseError):
            self.pack("tools", files)
        files = STAND_INS["web"]()
        files["site/fonts/MS_Sans_Serif-8.eofont"] = b"EOFN sans 8"
        with self.assertRaises(release.ReleaseError) as raised:
            self.pack("web", files)
        self.assertIn("site/fonts/MS_Sans_Serif-8.eofont: not on the web allow-list", str(raised.exception))

    def test_files_off_the_allow_list_stop_the_packing(self) -> None:
        files = STAND_INS["windows"]()
        files["probe.wasm"] = b"\0asm"
        with self.assertRaises(release.ReleaseError) as raised:
            self.pack("windows", files)
        self.assertIn("probe.wasm: not on the server-windows-x64 allow-list", str(raised.exception))

    def test_missing_required_files_stop_the_packing(self) -> None:
        files = STAND_INS["web"]()
        del files["site/verity_client.wasm"]
        with self.assertRaises(release.ReleaseError) as raised:
            self.pack("web", files)
        self.assertIn("site/verity_client.wasm: required and missing", str(raised.exception))
        for notice in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
            for key, make in STAND_INS.items():
                with self.subTest(package=key, missing=notice):
                    files = make()
                    del files[notice]
                    with self.assertRaises(release.ReleaseError) as raised:
                        self.pack(key, files)
                    self.assertIn(f"{notice}: required and missing", str(raised.exception))

    def test_verify_finds_a_changed_or_added_file(self) -> None:
        target = self.pack("web", STAND_INS["web"]())
        stem = release.package_stem(VER, release.PACKAGES["web"])
        tampered = self.out / "tampered"
        tampered.mkdir()
        with zipfile.ZipFile(target) as source, zipfile.ZipFile(tampered / target.name, "w") as copy:
            for name in source.namelist():
                data = source.read(name)
                copy.writestr(name, data + b"changed" if name.endswith("index.html") else data)
            copy.writestr(f"{stem}/site/extra.js", b"// not listed\n")
        problems = release.verify(tampered / target.name, release.PACKAGES["web"], VER)
        self.assertIn(f"{target.name}: site/index.html: its SHA-256 differs from MANIFEST.txt", problems)
        self.assertIn(f"{target.name}: site/extra.js: not on the web allow-list", problems)
        self.assertIn(f"{target.name}: site/extra.js: in the package, not in MANIFEST.txt", problems)

    def test_verify_refuses_entries_outside_the_package_folder(self) -> None:
        target = self.out / f"eo-verity-{VER}-web.zip"
        with zipfile.ZipFile(target, "w") as archive:
            archive.writestr("../escape.txt", b"x")
        with self.assertRaises(release.ReleaseError):
            release.verify(target, release.PACKAGES["web"], VER)


class VersionTest(unittest.TestCase):
    def test_one_version_everywhere(self) -> None:
        ver = release.version()
        manifest = json.loads((REPO / "vcpkg.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version-string"], ver, "vcpkg.json's version-string is not VERSION")
        self.assertTrue(release.changelog_has(ver), f"CHANGELOG.md has no '## {ver}' entry")
        first = next(line for line in (REPO / "CHANGELOG.md").read_text(encoding="utf-8").splitlines()
                     if line.startswith("## "))
        self.assertEqual(first, f"## {ver}", "the newest CHANGELOG.md entry is not VERSION")


class BuiltPackagesTest(unittest.TestCase):
    """The packages tools/release.py last made, if any: unpacked and checked like the stand-ins."""

    def test_built_packages(self) -> None:
        folder = REPO / "out" / "release"
        ver = release.version()
        built = sorted(folder.glob(f"eo-verity-{ver}-*")) if folder.is_dir() else []
        if not built:
            self.skipTest("no packages in out/release (python -I tools/release.py)")
        for path in built:
            with self.subTest(package=path.name):
                self.assertEqual(release.verify(path, release.package_for(path, ver), ver), [])
        sums = (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
        self.assertEqual(sorted(line.split("  ", 1)[1] for line in sums), [path.name for path in built])
        for line in sums:
            digest, name = line.split("  ", 1)
            self.assertEqual(hashlib.sha256((folder / name).read_bytes()).hexdigest(), digest)


if __name__ == "__main__":
    os.chdir(REPO)
    unittest.main()
