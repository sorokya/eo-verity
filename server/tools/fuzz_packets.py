"""Packet fuzzer for SEMANTICS.md S-AV (b): finds the places where a packet makes the server fault.

    python3 server/tools/fuzz_packets.py --exe <verity-server> --dbtool <verity-dbtool> --root <server folder>
        --out <dir> [--seed N] [--rounds N] [--admin]

Meant for a sanitizer build (linux-clang-asan, server/docker/fuzz.sh): a fault aborts the server with a report in
<out>/asan.*; the fuzzer records the packets that led to it in <out>/crashes.jsonl, restarts the server and goes on
with the next family/action.

Every connection reaches its state the way a client does: init, accounts made through the protocol, a character
made and entered (OP_PLAY), so only states the original could reach are fuzzed. Each connection is a WebSocket from
a fresh forwarded address and hardware id ([network] trusted_proxies = 127.0.0.1), so the original's bans and
address guards, which the fuzzing trips on purpose, do not stop the run. --admin raises the characters' privilege
first, to reach the admin commands. Listeners on 127.0.0.1 only, proved-free high ports (never 8078).
"""

from __future__ import annotations

import argparse
import json
import random
import sqlite3
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eoproto as eo  # noqa: E402
from account_flow import create, login, settle  # noqa: E402
from smoke_listeners import FORBIDDEN, Server, free_port  # noqa: E402

OP_CHARACTER, OP_PLAY = 3, 5
AC_PLAY = 15
FAMILIES = [1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 16, 17, 18, 19, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31,
            32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 45, 46, 47, 48, 49, 50, 51]
ACTIONS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30,
           31, 33, 34]
ACCOUNTS = [f"fuzz{c}{c}" for c in "abcdefgh"]
PASSWORD = b"fuzzpass1"


def payloads(rng: random.Random) -> list[bytes]:
    """Lengths at every boundary a handler checks, the break byte, large numbers, NULs, and random bytes. Never
    empty: Player_HandlePacket closes the connection on a packet without data, before any handler."""
    out = []
    for n in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 14, 16, 20, 32):
        out.append(bytes(rng.randint(1, 254) for _ in range(n)))
    out += [b"\xff", b"\xff" * 5, b"\xfe" * 8, b"\x01" * 8, b"\xfe\xfe\xff\xfe\xfe\xff", b"\x00", b"a\x00b\xffc",
            bytes(rng.randint(0, 255) for _ in range(120)), b"\xff".join(bytes(rng.randint(1, 254) for _ in
                                                                              range(rng.randint(0, 6)))
                                                                        for _ in range(5))]
    return out


OP_CHAT = 18
CHAT_ACTIONS = (8, 10, 21)  # AC_SET, AC_DO, AC_PUBLIC: the actions Packets.cpp reads commands from
COMMAND_LETTERS = "abcdfghijklmpqrstuvwxyz"


def command_payloads(rng: random.Random, names: list[str]) -> list[bytes]:
    """The '#' player commands and every '$' admin command letter, bare, with a name (own, another, unknown) and
    with numbers or junk after it."""
    out = [b"#", b"#kills", b"#kill", b"$", b"$$"]
    for letter in COMMAND_LETTERS:
        base = f"${letter}"
        out += [base.encode(), f"{base} ".encode()]
        for name in [*names, "nobody", ""]:
            out += [f"{base} {name}".encode(), f"{base} {name} {rng.randint(0, 70000)}".encode(),
                    f"{base} {name} {rng.randint(1, 300)} {rng.randint(0, 99)} {rng.randint(0, 99)}".encode(),
                    f"{base} {name} ".encode() + bytes(rng.randint(1, 254) for _ in range(rng.randint(1, 12)))]
    return out


