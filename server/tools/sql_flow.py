"""Client text in the server's SQL, on a live server (ADAPTATIONS.md A-SQLTEXT, A-BANROW).

    python -I server/tools/sql_flow.py --exe <verity-server> --dbtool <verity-dbtool> --root <server folder>

The original pastes some client text between quotes in its SQL as it came: the name of an offline member in the guild
kick (GUILD REMOVE) and in the rank change (GUILD RANK). A guild leader (walk_flow's session, placed by the guild master
of map 108, with two offline members and a member of another guild written into the database) opens the guild master
and sends each with a name that would end its literal: a quote, a backslash, x' OR '1'='1, a statement of its own.
Every member keeps their guild and rank; the guilds and characters tables are all there. Then the same requests with
plain names do what the original did: an offline member is kicked, another one ranked.

An HGM bans a player whose hardware id would end its literal and add a ban of its own (`$>`): the ban list gets one
row, with that id as it was sent; and the next server, which reads its bans from that list, refuses an init with it.

Each run uses a new SQLite database (verity-dbtool init); listeners on 127.0.0.1 only, on proved-free high ports
(never 8078), at below-normal CPU priority (smoke_listeners.Server). Exit code 0 when every check passes.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eoproto as eo  # noqa: E402
from account_flow import create  # noqa: E402
from resume_flow import enter, login, new_character  # noqa: E402
from walk_flow import session, start  # noqa: E402

OP_GUILD = 39
AC_REMOVE = 28
AC_RANK = 29
AC_OPEN = 13
AC_RESULT = 3
GUILD_MASTER = 46  # Guild Bob, of map 108 (8, 2)
GUILD_REPLY_BUSY = 1  # GuildReply_Busy: Server_TickOncePerFiveSeconds refused it
QUIET_S = 1.5
WRITE_S = 30.0  # how long a check waits for the database queue's write to show
# Four bytes at least: GUILD RANK drops a connection whose name is shorter (data under 9 bytes)
# x' OR ident_rank='5 is the one that kicks: the lookup then finds a member who is not the leader, and the UPDATE
# that follows, with the same text, kicks every rank-5 member of the guild.
PAYLOADS = [b"ab'c", b"ab\\c", b"ends\\", b"x' OR '1'='1", b"x' OR ident_rank='5",
            b"x'; DROP TABLE endl_characters; --"]

OP_CHAT = 18
AC_PUBLIC = 21
HIGH_GAME_MASTER = 4  # AdminLevel_HighGameMaster: the `$>` ban's level
INIT_BANNED = 3  # Server_BuildInitBanReply's reply code
# A hardware id (32 bytes at most: serial_h is CHAR(32)) that would end its literal and add a row of its own.
VICTIM_HDID = b"h'1\\'),(NOW(),1,'x','1.2.3.4'"

failures: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        failures.append(what)


def insert(db: Path, table: str, rows: list[dict[str, int | str]]) -> None:
    """Rows written past the table's insert trigger, which calls functions only the server registers: set aside for
    this one write and put back, as walk_flow.place does for an update."""
    con = sqlite3.connect(str(db), timeout=10, isolation_level=None)
    try:
        name = f"{table}_mysql_insert"
        query = "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = ?"
        (trigger,) = con.execute(query, (name,)).fetchone()
        con.execute("BEGIN IMMEDIATE")
        con.execute(f"DROP TRIGGER {name}")
        for row in rows:
            con.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                        tuple(row.values()))
        con.execute(trigger)
        con.execute("COMMIT")
    finally:
        con.close()


def connect(db: Path) -> sqlite3.Connection:
    """A reader of the server's database, with its collation (case-insensitive latin1, trailing spaces ignored)."""
    con = sqlite3.connect(str(db), timeout=10)
    con.create_collation("MYSQL_CI", lambda x, y: (x.rstrip(" ").lower() > y.rstrip(" ").lower()) -
                         (x.rstrip(" ").lower() < y.rstrip(" ").lower()))
    return con


def members(db: Path) -> dict[str, tuple[str, int]]:
    con = connect(db)
    try:
        return {name: (guild, rank) for name, guild, rank in
                con.execute("SELECT name, ident_guild, ident_rank FROM endl_characters ORDER BY name")}
    finally:
        con.close()


