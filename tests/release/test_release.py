"""tools/release.py: the packages' allow-list, deny-list and manifest, the archives' reproducibility, and the one
version. Each package test packs a small stand-in package into a scratch folder, unpacks it again (release.verify)
and checks what came out; the packages tools/release.py last made (out/release/) are verified the same way.

Usage: python -I -m unittest discover -s tests/release
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))
import release  # noqa: E402

VER = "1.2.3"
WHEN = 1_700_000_000


def common() -> dict[str, bytes]:
    return {"QUICKSTART.md": b"# start\n", "CHANGELOG.md": b"## 1.2.3\n", "VERSION": f"{VER}\n".encode(),
            "LICENSE": b"licence text\n", "THIRD_PARTY_NOTICES.md": b"# notices\n"}


def server(binaries: tuple[str, str], docker: bool = False) -> dict[str, bytes]:
    files = common()
    files.update({"config/verity.example.ini": b"[server]\n", "sql/schema.sqlite.sql": b"CREATE TABLE a(b);\n",
                  "sql/schema.mysql.sql": b"CREATE TABLE a(b INT);\n"})
    for name in binaries:
        files[name] = b"\x7fELF binary " + name.encode()
    for path in release.SERVER_PRESETS + release.SERVER_PRESETS_1_2:
        files[path] = f"; {path}\n".encode()
    files[release.GUIDE] = b"# guide\n"
    if docker:
        for path in release.DOCKER_SINCE_1_3:
            files[path] = f"# {path}\n".encode()
    return files


def web() -> dict[str, bytes]:
    files = common()
    files["examples/setup.ini"] = b"[CONNECTION]\nHost=eo.example.org\nPort=443\n"
    for path in (release.WEB_SITE + ("site/verity-present.js",) + release.WEB_PRESETS + release.WEB_PRESETS_1_2
                 + release.WEB_SITE_0329K
                 + (f"{release.SITE_0329K}/verity-present.js",)):
        files[path] = f"// {path}\n".encode()
    return files


def tools() -> dict[str, bytes]:
    files = common()
    for path in release.TOOLS_FILES + release.TOOLS_SINCE_1_1 + release.TOOLS_SINCE_1_3 + release.GUIDE_SINCE_1_3:
        files[path] = f"# {path}\n".encode()
    files.update(drawn_fonts())
    return files


def drawn_fonts() -> dict[str, bytes]:
    """Stand-ins for the faces a run drew from the free fonts."""
    return {"fonts/MS_Sans_Serif-8.eofont": b"EOFN sans 8", "fonts/Arial-7.eofont": b"EOFN arial 7"}


STAND_INS = {
    "windows": lambda: server(("verity-server.exe", "verity-dbtool.exe")),
    "linux": lambda: server(("verity-server", "verity-dbtool"), docker=True),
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


class PresetsTest(unittest.TestCase):
    """The presets/ folder (docs/VERSIONS_PLAN.md, 3.4): each file in the package its settings belong to, and the
    1.1.0 additions not asked of a 1.0.0 package."""

    def test_site_files_go_in_the_web_package_and_server_files_in_the_server_packages(self) -> None:
        site = release.preset_files(release.PRESET_SITE)
        self.assertEqual(sorted(site), sorted(release.WEB_PRESETS + release.WEB_PRESETS_1_2))
        for path, data in site.items():
            self.assertEqual(data, (REPO / path).read_bytes())
        web_package, windows = release.PACKAGES["web"], release.PACKAGES["windows"]
        self.assertEqual(checked(web_package, {**web_stand_in(), **site}, VER), [])
        fragment = release.preset_files(release.PRESET_SERVER + (release.PRESET_README,))
        self.assertEqual(sorted(fragment), sorted(release.SERVER_PRESETS + release.SERVER_PRESETS_1_2))
        server_files = without_presets(server(("verity-server.exe", "verity-dbtool.exe")))
        self.assertEqual(checked(windows, {**server_files, **fragment}, VER), [])
        self.assertEqual(checked(windows, server_files, VER),
                         [f"{path}: required and missing"
                          for path in release.SERVER_PRESETS + release.SERVER_PRESETS_1_2])
        self.assertIn("presets/0.3.29k/verity.ini.fragment: not on the web allow-list",
                      checked(web_package, {**web(), **fragment}, VER))
        self.assertIn("presets/0.0.28/setup.ini: not on the server-windows-x64 allow-list",
                      checked(windows, {**server_files, **site}, VER))

    def test_both_server_packages_ship_each_presets_readme_from_1_1_0(self) -> None:
        readmes = {f"presets/{v}/README.txt" for v in release.PRESET_VERSIONS}
        for v in release.PRESET_VERSIONS:
            self.assertTrue((REPO / "presets" / v / "README.txt").is_file(), v)
        packed = release.server_files(VER, {})
        self.assertTrue(readmes <= packed.keys())
        for path in readmes:
            self.assertEqual(packed[path], (REPO / path).read_bytes())
        for key, binaries in (("windows", ("verity-server.exe", "verity-dbtool.exe")),
                              ("linux", ("verity-server", "verity-dbtool"))):
            with self.subTest(package=key):
                package = release.PACKAGES[key]
                files = server(binaries)
                self.assertTrue(readmes <= files.keys())
                self.assertEqual(checked(package, files, "1.1.0"), [])
                without = {path: data for path, data in files.items() if path not in readmes}
                self.assertEqual(sorted(checked(package, without, "1.1.0")),
                                 sorted(f"{path}: required and missing" for path in readmes
                                        if path not in release.SERVER_PRESETS_1_2))
                self.assertEqual(checked(package, as_1_0_0(files), "1.0.0"), [])

    def test_every_file_a_presets_readme_names_is_in_the_folder_and_the_package_it_names(self) -> None:
        # "What is here": each "<file>   Server package." or "<file>   Web package." line. The web package carries
        # each README too, so a file its README places in the server packages is not in the web one by design.
        shipped_by = {"Server": ("windows", "linux"), "Web": ("web",)}
        for v in release.PRESET_VERSIONS:
            with self.subTest(preset=v):
                folder = REPO / "presets" / v
                named = {}
                for line in (folder / "README.txt").read_text(encoding="utf-8").splitlines():
                    words = line.split()
                    if (line.startswith("  ") and len(words) >= 3 and "." in words[0]
                            and words[1] in shipped_by and words[2].startswith("package")):
                        named[words[0]] = words[1]
                self.assertTrue(named, "no files named under What is here")
                self.assertEqual(sorted(named), sorted(path.name for path in folder.iterdir()
                                                       if path.name != release.PRESET_README))
                for name, where in named.items():
                    for key in shipped_by[where]:
                        self.assertIn(f"presets/{v}/{name}", release.PACKAGES[key].required_for(None),
                                      f"{name}: the README says the {where.lower()} package")

    def test_the_0028_preset_is_1_0_0s_shipped_files(self) -> None:
        self.assertEqual((REPO / "presets" / "0.0.28" / "setup.ini").read_bytes(),
                         (REPO / "tools" / "release" / "web" / "setup.ini").read_bytes())
        self.assertEqual((REPO / "presets" / "0.0.28" / "verity-site.json").read_bytes(),
                         (REPO / "client" / "web" / "verity-site.json").read_bytes())

    def test_the_extended_preset_is_the_base_one_with_every_fix_on_from_1_2_0(self) -> None:
        base, extended = REPO / "presets" / "0.3.29k", REPO / "presets" / "0.3.29k-extended"
        self.assertEqual((extended / "setup.ini").read_bytes(), (base / "setup.ini").read_bytes())
        base_site = json.loads((base / "verity-site.json").read_text(encoding="utf-8"))
        site = json.loads((extended / "verity-site.json").read_text(encoding="utf-8"))
        self.assertNotIn("fixes", base_site)
        self.assertEqual(site["fixes"], {name: True for name in (
            "npcBalloonQueue", "spellPopupGuard", "discoverSpellTarget", "fkeySpellFallback",
            "spellIconUntilCast")})
        self.assertEqual({key: value for key, value in site.items() if key != "fixes"}, base_site)
        readme = (extended / "README.txt").read_text(encoding="utf-8")
        self.assertIn("show_others_tp", readme)
        # A 1.1.0 package is complete without the extended preset; a 1.2.0 one is not.
        for key, files, added in (("web", web(), release.WEB_PRESETS_1_2),
                                  ("windows", server(("verity-server.exe", "verity-dbtool.exe")),
                                   release.SERVER_PRESETS_1_2)):
            with self.subTest(package=key):
                without = {path: data for path, data in files.items() if path not in added}
                self.assertEqual(checked(release.PACKAGES[key], without, "1.1.0"), [])
                self.assertEqual(sorted(checked(release.PACKAGES[key], without, "1.2.0")),
                                 sorted(f"{path}: required and missing" for path in added))

    def test_a_1_0_0_package_is_complete_without_the_1_1_0_files(self) -> None:
        old_web = as_1_0_0(web())
        old_tools = {path: data for path, data in tools().items() if path not in release.TOOLS_SINCE_1_1}
        old_windows = as_1_0_0(server(("verity-server.exe", "verity-dbtool.exe")))
        old_linux = as_1_0_0(server(("verity-server", "verity-dbtool")))
        for key, files in (("web", old_web), ("tools", old_tools), ("windows", old_windows), ("linux", old_linux)):
            with self.subTest(package=key):
                self.assertEqual(checked(release.PACKAGES[key], files, "1.0.0"), [])
                missing = checked(release.PACKAGES[key], files, "1.1.0")
                self.assertTrue(missing and all(problem.endswith("required and missing") for problem in missing))

    def test_the_tools_package_ships_0329ks_start_up_list_from_1_1_0(self) -> None:
        name = "startup-assets-0.3.29k.json"
        files = {path: data for path, data in tools().items() if path != name}
        self.assertEqual(checked(release.PACKAGES["tools"], files, "1.1.0"), [f"{name}: required and missing"])
        self.assertEqual(checked(release.PACKAGES["tools"], files, "1.0.0"), [])
        with mock.patch.object(release, "music_licence", return_value=b"licence"):
            packed = release.tools_files("1.1.0", drawn_fonts())
        self.assertEqual(packed[name], (REPO / "client" / "tools" / name).read_bytes())
        self.assertIn("stages", json.loads(packed[name]))

    def test_the_tools_package_ships_the_world_tool_from_1_3_0(self) -> None:
        files = {path: data for path, data in tools().items() if path not in release.TOOLS_SINCE_1_3}
        self.assertEqual(checked(release.PACKAGES["tools"], files, "1.2.0"), [])
        self.assertEqual(sorted(checked(release.PACKAGES["tools"], files, "1.3.0")),
                         sorted(f"{path}: required and missing" for path in release.TOOLS_SINCE_1_3))
        on_disk = sorted(path.name for path in (REPO / "client" / "tools" / "worldimport").glob("*.py"))
        self.assertEqual(on_disk, sorted(release.WORLD_MODULES))  # a new module is packed, or this fails
        with mock.patch.object(release, "music_licence", return_value=b"licence"):
            packed = release.tools_files("1.3.0", drawn_fonts())
        for path in release.TOOLS_SINCE_1_3:
            self.assertEqual(packed[path], (REPO / "client" / "tools" / path).read_bytes())

    def test_the_tools_and_server_packages_ship_the_migration_guide_from_1_3_0(self) -> None:
        guide = (REPO / "docs" / release.GUIDE).read_bytes()
        with mock.patch.object(release, "music_licence", return_value=b"licence"):
            packed = {"tools": release.tools_files("1.3.0", drawn_fonts()), "windows": release.server_files("1.3.0", {}),
                      "linux": release.server_files("1.3.0", {})}
        for key in ("tools", "windows", "linux"):
            with self.subTest(package=key):
                self.assertEqual(packed[key][release.GUIDE], guide)
                package = release.PACKAGES[key]
                files = STAND_INS[key]()
                self.assertEqual(checked(package, files, "1.3.0"), [])
                without = {path: data for path, data in files.items() if path != release.GUIDE}
                self.assertEqual(checked(package, without, "1.2.0"), [])
                self.assertEqual(checked(package, without, "1.3.0"), [f"{release.GUIDE}: required and missing"])
        self.assertIn(f"{release.GUIDE}: not on the web allow-list",
                      checked(release.PACKAGES["web"], {**web(), release.GUIDE: guide}, "1.3.0"))

    def test_the_linux_tarball_ships_the_docker_files_and_the_windows_zip_does_not(self) -> None:
        docker = (".dockerignore", "docker/compose.yml", "docker/compose.release.yml", "docker/Dockerfile.release",
                  "docker/Dockerfile.release.dockerignore")
        self.assertEqual(release.DOCKER_SINCE_1_3, docker)
        with tempfile.TemporaryDirectory(prefix="verity-release-docker-") as scratch:
            source = Path(scratch) / "server-docker"
            source.mkdir()
            for name in release.DOCKER_LAYOUT.values():
                (source / name).write_bytes(f"# {name}\n".encode())
            with mock.patch.object(release, "DOCKER_SOURCE", source):
                linux = release.server_files("1.3.0", {}, docker=True)
                windows = release.server_files("1.3.0", {})
                older = release.server_files("1.2.0", {}, docker=True)
            for packed, name in release.DOCKER_LAYOUT.items():
                self.assertEqual(linux[packed], (source / name).read_bytes())  # copied unchanged
            self.assertEqual(linux[".dockerignore"], b"# release-root.dockerignore\n")
            self.assertFalse(set(docker) & set(windows))
            self.assertFalse(set(docker) & set(older))
            (source / "compose.yml").unlink()
            with mock.patch.object(release, "DOCKER_SOURCE", source), self.assertRaises(release.ReleaseError):
                release.server_files("1.3.0", {}, docker=True)
            out = Path(scratch) / "out"
            out.mkdir()
            at_1_3 = {"VERSION": b"1.3.0\n"}
            tarball = release.pack(out, "1.3.0", "linux", {**STAND_INS["linux"](), **at_1_3}, WHEN)
            zipped = release.pack(out, "1.3.0", "windows", {**STAND_INS["windows"](), **at_1_3}, WHEN)
            stem = release.package_stem("1.3.0", release.PACKAGES["linux"])
            with tarfile.open(tarball, "r:gz") as archive:
                names = {member.name for member in archive.getmembers() if member.isfile()}
            self.assertTrue({f"{stem}/{path}" for path in docker} <= names, names)
            windows_stem = release.package_stem("1.3.0", release.PACKAGES["windows"])
            with zipfile.ZipFile(zipped) as archive:
                inside = {name.split("/", 1)[1] for name in archive.namelist() if name.startswith(windows_stem + "/")}
            self.assertFalse(set(docker) & inside)
        linux_package, windows_package = release.PACKAGES["linux"], release.PACKAGES["windows"]
        docker_files = {path: b"# x\n" for path in docker}
        without = {k: v for k, v in STAND_INS["linux"]().items() if k not in docker_files}
        self.assertEqual(checked(linux_package, without, "1.3.0"),
                         [f"{path}: required and missing" for path in docker])
        self.assertEqual(checked(linux_package, without, "1.2.0"), [])
        refused = checked(windows_package, {**STAND_INS["windows"](), **docker_files}, "1.3.0")
        for path in docker:
            self.assertIn(f"{path}: not on the server-windows-x64 allow-list", refused)

    def test_the_web_package_holds_0329ks_page_from_1_1_0(self) -> None:
        web_package = release.PACKAGES["web"]
        for path in release.WEB_SITE_0329K:
            with self.subTest(missing=path):
                files = {name: data for name, data in web().items() if name != path}
                self.assertEqual(checked(web_package, files, "1.1.0"), [f"{path}: required and missing"])
        self.assertEqual(checked(web_package, web(), "1.1.0"), [])
        self.assertIn(f"{release.SITE_0329K}/verity_client.wasm: not on the web allow-list",
                      checked(web_package, {**web(), f"{release.SITE_0329K}/verity_client.wasm": b"\0asm"}, "1.1.0"))

    def test_the_packed_0329k_page_is_its_operator_build(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            build = Path(scratch)
            page = {"index.html": b"<html>", "verity_client-0.3.29k.js": b"// K",
                    "verity_client-0.3.29k.wasm": b"\0asm", "verity-loader.js": b"// loader", "verity-present.js": b"// present",
                    "verity-build.js": b"self.verityTestHooks = false;\n",
                    "verity-site.json": b'{"client": {"version": "0.3.29k"}}',
                    "verity-version.json": b'{"build": "0123456789abcdef", "version": "1.1.0"}',
                    "CMakeCache.txt": b"not the page", "libverity_game_0329k.a": b"not the page"}
            for name, data in page.items():
                (build / name).write_bytes(data)
            packed = release.site_files("1.1.0", release.SITE_0329K, build, "verity_client-0.3.29k", "0.3.29k")
            self.assertEqual(packed, {f"{release.SITE_0329K}/{name}": data for name, data in page.items()
                                      if not name.endswith((".txt", ".a"))})
            (build / "verity-build.js").write_bytes(b"self.verityTestHooks = true;\n")
            with self.assertRaisesRegex(release.ReleaseError, "not the operator release"):
                release.site_files("1.1.0", release.SITE_0329K, build, "verity_client-0.3.29k", "0.3.29k")
            (build / "verity-build.js").write_bytes(page["verity-build.js"])
            (build / "verity-site.json").write_bytes(b'{"drawing": {}}')
            with self.assertRaisesRegex(release.ReleaseError, "does not load the 0.3.29k client"):
                release.site_files("1.1.0", release.SITE_0329K, build, "verity_client-0.3.29k", "0.3.29k")
            with self.assertRaisesRegex(release.ReleaseError, "not 1.2.0"):
                release.site_files("1.2.0", release.SITE_0329K, build, "verity_client-0.3.29k", "0.0.28")


def checked(package: release.Package, files: dict[str, bytes], ver: str) -> list[str]:
    """check_files on a package's files as packed (pack adds the manifest)."""
    return release.check_files(package, {**files, release.MANIFEST: b""}, ver)


