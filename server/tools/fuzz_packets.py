"""Packet fuzzer for SEMANTICS.md S-AV (b): finds the places where a packet makes the server fault.

    python3 server/tools/fuzz_packets.py --exe <verity-server> --dbtool <verity-dbtool> --root <server folder>
        --out <dir> [--seed N] [--rounds N] [--admin] [--version 0.0.28|0.3.29|both] [--short]

Meant for a sanitizer build (linux-clang-asan, server/docker/fuzz.sh): a fault aborts the server with a report in
<out>/asan.*; the fuzzer records the packets that led to it in <out>/crashes.jsonl, restarts the server and goes on
with the next family/action.

Every connection reaches its state the way a client does: init, accounts made through the protocol, a character
made and entered (OP_PLAY), so only states the original could reach are fuzzed. Each connection is a WebSocket from
a fresh forwarded address and hardware id ([network] trusted_proxies = 127.0.0.1), so the original's bans and
address guards, which the fuzzing trips on purpose, do not stop the run. --admin raises the characters' privilege
first, to reach the admin commands. Listeners on 127.0.0.1 only, proved-free high ports (never 8078).

--version 0.3.29 or both runs a mixed server ([game] clients = 0.0.28, 0.3.29) on a copy of the server folder whose
item file has the 0.3 item types (retyped_root) and whose characters hold them; with both, the connections
alternate between a 0.0.28 and a 0.3.29K init. It adds, per 0.3 connection:
  - before the game, on a connection that has only had its init and on one that has logged in, every 0.3 pair that
    comes before the game (eoproto.V03_REQUESTS: LOGIN GET, NEW, CONFIRM, UPDATE and ACCOUNT CONFIRM), with the
    payloads below;
  - in the game, the 0.3 parsers' own payloads: ITEM DO of each 0.3 item type held, ITEM PUBLIC with a held title
    certificate and titles of every length and byte, ADMIN GET of each kind with ids at the edges, CAPTCHA RESULT and
    REQUEST, each also with junk after its fields.
Families 52 (BOSS) and 249 (CAPTCHA) are fuzzed with the others. After each family the server must still answer a
new connection's init within HANG_S, else the run records a hang.

After every packet the server did not drop the connection for, the connection must still answer (alive_after): a
refresh in the game, the recover button before it. One that stays open but no longer answers would take the packets
after it nowhere, so it is closed and the next packet goes on a new one; the packets that silenced a connection are
counted at the end ("silenced after"). Before this check a run could send most of its packets into such a
connection without knowing it. --short is the gate's run (verity-check, "fuzz"): the
families the 0.3 work touches, both versions, one pass, every 0.3 payload and SHORT_PER_ACTION of the random ones per
family and action; without it (the longer run) every family and every payload, as before, with --rounds and --seed
for more. --minutes bounds a run: a run that reaches it fails, so its families are not called fuzzed.

Exit code 0 when no crash, hang or sanitizer report (an asan.* file in --out) was found.
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import collections
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eoproto as eo  # noqa: E402
from account_flow import create, login, settle  # noqa: E402
from smoke_listeners import FORBIDDEN, Server, free_port  # noqa: E402

OP_CHARACTER, OP_PLAY = 3, 5
AC_PLAY = 15
AC_DO = 10
OP_REFRESH = 25
FAMILIES = [1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 16, 17, 18, 19, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31,
            32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 45, 46, 47, 48, 49, 50, 51, eo.OP_BOSS, eo.OP_CAPTCHA]
ACTIONS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30,
           31, 33, 34, eo.AC_SWAP, eo.AC_CONFIG, eo.AC_ERROR]
# --short: the families the 0.3 work reads or answers (ACCOUNT, CHARACTER, LOGIN, MAGIC, ITEM, CHAT, PAPERDOLL,
# BARBER, GAMEBAR, ADMIN, BOSS, CAPTCHA)
SHORT_FAMILIES = [2, 3, 4, 12, 14, 18, 30, 38, 42, 48, eo.OP_BOSS, eo.OP_CAPTCHA]
# Every payload of the 0.3 pairs and parsers, and this many of the random ones for each family and action: a run of
# a few minutes (a dropped connection costs a new login), stopped as a failure after SHORT_MINUTES.
SHORT_PER_ACTION = 2
SHORT_MINUTES = 20
V0028, V0329 = (0, 0, 28), (0, 3, 29)
# The 0.3 item types and spec values the fuzzing characters hold (A-V03-ITEMS): a transformation, a skill book, a
# title certificate, a hair tool and a shaver
V03_ITEM_TYPES = [(5, 2), (7, 1), (28, 0), (29, 5), (29, 0)]
PREGAME = [(f, a) for f, a, _ in eo.V03_REQUESTS if f in (eo.OP_LOGIN, eo.OP_ACCOUNT)]
HANG_S = 10.0  # eoproto Session.hello's wait for the init reply
SLOW_S = 5.0  # a packet (with the new login and enter before it, if any) that takes longer is printed
ACCOUNTS = [f"fuzz{c}{c}" for c in "abcdefgh"]
PASSWORD = b"fuzzpass1"


def free_items(pub: Path, item_type: int) -> list[tuple[int, int]]:
    """The items of a type with no level, class or stat requirement in the server's first item file, as (id, the
    offset of its fields), read as the server reads it (Itemvalues.cpp Load): a 10-byte header with the count, then
    each record as a name length, the name and 58 bytes of fields."""
    data = (pub / "dat001.eif").read_bytes()
    total = eo.dec_number(data[7:9])
    found = []
    offset = 10
    for item_id in range(1, min(total, 900) + 1):
        fields = offset + 1 + eo.dec_number(data[offset:offset + 1])
        record = data[fields:fields + 58]
        requirements = record[37:53]
        if eo.dec_number(record[2:3]) == item_type and all(
                eo.dec_number(requirements[i:i + 1]) == 0 for i in range(len(requirements))):
            found.append((item_id, fields))
        offset = fields + 58
    return found


def retyped_root(a, types: list[tuple[int, int]]) -> tuple[argparse.Namespace, dict]:
    """A copy of the server folder beside it (<root>-v03items, as verity-flow v03 makes it) whose item file gives
    static items (type 0) the 0.3 types: each of `types` is (type, spec value), the record's third field byte and its
    3-byte number at 32 (Itemvalues.cpp Load). Returns the arguments with the copy as the root, and the item id given
    each type (the first of it) and each (type, spec value)."""
    root = a.root.with_name(a.root.name + "-v03items")
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(a.root, root, ignore=shutil.ignore_patterns("*.sqlite*"))
    eif = root / "pub" / "dat001.eif"
    data = bytearray(eif.read_bytes())
    ids = {}
    for (item_id, fields), (item_type, spec) in zip(free_items(root / "pub", 0), types):
        data[fields + 2:fields + 3] = eo.enc_number(item_type, 1)
        data[fields + 32:fields + 35] = eo.enc_number(spec, 3)
        ids.setdefault(item_type, item_id)
        ids[(item_type, spec)] = item_id
    eif.write_bytes(bytes(data))
    return argparse.Namespace(**{**vars(a), "root": root}), ids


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


def edge_numbers(width: int) -> list[bytes]:
    """EO numbers of `width` bytes at the edges: 0, 1, the largest, and bytes the decoder does not expect."""
    top = [253, 64009, 16194277, 4097152081][width - 1] - 1
    return [eo.enc_number(0, width), eo.enc_number(1, width), eo.enc_number(top, width), b"\xff" * width,
            b"\x00" * width]


def v03_payloads(rng: random.Random, item_ids: dict) -> list[tuple[int, int, bytes]]:
    """The 0.3 parsers' payloads, as (family, action, data): each fields' edges, then junk after them."""
    junk = [b"", b"\xff", bytes(rng.randint(0, 255) for _ in range(rng.randint(1, 40)))]
    out = []
    for item_type, item_id in sorted((k, v) for k, v in item_ids.items() if isinstance(k, int)):
        for tail in junk:
            out.append((eo.OP_ITEM, AC_DO, eo.enc_number(item_id, 2) + tail))
    certificate = eo.enc_number(item_ids[28], 2)
    titles = [b"", b";", b"'", b"\\", b"a" * 20, b"a" * 21, b"x" * 300, b"\x00", b"a\xffb",
              bytes(rng.randint(1, 255) for _ in range(rng.randint(1, 60)))]
    for title in titles:
        out.append((eo.OP_ITEM, eo.AC_PUBLIC, certificate + bytes([eo.BREAK]) + title))
        out.append((eo.OP_ITEM, eo.AC_PUBLIC, certificate + title))
    for kind in range(0, 5):
        for number in edge_numbers(2):
            for tail in junk:
                out.append((eo.OP_ADMIN, eo.AC_GET, eo.enc_number(kind, 1) + number + tail))
    for number in edge_numbers(2):
        for letters in (b"", b"abcde", b"ABCDE", b"a" * 6, b"\xff" * 5, bytes(rng.randint(0, 255) for _ in range(9))):
            out.append((eo.OP_CAPTCHA, eo.AC_RESULT, number + letters))
        out.append((eo.OP_CAPTCHA, eo.AC_REQUEST, number))
    return out


def pregame_payloads(rng: random.Random) -> list[tuple[int, int, bytes]]:
    """The 0.3 pairs before the game: the random payloads, and fields of names, mails and codes at their edges."""
    fields = [eo.fields(b"fuzzaa", b"m@x.y"), eo.fields(b"", b""), eo.fields(b"a" * 200, b"b" * 200),
              eo.fields(b"fuzzaa", b"code1", b"newpass1"), b"\xff" * 3]
    return [(f, a, data) for f, a in PREGAME for data in payloads(rng) + fields]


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
        self.versions = {"0.0.28": [V0028], "0.3.29": [V0329], "both": [V0028, V0329]}[a.version]
        self.item_ids: dict = getattr(a, "item_ids", {})
        self.version = V0028  # the last entered connection's
        self.silenced: list[str] = []  # alive_after

    def start(self) -> None:
        tcp = free_port(set())
        self.ws = free_port({tcp})
        env = {
            "VERITY_NETWORK_TCP_BIND": "127.0.0.1", "VERITY_NETWORK_WS_BIND": "127.0.0.1",
            "VERITY_NETWORK_TCP_PORT": str(tcp), "VERITY_NETWORK_WS_PORT": str(self.ws),
            "VERITY_NETWORK_TRUSTED_PROXIES": "127.0.0.1", "VERITY_DATABASE_SQLITE_PATH": f"data/{self.db_name}",
        }
        if V0329 in self.versions:
            env["VERITY_GAME_CLIENTS"] = "0.0.28, 0.3.29"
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

    def connect(self, version: tuple[int, int, int] = V0028) -> eo.Session:
        address = f"10.{self.rng.randint(0, 255)}.{self.rng.randint(0, 255)}.{self.rng.randint(1, 254)}"
        s = eo.Session.websocket("127.0.0.1", self.ws, headers={"X-Forwarded-For": address})
        s.init(hdid=str(self.rng.randint(10**9, 4 * 10**9)).encode(), version=version)
        # answered as a client does: a connection the fuzzing keeps for a while is never removed for missed pings
        # (3 rounds of 20 s, Packets.cpp Connection_Ping), which would look like a packet's doing
        s.answer_pings = True
        return s

    def answers(self) -> bool:
        """A new connection's init is answered within HANG_S: the server is not hung."""
        try:
            address = f"10.{self.rng.randint(0, 255)}.{self.rng.randint(0, 255)}.{self.rng.randint(1, 254)}"
            s = eo.Session.websocket("127.0.0.1", self.ws, headers={"X-Forwarded-For": address})
            s.hello(str(self.rng.randint(10**9, 4 * 10**9)).encode(), V0028)  # its reply within HANG_S
            s.close()
            return True
        except (ConnectionError, OSError, TimeoutError):
            return False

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

    def give_v03_items(self) -> None:
        """Each character holds two of every 0.3 item type, for ITEM DO and ITEM PUBLIC to reach their parsers."""
        held = "".join(f"{item_id}:2:" for key, item_id in self.item_ids.items() if isinstance(key, tuple)) + "EOF"
        con = sqlite3.connect(str(self.db))
        con.create_function("MYSQL_INT", 3, lambda x, lo, hi: x)
        con.create_function("MYSQL_CHAR", 2, lambda x, n: x)
        con.create_function("MYSQL_DATE", 1, lambda x: x)
        try:
            con.execute("UPDATE endl_characters SET invblob = ?", (held,))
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
        if self.item_ids:
            self.give_v03_items()

    def enter(self) -> eo.Session:
        """A connection whose character is in the game, on the next account in turn, from the next version in turn."""
        name = ACCOUNTS[self.next_account % len(ACCOUNTS)]
        self.version = self.versions[self.next_account % len(self.versions)]
        self.next_account += 1
        s = self.connect(self.version)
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
    ap.add_argument("--version", choices=("0.0.28", "0.3.29", "both"), default="0.0.28",
                    help="the clients the connections are (default 0.0.28, as before)")
    ap.add_argument("--short", action="store_true",
                    help="the gate's run: the 0.3 families, both versions, one pass, SHORT_PER_ACTION payloads each")
    ap.add_argument("--per-action", type=int, default=0,
                    help="this many of the random payloads per family and action, picked by the seed (0: all)")
    a = ap.parse_args()
    assert FORBIDDEN == 8078
    if a.short:
        a.version = "both"
        a.families = a.families or ",".join(str(f) for f in SHORT_FAMILIES)
        a.per_action = a.per_action or SHORT_PER_ACTION
        a.minutes = min(a.minutes, SHORT_MINUTES)
    rng = random.Random(a.seed)
    a.out.mkdir(parents=True, exist_ok=True)
    copy = None
    if a.version != "0.0.28":
        # the 0.3 item types exist only in a copy (the 0.0.28 files have none), beside the server folder
        retyped, a.item_ids = retyped_root(a, V03_ITEM_TYPES)
        copy = a.root = retyped.root
    game = Game(a, rng)
    game.db.unlink(missing_ok=True)
    if subprocess.run([str(a.dbtool), "init", str(game.db)], capture_output=True).returncode != 0:
        raise SystemExit("dbtool init failed")
    families = [int(f) for f in a.families.split(",")] if a.families else FAMILIES
    game.start()
    try:
        found = fuzz(a, game, families)
    finally:
        print(f"server exit {game.stop()}", flush=True)
        if copy is not None:
            shutil.rmtree(copy, ignore_errors=True)
    reports = sorted(a.out.glob("asan.*"))
    if reports:
        print(f"sanitizer report(s): {[r.name for r in reports]}", flush=True)
    print("fuzz: " + ("OK" if found == 0 and not reports else "FAILED"), flush=True)
    return 0 if found == 0 and not reports else 1


