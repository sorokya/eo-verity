"""tools/doctor.py: what it reports and its exit code, on a made-up machine (nothing real is probed)."""

from __future__ import annotations

import io
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "tools"))
import doctor  # noqa: E402

VERSIONS = {"cmake": "cmake version 3.30.0", "ninja": "1.11.1", "node": "v24.1.0", "clang-cl": "clang version 21.1.0",
            "g++": "g++ (GCC) 13.2.0", "docker": "Docker version 29.0.1", "clang": "clang version 23.1.5"}


class Machine(doctor.Probe):
    """A machine with the given programs on PATH and the given files; every other path is missing."""

    def __init__(self, programs: dict, files: dict, env: dict, python=(3, 12, 2), repo="C:/src/eo-verity"):
        super().__init__(env=env, which=lambda exe: f"/bin/{exe}" if exe in programs else None,
                         exists=lambda path: path in files or os.path.normpath(path) in files,
                         read=lambda path: files.get(path) or files[os.path.normpath(path)], python=python,
                         repo=repo)
        self.programs = programs
        self.ran: list = []

    def output(self, cmd):
        self.ran.append(cmd)
        name = os.path.basename(cmd[0]).removesuffix(".exe")
        return self.programs.get(name) or VERSIONS.get(name, "")


def full_machine(**changes) -> Machine:
    llvm, emsdk = "/tools/llvm", "/tools/emsdk"
    files = {
        os.path.join(llvm, "bin", "clang.exe" if doctor.WINDOWS else "clang"): "",
        os.path.join(emsdk, "upstream", "emscripten", "emscripten-version.txt"): '"7.0.1"',
        os.path.join("/tools/vcpkg", "vcpkg.exe" if doctor.WINDOWS else "vcpkg"): "",
        os.path.join(doctor.REPO, "tests", "e2e", "node_modules", "playwright-core"): "",
        "/tools/chrome": "", "/tools/vcvars32.bat": "",
    }
    env = {"VERITY_LLVM": llvm, "VERITY_EMSDK": emsdk, "VCPKG_ROOT": "/tools/vcpkg", "VERITY_BROWSER": "/tools/chrome",
           "VERITY_VCVARS": "/tools/vcvars32.bat"}
    env.update(changes.pop("env", {}))
    programs = dict(VERSIONS)
    programs.update(changes.pop("programs", {}))
    for gone in changes.pop("without", ()):
        programs.pop(gone, None)
    return Machine(programs, files, env, **changes)


def run(machine: Machine, *argv: str) -> tuple[int, str]:
    out = io.StringIO()
    code = doctor.main(list(argv), machine, out)
    return code, out.getvalue()


