"""Source diff ledger: the ported game units may differ from the archive only by recorded adaptation hunks.

Compares every unit of the archive's GameServer/src with server/src/game (line endings normalised, nothing else),
splits the differences into hunks, and requires each hunk to be listed, exactly, in docs/server/adaptations.ledger
under an adaptation id that docs/server/ADAPTATIONS.md defines. Fails on any unlisted hunk, any ledger entry that no
longer matches (stale), any unknown id, and any file added or dropped without a ledger entry.

Ledger format (blocks separated by blank lines):
    @@ <file> <ADAPTATION-ID>
    -<original line>            (zero or more)
    +<ported line>              (zero or more)
    @@ <file> <ADAPTATION-ID> removed        (a whole archive file not ported)

Usage:
    python -I server/tools/source_ledger.py <archive GameServer dir>            check (exit 1 on failure)
    python -I server/tools/source_ledger.py <archive GameServer dir> --propose  print unlisted hunks as ledger blocks
"""

from __future__ import annotations

import difflib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PORT_DIR = REPO / "server" / "src" / "game"
LEDGER = REPO / "docs" / "server" / "adaptations.ledger"
ADAPTATIONS = REPO / "docs" / "server" / "ADAPTATIONS.md"
UNIT_SUFFIXES = {".cpp", ".h", ".dfm"}


@dataclass(frozen=True)
class Hunk:
    file: str
    old: tuple[str, ...]
    new: tuple[str, ...]

    def block(self, adaptation: str) -> str:
        lines = [f"@@ {self.file} {adaptation}"]
        lines += [f"-{x}" for x in self.old]
        lines += [f"+{x}" for x in self.new]
        return "\n".join(lines)


def read_lines(path: Path) -> list[str]:
    return path.read_bytes().decode("latin-1").replace("\r\n", "\n").split("\n")


def hunks_for(name: str, original: list[str], ported: list[str]) -> list[Hunk]:
    out = []
    matcher = difflib.SequenceMatcher(a=original, b=ported, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            out.append(Hunk(name, tuple(original[i1:i2]), tuple(ported[j1:j2])))
    return out


def parse_ledger() -> tuple[dict[Hunk, str], dict[str, str]]:
    entries: dict[Hunk, str] = {}
    removed: dict[str, str] = {}
    if not LEDGER.exists():
        return entries, removed
    text = LEDGER.read_text(encoding="latin-1").replace("\r\n", "\n")
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [ln for ln in block.split("\n") if not ln.startswith("#")]
        if not lines:
            continue
        head = lines[0].split()
        if len(head) < 3 or head[0] != "@@":
            raise SystemExit(f"ledger: bad block header: {lines[0]!r}")
        file, adaptation = head[1], head[2]
        if len(head) == 4 and head[3] == "removed":
            removed[file] = adaptation
            continue
        old = tuple(ln[1:] for ln in lines[1:] if ln.startswith("-"))
        new = tuple(ln[1:] for ln in lines[1:] if ln.startswith("+"))
        entries[Hunk(file, old, new)] = adaptation
    return entries, removed


def known_ids() -> set[str]:
    return set(re.findall(r"^\| (A-[A-Z0-9-]+) \|", ADAPTATIONS.read_text(encoding="utf-8"), re.M))


def main() -> int:
    archive_src = Path(sys.argv[1]) / "src"
    propose = "--propose" in sys.argv
    entries, removed = parse_ledger()
    ids = known_ids()
    errors: list[str] = []
    found: list[Hunk] = []
    archive_files = {p.name for p in archive_src.iterdir() if p.suffix in UNIT_SUFFIXES}
    port_files = {p.name for p in PORT_DIR.iterdir() if p.suffix in UNIT_SUFFIXES}
    for name in sorted(archive_files - port_files):
        if name not in removed:
            errors.append(f"{name}: in the archive but not ported, and no 'removed' ledger entry")
    for name in sorted(port_files - archive_files):
        errors.append(f"{name}: not in the archive (new code belongs outside server/src/game)")
    for name in sorted(archive_files & port_files):
        found += hunks_for(name, read_lines(archive_src / name), read_lines(PORT_DIR / name))
    unlisted = [h for h in found if h not in entries]
    stale = [h for h in entries if h not in set(found)]
    for h in unlisted:
        errors.append(f"{h.file}: unlisted hunk\n{h.block('A-?')}")
    for h in stale:
        errors.append(f"{h.file}: ledger entry matches nothing (stale)\n{h.block(entries[h])}")
    for adaptation in sorted(set(entries.values()) | set(removed.values())):
        if adaptation not in ids:
            errors.append(f"adaptation id {adaptation} is not defined in ADAPTATIONS.md")
    if propose:
        print("\n\n".join(h.block("A-?") for h in unlisted))
        return 0
    per_id: dict[str, int] = {}
    for h in found:
        if h in entries:
            per_id[entries[h]] = per_id.get(entries[h], 0) + 1
    print(f"source ledger: {len(port_files)} units, {len(found)} hunks, {len(errors)} problems")
    for adaptation, count in sorted(per_id.items()):
        print(f"  {adaptation}: {count} hunk(s)")
    for e in errors:
        print(f"ERROR {e}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