def without_presets(files: dict[str, bytes]) -> dict[str, bytes]:
    """A package's stand-in files without presets/."""
    return {path: data for path, data in files.items() if not path.startswith("presets/")}


def as_1_0_0(files: dict[str, bytes]) -> dict[str, bytes]:
    """A package's stand-in files as a 1.0.0 package had them: without presets/ and the 0.3.29K page."""
    return {path: data for path, data in without_presets(files).items()
            if not path.startswith(f"{release.SITE_0329K}/")}


def web_stand_in() -> dict[str, bytes]:
    return without_presets(web())


def stand_in_library(bitmaps: dict[int, bytes]) -> bytes:
    """A resource-only PE file of RT_BITMAPs, as an .egf is: one .rsrc section."""
    sys.path.insert(0, str(REPO / "client" / "tools"))
    import egfpatch  # noqa: PLC0415

    rva, align, headers = 0x1000, 0x200, 0x400
    section = egfpatch._build({egfpatch.RT_BITMAP: {rid: [(1033, dib, 0)] for rid, dib in bitmaps.items()}}, rva)
    raw = egfpatch._align(len(section), align)
    out = bytearray(headers)
    out[:2] = b"MZ"
    struct.pack_into("<I", out, 0x3C, 0x40)
    out[0x40:0x44] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", out, 0x44, 0x14C, 1, 0, 0, 0, 0xE0, 0x2102)
    struct.pack_into("<H", out, 0x58, 0x10B)
    struct.pack_into("<II", out, 0x58 + 32, rva, align)
    struct.pack_into("<II", out, 0x58 + 56, rva + egfpatch._align(len(section), rva), headers)
    struct.pack_into("<I", out, 0x58 + 92, 16)
    struct.pack_into("<II", out, 0x58 + 96 + 16, rva, len(section))
    struct.pack_into("<8sIIIIIIHHI", out, 0x58 + 0xE0, b".rsrc\0\0\0", len(section), rva, raw, headers, 0, 0, 0, 0,
                     0x40000040)
    return bytes(out) + section + bytes(raw - len(section))


