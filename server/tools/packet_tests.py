"""Packet tests: scripted client packets against a live server, checked against expected server packets.

    python -I server/tools/packet_tests.py --exe <verity-server> --dbtool <verity-dbtool> --root <server folder>
        [--oracle DIR] [TEST.json ...]

Each test is a data file in tests/server/packets/ (all of them when none is named):

    {
      "name": "...", "what": "...",
      "provenance": "derived",                       # or {"trace": "<file>.jsonl", "session": "<name or number>"}
      "steps": [
        {"connect": "a"},                            # a WebSocket from a fresh forwarded address and hardware id;
                                                     # "version": [0, 0, 27], "init_reply": template (default ff ff 02 ..)
        {"account": ["fuzzaa", "secret1"], "on": "a"},  # made through the protocol (account_flow.create)
        {"send": "a", "packet": [2, 1, "'name'"]},   # family, action, data template
        {"expect": "a", "packet": [2, 3, "<id:2> 'OK'"]},
        {"expect": "a", "packet": [2, 3, "04 fe 'GO'"], "again": true},  # the send before it is a request: sent
                                                     # again until it is answered (eoproto Session.request); "again":
                                                     # ["05 fe"] also asks again on a reply that starts so
        {"silence": "a", "seconds": 1},              # nothing arrives
        {"closed": "a"},                             # the server closes the connection
        {"sleep": 0.3}                               # a fixed wait: for what no reply shows (none of the tests)
      ]
    }

A request the original answers only when it is ready (a create inside its cooldown, a query the database queue drops)
gets no reply at all, so a fixed wait before it would hold on an idle server and fail on a starved one. Its expect
carries "again" instead: the request is sent, and sent again while it gets no reply, as a player presses the button
again, for at most "timeout" seconds (default 60).

Data templates are space-separated tokens: hex bytes (`01 ff`), `'text'`, `${var:N}` (a captured value as an
N-byte EO number), `..` (in an expectation: any remaining bytes), `??` (any one byte) and `<var:N>` (in an
expectation: N bytes captured as an EO number, for later sends). `**` is `..` for a derived test; with a trace it
means "the rest exactly as traced". An expectation's "mask": [[offset, length], ...] (a negative offset counts from
the end) blanks bytes that differ by design in both the packet and the trace: a socket's player id, an NPC's random
position.

provenance "derived": the expectations were read from the original code, not yet trace-confirmed. A trace provenance
names a capture of the original 0.0.28 server (the oracle captures' oracle-out/ JSONL, one session per file: see
Trace). The runner then takes each expectation's bytes from that trace instead: the k-th expected packet of a family/action on a
connection is checked against the k-th server packet of that family/action in the session, through the same `??`,
`..` and `<var>` masks. Switching a test to trace-confirmed is an edit of its provenance field only.

Listeners on 127.0.0.1 only, on proved-free high ports (never 8078), at below-normal CPU priority
(smoke_listeners.Server); a new SQLite database per test.
"""

from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eoproto as eo  # noqa: E402
from smoke_listeners import FORBIDDEN, Server, free_port  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
TESTS = REPO / "tests" / "server" / "packets"


class Mismatch(Exception):
    pass


def tokens(template: str) -> list[str]:
    out, i = [], 0
    while i < len(template):
        if template[i] == " ":
            i += 1
        elif template[i] == "'":
            end = template.index("'", i + 1)
            out.append(template[i : end + 1])
            i = end + 1
        else:
            end = template.find(" ", i)
            end = len(template) if end < 0 else end
            out.append(template[i:end])
            i = end
    return out


def build(template: str, values: dict[str, int]) -> bytes:
    data = b""
    for t in tokens(template):
        if t.startswith("'"):
            data += t[1:-1].encode("latin-1")
        elif t.startswith("${"):
            name, width = t[2:-1].split(":")
            data += eo.enc_number(values[name], int(width))
        else:
            data += bytes([int(t, 16)])
    return data


def match(template: str, data: bytes, values: dict[str, int]) -> None:
    """Checks data against an expectation template; fills captured values."""
    pos = 0
    for t in tokens(template):
        if t in ("..", "**"):
            return
        if t.startswith("'"):
            want = t[1:-1].encode("latin-1")
        elif t.startswith("<"):
            name, width = t[1:-1].split(":")
            n = int(width)
            if pos + n > len(data):
                raise Mismatch(f"short packet: {data.hex(' ')} for {template!r}")
            values[name] = eo.dec_number(data[pos : pos + n])
            pos += n
            continue
        elif t == "??":
            pos += 1
            continue
        elif t.startswith("${"):
            name, width = t[2:-1].split(":")
            want = eo.enc_number(values[name], int(width))
        else:
            want = bytes([int(t, 16)])
        if data[pos : pos + len(want)] != want:
            raise Mismatch(f"at byte {pos}: got {data.hex(' ')}, expected {template!r}")
        pos += len(want)
    if pos != len(data):
        raise Mismatch(f"{len(data) - pos} extra byte(s): got {data.hex(' ')}, expected {template!r}")


