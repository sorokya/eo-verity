"""Inventory of the original 0.0.28 GameServer source, read from the archive.

Prints Markdown sections used by docs/server/INVENTORY.md and docs/server/FEATURES.md:
units, Borland/VCL usage, packet handlers, chat commands, database query types and SQL,
config keys, runtime files and the archive's QUIRKS headings.

Usage: python -I server/tools/inventory.py <archive GameServer dir> <section>
sections: units, borland, handlers, commands, callbacks, sql, columns, config, files, quirks, all
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BORLAND_MARKERS = {
    "VCL form/app": r"\bTForm\b|\bApplication->|\bTPanel\b|\bTTimer\b|\bTApplicationEvents\b|\bMessageDlg\b",
    "ScktComp sockets": r"\bTCustomWinSocket\b|\bTServerSocket\b|\bSendText\b|\bReceiveText\b|\bSocketHandle\b|"
    r"\bRemoteAddress\b|\bActiveConnections\b",
    "BDE database": r"\bTQuery\b|\bTDatabase\b|\bTSession\b|\bmyquery\b|\bFieldByName\b|\bExecSQL\b",
    "TThread/sync": r"\bTThread\b|\bSynchronize\b|\bTCriticalSection\b|\bSuspend\(|\bResume\(",
    "AnsiString (String)": r"\bString\b",
    "TStringList": r"\bTStringList\b",
    "TDateTime/TTimeStamp": r"\bTDateTime\b|\bTTimeStamp\b|\bNow\(\)|\bDateTimeToTimeStamp\b|\bDateToStr\b|"
    r"\bTimeToStr\b|\bDecodeDate\b|\bDayOfWeek\b",
    "SysUtils conv": r"\bIntToStr\b|\bStrToInt\b|\bStrToIntDef\b|\bIntToHex\b|\bLowerCase\b|\bUpperCase\b|"
    r"\bTrim\b|\bFileExists\b",
    "Borland RTL random": r"\brandom\(|\brandomize\(",
    "__fastcall": r"__fastcall",
    "Borland STL headers": r"#include <(vector|deque|list|stack|queue)\.h>",
    "io.h/dirent/fstream.h": r"#include <(io|dirent|fstream)\.h>",
    "Windows API": r"\bDWORD\b|\bSleep\(|\bGetTickCount\b|\bWINAPI\b",
}


def read(path: Path) -> str:
    return path.read_text(encoding="latin-1")


def units(src: Path) -> list[str]:
    rows = ["| unit | .cpp lines | .h lines | first comment |", "|---|---:|---:|---|"]
    for cpp in sorted(src.glob("*.cpp"), key=lambda p: p.name.lower()):
        h = cpp.with_suffix(".h")
        if not h.exists():
            h = next((p for p in src.glob("*.h") if p.stem.lower() == cpp.stem.lower()), h)
        hl = len(read(h).splitlines()) if h.exists() else 0
        htext = read(h) if h.exists() else ""
        m = re.search(r"^// (.+)$", htext, re.M)
        rows.append(f"| {cpp.stem} | {len(read(cpp).splitlines())} | {hl} | {m.group(1) if m else ''} |")
    return rows


def borland(src: Path) -> list[str]:
    files = sorted(list(src.glob("*.cpp")) + list(src.glob("*.h")), key=lambda p: p.name.lower())
    rows = ["| construct | files | hits | files (when few) |", "|---|---:|---:|---|"]
    for name, pat in BORLAND_MARKERS.items():
        rx = re.compile(pat)
        hit_files = []
        total = 0
        for f in files:
            n = len(rx.findall(read(f)))
            if n:
                hit_files.append(f.name)
                total += n
        few = ", ".join(hit_files) if len(hit_files) <= 8 else ""
        rows.append(f"| {name} | {len(hit_files)} | {total} | {few} |")
    return rows


def _handler_body(text: str, name: str) -> list[str]:
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith(name))
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == "}")
    return lines[start:end + 1]


def handlers(src: Path) -> list[tuple[str, str, int, str]]:
    """(family, action, line, description) for every family/action branch of Player_HandlePacket."""
    text = read(src / "Packets.cpp")
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("bool Packets::Player_HandlePacket"))
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == "}")
    out = []
    family = None
    family_desc = ""
    family_actions = 0
    fam_line = 0
    fam_rx = re.compile(r"^    if \(family == (OP_\w+)(?: && action == (AC_\w+))?\)")
    act_rx = re.compile(r"^        if \((action == AC_\w+(?: \|\| action == AC_\w+)*)\)")

    def comment_before(i: int) -> str:
        j = i - 1
        while j > start and lines[j].strip().startswith("//"):
            j -= 1
        block = [lines[k].strip()[2:].strip().lstrip(".").strip() for k in range(j + 1, i)]
        return " ".join(block)

    def close_family():
        if family and family_actions == 0:
            out.append((family, "(any)", fam_line, family_desc))

    for i in range(start, end):
        ln = lines[i]
        m = fam_rx.match(ln)
        if m:
            close_family()
            family = m.group(1)
            fam_line = i + 1
            family_desc = comment_before(i)
            family_actions = 0
            if m.group(2):
                out.append((family, m.group(2), i + 1, family_desc))
                family_actions = 1
            continue
        m = act_rx.match(ln)
        if m and family:
            acts = " / ".join(re.findall(r"AC_\w+", m.group(1)))
            out.append((family, acts, i + 1, comment_before(i) or family_desc))
            family_actions += 1
    close_family()
    return out


def commands(src: Path) -> list[tuple[str, int, str]]:
    text = read(src / "Packets.cpp")
    lines = text.splitlines()
    out = []
    for i, ln in enumerate(lines):
        m = re.match(r"^\s+if \((data\[2\] == '\w'(?: \|\| data\[2\] == '\w')*)(?: && (.*))?\)$", ln)
        if m and lines[i - 1].strip().startswith("// .."):
            letters = "/".join("$" + c for c in re.findall(r"'(\w)'", m.group(1)))
            out.append((letters, i + 1, lines[i - 1].strip()[5:].strip()))
        m = re.search(r'data == "(#\w+)"', ln)
        if m:
            out.append(("/".join(re.findall(r'"(#\w+)"', ln)), i + 1, "player command"))
    return out


def callbacks(src: Path) -> list[tuple[str, int, str]]:
    text = read(src / "Packets.cpp")
    lines = text.splitlines()
    out = []
    for i, ln in enumerate(lines):
        m = re.match(r"^    if \(query_result->query_type == (DbQueryType_\w+)\)", ln)
        if m:
            desc = lines[i - 1].strip()[2:].strip().lstrip(".").strip() if lines[i - 1].strip().startswith("//") else ""
            out.append((m.group(1), i + 1, desc))
    return out


def sql(src: Path) -> list[str]:
    out = []
    for f in sorted(src.glob("*.cpp"), key=lambda p: p.name.lower()):
        lines = read(f).splitlines()
        for i, ln in enumerate(lines):
            if re.search(r'"(SELECT|UPDATE|INSERT INTO|DELETE FROM|SHOW|REPLACE) ', ln):
                stmt = " ".join(x.strip() for x in lines[i:i + 4])
                stmt = re.sub(r"\s+", " ", stmt)[:230]
                out.append(f"| {f.name}:{i + 1} | `{stmt.replace('|', '/')}` |")
    return ["| where | statement (first lines) |", "|---|---|"] + out


def columns(src: Path) -> dict[str, set[str]]:
    """Columns per table, from INSERT/UPDATE/SELECT lists and Db_Get* labels (labels are unassigned)."""
    tables: dict[str, set[str]] = {}
    alltext = "\n".join(read(f) for f in src.glob("*.cpp"))
    joined = re.sub(r'"\s*\n\s*"', "", alltext)
    for m in re.finditer(r"INSERT INTO (endl_\w+) \(([^)]*)\)", joined):
        tables.setdefault(m.group(1), set()).update(c.strip() for c in m.group(2).split(","))
    for m in re.finditer(r"SELECT ([a-z_0-9, ()*]+?) FROM (endl_\w+)", joined, re.I):
        for c in m.group(1).split(","):
            c = c.strip().split(" as ")[0]
            if re.fullmatch(r"[a-z_0-9]+", c):
                tables.setdefault(m.group(2), set()).add(c)
    for m in re.finditer(r"UPDATE (endl_\w+) SET ((?:[a-z_0-9]+ = [^,\"]*,?\s*)+)", joined):
        for c in re.findall(r"([a-z_0-9]+) = ", m.group(2)):
            tables.setdefault(m.group(1), set()).add(c)
    for m in re.finditer(r'(?:query|save_query|sql)\w* = \w+ \+ "\s*,?\s*([a-z_0-9]+) = ', joined):
        tables.setdefault("(UPDATE builders)", set()).add(m.group(1))
    labels = set(re.findall(r'Db_Get(?:String|Int)\("(\w+)"\)', alltext))
    labels |= set(re.findall(r'FieldByName\("(\w+)"\)', alltext))
    tables["(Db_Get*/FieldByName labels)"] = labels
    return tables


def config(src: Path) -> list[str]:
    text = read(src / "Settings.cpp")
    keys = re.findall(r'ReadIni(Int|String|Bool)\("(\w+)", (\w+)\)', text)
    rows = ["| key (lower case) | type | field |", "|---|---|---|"]
    rows += [f"| {k} | {t} | {f} |" for t, k, f in keys]
    return rows


def files(src: Path) -> list[str]:
    out = set()
    for f in src.glob("*.cpp"):
        for m in re.finditer(r'"(\.?[\\/]{0,2}(?:\.\\\\|\./)?(?:config|logs|cache|pub|maps|quests)[^"]*)"', read(f)):
            out.add(f"| {m.group(1)} | {f.name} |")
    return ["| path literal | unit |", "|---|---|"] + sorted(out)


def quirks(gs: Path) -> list[str]:
    return [ln[3:] for ln in read(gs / "QUIRKS.md").splitlines() if ln.startswith("## ")]


def main() -> int:
    gs = Path(sys.argv[1])
    section = sys.argv[2] if len(sys.argv) > 2 else "all"
    src = gs / "src"
    sections = {
        "units": lambda: units(src),
        "borland": lambda: borland(src),
        "handlers": lambda: [f"| {f} | {a} | Packets.cpp:{n} | {d} |" for f, a, n, d in handlers(src)],
        "commands": lambda: [f"| {c} | Packets.cpp:{n} | {d} |" for c, n, d in commands(src)],
        "callbacks": lambda: [f"| {c} | Packets.cpp:{n} | {d} |" for c, n, d in callbacks(src)],
        "sql": lambda: sql(src),
        "columns": lambda: [f"- **{t}**: {', '.join(sorted(c))}" for t, c in sorted(columns(src).items())],
        "config": lambda: config(src),
        "files": lambda: files(src),
        "quirks": lambda: [f"- {q}" for q in quirks(gs)],
    }
    names = list(sections) if section == "all" else [section]
    for name in names:
        print(f"### {name}\n")
        print("\n".join(sections[name]()))
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