class DoctorTest(unittest.TestCase):
    def test_everything_present_passes(self):
        code, text = run(full_machine())
        self.assertEqual(code, 0, text)
        self.assertIn("every required tool is present", text)
        self.assertNotIn("MISS", text)

    def test_a_missing_tool_fails_and_says_how_to_get_it(self):
        code, text = run(full_machine(without=("ninja",)))
        self.assertEqual(code, 1)
        self.assertIn("MISS Ninja: ninja not on PATH", text)
        self.assertIn("how: ", text)

    @unittest.skipUnless(doctor.WINDOWS, "the server presets use clang-cl on Windows")
    def test_a_path_without_clang_cl_says_the_llvm_version_and_the_path_line(self):
        code, text = run(full_machine(without=("clang-cl",)), "--for", "server")
        self.assertEqual(code, 1)
        self.assertIn("MISS clang-cl (server presets): clang-cl not on PATH", text)
        self.assertIn("LLVM 23.1.5 (VERITY_LLVM, default C:/Tools/llvm-23.1.5)", text)
        self.assertIn('PowerShell: $env:PATH = "/tools/llvm/bin;$env:PATH"', text)
        self.assertIn('Git Bash: export PATH="/tools/llvm/bin:$PATH"', text)
        self.assertIn("CMakePresets.json", text)
        self.assertEqual([r.name for r in doctor.missing_for(full_machine(without=("clang-cl",)), ["server"])],
                         ["clang-cl (server presets)"])
        self.assertEqual(doctor.missing_for(full_machine(without=("clang-cl",)), ["client-web"]), [])

    def test_the_bash_line_turns_a_drive_path_into_git_bashs(self):
        self.assertIn('export PATH="/c/Tools/llvm-23.1.5/bin:$PATH"', doctor.clang_cl_hint("C:/Tools/llvm-23.1.5"))

    def test_a_cache_names_a_compiler_that_resolves_or_not(self):
        machine = full_machine()
        caches = {os.path.join("/b/ok", "CMakeCache.txt"): "CMAKE_C_COMPILER:FILEPATH=/tools/chrome\n",
                  os.path.join("/b/bare", "CMakeCache.txt"): "CMAKE_CXX_COMPILER:STRING=clang-cl\n",
                  os.path.join("/b/gone", "CMakeCache.txt"):
                  "CMAKE_C_COMPILER:FILEPATH=/gone/cc\nCMAKE_C_FLAGS:STRING=\n"}
        made_up_exists = machine.exists
        machine.exists = lambda path: path in caches or made_up_exists(path)
        machine.read = lambda path: caches[path]
        found = doctor.stale_caches(machine, ["/b/ok", "/b/bare", "/b/gone", "/b/none"])
        self.assertEqual([(folder, why.split(":")[0]) for folder, _entry, why in found],
                         [("/b/bare", "a bare name"), ("/b/gone", "that file is gone")])

    def test_an_old_version_fails(self):
        code, text = run(full_machine(programs={"cmake": "cmake version 3.20.1"}))
        self.assertEqual(code, 1)
        self.assertIn("3.20.1", text)
        self.assertIn("needs at least 3.28", text)

    def test_the_emscripten_version_must_be_exact(self):
        machine = full_machine()
        machine.read = lambda path: '"7.0.2"'
        code, text = run(machine, "--for", "client-web")
        self.assertEqual(code, 1)
        self.assertIn("needs 7.0.1", text)

    def test_a_part_not_chosen_does_not_count(self):
        code, text = run(full_machine(env={"VCPKG_ROOT": ""}), "--for", "e2e")
        self.assertEqual(code, 0, text)
        self.assertNotIn("VCPKG_ROOT", text)

    def test_the_default_is_what_the_suite_needs(self):
        machine = full_machine(env={"VERITY_BROWSER": ""}, without=("docker",))
        machine.exists = lambda path, old=machine.exists: "playwright-core" not in path and old(path)
        code, text = run(machine)
        self.assertEqual(code, 0, text)
        self.assertNotIn("Chrome or Edge", text)
        self.assertNotIn("tests/e2e packages", text)
        code, text = run(machine, "--for", "all")
        self.assertEqual(code, 1)
        self.assertIn("MISS tests/e2e packages", text)

    def test_docker_is_optional(self):
        code, text = run(full_machine(without=("docker",)), "--for", "release")
        self.assertEqual(code, 0, text)
        self.assertIn("opt  Docker", text)

    def test_outside_inputs_are_listed_and_never_fail_the_run(self):
        code, text = run(full_machine(), "--for", "e2e")
        self.assertEqual(code, 0)
        for name, _what, without in doctor.INPUTS:
            self.assertIn(f"{name}: not set", text)
            self.assertIn(without, text)

    def test_an_input_set_to_a_missing_folder_is_reported(self):
        code, text = run(full_machine(env={"VERITY_GAME_DATA": "/nowhere"}), "--for", "e2e")
        self.assertEqual(code, 0)
        self.assertIn("VERITY_GAME_DATA: set but missing: /nowhere", text)

    def test_it_only_asks_programs_for_their_version(self):
        machine = full_machine()
        run(machine)
        self.assertTrue(machine.ran)
        for cmd in machine.ran:
            self.assertEqual(cmd[1:], ["--version"], cmd)

    @unittest.skipUnless(doctor.WINDOWS, "the native client builds on Windows only")
    def test_a_long_checkout_path_fails_the_native_build(self):
        code, text = run(full_machine(repo="C:/" + "x" * 120), "--for", "client-native")
        self.assertEqual(code, 1)
        self.assertIn("MISS checkout path length: 123 characters (at most 80)", text)
        code, text = run(full_machine(), "--for", "client-native")
        self.assertEqual(code, 0, text)

    def test_the_one_time_network_use_is_said(self):
        _code, text = run(full_machine(), "--for", "e2e")
        self.assertIn("the first build fetches pinned", text)

    def test_old_python_fails(self):
        code, text = run(full_machine(python=(3, 9, 1)), "--for", "e2e")
        self.assertEqual(code, 1)
        self.assertIn("needs at least 3.10", text)

    def test_python_3_10_runs_everything_but_the_reoserv_import(self):
        code, text = run(full_machine(python=(3, 10, 12)), "--for", "e2e")
        self.assertEqual(code, 0, text)
        self.assertIn("opt  Python 3.11 for verity_worldtool.py import --source reoserv: 3.10.12 (REOSERV's", text)
        code, text = run(full_machine(), "--for", "e2e")
        self.assertIn("ok   Python 3.11 for verity_worldtool.py import --source reoserv: 3.12.2", text)


if __name__ == "__main__":
    unittest.main()
