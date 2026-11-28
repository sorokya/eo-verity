"""Source diff ledger: the ported game code may differ from the archive only in recorded hunks.

Every file under a game tree (client/game/ for 0.0.28, client/game-0.3.29k/ for 0.3.29K; --tree picks one) is a copy
of that client's archived GameClient/src file with the same name. This script diffs each copy against the original
(zero lines of context, so every changed run of lines is its own hunk) and checks that each hunk is recorded in the
tree's adaptations.json:

    {"hunks": [{"id": "A001", "file": "Endless.cpp", "removed_sha256": "...", "added_sha256": "...", "count": 1}]}

where the digests are over the hunk's removed and added lines joined with "\n", and count is how many times that
exact hunk occurs in the file (1 when absent). Each id must also appear as a row of
docs/client/ADAPTATIONS.md ("| A001 | ..."). The check fails on: an unrecorded hunk, a recorded hunk that no longer
exists (stale entry), an id with no ADAPTATIONS.md row, a game file with no archive original.

File names are git's (`git ls-files client/<tree>`), compared case-sensitively, so a ledger entry spelled differently
from the committed file fails here as it does on a case-sensitive file system, even on Windows, where the checkout's
own spelling on disk may differ from git's. The archive original is found by name ignoring case (it comes from
Windows, where case never mattered).

Usage:
  python -I client/tools/source_diff.py --archive <GameClient/src> [--repo .]          check (exit 1 on failure)
  python -I client/tools/source_diff.py --archive <GameClient/src> --print-hunks       show hunks with digests
  python -I client/tools/source_diff.py --archive <GameClient/src> --record A003=Unit.cpp,Other.cpp
                                     add the unrecorded hunks of those files to the ledger under that id
  ... --tree game-0.3.29k --archive <0.3.x/GameClient/src>        any of the above for the 0.3.29K tree
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass

GAME_DIR = os.path.join("client", "game")
DOC = os.path.join("docs", "client", "ADAPTATIONS.md")
SOURCE_SUFFIXES = (".cpp", ".h", ".dfm")


@dataclass(frozen=True)
class Hunk:
    file: str
    old_start: int
    removed: tuple[str, ...]
    added: tuple[str, ...]

    @property
    def removed_sha256(self) -> str:
        return digest(self.removed)

    @property
    def added_sha256(self) -> str:
        return digest(self.added)


def digest(lines: tuple[str, ...]) -> str:
    return hashlib.sha256("\n".join(lines).encode("latin-1")).hexdigest()


def read_lines(path: str) -> list[str]:
    # The archive is Latin-1 text with CRLF or LF; compare line content only.
    with open(path, encoding="latin-1", newline="") as handle:
        return handle.read().replace("\r\n", "\n").split("\n")


def hunks_for(name: str, original: list[str], ported: list[str]) -> list[Hunk]:
    result = []
    matcher = difflib.SequenceMatcher(a=original, b=ported, autojunk=False)
    for tag, a0, a1, b0, b1 in matcher.get_opcodes():
        if tag == "equal":
            continue
        result.append(Hunk(name, a0 + 1, tuple(original[a0:a1]), tuple(ported[b0:b1])))
    return result


def game_files(repo: str, tree: str = GAME_DIR) -> list[str]:
    """The game units' names as git has them (exact case); the directory's own listing outside a git checkout."""
    game = os.path.join(repo, tree)
    try:
        listed = subprocess.run(["git", "-C", repo, "ls-files", "-z", "--", tree.replace(os.sep, "/")],
                                capture_output=True, check=True, timeout=60).stdout.decode("utf-8")
        names = [path.rsplit("/", 1)[-1] for path in listed.split("\0") if path]
    except (OSError, subprocess.SubprocessError):
        names = os.listdir(game) if os.path.isdir(game) else []
    # Units added but not yet staged are still checked, under their spelling on disk.
    known = {name.lower() for name in names}
    if os.path.isdir(game):
        names += [name for name in os.listdir(game) if name.lower() not in known]
    return sorted(name for name in names if name.endswith(SOURCE_SUFFIXES))


def collect_hunks(archive: str, repo: str, tree: str = GAME_DIR) -> tuple[list[Hunk], list[str]]:
    errors = []
    hunks: list[Hunk] = []
    game = os.path.join(repo, tree)
    if not os.path.isdir(game):
        return hunks, errors
    originals = {name.lower(): name for name in os.listdir(archive)} if os.path.isdir(archive) else {}
    for name in game_files(repo, tree):
        original = originals.get(name.lower())
        if original is None:
            errors.append(f"{name}: no archive original (new files belong under platform/, not {tree})")
            continue
        hunks.extend(hunks_for(name, read_lines(os.path.join(archive, original)), read_lines(os.path.join(game, name))))
    return hunks, errors


def ledger_of(tree: str) -> str:
    return os.path.join(tree, "adaptations.json")


def load_ledger(repo: str, tree: str = GAME_DIR) -> list[dict]:
    path = os.path.join(repo, ledger_of(tree))
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)["hunks"]


def documented_ids(repo: str) -> set[str]:
    path = os.path.join(repo, DOC)
    if not os.path.isfile(path):
        return set()
    with open(path, encoding="utf-8") as handle:
        return set(re.findall(r"^\|\s*(A\d{3,})\s*\|", handle.read(), re.M))


def check(archive: str, repo: str, tree: str = GAME_DIR) -> list[str]:
    hunks, errors = collect_hunks(archive, repo, tree)
    ledger = load_ledger(repo, tree)
    documented = documented_ids(repo)
    keyed = {(e["file"], e["removed_sha256"], e["added_sha256"]): e for e in ledger}
    seen: dict[tuple[str, str, str], int] = {}
    for hunk in hunks:
        key = (hunk.file, hunk.removed_sha256, hunk.added_sha256)
        entry = keyed.get(key)
        if entry is None:
            errors.append(f"{hunk.file}:{hunk.old_start}: unrecorded hunk (-{len(hunk.removed)} +{len(hunk.added)} "
                          f"lines) removed={hunk.removed_sha256[:12]} added={hunk.added_sha256[:12]}")
            continue
        seen[key] = seen.get(key, 0) + 1
        if entry["id"] not in documented:
            errors.append(f"{hunk.file}:{hunk.old_start}: hunk {entry['id']} has no row in {DOC}")
    for key, entry in keyed.items():
        found = seen.get(key, 0)
        expected = entry.get("count", 1)
        if found == 0:
            errors.append(f"{entry['file']}: stale ledger entry {entry['id']} (the hunk no longer exists)")
        elif found != expected:
            errors.append(f"{entry['file']}: hunk {entry['id']} occurs {found} times, the ledger says {expected}")
    return errors


def record(archive: str, repo: str, spec: str, tree: str = GAME_DIR) -> int:
    """Adds the unrecorded hunks of the named files to the ledger under one id."""
    hunk_id, _, files = spec.partition("=")
    if not re.fullmatch(r"A\d{3,}", hunk_id) or not files:
        print("source_diff: --record takes A###=File.cpp[,File.cpp...]")
        return 2
    names = set(files.split(","))
    hunks, _ = collect_hunks(archive, repo, tree)
    ledger = load_ledger(repo, tree)
    keyed = {(e["file"], e["removed_sha256"], e["added_sha256"]): e for e in ledger}
    added = 0
    for hunk in hunks:
        if hunk.file not in names:
            continue
        key = (hunk.file, hunk.removed_sha256, hunk.added_sha256)
        if key not in keyed:
            entry = {"id": hunk_id, "file": hunk.file, "removed_sha256": hunk.removed_sha256,
                     "added_sha256": hunk.added_sha256}
            keyed[key] = entry
            ledger.append(entry)
            added += 1
    # Recount every entry of this id from the current hunks.
    for entry in ledger:
        if entry["id"] == hunk_id:
            entry["count"] = sum(1 for h in hunks if (h.file, h.removed_sha256, h.added_sha256) ==
                                 (entry["file"], entry["removed_sha256"], entry["added_sha256"]))
    ledger.sort(key=lambda e: (e["id"], e["file"], e["removed_sha256"], e["added_sha256"]))
    with open(os.path.join(repo, ledger_of(tree)), "w", encoding="utf-8", newline="\n") as handle:
        json.dump({"hunks": ledger}, handle, indent=2)
        handle.write("\n")
    print(f"source_diff: {added} hunk entries recorded under {hunk_id}")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--archive", required=True, help="the archive's GameClient/src folder")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--tree", default="game",
                        help="the game tree under client/: game (0.0.28, the default) or game-0.3.29k")
    parser.add_argument("--print-hunks", action="store_true")
    parser.add_argument("--record", metavar="A###=FILES", help="record the unrecorded hunks of FILES under an id")
    args = parser.parse_args(argv)
    tree = os.path.join("client", args.tree)
    if args.record:
        return record(args.archive, args.repo, args.record, tree)
    if args.print_hunks:
        hunks, errors = collect_hunks(args.archive, args.repo, tree)
        for hunk in hunks:
            print(f"== {hunk.file}:{hunk.old_start} removed={hunk.removed_sha256} added={hunk.added_sha256}")
            for line in hunk.removed:
                print(f"- {line}")
            for line in hunk.added:
                print(f"+ {line}")
        for error in errors:
            print(f"ERROR {error}")
        return 1 if errors else 0
    errors = check(args.archive, args.repo, tree)
    for error in errors:
        print(f"source_diff: {error}")
    hunks, _ = collect_hunks(args.archive, args.repo, tree)
    print(f"source_diff: {len(hunks)} hunks, {len(errors)} errors")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