def send_all(game: Game, s: eo.Session | None, packets: list[tuple[int, int, bytes]], recent: list[str],
             in_game: bool = True):
    """Sends each packet on `s` (None: the connection is gone), reading replies between them, and for a connection in
    the game checking it still answers (alive_after); returns `s`."""
    for family, action, data in packets:
        if s is None or not game.alive():
            break
        recent.append(f"{family}/{action}:{data.hex()}")
        try:
            s.send(family, action, data)
        except OSError:
            return None
        if not drain(s, 0.03):
            return None
        if not alive_after(game, s, family, action, data, refreshed if in_game else recovery_answered):
            return None
    return s


def recovery_answered(s: eo.Session) -> bool:
    """A 0.3 connection before the game still answers: its recover button (LOGIN GET) opens the form (A-V03-PAIRS),
    whatever the connection's state before the game."""
    try:
        s.send(eo.OP_LOGIN, eo.AC_GET, eo.enc_number(1, 1))
        s.expect(eo.OP_LOGIN, eo.AC_GET, timeout=5)
        return True
    except (ConnectionError, OSError, TimeoutError):
        return False


def alive_after(game: Game, s: eo.Session, family: int, action: int, data: bytes, answers=None) -> bool:
    """After a packet the server did not drop the connection for: it still answers (`answers`; by default a refresh,
    for a character in the game). A connection that stays open but no longer answers (its packets would go nowhere)
    is closed and noted in game.silenced, so the fuzzing goes on from a new one. One the server closed meanwhile is a
    drop, not noted."""
    if (answers or refreshed)(s):
        return True
    if drain(s, 0.2):  # still open
        game.silenced.append(f"{family}/{action}:{data.hex()}")
    try:
        s.close()
    except OSError:
        pass
    return False


