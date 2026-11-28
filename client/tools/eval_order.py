"""Evaluation-order audit of client/game (docs/client/SEMANTICS.md #27; the server's method, S-EVAL).

BCB5 evaluates call arguments right to left and binary operands left to right, and predates C++17's sequencing of
`=`, `<<`, `[]` and member calls. Our native build (clang-cl, MS ABI) evaluates arguments right to left, the wasm
build left to right. An expression whose result depends on that order is found here in three ways:

  clang   clang-cl -fsyntax-only -Wunsequenced over every unit, under C++20 and under C++14 rules
  gcc     g++ -fsyntax-only -Wsequence-point -Winit-self, under C++20 and with -fstrong-eval-order=none
  query   clang-query: a call, operator or overloaded operator with two operands that each hold an order-dependent
          effect (random/rand, ++/--, an assignment, a call to a non-const member that is not a pure getter)

Each stage first runs on a probe with known cases and fails if it does not report them. A finding not in REVIEWED
(reviewed, order-independent sites) fails the audit.

Usage: python -I client/tools/eval_order.py [--only clang,gcc,query]
Needs the native build (build/client-native-debug, for its compile commands); gcc from VERITY_GXX
(default C:/SysGCC/mingw32/bin/g++.exe; the stage is skipped with a note when it is missing).
Runs at Idle priority, one compiler process at a time.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
GAME = os.path.join(REPO, "client", "game")
BUILD = os.path.join(REPO, "build", "client-native-debug")
LLVM = os.environ.get("VERITY_LLVM", "C:/Tools/llvm-23.1.5")
GXX = os.environ.get("VERITY_GXX", "C:/SysGCC/mingw32/bin/g++.exe")
NINJA = os.environ.get("VERITY_NINJA", "ninja")
FLAGS = (0x40 | 0x08000000) if os.name == "nt" else 0  # IDLE_PRIORITY_CLASS | CREATE_NO_WINDOW

PROBE = """int f(int a, int b) { return a - b; }
int random(int n);
struct S { int n = 0; int Next() { return ++n; } };
int probe(int i, int* a, S& s)
{
    i = i++;
    a[i] = i++;
    int j = f(i++, i);
    int k = f(random(3), random(4));
    return j + k + f(s.Next(), s.Next());
}
"""
PROBE_LINES = {"clang": {6, 7, 8}, "gcc": {6, 7, 8}, "query": {9, 10}}

# Members named like getters that change state: they stay in the query.
STATEFUL_GETTERS = ["IsActionDelayElapsed", "CanAct", "IsRequestDelayDone", "IsFullRedrawPending",
                    "CountDrawError", "ReadPost", "CancelDrag", "CancelCast", "CancelPath", "GetTotalWeight",
                    "ReadHeader", "ReadMapChecksum", "ReadMapName", "ReadSlotValue", "GetType", "GetGraphic",
                    "GetSubItemGraphic"]
GETTER_PATTERN = ("::(Get|Is|Has|Can|Read|data|size|begin|end|c_str|Count|Length|SubString|ToInt|Pos|Trim|"
                  "LowerCase|UpperCase|operator)[A-Za-z_]*$")

# Reviewed query matches (unit, the matched line's text): each operand is a pure function of its arguments, so the
# order cannot change the result. Client::DeobfuscateString (Packetcontrols.cpp) reads only its argument.
REVIEWED = [
    ("Packetproces.cpp", "MainForm->animation->interface_controller->chat->AddLocalMessage(ChatIcon_Lookup, CHAT_COLOR_DEFAULT,"),
    ("Sys_keyboard.cpp", "String played_text = IntToStr(hours) +"),
    ("Sys_keyboard.cpp", "MainForm->animation->interface_controller->chat->AddLocalMessage(ChatIcon_Lookup,"),
    ("Sys_keyboard.cpp", "MainForm->net_client->DeobfuscateString("),
]


def run(cmd: list[str], cwd: str = REPO) -> tuple[int, str]:
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, creationflags=FLAGS)
    return result.returncode, result.stdout + result.stderr


def game_commands() -> list[dict]:
    code, out = run([NINJA, "-t", "compdb"], cwd=BUILD)
    if code != 0:
        sys.exit(f"ninja -t compdb failed in {BUILD} (build the native client first):\n{out}")
    entries = [e for e in json.loads(out) if e["command"] and e["file"].replace("\\", "/").startswith(
        GAME.replace("\\", "/")) and e["file"].endswith(".cpp")]
    for entry in entries:
        head, _, source = entry["command"].partition(" -c -- ")
        parts = [p for p in head.split(" ") if not p.startswith(("/Fo", "/Fd", "/showIncludes"))]
        entry["head"] = " ".join(parts)
        entry["source"] = source
    return entries


def lines_of(text: str, marker: str, source: str) -> set[int]:
    base = os.path.basename(source).lower()
    found = set()
    for line in text.splitlines():
        if marker not in line:
            continue
        match = re.search(r"([^\\/:]+)[(:](\d+)[,:]", line)
        if match and match.group(1).lower() == base:
            found.add(int(match.group(2)))
    return found


def clang_stage(entries: list[dict], probe: str) -> list[str]:
    def scan(head: str, source: str, std: str) -> tuple[set[int], str]:
        command = head.replace("-std:c++20", std) + " /clang:-fsyntax-only -Wunsequenced -- " + source
        _, out = run(command if os.name == "nt" else command.split())
        return lines_of(out, "[-Wunsequenced]", source), out

    head = entries[0]["head"]
    for std in ("-std:c++20", "-std:c++14"):
        got, _ = scan(head, probe, std)
        want = PROBE_LINES["clang"] if std == "-std:c++14" else {8}
        if not want <= got:
            sys.exit(f"clang probe ({std}): expected lines {sorted(want)}, got {sorted(got)}")
    findings = []
    for entry in entries:
        for std in ("-std:c++20", "-std:c++14"):
            for line in sorted(scan(entry["head"], entry["source"], std)[0]):
                findings.append(f"clang {std}: {os.path.basename(entry['source'])}:{line}")
    return findings


def gcc_stage(probe: str) -> list[str]:
    if not os.path.exists(GXX):
        print(f"gcc: {GXX} not found; stage skipped")
        return []
    includes = []
    for folder in ("client/game", "platform/legacy", "compat/core/vcl", "compat/core/vcl/posix", "compat/core/include",
                   "platform/include"):
        includes += ["-I", os.path.join(REPO, folder)]
    base = [GXX, "-fsyntax-only", "-std=gnu++20", "-fsigned-char", "-fwrapv", "-fpermissive", "-Wsequence-point",
            "-Winit-self"]
    prelude = ["-include", os.path.join(REPO, "compat", "core", "vcl", "legacy_prelude.h")]

    def scan(source: str, mode: list[str], with_prelude: bool) -> set[int]:
        _, out = run(base + mode + (prelude + includes if with_prelude else []) + [source])
        return lines_of(out, "[-Wsequence-point]", source) | lines_of(out, "[-Winit-self]", source)

    for mode in ([], ["-fstrong-eval-order=none"]):
        got = scan(probe, mode, False)
        if not PROBE_LINES["gcc"] <= got:
            sys.exit(f"gcc probe {mode}: expected lines {sorted(PROBE_LINES['gcc'])}, got {sorted(got)}")
    findings = []
    for unit in sorted(os.listdir(GAME)):
        if unit.endswith(".cpp"):
            for mode in ([], ["-fstrong-eval-order=none"]):
                for line in sorted(scan(os.path.join(GAME, unit), mode, True)):
                    findings.append(f"gcc {' '.join(mode) or 'c++20'}: {unit}:{line}")
    return findings


def query_text(max_args: int = 8) -> str:
    calls = "|".join(f'"{name}"' for name in ("random", "rand", "Random")).replace("|", ", ")
    stateful = ", ".join(f'"{name}"' for name in STATEFUL_GETTERS)
    pure = ", ".join(f'"{name}"' for name in ("SubString", "Length", "c_str", "ToInt", "Pos", "IsEmpty",
                                               "operator[]", "Trim", "LowerCase", "UpperCase"))
    member = (f'cxxMemberCallExpr(unless(callee(cxxMethodDecl(isConst()))), '
              f'unless(callee(cxxMethodDecl(matchesName("{GETTER_PATTERN}"), unless(hasAnyName({stateful}))))), '
              f'unless(callee(cxxMethodDecl(hasAnyName({pure})))))')
    effects = [f"callExpr(callee(functionDecl(hasAnyName({calls}))))",
               'unaryOperator(hasAnyOperatorName("++", "--"))', "binaryOperator(isAssignmentOperator())",
               "cxxOperatorCallExpr(isAssignmentOperator())", member]
    se = "expr(anyOf(" + ", ".join(effects + [f"hasDescendant({e})" for e in effects]) + "))"
    pairs = ", ".join(f"allOf(hasArgument({a}, se), hasArgument({b}, se))"
                      for a in range(max_args) for b in range(a + 1, max_args))
    return "\n".join([
        "set output diag",
        f"let se {se}",
        f"match callExpr(isExpansionInMainFile(), anyOf({pairs}))",
        'match binaryOperator(isExpansionInMainFile(), unless(hasAnyOperatorName("&&", "||", ",")), '
        "hasLHS(se), hasRHS(se))",
        'match cxxOperatorCallExpr(isExpansionInMainFile(), unless(hasAnyOverloadedOperatorName("&&", "||", ",", '
        '"=")), hasArgument(0, se), hasArgument(1, se))',
        "",
    ])


def query_stage(entries: list[dict], probe: str, workdir: str) -> list[str]:
    query = os.path.join(workdir, "query.txt")
    with open(query, "w", encoding="utf-8") as f:
        f.write(query_text())
    probe_entry = dict(entries[0], file=probe, command=entries[0]["head"] + " -c -- " + probe)
    database = [dict(e, command=e["head"] + " -c -- " + e["source"]) for e in entries] + [probe_entry]
    with open(os.path.join(workdir, "compile_commands.json"), "w", encoding="utf-8") as f:
        json.dump([{k: e[k] for k in ("directory", "command", "file")} for e in database], f)
    tool = os.path.join(LLVM, "bin", "clang-query.exe" if os.name == "nt" else "clang-query")

    def scan(source: str) -> list[tuple[int, str]]:
        _, out = run([tool, "-p", workdir, "-f", query, source])
        lines = out.splitlines()
        hits = []
        for i, line in enumerate(lines):
            if '"root" binds here' in line:
                match = re.search(r"\((\d+),\d+\)|:(\d+):\d+:", line)
                number = int(match.group(1) or match.group(2)) if match else 0
                text = lines[i + 1].split("|", 1)[1].strip() if i + 1 < len(lines) and "|" in lines[i + 1] else ""
                hits.append((number, text))
        return hits

    got = {number for number, _ in scan(probe)}
    if not PROBE_LINES["query"] <= got:
        sys.exit(f"query probe: expected lines {sorted(PROBE_LINES['query'])}, got {sorted(got)}")
    findings = []
    for entry in entries:
        unit = os.path.basename(entry["source"])
        for number, text in sorted(set(scan(entry["source"]))):
            reviewed = any(unit == u and text.startswith(t) for u, t in REVIEWED)
            findings.append(f"query{' (reviewed)' if reviewed else ''}: {unit}:{number}: {text}")
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", default="clang,gcc,query")
    args = parser.parse_args()
    stages = args.only.split(",")
    entries = game_commands()
    print(f"{len(entries)} game units")
    findings: list[str] = []
    with tempfile.TemporaryDirectory() as workdir:
        probe = os.path.join(workdir, "probe.cpp")
        with open(probe, "w", encoding="utf-8") as f:
            f.write(PROBE)
        if "clang" in stages:
            findings += clang_stage(entries, probe)
        if "gcc" in stages:
            findings += gcc_stage(probe)
        if "query" in stages:
            findings += query_stage(entries, probe, workdir)
    for finding in findings:
        print(finding)
    open_findings = [f for f in findings if "(reviewed)" not in f]
    print(f"EVAL ORDER {'ok' if not open_findings else 'FAIL'}: {len(findings)} findings, {len(open_findings)} "
          "not reviewed")
    return 1 if open_findings else 0


if __name__ == "__main__":
    sys.exit(main())