class Trace:
    """The server packets of one oracle session, by family/action, in order.

    The oracle captures' format: a header line {"session": n, "name": ...}, then records {"ev": "connect" | "in" |
    "out" | "disconnect" | ..., "sock", "tick", "ms", "hex"} with the bytes as they crossed the wire. Each socket's
    first server packet is the raw init reply (kept under INIT); the later ones are decoded with the server multiple
    it announced.
    """

    INIT = (255, 255)

    def __init__(self, path: Path, session: str | int):
        self.packets: dict[tuple[int, int], list[bytes]] = {}
        lines = path.read_text(encoding="utf-8").splitlines()
        header = json.loads(lines[0])
        if session not in (header.get("session"), header.get("name")):
            raise SystemExit(f"{path}: session {header.get('session')} {header.get('name')!r}, not {session!r}")
        multiples: dict[int, int] = {}
        for line in lines[1:]:
            record = json.loads(line)
            if record.get("ev") == "connect":
                multiples.pop(record["sock"], None)
            if record.get("ev") != "out":
                continue
            raw = bytes.fromhex(record["hex"])
            while raw:
                size = eo.dec_number(raw[:2])
                packet, raw = raw[2 : 2 + size], raw[2 + size :]
                if record["sock"] not in multiples:
                    multiples[record["sock"]] = packet[5]
                    self.packets.setdefault(self.INIT, []).append(packet)
                    continue
                plain = eo.deinterleave(multiples[record["sock"]], eo.flip(packet))
                self.packets.setdefault((plain[1], plain[0]), []).append(plain[2:])
        self.taken: dict[tuple[int, int], int] = {}

    def next(self, family: int, action: int) -> bytes:
        k = self.taken.get((family, action), 0)
        self.taken[(family, action)] = k + 1
        try:
            return self.packets[(family, action)][k]
        except (KeyError, IndexError):
            raise Mismatch(f"the trace has no packet #{k + 1} of {family}/{action}") from None


def masked(data: bytes, masks: list[list[int]]) -> bytes:
    """data with each [offset, length] range (a negative offset counts from the end) set to zero."""
    out = bytearray(data)
    for offset, length in masks:
        start = offset if offset >= 0 else len(out) + offset
        out[start : start + length] = bytes(min(length, max(0, len(out) - start)))
    return bytes(out)


def check(template: str, data: bytes, values: dict[str, int], trace: Trace | None, key: tuple[int, int],
          trace_values: dict[str, int], masks: list[list[int]]) -> None:
    """data against the expectation; with a trace, against the traced packet under the template's masks."""
    data = masked(data, masks)
    if trace is None:
        match(template, data, values)
        return
    traced = masked(trace.next(*key), masks)
    match(template, traced, trace_values)  # the trace bears the derived expectation out
    match(trace_template(template, traced), data, values)


def following_again(steps: list[dict], step: dict) -> bool:
    """The step after this send is an expect with "again": the send is made there, as a request."""
    at = next(i for i, s in enumerate(steps) if s is step)
    return at + 1 < len(steps) and "expect" in steps[at + 1] and bool(steps[at + 1].get("again"))