def refreshed(s: eo.Session) -> bool:
    """The connection's character is still in the game: its refresh (what F12 sends) is answered."""
    try:
        s.send(OP_REFRESH, eo.AC_REQUEST, bytes([eo.BREAK]))
        s.expect(OP_REFRESH, eo.AC_RESULT, timeout=5)
        return True
    except (ConnectionError, OSError, TimeoutError):
        return False


def enter_v03(game: Game) -> eo.Session:
    """A 0.3 connection in the game: the next accounts in turn until one is a 0.3 one that enters (an account whose
    last connection the server has not yet removed is refused, and the next one is tried)."""
    for _ in range(4 * len(ACCOUNTS)):
        try:
            s = game.enter()
        except (ConnectionError, OSError, TimeoutError, KeyError) as e:
            print(f"enter failed ({e!r}); next account", flush=True)
            continue
        if game.version == V0329:
            return s
        s.close()
    raise SystemExit("no 0.3 connection entered the game")


def pregame(a, game: Game, log) -> int:
    """The 0.3 pairs before the game, on 0.3 connections that have had only their init and that have logged in."""
    found = 0
    for logged_in in (False, True):
        recent: list[str] = []
        batch = pregame_payloads(game.rng)
        while batch and game.alive():
            s = game.connect(V0329)
            if logged_in:
                name = ACCOUNTS[game.rng.randrange(len(ACCOUNTS))]
                if login(s, name.encode(), PASSWORD, until_gone=True)["code"] != 3:
                    raise SystemExit(f"login {name} refused")
                settle()
            done = len(recent)
            send_all(game, s, batch, recent, in_game=False)
            batch = batch[len(recent) - done:]  # a dropped connection: the rest on a new one
            try:
                s.close()
            except OSError:
                pass
        found += record(game, log, "pregame-login" if logged_in else "pregame", 0, recent)
    return found


