"""Feature ledger source tables for the 0.0.28 GameClient.

Extracts, from the archived source (read-only):
  * every server packet the client handles: PacketProcessor::DispatchPacket's family/action branches plus the raw
    frames Client::HandleRawPacket routes into it;
  * every packet the client sends: PacketOperator's methods and the family/action each one sends;
  * every UI controller (Ctrl_*.h) with the comment that introduces it.

Usage: python -I client/tools/features.py <archive GameClient/src> [--out docs/client/FEATURES.generated.md]

docs/client/FEATURES.md groups these rows into player-visible features and tracks each one's proof state; this
script keeps the raw lists complete, so a handler can never be missing from the ledger.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass


@dataclass
class Handler:
    family: str
    action: str
    line: int
    guard: str


def read(src: str, name: str) -> str:
    with open(os.path.join(src, name), encoding="latin-1") as handle:
        return handle.read()


def match_paren(text: str, start: int, open_ch: str = "(", close_ch: str = ")") -> int:
    """Index just past the bracket that closes the one at text[start]."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == open_ch:
            depth += 1
        elif text[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
    raise ValueError(f"unbalanced {open_ch} at {start}")


def blank_comments(text: str) -> str:
    """Replace comments with spaces, keeping offsets and line numbers."""
    def spaces(m: re.Match) -> str:
        return re.sub(r"[^\n]", " ", m.group(0))
    return re.sub(r"//[^\n]*|/\*.*?\*/", spaces, text, flags=re.S)


def if_blocks(code: str, lo: int, hi: int):
    """Yield (condition, body_start, body_end, cond_pos) for each `if (` in code[lo:hi]."""
    for m in re.finditer(r"\bif\s*\(", code[lo:hi]):
        cond_start = lo + m.end() - 1
        cond_end = match_paren(code, cond_start)
        cond = code[cond_start + 1:cond_end - 1]
        rest = code[cond_end:]
        stripped = rest.lstrip()
        body_start = cond_end + (len(rest) - len(stripped))
        if stripped.startswith("{"):
            body_end = match_paren(code, body_start, "{", "}")
        else:
            body_end = code.index(";", body_start) + 1
        yield cond, body_start, body_end, lo + m.start()


def dispatch_handlers(src: str) -> list[Handler]:
    text = read(src, "Packetproces.cpp")
    code = blank_comments(text)
    start = code.index("void PacketProcessor::DispatchPacket(")
    body_start = code.index("{", start)
    body_end = match_paren(code, body_start, "{", "}")
    blocks = list(if_blocks(code, body_start, body_end))
    family_blocks = [(re.findall(r"family\s*==\s*(OP_\w+)", c), b0, b1) for c, b0, b1, _ in blocks
                     if "family" in c]
    handlers: list[Handler] = []
    for cond, b0, b1, pos in blocks:
        actions = re.findall(r"action\s*==\s*(AC_\w+)", cond)
        if not actions:
            continue
        families = re.findall(r"family\s*==\s*(OP_\w+)", cond)
        if not families:
            enclosing = [(f, x0, x1) for f, x0, x1 in family_blocks if x0 < pos < x1]
            if not enclosing:
                continue
            families = min(enclosing, key=lambda e: e[2] - e[1])[0]
        guard = re.sub(r"\s+", " ", re.sub(r"(family|action)\s*==\s*\w+\s*(&&|\|\|)?", "", cond)).strip(" &|()")
        line = code.count("\n", 0, pos) + 1
        for family in families:
            for action in actions:
                handlers.append(Handler(family, action, line, guard))
    return handlers


def raw_frame_routes(src: str) -> list[tuple[str, str, int]]:
    text = read(src, "Packetcontrols.cpp")
    routes = []
    for m in re.finditer(r"DispatchPacket\((AC_\w+),\s*(OP_\w+)", text):
        routes.append((m.group(2), m.group(1), text.count("\n", 0, m.start()) + 1))
    return routes


def operations(src: str) -> list[tuple[str, list[tuple[str, str]], str, int]]:
    text = read(src, "Packetoperations.cpp")
    code = blank_comments(text)
    ops = []
    for m in re.finditer(r"^\w[\w\s\*&]*?PacketOperator::(\w+)\s*\(", code, re.M):
        name = m.group(1)
        if name in ("PacketOperator", "ByteToChar"):
            continue
        body_start = code.index("{", match_paren(code, m.end() - 1))
        body_end = match_paren(code, body_start, "{", "}")
        sends = re.findall(r"SendPacket\((AC_\w+),\s*(OP_\w+)", code[body_start:body_end])
        before = text[:m.start()].rstrip("\n").split("\n")
        comment_lines = []
        while before and before[-1].lstrip().startswith("//"):
            comment_lines.insert(0, before.pop().lstrip()[2:].strip())
        ops.append((name, sorted(set((f, a) for a, f in sends)), " ".join(comment_lines),
                    code.count("\n", 0, m.start()) + 1))
    return ops


def controllers(src: str) -> list[tuple[str, str, str]]:
    rows = []
    for name in sorted(os.listdir(src)):
        if not (name.startswith("Ctrl_") and name.endswith(".h")):
            continue
        text = read(src, name)
        m = re.search(r"((?:^//[^\n]*\n)+)struct\s+(\w+)", text, re.M)
        if m:
            comment = " ".join(line[2:].strip() for line in m.group(1).strip().split("\n"))
            rows.append((name[:-2], m.group(2), comment))
        else:
            s = re.search(r"struct\s+(\w+)", text)
            rows.append((name[:-2], s.group(1) if s else "?", ""))
    return rows


def render(src: str) -> str:
    out = ["<!-- generated by client/tools/features.py; do not edit by hand -->", ""]
    handlers = dispatch_handlers(src)
    routes = raw_frame_routes(src)
    ops = operations(src)
    ctrls = controllers(src)
    pairs = sorted({(h.family, h.action) for h in handlers})
    out.append(f"{len(handlers)} handler branches over {len(pairs)} distinct family/action pairs in "
               f"`PacketProcessor::DispatchPacket`; {len(routes)} raw-frame routes in `Client::HandleRawPacket`; "
               f"{len(ops)} send operations in `PacketOperator`; {len(ctrls)} UI controllers.")
    out.append("")
    out.append("## Server packets handled (DispatchPacket)")
    out.append("")
    out.append("| # | family | action | source line | extra guard |")
    out.append("|---:|---|---|---:|---|")
    for i, h in enumerate(sorted(handlers, key=lambda h: h.line), 1):
        guard = h.guard.replace("|", "\\|")
        out.append(f"| {i} | {h.family} | {h.action} | Packetproces.cpp:{h.line} | `{guard}` |"
                   if guard else f"| {i} | {h.family} | {h.action} | Packetproces.cpp:{h.line} | |")
    out.append("")
    out.append("## Raw frames routed into DispatchPacket (HandleRawPacket)")
    out.append("")
    out.append("| family | action | source line |")
    out.append("|---|---|---:|")
    for family, action, line in routes:
        out.append(f"| {family} | {action} | Packetcontrols.cpp:{line} |")
    out.append("")
    out.append("## Client packets sent (PacketOperator)")
    out.append("")
    out.append("| # | operation | sends | purpose (source comment) | line |")
    out.append("|---:|---|---|---|---:|")
    for i, (name, sends, comment, line) in enumerate(ops, 1):
        sent = ", ".join(f"{f}/{a}" for f, a in sends) or "(none directly)"
        out.append(f"| {i} | `{name}` | {sent} | {comment.replace('|', '/')} | {line} |")
    out.append("")
    out.append("## UI controllers")
    out.append("")
    out.append("| unit | class | what it is (source comment) |")
    out.append("|---|---|---|")
    for unit, cls, comment in ctrls:
        out.append(f"| {unit} | `{cls}` | {comment.replace('|', '/')} |")
    out.append("")
    return "\n".join(out)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("src")
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    text = render(args.src)
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text + "\n")
    else:
        sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