def tables(db: Path) -> set[str]:
    con = connect(db)
    try:
        return {name for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    finally:
        con.close()


def written(read, done, timeout: float = WRITE_S):
    """What `read()` gives once `done` holds of it: the database queue's writes land in their order, so a later write
    that shows means every earlier one has run. The last reading after `timeout` seconds otherwise."""
    end = time.time() + timeout
    while True:
        value = read()
        if done(value) or time.time() >= end:
            return value
        time.sleep(0.1)


def guild_request(c, action: int, data: bytes) -> list[tuple[int, int, bytes]]:
    """A guild request, sent again when the server's once-in-five-seconds guard answers Busy."""
    for _ in range(4):
        c.s.send(OP_GUILD, action, data)
        answers = [p for p in c.packets(QUIET_S) if p[0] == OP_GUILD]
        if not any(act == AC_RESULT and eo.dec_number(d[:2]) == GUILD_REPLY_BUSY for _, act, d in answers):
            return answers
        time.sleep(5)
    raise TimeoutError("the guild requests stayed busy")


def guild_text(a) -> None:
    leader = {"nav_map": 108, "nav_x": 8, "nav_y": 5, "ident_guild": "TST", "ident_rank": 1, "guild": "Testers",
              "rank": "Leader"}
    server, c, db = session(a, "guild", {}, leader)
    c.s.answer_pings = True  # the guild requests come at most once in five seconds: a session of a minute or more
    try:
        insert(db, "endl_guilds", [{"tag": "TST", "name": "Testers", "description": "", "rank1": "Leader",
                                    "rank2": "Officer", "rank3": "Member"}])
        insert(db, "endl_characters", [
            {"ident_account": 9, "name": "bobby", "ident_guild": "TST", "ident_rank": 5},
            {"ident_account": 9, "name": "carla", "ident_guild": "TST", "ident_rank": 5},
            {"ident_account": 9, "name": "other", "ident_guild": "OTH", "ident_rank": 5},
        ])
        before = members(db)
        view = c.view()
        index = next((i for i, (npc, _, _) in view.npcs.items() if npc == GUILD_MASTER), None)
        check(index is not None, f"the guild master is in view ({view.npcs})")
        opened = guild_request(c, AC_OPEN, eo.enc_number(index or 0, 2))
        token = [eo.dec_number(d[:3]) for _, act, d in opened if act == AC_OPEN]
        check(len(token) == 1, f"GUILD OPEN gives the session token ({opened})")
        token_bytes = eo.enc_number(token[0] if token else 0, 4)
        for payload in PAYLOADS:
            guild_request(c, AC_REMOVE, token_bytes + payload)
            guild_request(c, AC_RANK, token_bytes + eo.enc_number(3, 1) + payload)
        # A plain kick after them: once it shows, every write the payloads made has run (written)
        guild_request(c, AC_REMOVE, token_bytes + b"bobby")
        kicked = written(lambda: members(db), lambda m: m.get("bobby", ("?", 0))[0] == "0")
        check({name: row for name, row in kicked.items() if name != "bobby"} ==
              {name: row for name, row in before.items() if name != "bobby"},
              f"no kick or rank change with text that would end its literal ({kicked})")
        check({"endl_characters", "endl_guilds", "endl_accounts"} <= tables(db), "every table is still there")
        guild_request(c, AC_RANK, token_bytes + eo.enc_number(3, 1) + b"carla")
        after = written(lambda: members(db), lambda m: m.get("carla") == ("TST", 3))
        check(after.get("bobby", ("?", 0))[0] == "0" and after.get("carla") == ("TST", 3) and
              after.get("other") == ("OTH", 5),
              f"plain names as before: bobby kicked, carla ranked 3, the other guild untouched ({after})")
    except (ConnectionError, TimeoutError) as e:
        check(False, f"the connection stays ({type(e).__name__}: {e})")
    except BaseException:
        print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
        raise
    finally:
        server.stop()
        db.unlink(missing_ok=True)


def bans(db: Path) -> list[tuple[int, str, str, bytes, str]]:
    con = connect(db)
    con.text_factory = bytes
    try:
        rows = con.execute("SELECT permanent, executor, ipaddress, serial_h, reason FROM endl_banlist").fetchall()
        return [(permanent, executor.decode(), ip.decode(), serial, reason.decode())
                for permanent, executor, ip, serial, reason in rows]
    finally:
        con.close()


def ban_row(a) -> None:
    server, hgm, db = session(a, "ban", {}, {"privilege": HIGH_GAME_MASTER})
    try:
        victim = eo.Session.websocket("127.0.0.1", server.ws)
        victim.init(hdid=VICTIM_HDID)
        create(victim, b"victimacc", b"secret1")
        check(login(victim, b"victimacc", b"secret1") == eo.LOGIN_OK, "the player to ban logs in")
        enter(victim, new_character(victim, b"victim"))
        hgm.s.send(OP_CHAT, AC_PUBLIC, b"$> victim")
        rows = written(lambda: bans(db), bool)
        check(rows == [(1, "walkerban", "127.0.0.1", VICTIM_HDID, "perm-ban by HGM")],
              f"the ban writes one row, with the hardware id as it was sent ({rows})")
    except (ConnectionError, TimeoutError) as e:
        check(False, f"the ban runs ({type(e).__name__}: {e})")
    except BaseException:
        print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
        raise
    finally:
        server.stop()
    # A new server reads its bans from the list: the banned hardware id is refused at init.
    server = start(a, db.name, {})
    try:
        s = eo.Session.websocket("127.0.0.1", server.ws)
        reply = s.hello(hdid=VICTIM_HDID)
        check(len(reply) > 2 and reply[2] == INIT_BANNED, f"the next server refuses that hardware id at init ({reply})")
        s.close()
    finally:
        server.stop()
        db.unlink(missing_ok=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True, type=Path)
    ap.add_argument("--dbtool", required=True, type=Path)
    ap.add_argument("--root", required=True, type=Path)
    a = ap.parse_args()
    guild_text(a)
    ban_row(a)
    print("sql_flow: " + ("OK" if not failures else f"{len(failures)} check(s) failed"), flush=True)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
