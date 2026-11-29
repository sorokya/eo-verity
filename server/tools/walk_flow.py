"""Steps and swings beside npcs on a live server (ADAPTATIONS.md A-STEPSYNC).

    python -I server/tools/walk_flow.py --exe <verity-server> --dbtool <verity-dbtool> --root <server folder>

A WebSocket client (server/tools/eoproto.py) plays through the original packets and takes the truth from the
server's own refresh (OP_REFRESH AC_REQUEST, what F12 sends): where the server has the player and every npc in view.
  1. [server] refused_step_refresh = on (the default): a step onto the tile of an npc standing beside the player is
     refused and answered with OP_REFRESH AC_RESULT naming the player's own, unchanged tile.
  2. refused_step_refresh = off: the same step gets no answer at all, as in the original, and the server has not
     moved the player.
  3. The first swing at an npc the server has beside the player is answered (its damage, a miss, or the kill).

The character is put beside the npcs in the database before it enters the game: for 1 and 2 by the first npc a map
places with the slowest spawn kind (7, one npc), for 3 by the snakes of map 1. An npc that steps away in the moment
between the refresh and the step or swing makes that try inconclusive; the client follows it and tries again.
Each run uses a new SQLite database (verity-dbtool init); listeners on 127.0.0.1 only, on proved-free high ports
(never 8078), at below-normal CPU priority (smoke_listeners.Server). Exit code 0 when every check passes.
"""

from __future__ import annotations

import argparse
import datetime
import sqlite3
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eoproto as eo  # noqa: E402
from account_flow import create  # noqa: E402
from resume_flow import enter, login, new_character  # noqa: E402
from smoke_listeners import Server, free_port  # noqa: E402

OP_MOVE = 6
OP_ATTACK = 11
OP_REFRESH = 25
OP_NPC = 26
AC_SET = 8
AC_DO = 10
AC_CONFIRM = 2
AC_HIT = 16
# FacingDirection: down, left, up, right, and the step each takes.
STEPS = {0: (0, 1), 1: (-1, 0), 2: (0, -1), 3: (1, 0)}
# The client's clock may not repeat an action within 44 hundredths of a second (Walk_Execute, Attack_Execute); the
# early-action queue holds one sooner than 350 ms (Packets.cpp). Every action here waits longer than both.
ACTION_GAP_S = 0.6
ANSWER_S = 1.5
SLOW_SPAWN_KIND = 7
SNAKE = 6
# How long a check may look for its npc: map 1's snakes spawn 30 s after the server starts (its map file).
DEADLINE_S = 90
# The character that hunts snakes: enough HP to outlive any hunt. With constitution 40 and 60 HP the snakes around
# it killed it in one run in six: the server warped it to the respawn map (MAP REQUEST), and the hunt saw no more
# snakes. Max HP is the base plus constitution x 1.25 below level 10 (Player::CalculateHP_TP_SP), so at least 500 here.
FIGHTER = {"stat_constitution": 400, "hp_now": 500}

failures: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        failures.append(what)


@dataclass
class View:
    x: int
    y: int
    npcs: dict[int, tuple[int, int, int]]  # index: (id, x, y)


def parse_refresh(data: bytes, name: bytes) -> View:
    """Refresh_BuildReply: the player count, a break, each player (name, a break, 46 bytes, a break), then each npc
    (index 1, id 2, x 1, y 1, direction 1) up to a break, then the items."""
    count = eo.dec_number(data[:1])
    pos = 2
    own = None
    for _ in range(count):
        end = data.index(eo.BREAK, pos)
        player = data[pos:end]
        pos = end + 1
        if player == name:
            own = (eo.dec_number(data[pos + 4:pos + 6]), eo.dec_number(data[pos + 6:pos + 8]))
        pos += 47
    npcs = {}
    while data[pos] != eo.BREAK:
        npcs[eo.dec_number(data[pos:pos + 1])] = (eo.dec_number(data[pos + 1:pos + 3]),
                                                  eo.dec_number(data[pos + 3:pos + 4]),
                                                  eo.dec_number(data[pos + 4:pos + 5]))
        pos += 6
    if own is None:
        raise SystemExit(f"the refresh does not list {name!r}: it has left the map (died, or warped)")
    return View(own[0], own[1], npcs)