def record(game: Game, log, family, action, recent: list[str]) -> int:
    """1 when the server crashed or hung on the packets just sent (recorded, the server restarted), else 0."""
    if game.alive() and game.answers():
        return 0
    kind = "CRASH" if not game.alive() else "HANG"
    if kind == "HANG":
        game.stop()
    code = game.server.proc.returncode if game.server else None
    log.write(json.dumps({"kind": kind, "family": family, "action": action, "exit": code, "packets": recent[-6:],
                          "report_tail": game.last_lines()[-3000:]}) + "\n")
    log.flush()
    print(f"{kind} family {family} action {action} exit {code}", flush=True)
    game.server = None
    game.start()
    return 1


def fuzz(a, game: Game, families: list[int]) -> int:
    """The crashes and hangs found."""
    game.make_accounts()
    game.make_characters()
    crashes = sent = failed_enters = 0
    s = None
    started = time.time()
    deadline = started + a.minutes * 60
    with (a.out / "crashes.jsonl").open("a", encoding="utf-8") as log:
        if V0329 in game.versions:
            crashes += pregame(a, game, log)
            print(f"0.3 pairs before the game done: {crashes} crash(es) or hang(s)", flush=True)
            recent: list[str] = []
            pending = v03_payloads(game.rng, game.item_ids)
            while pending and game.alive():
                s = enter_v03(game)
                done = len(recent)
                s = send_all(game, s, pending, recent)
                pending = pending[len(recent) - done:]
                if s is not None:
                    s.close()
                    s = None
            crashes += record(game, log, "v03-parsers", 0, recent)
            print(f"0.3 parsers done: {crashes} crash(es) or hang(s)", flush=True)
        for round_no in range(a.rounds):
            for family in families:
                if time.time() > deadline:
                    print(f"time budget reached before family {family}", flush=True)
                    return crashes + 1
                for action in ACTIONS:
                    if time.time() > deadline:
                        print(f"time budget reached in family {family}, before action {action}", flush=True)
                        return crashes + 1
                    recent: list[str] = []
                    batch = payloads(game.rng)
                    if a.per_action:
                        batch = game.rng.sample(batch, min(a.per_action, len(batch)))
                    if a.admin and family == OP_CHAT and action in CHAT_ACTIONS:
                        batch = command_payloads(game.rng, [f"x{name[4:]}char" for name in ACCOUNTS])
                    for data in batch:
                        step = time.time()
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
                        if s is not None and not alive_after(game, s, family, action, data):
                            s = None
                        if time.time() - step > SLOW_S:  # a slow answer is reported (an enter included)
                            print(f"slow: {family}/{action}:{data.hex()} took {time.time() - step:.1f} s", flush=True)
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
                if game.alive() and not game.answers():
                    crashes += record(game, log, family, -1, [])
                    s = None
                print(f"family {family} done: {sent} packets, {game.next_account} enters, {len(game.silenced)} "
                      f"silenced, {crashes} crash(es), {time.time() - started:.0f} s", flush=True)
    if s is not None:
        s.close()
    # the packets after which a connection stayed open but stopped answering, by family and action
    silenced = collections.Counter(p.split(":")[0] for p in game.silenced)
    print(f"silenced after: {dict(sorted(silenced.items()))}", flush=True)
    print(f"done: {sent} packets, {crashes} crash(es) or hang(s)")
    return crashes


if __name__ == "__main__":
    sys.exit(main())