class Game:
    """One server under test and the accounts that play on it."""

    def __init__(self, a, rng: random.Random):
        self.a, self.rng = a, rng
        self.db_name = "fuzz.sqlite"
        self.db = a.root / "data" / self.db_name
        self.server: Server | None = None
        self.ws = 0
        self.next_account = 0

    def start(self) -> None:
        tcp = free_port(set())
        self.ws = free_port({tcp})
        env = {
            "VERITY_NETWORK_TCP_BIND": "127.0.0.1", "VERITY_NETWORK_WS_BIND": "127.0.0.1",
            "VERITY_NETWORK_TCP_PORT": str(tcp), "VERITY_NETWORK_WS_PORT": str(self.ws),
            "VERITY_NETWORK_TRUSTED_PROXIES": "127.0.0.1", "VERITY_DATABASE_SQLITE_PATH": f"data/{self.db_name}",
        }
        self.server = Server(self.a.exe, self.a.root, env)
        if not self.server.wait_for("listening:"):
            raise SystemExit("server did not start:\n" + "\n".join(self.server.log))
        # Keep both pipes drained (a full pipe would stall the server) and the last lines for a crash record.
        self.tail: deque[str] = deque(maxlen=60)
        self.readers = [threading.Thread(target=self._read, args=(pipe,), daemon=True)
                        for pipe in (self.server.proc.stdout, self.server.proc.stderr)]
        for reader in self.readers:
            reader.start()

    def _read(self, pipe) -> None:
        for line in iter(pipe.readline, b""):
            self.tail.append(line.decode(errors="replace").rstrip())

    def last_lines(self) -> str:
        for reader in self.readers:
            reader.join(timeout=10)
        return "\n".join(self.tail)

    def alive(self) -> bool:
        return self.server is not None and self.server.proc.poll() is None

    def stop(self) -> int:
        code = self.server.stop() if self.server else 0
        self.server = None
        return code

    def connect(self) -> eo.Session:
        address = f"10.{self.rng.randint(0, 255)}.{self.rng.randint(0, 255)}.{self.rng.randint(1, 254)}"
        s = eo.Session.websocket("127.0.0.1", self.ws, headers={"X-Forwarded-For": address})
        s.init(hdid=str(self.rng.randint(10**9, 4 * 10**9)).encode())
        return s

    def make_accounts(self) -> None:
        for name in ACCOUNTS:
            s = self.connect()
            result = create(s, name.encode(), PASSWORD)
            s.close()
            if result.get("create", {}).get("code") != 3:
                raise SystemExit(f"account {name}: {result}")

    def characters(self) -> dict[str, int]:
        con = sqlite3.connect(str(self.db))
        con.create_collation("MYSQL_CI", lambda x, y: (x.lower() > y.lower()) - (x.lower() < y.lower()))
        try:
            rows = con.execute("SELECT c.ident, a.account FROM endl_characters c JOIN endl_accounts a "
                               "ON a.ident = c.ident_account").fetchall()
        finally:
            con.close()
        return {account.lower(): ident for ident, account in rows}

    def raise_privilege(self) -> None:
        con = sqlite3.connect(str(self.db))
        # The schema's update triggers call the server's MYSQL_* functions; the stored values are already in range,
        # so pass-through stand-ins keep every column as it is (privilege 4 and level 10 are in range too).
        con.create_function("MYSQL_INT", 3, lambda x, lo, hi: x)
        con.create_function("MYSQL_CHAR", 2, lambda x, n: x)
        con.create_function("MYSQL_DATE", 1, lambda x: x)
        try:
            con.execute("UPDATE endl_characters SET privilege = 4, level = 10")  # level 5+: not protected
            con.commit()
        finally:
            con.close()

    def make_characters(self) -> None:
        """One character per account, made through the protocol; --admin then raises them all (read at login)."""
        for name in ACCOUNTS:
            s = self.connect()
            if login(s, name.encode(), PASSWORD)["code"] != 3:
                raise SystemExit(f"login {name} refused")
            settle()
            s.send(OP_CHARACTER, eo.AC_REQUEST, b"NEW")
            session = eo.dec_number(s.expect(OP_CHARACTER, eo.AC_RESULT)[:2])
            time.sleep(4)  # the create cooldown the login set
            fields = eo.enc_number(session, 2) + eo.enc_number(0, 2) + eo.enc_number(1, 2) + eo.enc_number(0, 2)
            fields += eo.enc_number(0, 2) + bytes([eo.BREAK]) + ("x" + name[4:] + "char").encode() + bytes([eo.BREAK])
            s.send(OP_CHARACTER, eo.AC_NEW, fields)
            s.expect(OP_CHARACTER, eo.AC_RESULT)
            s.close()
        time.sleep(0.5)
        if set(self.characters()) != set(ACCOUNTS):
            raise SystemExit(f"characters not made: {self.characters()}")
        if self.a.admin:
            self.raise_privilege()

    def enter(self) -> eo.Session:
        """A connection whose character is in the game, on the next account in turn."""
        name = ACCOUNTS[self.next_account % len(ACCOUNTS)]
        self.next_account += 1
        s = self.connect()
        if login(s, name.encode(), PASSWORD)["code"] != 3:
            raise ConnectionError(f"login {name} refused")
        ident = self.characters()[name]
        settle()
        s.send(OP_PLAY, eo.AC_REQUEST, eo.enc_number(ident, 4))
        welcome = s.expect(OP_PLAY, eo.AC_RESULT)
        session = eo.dec_number(welcome[2:4])
        settle()
        s.send(OP_PLAY, AC_PLAY, eo.enc_number(session, 3) + eo.enc_number(ident, 4))
        s.expect(OP_PLAY, eo.AC_RESULT)
        return s