def emf_number(data: bytes) -> int:
    return eo.dec_number(bytes(254 if b == 0 else b for b in data))


def slow_spawn(maps: Path) -> tuple[int, int, int]:
    """The first one-npc spawn of the slowest kind, as MapContainer::LoadMaps reads a map file: (map, x, y)."""
    for path in sorted(maps.glob("*.emf")):
        body = path.read_bytes()[46:]
        for i in range(emf_number(body[:1])):
            spawn = body[1 + 8 * i:9 + 8 * i]
            x, y, kind, amount = (emf_number(spawn[0:1]), emf_number(spawn[1:2]), emf_number(spawn[4:5]),
                                  emf_number(spawn[7:8]))
            if kind >= SLOW_SPAWN_KIND and amount == 1 and x > 0:
                return int(path.stem), x, y
    raise SystemExit(f"no map in {maps} has a spawn of kind {SLOW_SPAWN_KIND} or more")


def place(db: Path, character: int, columns: dict[str, int | str]) -> None:
    """Columns of a character that is not in the game. The table's update trigger re-applies the server's
    MySQL rules through functions only the server registers: it is set aside for this one write and put back."""
    con = sqlite3.connect(str(db), timeout=10, isolation_level=None)
    try:
        (trigger,) = con.execute("SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = "
                                 "'endl_characters_mysql_update'").fetchone()
        con.execute("BEGIN IMMEDIATE")
        con.execute("DROP TRIGGER endl_characters_mysql_update")
        assignments = ", ".join(f"{column} = ?" for column in columns)
        con.execute(f"UPDATE endl_characters SET {assignments} WHERE ident = ?", (*columns.values(), character))
        con.execute(trigger)
        con.execute("COMMIT")
    finally:
        con.close()


