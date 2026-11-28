"""Lockstep replay of a whole oracle run: the original 0.0.28 server's trace, played against a hooks build of ours,
compared byte for byte on the wire.

    python -I server/tools/oracle_replay.py --exe <hooks verity-server> --dbtool <verity-dbtool> --root <server folder>
        --trace <run.jsonl>

The server must be a -DVERITY_TEST_HOOKS=ON build (the *-hooks presets); it runs with VERITY_TEST_LOCKSTEP=1, so its
game timer, clock seeds, socket handles and database results are the replay's to give (server/src/app/TestHooks.h).
The trace is the oracle capture's full-run JSONL from the original's start (tick 0): optional header lines without "ev",
then records in true order:

    {"ev": "start", "tick": 0, "rng_boot"}     the process started (srand(1) of the RTL's startup)
    {"ev": "seed", "tick", "srand"}            randomize() took this clock value (the form's constructor, then pings)
    {"ev": "connect", "sock", "tick"}          a client connected; its socket handle
    {"ev": "in", "sock", "tick", "hex"}        bytes the client sent, as on the wire
    {"ev": "out", "sock", "tick", "hex"}       bytes the server sent, as on the wire
    {"ev": "dbresult", "tick"}                 a database result ran (OnResult on the main thread)
    {"ev": "disconnect", "sock", "tick"}       the connection ended
    {"ev": "tick", "tick", "ms"}               a timer firing starts (its time: Now() reads it, VERITY_TEST_CLOCK)
    {"ev": "timer", "tick"}                    timer statistics (ignored)

A record at tick T happened after firing T and before firing T + 1, so before it the replay fires the game timer
until the counter reads T. Every seed is queued before the server starts (VERITY_TEST_SEEDS: the first randomize()
is in the form's constructor): randomize() takes them in order, and each seed record checks that exactly that many
have been taken by its tick, so a different number of randomize() calls shows as a mismatch. Each connection gets the original's socket handle and sends the captured
bytes; with the same seeds and the same number of random() calls our multiples, sequence starts and session ids
are the original's, so those bytes stay valid. Every byte the server sends must equal the trace, in order, per
socket. Without dbresult records a held result is released when an expected packet does not come.

The first mismatch stops the run: its record number, the expected and received bytes, and the decoded packets.
Listeners on 127.0.0.1 only, on proved-free high ports (never 8078), at below-normal CPU priority
(smoke_listeners.Server); a new SQLite database.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from smoke_listeners import FORBIDDEN, Server, free_port  # noqa: E402


class Mismatch(Exception):
    pass


class Exited(Exception):
    """The server process ended (after a shutdown, Game_Tick's Application->Terminate)."""


def is_shutdown_broadcast(hex_bytes: str) -> bool:
    """Server_Shutdown's SYSTEM/CLOSE "r" (AC_CLOSE 14, OP_SYSTEM 35, 'r'): the trace has no record of the window's
    WM_CLOSE itself, so the replay closes ours (the console's shutdown) where this first broadcast stands."""
    data = bytes.fromhex(hex_bytes)
    plain = bytes((b + 128) % 256 if b != 128 else b for b in data[2:])
    return len(plain) == 3 and set(plain) == {14, 35, ord("r")}


class Replay:
    def __init__(self, server: Server, port: int):
        self.server = server
        self.port = port
        self.sockets: dict[int, socket.socket] = {}
        self.received: dict[int, bytes] = {}
        self.ms = 0
        self.skew = 0.0
        self.shutting_down = False
        self.state = self.command("test.state")

    def command(self, line: str) -> dict[str, int]:
        reply = self.server.command(line)
        if reply == "":
            try:
                self.server.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                raise Mismatch(f"{line}: no reply") from None
            raise Exited()
        if not reply.startswith("ok"):
            raise Mismatch(f"{line}: {reply}")
        words = reply.split()[1:]
        return {words[i]: int(words[i + 1]) for i in range(0, len(words) - 1, 2)}

    def clock(self, ms: float) -> None:
        # Now() is GetLocalTime: whole ms, with its own phase against the trace's QPC ms (self.skew)
        whole = math.floor(ms + self.skew)
        if whole != self.ms:
            self.server.command(f"test.clock {whole}")
            self.ms = whole

    def advance(self, tick: int) -> None:
        # after a shutdown one firing at a time, so the firing in which the server ends is known exactly
        while self.state["tick"] < tick:
            if self.shutting_down:
                # the logout saves run on the database thread in the original's real time: Game_Tick ends the
                # server only once that thread has gone idle (Database_TryShutdown)
                self.settle()
            step = 1 if self.shutting_down else tick - self.state["tick"]
            self.state = self.command(f"test.tick {step}")
        if self.state["tick"] != tick:
            raise Mismatch(f"the timer reads {self.state['tick']}, the trace {tick}")

    def wait(self, key: str, value: int, what: str, seconds: float = 10) -> None:
        end = time.time() + seconds
        while time.time() < end:
            self.state = self.command("test.state")
            if self.state[key] >= value:
                return
            time.sleep(0.01)
        raise Mismatch(f"{what}: {key} is {self.state[key]}, waited for {value}")

    def connect(self, sock_id: int, addr: str = "127.0.0.1") -> None:
        self.command(f"test.id {sock_id}")
        accepted = self.state["accepted"]
        # from the trace's own loopback address (the address guards count per ip)
        if not addr.startswith("127."):
            raise Mismatch(f"connect from {addr}: only loopback addresses can be replayed")
        s = socket.create_connection(("127.0.0.1", self.port), timeout=10, source_address=(addr, 0))
        self.sockets[sock_id] = s
        self.received[sock_id] = b""
        self.wait("accepted", accepted + 1, f"connect {sock_id}")

    def settle(self) -> None:
        """The database thread at rest, as the original's was when the client's next bytes came (the trace's gaps
        are hundreds of ms; the replay's are not): suspended on an empty queue, or waiting with a held result.
        Mysqltask.cpp EnqueueTask drops a query of the same player and type as the one the thread took last until
        the thread has looked at an empty queue again (after its Sleep(25)), so sending sooner loses queries."""
        end = time.time() + 5
        while time.time() < end:
            state = self.command("test.state")
            if state.get("held", 0) > 0 or (state.get("worker_suspended", 1) == 1 and state.get("queued", 0) == 0):
                self.state = state
                return
            time.sleep(0.005)
        raise Mismatch(f"the database thread did not come to rest: {state}")

    def send(self, sock_id: int, data: bytes) -> None:
        self.settle()
        handled = self.state["bytes"]
        self.sockets[sock_id].sendall(data)
        self.wait("bytes", handled + len(data), f"in on {sock_id}")

    def expect(self, sock_id: int, data: bytes, may_release: bool) -> None:
        s = self.sockets[sock_id]
        have = self.received[sock_id]
        end = time.time() + 10
        while len(have) < len(data):
            s.settimeout(0.3)
            try:
                chunk = s.recv(65536)
            except TimeoutError:
                chunk = None
            if chunk == b"":
                raise Mismatch(f"socket {sock_id} closed; expected {data.hex(' ')}")
            if chunk:
                have += chunk
                continue
            if may_release and self.command("test.state")["held"] > 0:
                self.state = self.command("test.db_release")
                continue
            if time.time() > end:
                raise Mismatch(f"socket {sock_id}: got {have.hex(' ') or 'nothing'}, expected {data.hex(' ')}")
        if have[: len(data)] != data:
            raise Mismatch(f"socket {sock_id}: got {have[:len(data)].hex(' ')}, expected {data.hex(' ')}")
        self.received[sock_id] = have[len(data) :]

    def close(self, sock_id: int) -> None:
        s = self.sockets.pop(sock_id, None)
        if s is not None:
            s.close()


def sql_steps(trace: Path, records: list[dict]) -> list[tuple[float, str]]:
    """The database changes the oracle's client made between and during sessions ("SQL: ..." client steps in each
    session file's header, timed from the session's start), placed on the full trace's ms clock: a session starts
    at its first connect record, which is its first "connect from" step."""
    connects = [r for r in records if r.get("ev") == "connect"]
    steps: list[tuple[float, str]] = []
    for session in sorted(trace.parent.glob("s[0-9]*_*.jsonl")):
        header = json.loads(session.read_text(encoding="utf-8").split("\n", 1)[0])
        client = header.get("client_steps", [])
        # a SELECT changes nothing: only the statements that write are replayed
        sqls = [s for s in client if s.get("step", "").startswith("SQL: ")
                and not s["step"][5:].lstrip().upper().startswith("SELECT")]
        if not sqls:
            continue
        first = next((s for s in client if "connect from" in s.get("step", "")), None)
        start = header.get("trace_offsets", [0])[0]
        # the session's first connect record: the first connect at or after its slice's start in the full trace
        anchor = next((r for r in connects if r["_offset"] >= start), None)
        if first is None or anchor is None:
            raise SystemExit(f"{session.name}: SQL steps with no connect to place them by")
        zero = anchor["ms"] - first["t"] * 1000
        steps += [(zero + s["t"] * 1000, s["step"][5:]) for s in sqls]
    return sorted(steps)


def run_sql(db: Path, statement: str) -> None:
    con = sqlite3.connect(str(db))
    # the schema's triggers call the server's MYSQL_* functions; the oracle's values are in range
    con.create_function("MYSQL_INT", 3, lambda x, lo, hi: x)
    con.create_function("MYSQL_CHAR", 2, lambda x, n: x)
    con.create_function("MYSQL_DATE", 1, lambda x: x)
    # names compare without case, as MySQL's default collation did (the server registers the same)
    con.create_collation("MYSQL_CI", lambda x, y: (x.lower() > y.lower()) - (x.lower() < y.lower()))
    try:
        con.execute(statement)
        con.commit()
    finally:
        con.close()


def load(path: Path) -> list[dict]:
    records = []
    offset = 0
    with path.open("rb") as f:
        for n, raw in enumerate(f, start=1):
            if raw.strip():
                record = json.loads(raw)
                record["_line"] = n
                record["_offset"] = offset
                records.append(record)
            offset += len(raw)
    return records


def reset_cache(root: Path, source: Path) -> None:
    """The oracle starts every run with the server folder's cache/ reset from the archive's copy."""
    cache = root / "cache"
    cache.mkdir(exist_ok=True)
    for old in cache.iterdir():
        if old.is_file() and old.name != ".gitkeep":
            old.unlink()
    for new in source.iterdir():
        if new.is_file() and new.name != ".gitkeep":
            shutil.copyfile(new, cache / new.name)


def same_cache(root: Path, expected: Path) -> list[str]:
    """The cache files that differ from the oracle's copy after its shutdown (an empty list: all equal)."""
    names = {p.name for p in expected.iterdir() if p.is_file()} | {
        p.name for p in (root / "cache").iterdir() if p.is_file()}
    return sorted(n for n in names if n != ".gitkeep" and (
        not (root / "cache" / n).is_file() or not (expected / n).is_file()
        or (root / "cache" / n).read_bytes() != (expected / n).read_bytes()))


def status_writes(log: Path) -> list[dict[str, str]]:
    """Each UPDATE endl_server the server ran, from its --sql-log output, as {column: value text}."""
    writes = []
    if not log.is_file():
        return writes
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        at = line.find("UPDATE endl_server SET ")
        if at < 0:
            continue
        values = {}
        for part in line[at + len("UPDATE endl_server SET "):].split(","):
            key, _, value = part.partition("=")
            values[key.strip()] = value.strip().strip("'")
        writes.append(values)
    return writes


def chat_logs_differ(root: Path, trace_dir: Path) -> list[str] | None:
    """The chat log files (ChatLog = on) that differ from the oracle's server_logs/ copies; None when the run has
    none. Line ends are compared as text (the original's text-mode "\\n" is CRLF on Windows only)."""
    theirs = sorted((trace_dir / "server_logs").glob("chat*.log"))
    if not theirs:
        return None
    ours = {p.name for p in (root / "logs").glob("chat*.log")}
    differ = sorted(ours - {p.name for p in theirs})
    for path in theirs:
        mine = root / "logs" / path.name
        if not mine.is_file() or mine.read_bytes().replace(b"\r\n", b"\n") != path.read_bytes().replace(
                b"\r\n", b"\n"):
            differ.append(path.name)
    return differ


def replay(a, records: list[dict]) -> int:
    if a.cache is not None:
        reset_cache(a.root, a.cache)
    # a run's chat logs start empty, as the oracle's run folder did
    for old in (a.root / "logs").glob("chat*.log"):
        old.unlink()
    db = a.root / "data" / "oracle_replay.sqlite"
    db.unlink(missing_ok=True)
    subprocess.run([str(a.dbtool), "init", str(db)], check=True, capture_output=True)
    tcp = free_port(set())
    ws = free_port({tcp})
    seeds = [record for record in records if record.get("ev") == "seed"]
    start = next((record for record in records if record.get("ev") == "start" and "local" in record), None)
    maploads = [record for record in records if record.get("ev") == "mapload"]
    npcnow_file = a.root / "data" / "oracle_replay_npcnow.txt"
    npc_steps: dict[int, str] = {}
    clock_env = {}
    if start:
        clock_env["VERITY_TEST_CLOCK"] = start["local"]
        if maploads:
            # Now() while each map loads: the original's reading (now_time_ms) on the trace's clock
            hms, frac = start["local"].split(" ")[1].split(".")
            h, m, s = (int(x) for x in hms.split(":"))
            start_of_day = ((h * 60 + m) * 60 + s) * 1000 + int(frac)
            begin = maploads[0]

            def offset(r: dict) -> int:
                return r["now_time_ms"] - start_of_day + (r["now_date"] - begin["now_date"]) * 86400000

            clock_env["VERITY_TEST_CLOCK_MS"] = str(offset(begin))
            # a map's npcs are stamped while it loads, between its own record and the next one: --stamp-at picks
            # the reading the clock takes then
            stamps = []
            for r, nxt in zip(maploads, maploads[1:] + maploads[-1:]):
                if r.get("phase") == "map":
                    stamps.append(f"{r['map']}:{offset(nxt if a.stamp_at == 'next' else r)}")
            clock_env["VERITY_TEST_MAPLOAD"] = ",".join(stamps)
            # hook v5: each Npc constructor's own reading, and the readings of the respawn checks in each npc tick
            # (only the form's load: an Npc made later, by a map reload, reads the trace's clock as it plays)
            npcnow = [record for record in records if record.get("ev") == "npcnow" and record["tick"] == 0]
            if npcnow:
                npcnow_file.write_text("".join(f"{offset(record)}\n" for record in npcnow), encoding="ascii")
                clock_env["VERITY_TEST_NPCNOW_FILE"] = str(npcnow_file)
            for record in records:
                if record.get("ev") == "npctick" and record.get("phase") == "end" and record.get("check_now_steps"):
                    npc_steps[record["tick"]] = ",".join(
                        f"{k}:{offset({'now_time_ms': ms, 'now_date': record['now_date']})}"
                        for k, ms in record["check_now_steps"])
        if a.boot_ms is not None:
            clock_env["VERITY_TEST_CLOCK_MS"] = str(int(a.boot_ms))
    server = Server(a.exe, a.root, {
        "VERITY_TEST_LOCKSTEP": "1",
        # queued before the form's constructor, whose randomize() takes the first one
        "VERITY_TEST_SEEDS": ",".join(str(record["srand"]) for record in seeds),
        **clock_env,
        **({"VERITY_TEST_SQLLOG": "1", "VERITY_TEST_THREADLOG": "1"} if a.sql_log else {}),
        "VERITY_NETWORK_TCP_BIND": "127.0.0.1", "VERITY_NETWORK_WS_BIND": "127.0.0.1",
        "VERITY_NETWORK_TCP_PORT": str(tcp), "VERITY_NETWORK_WS_PORT": str(ws),
        "VERITY_DATABASE_SQLITE_PATH": "data/oracle_replay.sqlite",
    })
    done = 0
    try:
        if not server.wait_for("listening:"):
            raise SystemExit("server did not start:\n" + "\n".join(server.log))
        if not any("TEST HOOKS: lockstep" in line for line in server.log):
            raise SystemExit("not a lockstep hooks build (-DVERITY_TEST_HOOKS=ON and VERITY_TEST_LOCKSTEP=1)")
        # stderr is drained so a long run never blocks on a full pipe (stdout carries the test.* replies)
        # with --sql-log the whole log is also kept in <root>/data/replay_server.log
        keep = open(Path(a.root) / "data" / "replay_server.log", "w", encoding="utf-8") if a.sql_log else None

        def drain() -> None:
            for line in iter(server.proc.stderr.readline, b""):
                text = line.decode(errors="replace").rstrip()
                server.log.append(text)
                del server.log[:-200]
                if keep is not None:
                    keep.write(text + "\n")
                    keep.flush()

        threading.Thread(target=drain, daemon=True).start()
        r = Replay(server, tcp)
        if start and maploads:
            # Now() against the trace's ms: the map-load records hold both; Now() floors to whole ms, so the upper
            # envelope of (Now() - start - ms) is the phase between the two clocks
            r.skew = max(m["now_time_ms"] - start_of_day - m["ms"] for m in maploads)
        for record in maploads:
            if record.get("phase") != "map" or "rng" not in record:
                continue
            reply = server.command(f"test.boot_rng {record['map']}")
            want = f"ok lo {record['rng']['lo']} hi {record['rng']['hi']}"
            if reply != want:
                print(f"MISMATCH at trace line {record['_line']} (mapload, map {record['map']}): our RNG when the "
                      f"map began: {reply}; the original's: {want}")
                return 1
        if "VERITY_TEST_NPCNOW_FILE" in clock_env:
            boot = r.command("test.state")
            want = sum(1 for record in records if record.get("ev") == "npcnow" and record["tick"] == 0)
            if boot["npcnow_taken"] != want or boot["npcnow_left"] != 0:
                print(f"MISMATCH at boot: the npcs read Now() {boot['npcnow_taken']} time(s) with "
                      f"{boot['npcnow_left']} reading(s) left; the original's npcs read it {want} times")
                return 1
        with_dbresults = any(record.get("ev") == "dbresult" for record in records)
        taken = 0
        failures = 0
        exited_at = None
        pending_sql = sql_steps(a.trace, records)
        for record in records:
            ev = record.get("ev")
            if ev is None or "tick" not in record or ev in ("start", "timer", "mapload", "rng", "npcnow", "npctick"):
                continue
            if a.until_tick is not None and record["tick"] > a.until_tick:
                break
            # the oracle client's database changes, at their time on the trace's clock. The original's database
            # thread had long written what it had queued (a logout's save) when its client made them, hundreds of ms
            # later; ours may still be writing (a slow build: sanitizers), and a save that lands after the change
            # undoes it. So the thread comes to rest first.
            while pending_sql and "ms" in record and pending_sql[0][0] <= record["ms"]:
                r.settle()
                run_sql(db, pending_sql.pop(0)[1])
            try:
                if start and "ms" in record:
                    r.clock(record["ms"])
                if ev == "tick":
                    if "rng" in record:
                        # the state before the firing: a different number of random() calls shows at its tick
                        r.advance(record["tick"] - 1)
                        state = r.command("test.state")
                        want = (record["rng"]["lo"], record["rng"]["hi"])
                        if (state["lo"], state["hi"]) != want:
                            raise Mismatch(f"RNG state lo {state['lo']} hi {state['hi']} before firing "
                                           f"{record['tick']}, the original's lo {want[0]} hi {want[1]} "
                                           f"({state['draws']} draw(s) since seed {state['seed']})")
                    # the firing at the trace's time: Now() reads its ms while it runs, and its respawn checks
                    # read the original's own steps
                    if record["tick"] in npc_steps:
                        r.server.command(f"test.npcclock {npc_steps[record['tick']]}")
                    r.advance(record["tick"])
                    continue
                r.advance(record["tick"])
                if ev == "seed":
                    # randomize() at the same point: every seed up to this one taken, none after it
                    taken += 1
                    left = r.command("test.state")["seeds"]
                    if left != len(seeds) - taken:
                        raise Mismatch(f"{len(seeds) - left} randomize() call(s) by tick {record['tick']}, "
                                       f"the trace {taken}")
                elif ev == "connect":
                    r.connect(record["sock"], record.get("addr", "127.0.0.1"))
                    if a.keep_going:
                        print(f"line {record['_line']} connect {record['sock']} at tick {record['tick']}: "
                              f"{r.command('test.state')['draws']} draw(s) since the last seed")
                elif ev == "in":
                    r.send(record["sock"], bytes.fromhex(record["hex"]))
                elif ev == "out" and record["sock"] < 0:
                    # SendText on a socket already gone (rc -1): nothing reached any client
                    pass
                elif ev == "out":
                    if not r.shutting_down and is_shutdown_broadcast(record["hex"]):
                        # the window's close: FormClose -> Server_Shutdown, at this point of the trace
                        reply = server.command("shutdown")
                        if not reply.startswith("shutting down"):
                            raise Mismatch(f"shutdown: {reply}")
                        r.shutting_down = True
                    r.expect(record["sock"], bytes.fromhex(record["hex"]), not with_dbresults)
                elif ev == "dbresult":
                    r.wait("held", 1, "dbresult")
                    r.state = r.command("test.db_release")
                elif ev == "disconnect":
                    r.close(record["sock"])
            except (Exited, Mismatch, OSError) as e:
                if r.shutting_down and server.proc.poll() is not None:
                    exited_at = record
                    break
                if isinstance(e, Exited):
                    print(f"MISMATCH at trace line {record['_line']} ({ev}, tick {record.get('tick')}): the server "
                          f"ended (exit code {server.proc.returncode}) with no shutdown in the trace")
                    print("server log (last lines):\n  " + "\n  ".join(server.log[-15:]))
                    return 1
                print(f"MISMATCH at trace line {record['_line']} ({ev}, tick {record.get('tick')}): {e}")
                print(f"server state: {r.command('test.state')}")
                print("server log (last lines):\n  " + "\n  ".join(server.log[-15:]))
                failures += 1
                if not a.keep_going or failures >= 20:
                    return 1
                if ev == "out":
                    r.received[record["sock"]] = b""  # diagnosis only: drop what came and go on
            done += 1
        if r.shutting_down:
            # the original ended in Game_Tick (Application->Terminate) during the trace's last firing, and sent
            # nothing after the records already matched
            last_tick = max(record["tick"] for record in records if record.get("ev") == "tick")
            # the firing that calls Application->Terminate still answers its test.tick: the server then ends, so the
            # last firing that answered is the one it ended in
            try:
                server.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                print(f"MISMATCH at the end: the server still runs after the trace's last firing {last_tick}")
                print(f"server state: {r.command('test.state')}")
                print("server log (last lines):\n  " + "\n  ".join(server.log[-15:]))
                return 1
            ended = r.state["tick"]
            rest = records[records.index(exited_at):] if exited_at is not None else []
            later = [rec for rec in rest if rec.get("ev") in ("out", "in", "dbresult")]
            if server.proc.returncode != 0 or ended != last_tick or later:
                print(f"MISMATCH at the end: the server ended in firing {ended} with exit code "
                      f"{server.proc.returncode}; the original in firing {last_tick} with 0; "
                      f"{len(later)} record(s) of traffic left")
                return 1
            flushed = a.trace.parent / "cache_after_shutdown"
            if flushed.is_dir():
                differ = same_cache(a.root, flushed)
                if differ:
                    print(f"MISMATCH at the end: the cache files flushed at shutdown differ from the original's: "
                          f"{', '.join(differ)}")
                    return 1
            chat = chat_logs_differ(a.root, a.trace.parent)
            if chat:
                print(f"MISMATCH at the end: chat log(s) differ from the original's: {', '.join(chat)}")
                return 1
            print(f"MATCH: {done} records, every server byte as the original sent it; shut down and ended in "
                  f"firing {ended} with exit code 0, as the original"
                  + ("; the flushed cache files equal the original's" if flushed.is_dir() else ""))
            return 0
        state = r.command("test.state")
        if failures:
            print(f"{failures} mismatch(es)")
            return 1
        if state["seeds"]:
            print(f"MISMATCH at the end: {state['seeds']} seed(s) never taken (fewer randomize() calls than the trace)")
            return 1
        if a.status_tsv is not None:
            # the status row UpdateServerStatus wrote (T:Status_Tick), as the oracle's dump of endl_server at the end
            header, values = a.status_tsv.read_text(encoding="utf-8").splitlines()[:2]
            columns = header.split("\t")
            r.settle()
            con = sqlite3.connect(str(db))
            try:
                ours = con.execute(f"SELECT {', '.join(columns)} FROM endl_server").fetchall()
            finally:
                con.close()
            want = [tuple(values.split("\t"))]
            got = [tuple(str(v) for v in row) for row in ours]
            if got != want:
                # The original's DB thread may not have applied its last writes when the oracle dumped the table
                # (SEMANTICS.md S-THREAD): then its row must be one of the rows we wrote (--sql-log keeps them).
                written = status_writes(Path(a.root) / "data" / "replay_server.log") if a.sql_log else []
                original = dict(zip(columns, want[0]))
                hits = [n for n, w in enumerate(written, 1) if all(original.get(k) == v for k, v in w.items())]
                if not hits:
                    print(f"MISMATCH at the end: endl_server {got}, the original's {want}" +
                          ("" if a.sql_log else " (--sql-log shows whether it is one of our earlier writes)"))
                    return 1
                print(f"endl_server: the original's final row {want[0]} is our status write {hits[-1]} of "
                      f"{len(written)}; ours at the end is {got[0]} (its later writes were not in its table when it "
                      f"was dumped: S-THREAD)")
            else:
                print(f"endl_server at the end equals the original's: {want[0]}")
        chat = chat_logs_differ(a.root, a.trace.parent)
        if chat:
            print(f"MISMATCH at the end: chat log(s) differ from the original's: {', '.join(chat)}")
            return 1
        if chat is not None:
            print("the chat log files equal the original's")
        print(f"MATCH: {done} records, tick {state['tick']}, every server byte as the original sent it")
        return 0
    finally:
        server.stop()
        db.unlink(missing_ok=True)
        npcnow_file.unlink(missing_ok=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True, type=Path)
    ap.add_argument("--dbtool", required=True, type=Path)
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--trace", required=True, type=Path)
    ap.add_argument("--keep-going", action="store_true",
                    help="diagnosis: report up to 20 mismatches and the random() draws at each connection")
    ap.add_argument("--until-tick", type=int, help="diagnosis: stop at this tick")
    ap.add_argument("--sql-log", action="store_true", help="diagnosis: the server prints every SQL statement")
    ap.add_argument("--stamp-at", choices=("begin", "next"), default="next",
                    help="the clock while a map loads: its own record's reading, or the next record's (default: the "
                    "next, as the npcs are made after the map's record; runs A2 and C match with it)")
    ap.add_argument("--cache", type=Path,
                    help="reset the server folder's cache/ from this folder first (the archive's src/cache), as the "
                         "oracle did before every run")
    ap.add_argument("--status-tsv", type=Path,
                    help="the oracle's endl_server_at_end.tsv: the status row must equal it at the end (needs a "
                         "server folder with the run's RefreshTime)")
    ap.add_argument("--boot-ms", type=float,
                    help="the trace's ms while the form loads and stamps its npcs (default: the start, 0)")
    a = ap.parse_args()
    assert FORBIDDEN == 8078
    return replay(a, load(a.trace))


if __name__ == "__main__":
    sys.exit(main())