def drain(s: eo.Session, seconds: float) -> bool:
    """Reads replies for a moment; False when the server closed the connection."""
    end = time.time() + seconds
    try:
        while time.time() < end:
            s.recv(max(0.01, end - time.time()))
    except TimeoutError:
        return True
    except (ConnectionError, OSError):
        return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True, type=Path)
    ap.add_argument("--dbtool", required=True, type=Path)
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--rounds", type=int, default=1, help="passes over every family/action")
    ap.add_argument("--admin", action="store_true")
    ap.add_argument("--families", default="", help="comma list to fuzz only these")
    ap.add_argument("--minutes", type=float, default=25, help="no family starts after this many minutes")
    a = ap.parse_args()
    assert FORBIDDEN == 8078
    rng = random.Random(a.seed)
    a.out.mkdir(parents=True, exist_ok=True)
    game = Game(a, rng)
    game.db.unlink(missing_ok=True)
    if subprocess.run([str(a.dbtool), "init", str(game.db)], capture_output=True).returncode != 0:
        raise SystemExit("dbtool init failed")
    families = [int(f) for f in a.families.split(",")] if a.families else FAMILIES
    game.start()
    try:
        return fuzz(a, game, families)
    finally:
        print(f"server exit {game.stop()}", flush=True)


def fuzz(a, game: Game, families: list[int]) -> int:
    game.make_accounts()
    game.make_characters()
    crashes = sent = failed_enters = 0
    s = None
    started = time.time()
    deadline = started + a.minutes * 60
    with (a.out / "crashes.jsonl").open("a", encoding="utf-8") as log:
        for round_no in range(a.rounds):
            for family in families:
                if time.time() > deadline:
                    print(f"time budget reached before family {family}", flush=True)
                    return 1
                for action in ACTIONS:
                    recent: list[str] = []
                    batch = payloads(game.rng)
                    if a.admin and family == OP_CHAT and action in CHAT_ACTIONS:
                        batch = command_payloads(game.rng, [f"x{name[4:]}char" for name in ACCOUNTS])
                    for data in batch:
                        if s is None:
                            try:
                                s = game.enter()
                                failed_enters = 0
                            except (ConnectionError, OSError, TimeoutError, KeyError) as e:
                                if not game.alive():
                                    break
                                failed_enters += 1
                                if failed_enters >= 10:
                                    raise SystemExit(f"10 failed enters in a row; last: {e!r}") from e
                                print(f"enter failed ({e!r}); next account", flush=True)
                                continue
                        recent.append(f"{family}/{action}:{data.hex()}")
                        try:
                            s.send(family, action, data)
                            sent += 1
                        except OSError:
                            s = None
                        if s is not None and not drain(s, 0.03):
                            s = None
                        if not game.alive():
                            break
                    if not game.alive():
                        crashes += 1
                        code = game.server.proc.returncode
                        log.write(json.dumps({"round": round_no, "family": family, "action": action,
                                              "exit": code, "packets": recent[-6:],
                                              "report_tail": game.last_lines()[-3000:]}) + "\n")
                        log.flush()
                        print(f"CRASH family {family} action {action} exit {code}", flush=True)
                        game.server = None
                        s = None
                        game.start()
                print(f"family {family} done: {sent} packets, {crashes} crash(es), {time.time() - started:.0f} s",
                      flush=True)
    if s is not None:
        s.close()
    print(f"done: {sent} packets, {crashes} crash(es)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