def stand_in_dib(fill: int) -> bytes:
    return struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 0, 0, 0, 0) + bytes([fill]) * 4


class ToolsPackageTest(unittest.TestCase):
    """The tools package's asset step, laid out as the package lays it out, run on stand-in data for 0.3.29K."""

    def test_assets_py_version_0329k_runs_from_the_package(self) -> None:
        with tempfile.TemporaryDirectory(prefix="verity-tools-test-") as scratch:
            root = Path(scratch)
            package = root / "eo-verity-tools"
            package.mkdir()
            for name in ("assets.py", "egfpatch.py", "soundfont.py", "startup-assets.json"):
                shutil.copyfile(REPO / "client" / "tools" / name, package / name)
            (package / "fonts").mkdir()
            (package / "fonts" / "Arial-7.eofont").write_bytes(b"EOFN arial 7")
            data = root / "data-0.0.28"
            for folder in ("gfx", "sfx", "mfx", "jbox", "data", "pub", "maps", "help", "screen", "config"):
                (data / folder).mkdir(parents=True)
            (data / "gfx" / "gfx002.egf").write_bytes(stand_in_library({101: stand_in_dib(1)}))
            (data / "mfx" / "mfx001.mid").write_bytes(b"MThd")
            (data / "config" / "setup.ini").write_bytes(b"Host=eo.example.org\nPort=443\n")
            release_k = root / "Endless03X-K"
            (release_k / "gfx-update").mkdir(parents=True)
            new = stand_in_dib(9)
            (release_k / "gfx-update" / "002-00170.bmp").write_bytes(
                b"BM" + struct.pack("<IHHI", 14 + len(new), 0, 0, 54) + new)
            (release_k / "gfx").mkdir()
            (release_k / "gfx" / "gfx026.egf").write_bytes(stand_in_library({101: stand_in_dib(2)}))
            (release_k / "data").mkdir()
            (release_k / "data" / "dat013.edf").write_bytes(b"captcha")
            (release_k / "Endless.exe").write_bytes(b"MZ never run")
            out = root / "assets-0.3.29k"
            # The music bank is made once per data set; a fresh one is kept (no download in a test).
            music = out / "verity" / "music"
            music.mkdir(parents=True)
            (music / "GeneralUser-GS.sf2").write_bytes(b"bank")
            (music / "LICENSE-GeneralUser-GS.txt").write_bytes(b"licence")
            later = time.time() + 3600
            for path in music.iterdir():
                os.utime(path, (later, later))
            done = subprocess.run([sys.executable, "-I", str(package / "assets.py"), "--version", "0.3.29k",
                                   "--from", str(data), "--update", str(release_k), "--out", str(out)],
                                  capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL,
                                  **release.quiet())
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("update: 2 files copied, 1 bitmaps written into the libraries", done.stdout)
            self.assertTrue((out / "gfx" / "gfx026.egf").is_file())
            self.assertTrue((out / "data" / "dat013.edf").is_file())
            self.assertFalse((out / "Endless.exe").exists())
            sys.path.insert(0, str(REPO / "client" / "tools"))
            import assets  # noqa: PLC0415

            patched = (out / "gfx" / "gfx002.egf").read_bytes()
            ids = {rid: patched[start:start + size] for rid, start, size in assets.bitmap_resources(patched)}
            self.assertEqual(ids[170], new)
            self.assertEqual(ids[101], stand_in_dib(1))
            self.assertTrue((out / "verity" / "manifest.json").is_file())
            self.assertFalse((out / "verity" / "startup").exists())  # no 0.3.29K start-up list learned yet


class VersionTest(unittest.TestCase):
    def test_one_version_everywhere(self) -> None:
        ver = release.version()
        manifest = json.loads((REPO / "vcpkg.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version-string"], ver, "vcpkg.json's version-string is not VERSION")
        self.assertTrue(release.changelog_has(ver), f"CHANGELOG.md has no '## {ver}' entry")
        # An "## Unreleased" entry may stand above it: the next version's draft.
        first = next(line for line in (REPO / "CHANGELOG.md").read_text(encoding="utf-8").splitlines()
                     if line.startswith("## ") and line.strip() != "## Unreleased")
        self.assertEqual(first, f"## {ver}", "the newest released CHANGELOG.md entry is not VERSION")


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