class Client:
    def __init__(self, s: eo.Session, name: bytes):
        self.s = s
        self.name = name
        self.last = 0.0

    def tick(self) -> bytes:
        """The client's clock in hundredths of a second since midnight, as Client::CanAct reads it."""
        wait = self.last + ACTION_GAP_S - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self.last = time.monotonic()
        now = datetime.datetime.now()
        return eo.enc_number((now.hour * 3600 + now.minute * 60 + now.second) * 100 + now.microsecond // 10000, 3)

    def packets(self, seconds: float) -> list[tuple[int, int, bytes]]:
        """Every packet within `seconds`, as (family, action, data)."""
        out = []
        end = time.time() + seconds
        while time.time() < end:
            try:
                action, family, data = self.s.recv(max(0.05, end - time.time()))
            except TimeoutError:
                break
            out.append((family, action, data))
        return out

    def view(self) -> View:
        """The server's refresh. It flushes the action queue, so the next action is spaced as if it were one: a step
        the server would queue (sooner than 350 ms after the last action) is then never thrown away by it."""
        self.packets(0.2)  # what was still on its way
        self.s.send(OP_REFRESH, eo.AC_REQUEST, bytes([eo.BREAK]))  # PacketOperator::RequestRefresh's one byte
        view = parse_refresh(self.s.expect(OP_REFRESH, eo.AC_RESULT), self.name)
        self.last = time.monotonic()
        return view

    def step(self, direction: int, x: int, y: int) -> list[tuple[int, int, bytes]]:
        dx, dy = STEPS[direction]
        self.s.send(OP_MOVE, AC_SET, bytes([direction + 1]) + self.tick() + eo.enc_number(x + dx, 1) +
                    eo.enc_number(y + dy, 1))
        return self.packets(ANSWER_S)

    def swing(self, direction: int) -> list[tuple[int, int, bytes]]:
        self.s.send(OP_ATTACK, AC_DO, bytes([direction + 1]) + self.tick())
        return self.packets(ANSWER_S)


def beside(view: View, ids: set[int] | None) -> tuple[int, int] | None:
    """(direction, npc index) of an npc on a tile next to the player, or None."""
    for index, (npc_id, x, y) in view.npcs.items():
        if ids is not None and npc_id not in ids:
            continue
        for direction, (dx, dy) in STEPS.items():
            if (view.x + dx, view.y + dy) == (x, y):
                return direction, index
    return None


def towards(c: Client, view: View, ids: set[int] | None) -> None:
    """One step toward the nearest npc (never onto one); a wall in the way only costs the try."""
    npcs = [(x, y) for npc_id, x, y in view.npcs.values() if ids is None or npc_id in ids]
    if not npcs:
        c.packets(ACTION_GAP_S)
        return
    x, y = min(npcs, key=lambda n: abs(n[0] - view.x) + abs(n[1] - view.y))
    if abs(x - view.x) >= abs(y - view.y):
        direction = 3 if x > view.x else 1
    else:
        direction = 0 if y > view.y else 2
    dx, dy = STEPS[direction]
    if (view.x + dx, view.y + dy) not in [(nx, ny) for _, nx, ny in view.npcs.values()]:
        c.step(direction, view.x, view.y)


def has(packets: list[tuple[int, int, bytes]], family: int, *actions: int) -> list[bytes]:
    return [data for f, a, data in packets if f == family and a in actions]


def npc_moves(packets: list[tuple[int, int, bytes]], index: int) -> list[tuple[int, int]]:
    """The tiles npc `index` stepped to in these packets: NPC SET's moves, before its first break, 4 bytes each (the
    index, x, y, the direction), sent to every player in range of a moved npc (Npccontrol.cpp Tick, pos_buffer)."""
    tiles = []
    for data in has(packets, OP_NPC, AC_SET):
        moves = data.split(bytes([eo.BREAK]))[0]
        for at in range(0, len(moves) - 3, 4):
            if eo.dec_number(moves[at:at + 1]) == index:
                tiles.append((eo.dec_number(moves[at + 1:at + 2]), eo.dec_number(moves[at + 2:at + 3])))
    return tiles


def start(a, db_name: str, env: dict[str, str]) -> Server:
    tcp = free_port(set())
    ws = free_port({tcp})
    server = Server(a.exe, a.root, {
        "VERITY_NETWORK_TCP_BIND": "127.0.0.1", "VERITY_NETWORK_WS_BIND": "127.0.0.1",
        "VERITY_NETWORK_TCP_PORT": str(tcp), "VERITY_NETWORK_WS_PORT": str(ws),
        "VERITY_DATABASE_SQLITE_PATH": f"data/{db_name}", **env,
    })
    if not server.wait_for("listening:"):
        server.stop()
        raise SystemExit("server did not start:\n" + "\n".join(server.log))
    server.ws = ws

    def drain() -> None:  # a full stderr pipe would stop the server
        for line in iter(server.proc.stderr.readline, b""):
            server.log.append(line.decode(errors="replace").rstrip())
            del server.log[:-200]

    threading.Thread(target=drain, daemon=True).start()
    return server


def session(a, label: str, env: dict[str, str], columns: dict[str, int | str],
            version: tuple[int, int, int] = (0, 0, 28)) -> tuple[Server, Client, Path]:
    """A new database and server, an account and character placed by `columns`, in the game, from a client that
    gives `version` at init."""
    db_name = f"walk_flow_{label}.sqlite"
    db = a.root / "data" / db_name
    db.unlink(missing_ok=True)
    tool = subprocess.run([str(a.dbtool), "init", str(db)], capture_output=True, text=True)
    if tool.returncode != 0:
        raise SystemExit(f"dbtool init: {tool.stderr}")
    server = start(a, db_name, env)
    try:
        c = join(server, db, label, columns, version)
    except BaseException:
        server.stop()
        raise
    return server, c, db


def join(server: Server, db: Path, label: str, columns: dict[str, int | str],
         version: tuple[int, int, int] = (0, 0, 28)) -> Client:
    """An account and character on a running server, placed by `columns`, in the game, from a client that gives
    `version` at init."""
    account = f"walk{label}".encode()
    name = f"walker{label}".encode()
    s = eo.Session.websocket("127.0.0.1", server.ws)
    s.init(version=version)
    s.answer_pings = True  # the join may outlast two pings (eoproto.SILENCE_S), which the server would remove it for
    create(s, account, b"secret1")
    if login(s, account, b"secret1") != eo.LOGIN_OK:
        raise SystemExit(f"login {account!r} failed")
    character = new_character(s, name)
    # The login reads the account's characters, so the new place is written between two logins.
    s.close()
    place(db, character, columns)
    s = eo.Session.websocket("127.0.0.1", server.ws)
    s.init(version=version)
    s.answer_pings = True
    if login(s, account, b"secret1", until_gone=True) != eo.LOGIN_OK:
        raise SystemExit(f"second login {account!r} failed")
    enter(s, character)
    c = Client(s, name)
    c.packets(1.0)  # the welcome's packets; entering counts as an action (last_action_tick)
    return c


def refused_step(a, refresh: bool) -> None:
    label = "on" if refresh else "off"
    map_id, npc_x, npc_y = slow_spawn(a.root / "maps")
    server, c, db = session(a, label, {"VERITY_SERVER_REFUSED_STEP_REFRESH": label},
                            {"nav_map": map_id, "nav_x": npc_x - 1, "nav_y": npc_y})
    try:
        deadline = time.monotonic() + DEADLINE_S
        while time.monotonic() < deadline:
            view = c.view()
            near = beside(view, None)
            if near is None:
                towards(c, view, None)
                continue
            direction, index = near
            answers = c.step(direction, view.x, view.y)
            if has(answers, OP_MOVE, eo.AC_RESULT):
                continue  # the npc stepped away first: the step was taken
            refreshes = has(answers, OP_REFRESH, eo.AC_RESULT)
            after = c.view()
            if refresh:
                got = parse_refresh(refreshes[0], c.name) if refreshes else None
                check(got is not None and (got.x, got.y) == (view.x, view.y),
                      f"on: a step onto npc {index}'s tile at {view.npcs[index][1:]} from {view.x},{view.y} is "
                      f"answered with a refresh of the player's own tile ({got and (got.x, got.y)})")
            else:
                if after.npcs.get(index, (0, -1, -1))[1:] != view.npcs[index][1:]:
                    continue  # the npc moved on since: whether it stood there for the step is not known
                check(not refreshes, f"off: a step onto npc {index}'s tile at {view.npcs[index][1:]} gets no "
                      f"answer, as in the original ({len(refreshes)} refresh(es))")
            check((after.x, after.y) == (view.x, view.y),
                  f"{label}: the server keeps the player on {view.x},{view.y} ({after.x},{after.y})")
            return
        check(False, f"{label}: no step onto a standing npc's tile in {DEADLINE_S} s")
    except BaseException:
        print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
        raise
    finally:
        server.stop()
        db.unlink(missing_ok=True)


def first_swing(a) -> None:
    server, c, db = session(a, "swing", {}, {"nav_map": 1, "nav_x": 12, "nav_y": 9, **FIGHTER})
    try:
        deadline = time.monotonic() + DEADLINE_S
        while time.monotonic() < deadline:
            view = c.view()
            near = beside(view, {SNAKE})
            if near is None:
                towards(c, view, {SNAKE})
                continue
            direction, index = near
            answers = c.swing(direction)
            answered = has(answers, OP_NPC, eo.AC_RESULT, AC_CONFIRM, AC_HIT)
            # A swing at an empty tile gets no answer (Attack_Execute finds no npc there) [code]. The snake wanders on
            # its own clock, and the swing goes out ACTION_GAP_S after the view: it may step off before the swing
            # reaches the server and back before the next view. Every step it takes in range is an NPC SET [code], so
            # a snake that moved since the view is a new try, and one that did not must be hit.
            moved = npc_moves(answers, index)
            if not answered and (moved or c.view().npcs.get(index, (0, -1, -1))[1:] != view.npcs[index][1:]):
                continue
            check(bool(answered), f"the first swing at snake {index} beside the player is answered "
                  f"({len(answered)} answer(s); its steps meanwhile: {moved})")
            return
        check(False, f"no swing at a snake beside the player in {DEADLINE_S} s")
    except BaseException:
        print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
        raise
    finally:
        server.stop()
        db.unlink(missing_ok=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True, type=Path)
    ap.add_argument("--dbtool", required=True, type=Path)
    ap.add_argument("--root", required=True, type=Path)
    a = ap.parse_args()
    refused_step(a, refresh=True)
    refused_step(a, refresh=False)
    first_swing(a)
    print("walk_flow: " + ("OK" if not failures else f"{len(failures)} check(s) failed"), flush=True)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