def run_test(a, path: Path) -> str:
    test = json.loads(path.read_text(encoding="utf-8"))
    provenance = test.get("provenance", "derived")
    trace = None
    if isinstance(provenance, dict):
        trace_path = a.oracle / provenance["trace"]
        if not trace_path.exists():
            return f"SKIP: the trace {trace_path} is not here (--oracle)"
        trace = Trace(trace_path, provenance["session"])
    rng = random.Random(path.name)
    db = a.root / "data" / "packet_test.sqlite"
    db.unlink(missing_ok=True)
    subprocess.run([str(a.dbtool), "init", str(db)], check=True, capture_output=True)
    tcp = free_port(set())
    ws = free_port({tcp})
    server = Server(a.exe, a.root, {
        "VERITY_NETWORK_TCP_BIND": "127.0.0.1", "VERITY_NETWORK_WS_BIND": "127.0.0.1",
        "VERITY_NETWORK_TCP_PORT": str(tcp), "VERITY_NETWORK_WS_PORT": str(ws),
        "VERITY_NETWORK_TRUSTED_PROXIES": "127.0.0.1", "VERITY_DATABASE_SQLITE_PATH": "data/packet_test.sqlite",
        **test.get("env", {}),
    })
    sessions: dict[str, eo.Session] = {}
    values: dict[str, int] = {}
    trace_values: dict[str, int] = {}  # what the trace captured: its own session ids
    request: tuple[int, int, bytes] = (0, 0, b"")  # a send an "again" expect makes (following_again)
    try:
        if not server.wait_for("listening:"):
            raise Mismatch("server did not start")
        for step in test["steps"]:
            if "connect" in step:
                address = step.get("address") or f"10.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}"
                s = eo.Session.websocket("127.0.0.1", ws, headers={"X-Forwarded-For": address})
                sessions[step["connect"]] = s
                reply = s.hello(str(rng.randint(10**9, 4 * 10**9)).encode(), tuple(step.get("version", (0, 0, 28))))
                check(step.get("init_reply", "ff ff 02 .."), reply, values, trace, Trace.INIT, trace_values,
                      step.get("mask", []))
                if reply[2] == 2:
                    s.accept(reply)
            elif "account" in step:
                name, password = (text.encode() for text in step["account"])
                s = sessions[step["on"]]
                checked = s.request(eo.OP_ACCOUNT, eo.AC_REQUEST, name)
                if checked.endswith(b"NO"):
                    raise Mismatch(f"account {name!r}: the name check says {checked.hex(' ')}")
                form = (eo.enc_number(eo.dec_number(checked[:2]), 2) + bytes([eo.BREAK]) +
                        eo.fields(name, password, b"Real Name", b"Location", b"mail@example.com", b"serialc",
                                  b"serialh"))
                time.sleep(eo.CREATE_COOLDOWN_S)  # the check's cooldown (account_flow.create)
                created = s.request(eo.OP_ACCOUNT, eo.AC_NEW, form, reply=(eo.OP_ACCOUNT, eo.AC_RESULT))
                if eo.dec_number(created[:2]) != eo.ACCOUNT_CREATED:
                    raise Mismatch(f"account {name!r}: the create says {created.hex(' ')}")
            elif "send" in step:
                family, action, template = step["packet"]
                request = (family, action, build(template, values))
                if not following_again(test["steps"], step):
                    sessions[step["send"]].send(*request)
            elif "expect" in step:
                family, action, template = step["packet"]
                s = sessions[step["expect"]]
                if step.get("again"):
                    again_on = tuple(build(prefix, values) for prefix in step["again"]) \
                        if isinstance(step["again"], list) else ()
                    data = s.request(*request, reply=(family, action), again_on=again_on,
                                     timeout=step.get("timeout", eo.REQUEST_S))
                else:
                    data = s.expect(family, action, step.get("timeout", 10))
                check(template, data, values, trace, (family, action), trace_values, step.get("mask", []))
            elif "silence" in step:
                try:
                    f, act, data = sessions[step["silence"]].recv(step.get("seconds", 1))
                    raise Mismatch(f"unexpected {f}/{act}: {data.hex(' ')}")
                except TimeoutError:
                    pass
            elif "closed" in step:
                try:
                    while True:
                        sessions[step["closed"]].recv(step.get("seconds", 5))
                except ConnectionError:
                    pass
                except TimeoutError:
                    raise Mismatch(f"connection {step['closed']} still open") from None
            elif "sleep" in step:
                time.sleep(step["sleep"])
        return "trace-confirmed" if trace else "derived, not yet trace-confirmed"
    finally:
        for s in sessions.values():
            s.close()
        server.stop()
        db.unlink(missing_ok=True)


def trace_template(template: str, traced: bytes) -> str:
    """The traced bytes as an expectation, keeping the test's masks (`??`, `<var>`, `..`) where it has them."""
    out, pos = [], 0
    for t in tokens(template):
        if t == "..":
            out.append("..")
            return " ".join(out)
        if t == "**":
            break  # the rest exactly as traced
        if t == "??":
            out.append("??")
            pos += 1
        elif t.startswith("<") or t.startswith("${"):
            out.append(t)  # values of this run (session ids ...): the trace's own are of another run
            pos += int(t.split(":")[1].rstrip(">}"))
        else:
            n = len(t) - 2 if t.startswith("'") else 1
            out += [f"{b:02x}" for b in traced[pos : pos + n]]
            pos += n
    out += [f"{b:02x}" for b in traced[pos:]]
    return " ".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True, type=Path)
    ap.add_argument("--dbtool", required=True, type=Path)
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--oracle", type=Path, default=REPO.parent / "oracle-out")
    ap.add_argument("tests", nargs="*", type=Path)
    a = ap.parse_args()
    assert FORBIDDEN == 8078
    failures = 0
    for path in a.tests or sorted(TESTS.glob("*.json")):
        try:
            status = run_test(a, path)
            print(status.replace("SKIP:", f"SKIP {path.stem}:") if status.startswith("SKIP") else
                  f"PASS {path.stem} ({status})", flush=True)
        except Mismatch as e:
            failures += 1
            print(f"FAIL {path.stem}: {e}", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
