"""The 0.3.29K client's own requests in the game, on a live server (ADAPTATIONS.md A-V03-PAIRS, A-V03-SWAP,
A-V03-ITEMS, A-V03-BOSS, VERSIONS_PLAN.md 2).

    python -I server/tools/v03_flow.py --exe <verity-server> --dbtool <verity-dbtool> --root <server folder>

A WebSocket client (server/tools/eoproto.py) that gives 0.3.29 at init enters the game on a server with
[game] clients = 0.0.28, 0.3.29, as walk_flow's session does, then sends the in-game pairs the original has no handler
for and drops the connection on:
  1. ITEM PUBLIC naming an item that is not a title certificate;
  2. ADMIN GET of a kind K never sends (3);
  3. CAPTCHA RESULT and CAPTCHA REQUEST.
Each is taken without a reply, and the connection stays: the server's refresh (what F12 sends) still answers. The
recovery and signup pairs, which come before the game, are packet tests (tests/server/packets/v03_pairs.json).

Then PAPERDOLL SWAP (S4): a character that wears a weapon and holds another (two weapons of the server's item file
with no requirements) equips the held one. A 0.3 player gets PAPERDOLL SWAP: the new weapon on, the old one back in
the inventory, and equipping the old one swaps them back. A 0.0.28 player gets no reply, as from the original, which
refuses an equip over a worn weapon.

Then the 0.3 item types (S5), on a copy of the server folder whose item file has four items without requirements
retyped: a transformation (5, skin 2), a skill book (7, spell 1), a title certificate (28) and a hair tool (29, style
5); the 0.0.28 files have none. A 0.3 player uses each and gets ITEM RESULT with the change (the hair tool also a PLAYER
UPDATE to themselves, and a shaver, a hair tool of spec 0, makes them bald); an empty title and one with a ';' are
refused and the certificate kept, then one with a quote
and a backslash is taken and saved as typed. An item of a type the original does not use (0) is kept with no reply:
junking one of two afterwards leaves one. The original takes it and then drops the connection (its ITEM DO has no
return for such a type), as a 0.0.28 player still sees.

Then the boss bar (S6), on a copy of the server folder whose npc file makes the snake a boss: a 0.3 player swings at
snakes until one dies, with a 0.3 and a 0.0.28 player standing on the same map. Each hit (a miss included) gives the
attacker and the other 0.3 player BOSS SYN1 with the npc's index and id, the hit's damage and health as the original's
NPC reply gives them, state 0, and the kill state 1 with no health left; the 0.0.28 player gets no BOSS packet.

Then the character-create limits (A-V03-CREATE), on a mixed server with [v03] skins = 6, hair_styles = 30 and
name_max_length = 14: a 0.3 player creates a character with skin 5, style 30 and a 14-letter name, and a bald one
(style 0); skin 6, style 31 and a 15-letter name drop the connection, as the original drops a create outside its
ranges. A 0.0.28 player on the same server keeps the original's limits: skin 3, style 20 and 12 letters are taken,
skin 4, style 21, style 0 and 13 letters drop it.

Then the barber (A-V03-BARBER), on a copy of the server folder whose npc file makes the snake a barber (npc type 10):
a level-3 0.3 player's BARBER OPEN carries the style count (20), the base price (0) and the price per level (20), and
a haircut leaves 5000 - 3 x 20 gold; a 0.0.28 player's open is the session alone, as from the original, and the same
haircut leaves 5000 - 3 x 200.

Then the names (A-V03-NAMES), on a mixed server: a 0.3 player creates JoHnsmith, listed so; johnsmith is then taken;
JOhnny and AbCdEf (capitals K's box would not give) are saved in lower case, and a 0.0.28 player's MaRy as mary, as by
the original. A 0.0.28 player whispers a 0.3 player saved as WalKerkay by typing walkerkay: it arrives, and the
answer comes from WalKerkay.

Then the looks a 0.0.28 client cannot draw (A-V03-LOOKS), on the barber copy with [v03] hair_styles = 30: a 0.3
player with skin 5 and hair style 25 enters beside a 0.0.28 and a 0.3 player. The 0.0.28 player sees it arrive, and in
its refresh, with skin 0 and style 5; after a haircut to style 23 its PLAYER UPDATE says 3. The 0.3 player sees 5, 25
and 23. The 0.0.28 client logging in to the same account lists the character with skin 0 and style 3.

Then the captcha (A-V03-CAPTCHA), on the boss copy with [v03] captcha_kills = 1 and captcha_reward_exp = 77: a 0.3
player's first kill opens a captcha (CAPTCHA OPEN with the reward and five letters A-Z), the next kill gives no
experience; a new picture's request and a wrong answer each get CAPTCHA UPDATE with new letters, and the right ones,
typed in lower case under K's id 2, get CAPTCHA CLOSE with the experience plus 77.

Then the lookups (S7): a 0.3 player's #item for an item an npc drops, and #npc for the snake, get ADMIN CONFIRM: the
drops with their rates as the server's drop file gives them (out of 64000, shown in hundredths of a percent), the
craft, seller and quest lists and the gather and chest counts, read to the last byte; #item for an item a quest file
gives lists that quest by name, and for an item a shop sells and one a shop crafts the shop file's shops by name
(a shop sells what it has a buy price for); the snake's spawn maps and spots are at least 1.

Then the admin commands' replies (A-V03-ADMINCMD, S8): two level-0 game masters, a 0.3 and a 0.0.28 one, each jail
the other ($j), which the original refuses for a player under level 5, and toggle the world chat ($g). The 0.3 one gets
the refusal as CHAT ERROR and the toggle as CHAT UPDATE; the 0.0.28 one gets both as CHAT SYSTEM, as from the
original. The texts are the original's.

Then a quest's level-up (A-V03-GAMEBAR, S12), on a copy of the server folder whose quest 1 gives 5000 experience at
the player's next event: a level-0 player in it junks a gold piece. A 0.3 player's GAMEBAR RESULT carries the new level
and then its max HP, TP and SP (17 bytes, which K reads); a 0.0.28 player's is the original's 11.

Then a discover spell (S13), on a copy of the server folder whose spell file makes Small Thunder (spell 5) skill type 3,
K's discover spell (Sys_mouse.cpp shows the npc's weakness itself); Small Fire (spell 4) keeps type 1. A 0.3 player
who knows both casts each at a snake in view, as the client casts: MAGIC REQUEST, then MAGIC TARGET after the cast
time. The discover spell gets no reply and hurts nothing; Small Fire cast next at the same snake gets the original's
hit (or kill) reply, so the cast reached the spell's type.

Then the view range (S14): K draws a player at dx + dy <= 12 (14 to the lower right; Sys_players.cpp IsInViewRange).
A 0.3 player at 12,9 on a server whose server.ini takes 20 connections from one address sees a player who enters at
12,21 (12 tiles away) arrive and lists it in its refresh; one who enters at 12,22 (13 away) neither arrives nor is
listed. The server's range (Server_InViewRange) is the original's, which already is K's.

Then the private server's switches, each off on its own server: with [v03] item_lookup = off a 0.3 player's #item
gets no reply; with hotswap = off its equip over a worn weapon gets none, as a 0.0.28 player's, and the old weapon
stays on; with boss_bars = off, on the boss copy, its hits on a boss give no BOSS packet. Each connection stays.

Each run uses a new SQLite database (verity-dbtool init); listeners on 127.0.0.1 only, on proved-free high ports
(never 8078), at below-normal CPU priority (smoke_listeners.Server). Exit code 0 when every check passes.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eoproto as eo  # noqa: E402
from account_flow import create  # noqa: E402
from resume_flow import login  # noqa: E402
from walk_flow import ANSWER_S, DEADLINE_S, FIGHTER, SNAKE, beside, join, session, start, towards  # noqa: E402

OP_ITEM = eo.OP_ITEM
OP_PLAYER = 23
OP_PAPERDOLL = 30
# A saved title that only the original's entry cut changes (A-V03-TITLE): a quote, a ';', capitals
SAVED_TITLE = "Ann's;X"
OP_ADMIN = eo.OP_ADMIN
OP_PLAYERS = 22
OP_REFRESH = 25
OP_CHAT = 18
AC_PRIVATE = 20
CHARACTER_EXISTS = 1  # CharacterReply_Exists
OP_BARBER = 38
AC_OPEN = 13
AC_BUY = 11
BARBER_TYPE = 10
OP_CHARACTER = 3
AC_NEW = 6
CHARACTER_OK = 5  # CharacterReply_Ok
OP_BOSS = eo.OP_BOSS
OP_NPC = 26
OP_CAPTCHA = eo.OP_CAPTCHA
AC_REQUEST = 1
AC_RESULT = 3
AC_GET = eo.AC_GET
AC_ADD = 7
AC_DO = 10
AC_UPDATE = 5
AC_JUNK = 25
AC_PUBLIC = eo.AC_PUBLIC
AC_SWAP = eo.AC_SWAP
AC_SYN1 = eo.AC_SYN1
AC_HIT = 16
AC_CONFIRM = 2
AC_OPEN_CAPTCHA = 13
AC_CHAT_ERROR = eo.AC_ERROR
AC_SYSTEM = 23
OP_GAMEBAR = 42
OP_MAGIC = 12
OP_M_NPC = 44  # a spell's hit on an npc (Playercommand.h)
AC_TARGET = 31
DISCOVER_SPELL = 5  # Small Thunder, retyped to K's discover spell (skill type 3)
ATTACK_SPELL = 4  # Small Fire, skill type 1
AC_CLOSE = 14
ITEM_TYPE_STATIC = 0
ITEM_TYPE_WEAPON = 10
QUIET_S = 1.5
BOSS_HP = 3
SAVE_S = 30.0
# A title K's box can give that would end its literal in the save query: stored as typed (A-SQLTEXT's escape)
TYPED_TITLE = b"Bob's \\ x"

failures: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        failures.append(what)


def in_game_pairs(a) -> None:
    mixed = {"VERITY_GAME_CLIENTS": "0.0.28, 0.3.29"}
    # The label names the account and the character (walkerkay): letters only, as the original's character create
    # drops a connection whose name has a digit in it
    server, c, db = session(a, "kay", mixed, {"nav_map": 1, "nav_x": 12, "nav_y": 9}, version=(0, 3, 29))
    try:
        c.view()
        requests = [
            ("ITEM PUBLIC", OP_ITEM, AC_PUBLIC, eo.enc_number(1, 2) + b"Hero"),
            ("ADMIN GET (kind 3)", OP_ADMIN, AC_GET, eo.enc_number(3, 1) + eo.enc_number(1, 2)),
            ("CAPTCHA RESULT", OP_CAPTCHA, AC_RESULT, eo.enc_number(1, 2) + b"abcde"),
            ("CAPTCHA REQUEST", OP_CAPTCHA, AC_REQUEST, eo.enc_number(1, 2)),
        ]
        for label, family, action, data in requests:
            c.s.send(family, action, data)
            answers = [p for p in c.packets(QUIET_S) if p[0] in (OP_ITEM, OP_ADMIN, OP_CAPTCHA)]
            check(not answers, f"{label} from a 0.3 player in the game gets no reply ({len(answers)} packet(s))")
        after = c.view()
        check(True, f"the connection stays: the refresh still answers (the player at {after.x},{after.y})")
    except (ConnectionError, TimeoutError) as e:
        check(False, f"the connection stays ({type(e).__name__}: {e})")
    except BaseException:
        print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
        raise
    finally:
        server.stop()
        db.unlink(missing_ok=True)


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


def free_weapons(pub: Path) -> list[int]:
    return [item_id for item_id, _ in free_items(pub, ITEM_TYPE_WEAPON)]


def swap_fields(data: bytes) -> dict[str, int]:
    """PAPERDOLL SWAP as the 0.3.29K client reads it (Packetproces.cpp OP_PAPERDOLL): the player id, two flags, five
    looks; the item put on, the amount of it left, the slot; the item that came off and the amount of it held."""
    return {"item": eo.dec_number(data[14:16]), "left": eo.dec_number(data[16:19]),
            "returned": eo.dec_number(data[20:22]), "held": eo.dec_number(data[22:25]), "length": len(data)}


def equip(c, item_id: int) -> list[tuple[int, int, bytes]]:
    c.s.send(OP_PAPERDOLL, AC_ADD, eo.enc_number(item_id, 2) + eo.enc_number(0, 1))
    return [p for p in c.packets(QUIET_S) if p[0] == OP_PAPERDOLL]


def paperdoll_swap(a) -> None:
    worn, held = free_weapons(a.root / "pub")[:2]
    columns = {"nav_map": 1, "nav_x": 12, "nav_y": 9, "eq_weapon": worn, "invblob": f"{held}:1:EOF"}
    mixed = {"VERITY_GAME_CLIENTS": "0.0.28, 0.3.29"}
    for label, version in (("swap", (0, 3, 29)), ("olden", (0, 0, 28))):
        server, c, db = session(a, label, mixed, columns, version=version)
        try:
            c.view()
            first = equip(c, held)
            if version == (0, 0, 28):
                check(not first, f"0.0.28: an equip over a worn weapon gets no reply, as from the original "
                                 f"({len(first)} packet(s))")
                continue
            got = [swap_fields(d) for f, act, d in first if act == AC_SWAP]
            check(len(got) == 1 and len(first) == 1, f"0.3: the equip over the worn weapon gets one PAPERDOLL SWAP "
                                                     f"({[(f, act) for f, act, _ in first]})")
            check(got[:1] == [{"item": held, "left": 0, "returned": worn, "held": 1, "length": 51}],
                  f"0.3: SWAP puts on {held} (none left) and returns {worn} (1 held), stats after: {got}")
            back = [swap_fields(d) for f, act, d in equip(c, worn) if act == AC_SWAP]
            check(back[:1] == [{"item": worn, "left": 0, "returned": held, "held": 1, "length": 51}],
                  f"0.3: equipping {worn} swaps them back: {back}")
            after = c.view()
            check(True, f"the connection stays: the refresh still answers (the player at {after.x},{after.y})")
        except (ConnectionError, TimeoutError) as e:
            check(False, f"{label}: the connection stays ({type(e).__name__}: {e})")
        except BaseException:
            print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
            raise
        finally:
            server.stop()
            db.unlink(missing_ok=True)


def retyped_root(a, types: list[tuple[int, int]]) -> tuple[argparse.Namespace, dict[int, int]]:
    """A copy of the server folder beside it whose item file gives static items (type 0) the 0.3 types: each of
    `types` is (type, spec value). The type is the record's third field byte and the spec value its 3-byte number at
    32 (Itemvalues.cpp Load). Returns the arguments with the copy as the root, and the item id given each type (the
    first of it) and each (type, spec value)."""
    root = a.root.with_name(a.root.name + "-v03items")
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(a.root, root, ignore=shutil.ignore_patterns("*.sqlite*"))
    eif = root / "pub" / "dat001.eif"
    data = bytearray(eif.read_bytes())
    ids = {}
    for (item_id, fields), (item_type, spec) in zip(free_items(root / "pub", ITEM_TYPE_STATIC), types):
        data[fields + 2:fields + 3] = eo.enc_number(item_type, 1)
        data[fields + 32:fields + 35] = eo.enc_number(spec, 3)
        ids.setdefault(item_type, item_id)
        ids[(item_type, spec)] = item_id
    eif.write_bytes(bytes(data))
    return argparse.Namespace(**{**vars(a), "root": root}), ids


def item_results(packets: list[tuple[int, int, bytes]]) -> list[bytes]:
    return [d for f, act, d in packets if (f, act) == (OP_ITEM, AC_RESULT)]


def saved_titles(db: Path) -> dict[bytes, bytes]:
    con = sqlite3.connect(str(db), timeout=10)
    con.text_factory = bytes
    try:
        return dict(con.execute("SELECT name, title FROM endl_characters").fetchall())
    finally:
        con.close()


def item_types(a) -> None:
    skin, spell, style = 2, 1, 5
    b, ids = retyped_root(a, [(5, skin), (7, spell), (28, 0), (29, style), (29, 0)])
    kept = free_items(b.root / "pub", ITEM_TYPE_STATIC)[0][0]  # a static item still: no use
    held = {kept: 2, ids[5]: 1, ids[7]: 1, ids[28]: 1, ids[29]: 1, ids[(29, 0)]: 2}
    columns = {"nav_map": 1, "nav_x": 12, "nav_y": 9,
               "invblob": "".join(f"{item_id}:{amount}:" for item_id, amount in held.items()) + "EOF",
               "title": SAVED_TITLE}
    mixed = {"VERITY_GAME_CLIENTS": "0.0.28, 0.3.29"}
    try:
        for label, version in (("items", (0, 3, 29)), ("oldie", (0, 0, 28))):
            server, c, db = session(b, label, mixed, columns, version=version)
            try:
                c.view()
                c.s.send(OP_PAPERDOLL, AC_REQUEST, eo.enc_number(c.s.player_id, 2))
                shown = c.s.expect(OP_PAPERDOLL, AC_RESULT).split(bytes([eo.BREAK]))[3]
                entered = b"Ann'sX" if version == (0, 3, 29) else b"annsx"
                check(shown == entered, f"{label}: the saved title {SAVED_TITLE!r} enters as {entered!r} ({shown!r})")
                c.s.send(OP_ITEM, AC_DO, eo.enc_number(kept, 2))
                if version == (0, 0, 28):
                    # The original's ITEM DO has no return for a type it does not use: it falls through to the
                    # end of the dispatch, which drops the connection (the item already taken)
                    try:
                        c.s.wait_closed(QUIET_S * 4)
                        closed = True
                    except TimeoutError:
                        closed = False
                    check(closed, "0.0.28: a static item used drops the connection, as from the original")
                    continue
                used = [p for p in c.packets(QUIET_S) if p[0] == OP_ITEM]
                c.s.send(OP_ITEM, AC_JUNK, eo.enc_number(kept, 2) + eo.enc_number(1, 3))
                junk = [d for f, act, d in c.packets(QUIET_S) if (f, act) == (OP_ITEM, AC_JUNK)]
                left = eo.dec_number(junk[0][5:9]) if junk else None
                check(not used and left == 1, f"0.3: a static item used is kept with no reply (replies {used}, left "
                                              f"after junking one of two: {left})")
                for item_type, at, width, value in ((5, 9, 1, skin), (7, 9, 2, spell)):
                    c.s.send(OP_ITEM, AC_DO, eo.enc_number(ids[item_type], 2))
                    got = item_results(c.packets(QUIET_S))
                    fields = [(eo.dec_number(d[0:1]), eo.dec_number(d[1:3]), eo.dec_number(d[3:7]),
                               eo.dec_number(d[at:at + width])) for d in got]
                    check(fields == [(item_type, ids[item_type], 0, value)],
                          f"0.3: type {item_type} gives ITEM RESULT with {value} (got {fields})")
                c.s.send(OP_ITEM, AC_DO, eo.enc_number(ids[29], 2))
                answers = c.packets(QUIET_S)
                own = [d for f, act, d in answers if (f, act) == (OP_PLAYER, AC_UPDATE)]
                check([eo.dec_number(d[0:1]) for d in item_results(answers)] == [29] and len(own) == 1 and
                      eo.dec_number(own[0][2:3]) == 2 and eo.dec_number(own[0][4:5]) == style,
                      f"0.3: the hair tool gives ITEM RESULT 29 and the player's own PLAYER UPDATE with style "
                      f"{style} ({[(f, act) for f, act, _ in answers]})")
                # a shaver (a hair tool of spec 0): bald, then a second use changes nothing and keeps it
                c.s.send(OP_ITEM, AC_DO, eo.enc_number(ids[(29, 0)], 2))
                answers = c.packets(QUIET_S)
                own = [d for f, act, d in answers if (f, act) == (OP_PLAYER, AC_UPDATE)]
                c.s.send(OP_ITEM, AC_DO, eo.enc_number(ids[(29, 0)], 2))
                again = [p for p in c.packets(QUIET_S) if p[0] == OP_ITEM]
                check([eo.dec_number(d[0:1]) for d in item_results(answers)] == [29] and len(own) == 1 and
                      eo.dec_number(own[0][4:5]) == 0 and not again,
                      f"0.3: a shaver makes the player bald (ITEM RESULT 29 and PLAYER UPDATE with style 0), and a "
                      f"second use when bald gets no reply ({[(f, act) for f, act, _ in answers]}, again {again})")
                c.s.send(OP_ITEM, AC_PUBLIC, eo.enc_number(ids[28], 2) + bytes([eo.BREAK]))
                refused = item_results(c.packets(QUIET_S))
                c.s.send(OP_ITEM, AC_PUBLIC, eo.enc_number(ids[28], 2) + bytes([eo.BREAK]) + b"a;1")
                refused += item_results(c.packets(QUIET_S))
                c.s.send(OP_ITEM, AC_PUBLIC, eo.enc_number(ids[28], 2) + bytes([eo.BREAK]) + TYPED_TITLE)
                taken = [(eo.dec_number(d[0:1]), eo.dec_number(d[1:3])) for d in item_results(c.packets(QUIET_S))]
                check(not refused and taken == [(28, ids[28])],
                      f"0.3: an empty title and one with a ';' are refused, then one with a quote and a backslash "
                      f"takes the kept certificate (refused {refused}, taken {taken})")
                after = c.view()
                check(True, f"the connection stays: the refresh still answers (the player at {after.x},{after.y})")
                if version == (0, 3, 29):
                    c.s.close()
                    # the logout's save, through the database queue: read until it shows, for SAVE_S at most
                    end = time.time() + SAVE_S
                    titles = saved_titles(db)
                    while titles.get(c.name) != TYPED_TITLE and time.time() < end:
                        time.sleep(0.1)
                        titles = saved_titles(db)
                    check(titles.get(c.name) == TYPED_TITLE,
                          f"0.3: the title is saved as typed ({titles.get(c.name)!r})")
            except (ConnectionError, TimeoutError) as e:
                check(False, f"{label}: the connection stays ({type(e).__name__}: {e})")
            except BaseException:
                print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
                raise
            finally:
                server.stop()
                db.unlink(missing_ok=True)
    finally:
        shutil.rmtree(b.root, ignore_errors=True)


def bossed_root(a, npc_id: int) -> argparse.Namespace:
    """A copy of the server folder beside it whose npc file gives `npc_id` the boss value 1 and BOSS_HP hp: the
    record's 2 bytes after its graphic (2) and race (1), and its 3 bytes at 11, behind its name (Npcvalues.cpp Load: a
    10-byte header, then each record as a name length, the name and 39 bytes of fields). Its server.ini takes 20
    connections from one address."""
    root = a.root.with_name(a.root.name + "-v03boss")
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(a.root, root, ignore=shutil.ignore_patterns("*.sqlite*"))
    enf = root / "pub" / "dtn001.enf"
    data = bytearray(enf.read_bytes())
    offset = 10
    for _ in range(1, npc_id):
        offset += 1 + eo.dec_number(data[offset:offset + 1]) + 39
    fields = offset + 1 + eo.dec_number(data[offset:offset + 1])
    data[fields + 3:fields + 5] = eo.enc_number(1, 2)
    data[fields + 11:fields + 14] = eo.enc_number(BOSS_HP, 3)  # few enough for a level-0 player's hits of 0 or 1
    enf.write_bytes(bytes(data))
    # three players from 127.0.0.1: the original refuses more than MaxClones connections from one address
    ini = root / "config" / "server.ini"
    ini.write_text(re.sub(r"(?mi)^MaxClones\s*=.*$", "MaxClones = 20", ini.read_text(encoding="latin-1")),
                   encoding="latin-1")
    return argparse.Namespace(**{**vars(a), "root": root})


def bar_fields(data: bytes) -> tuple[int, int, int, int, int]:
    """BOSS SYN1 as the 0.3.29K client reads it (Packetproces.cpp OP_BOSS): the npc's index, its id, the damage, the
    health percent and the state (1: killed)."""
    return (eo.dec_number(data[0:2]), eo.dec_number(data[2:4]), eo.dec_number(data[4:7]), eo.dec_number(data[7:8]),
            eo.dec_number(data[8:9]))


class Watcher:
    """A player who only watches: a thread of its own reads every packet it is sent (answering the server's pings,
    which remove a player who misses two) until stop()."""

    def __init__(self, c):
        self.c = c
        self.got: list[tuple[int, int, bytes]] = []
        self.done = threading.Event()
        c.s.answer_pings = True
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self) -> None:
        while not self.done.is_set():
            try:
                self.got += self.c.packets(0.2)
            except (ConnectionError, OSError) as e:
                self.got.append((-1, -1, str(e).encode()))
                return

    def stop(self) -> list[tuple[int, int, bytes]]:
        self.done.set()
        self.thread.join()
        return self.got


def boss_bar(a) -> None:
    b = bossed_root(a, SNAKE)
    start_at = {"nav_map": 1, "nav_x": 12, "nav_y": 9}
    db = b.root / "data" / "walk_flow_boss.sqlite"
    tool = subprocess.run([str(a.dbtool), "init", str(db)], capture_output=True, text=True)
    if tool.returncode != 0:
        raise SystemExit(f"dbtool init: {tool.stderr}")
    server = start(b, db.name, {"VERITY_GAME_CLIENTS": "0.0.28, 0.3.29"})
    try:
        # the watchers first, each reading from then on
        mate = Watcher(join(server, db, "mate", start_at, version=(0, 3, 29)))
        oldie = Watcher(join(server, db, "olden", start_at))
        c = join(server, db, "boss", {**start_at, **FIGHTER}, version=(0, 3, 29))
        c.s.answer_pings = True
        hits, kill = [], None
        # The snakes wander, and the walk to one is most of the time (towards: a wall only costs the try), so the
        # deadline is DEADLINE_S without an answered swing, not the whole fight: the kill takes several hits of 0 or 1
        deadline = time.monotonic() + DEADLINE_S
        while kill is None and time.monotonic() < deadline:
            view = c.view()
            near = beside(view, {SNAKE})
            if near is None:
                towards(c, view, {SNAKE})
                continue
            direction, index = near
            answers = c.swing(direction)
            bars = [bar_fields(d) for f, act, d in answers if (f, act) == (OP_BOSS, AC_SYN1)]
            if any(f == OP_NPC and act in (AC_RESULT, AC_HIT, AC_CONFIRM) for f, act, _ in answers):
                deadline = time.monotonic() + DEADLINE_S
            for f, act, d in answers:
                if (f, act) == (OP_NPC, AC_RESULT):
                    # the original's hit reply: the attacker, the direction, the index, the damage, the health
                    hits.append(((eo.dec_number(d[3:5]), SNAKE, eo.dec_number(d[5:8]), eo.dec_number(d[8:10]), 0),
                                 bars))
                elif (f, act) in ((OP_NPC, AC_HIT), (OP_NPC, AC_CONFIRM)):
                    # the kill: the index at 3, the damage after the drop's fields
                    kill = ((eo.dec_number(d[3:5]), SNAKE, eo.dec_number(d[15:18]), 0, 1), bars)
        check(bool(hits) and all(bars == [want] for want, bars in hits),
              f"0.3: each hit on the boss gives the attacker one BOSS SYN1 as the hit reply has it ({hits})")
        check(kill is not None and kill[1] == [kill[0]],
              f"0.3: the kill gives BOSS SYN1 with state 1 and no health left ({kill}, after {len(hits)} hit(s))")
        sent = [want for want, _ in hits] + ([kill[0]] if kill else [])
        c.packets(QUIET_S)  # the watchers' copies on their way
        watched = mate.stop()
        seen = [bar_fields(d) for f, act, d in watched if (f, act) == (OP_BOSS, AC_SYN1)]
        check(seen == sent and (-1, -1) not in [(f, act) for f, act, _ in watched],
              f"0.3: another 0.3 player on the map gets the same bars ({len(seen)} of {len(sent)})")
        olds = oldie.stop()
        old = [p for p in olds if p[0] == OP_BOSS]
        check(not old and olds and (-1, -1) not in [(f, act) for f, act, _ in olds],
              f"0.0.28: a player on the map, still connected, gets no BOSS packet ({len(old)} of {len(olds)})")
    except BaseException:
        print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
        raise
    finally:
        server.stop()
        db.unlink(missing_ok=True)
        shutil.rmtree(b.root, ignore_errors=True)


def try_create(s, name: bytes, style: int, skin: int) -> int | None:
    """CHARACTER NEW as the client sends it (gender 0, hair colour 0): the reply's code, or None when the server
    dropped the connection."""
    try:
        s.send(OP_CHARACTER, eo.AC_REQUEST, b"NEW")
        create_session = eo.dec_number(s.expect(OP_CHARACTER, AC_RESULT)[:2])
        form = (eo.enc_number(create_session, 2) + eo.enc_number(0, 2) + eo.enc_number(style, 2) +
                eo.enc_number(0, 2) + eo.enc_number(skin, 2) + bytes([eo.BREAK]) + name + bytes([eo.BREAK]))
        return eo.dec_number(s.request(OP_CHARACTER, AC_NEW, form, reply=(OP_CHARACTER, AC_RESULT))[:2])
    except (ConnectionError, OSError):
        return None


# (the version, the name, the style, the skin, taken): [v03] skins = 6, hair_styles = 30, name_max_length = 14
CREATES = [
    ((0, 3, 29), b"abcdefghijklmn", 30, 5, True),
    ((0, 3, 29), b"baldplayer", 0, 0, True),
    ((0, 3, 29), b"skinsixplayer", 1, 6, False),
    ((0, 3, 29), b"stylepastlimit", 31, 0, False),
    ((0, 3, 29), b"abcdefghijklmno", 1, 0, False),
    ((0, 0, 28), b"oldcharacter", 20, 3, True),
    ((0, 0, 28), b"oldskinfour", 1, 4, False),
    ((0, 0, 28), b"oldstyletoo", 21, 0, False),
    ((0, 0, 28), b"oldthirteenab", 1, 0, False),
    ((0, 0, 28), b"oldbaldplayer", 0, 0, False),
]


def create_limits(a) -> None:
    db = a.root / "data" / "walk_flow_limits.sqlite"
    db.unlink(missing_ok=True)
    tool = subprocess.run([str(a.dbtool), "init", str(db)], capture_output=True, text=True)
    if tool.returncode != 0:
        raise SystemExit(f"dbtool init: {tool.stderr}")
    server = start(a, db.name, {"VERITY_GAME_CLIENTS": "0.0.28, 0.3.29", "VERITY_V03_SKINS": "6",
                                "VERITY_V03_HAIR_STYLES": "30", "VERITY_V03_NAME_MAX_LENGTH": "14"})
    accounts = {(0, 3, 29): b"limitkay", (0, 0, 28): b"limitold"}
    try:
        for version, account in accounts.items():
            s = eo.Session.websocket("127.0.0.1", server.ws)
            s.init(version=version)
            create(s, account, b"secret1")
            s.close()
        for version, name, style, skin, taken in CREATES:
            s = eo.Session.websocket("127.0.0.1", server.ws)
            s.init(version=version)
            if login(s, accounts[version], b"secret1", until_gone=True) != eo.LOGIN_OK:
                raise SystemExit(f"login {accounts[version]!r} failed")
            code = try_create(s, name, style, skin)
            line = ".".join(map(str, version))
            check(code == (CHARACTER_OK if taken else None),
                  f"{line}: a create with skin {skin}, style {style} and {len(name)} letters is "
                  f"{'taken' if taken else 'dropped'} (reply {code})")
            s.close()
    except BaseException:
        print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
        raise
    finally:
        server.stop()
        db.unlink(missing_ok=True)


def barber_root(a, npc_id: int) -> argparse.Namespace:
    """A copy of the server folder beside it whose npc file gives `npc_id` the npc type 10, a barber (the record's 2
    bytes at 7 behind its name, Npcvalues.cpp Load; Packets.cpp BARBER OPEN reads type 10). Its server.ini takes 20
    connections from one address."""
    root = a.root.with_name(a.root.name + "-v03barber")
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(a.root, root, ignore=shutil.ignore_patterns("*.sqlite*"))
    enf = root / "pub" / "dtn001.enf"
    data = bytearray(enf.read_bytes())
    offset = 10
    for _ in range(1, npc_id):
        offset += 1 + eo.dec_number(data[offset:offset + 1]) + 39
    fields = offset + 1 + eo.dec_number(data[offset:offset + 1])
    data[fields + 7:fields + 9] = eo.enc_number(BARBER_TYPE, 2)
    enf.write_bytes(bytes(data))
    ini = root / "config" / "server.ini"
    ini.write_text(re.sub(r"(?mi)^MaxClones\s*=.*$", "MaxClones = 20", ini.read_text(encoding="latin-1")),
                   encoding="latin-1")
    return argparse.Namespace(**{**vars(a), "root": root})


def find_barber(c) -> int | None:
    """The map index of a barber (the retyped snake) close enough for BARBER OPEN, walking toward the snakes until
    one is: the map's npcs spawn over the first seconds. The refresh lists an npc up to 15 steps to the player's lower
    right, but BARBER OPEN measures from the barber to the player (Packets.cpp Server_InViewRange(barber, player)),
    where that npc is past the 12 steps of every other way and the original answers nothing: 12 steps is close
    enough from either side."""
    deadline = time.monotonic() + DEADLINE_S
    while time.monotonic() < deadline:
        view = c.view()
        barbers = [index for index, (npc_id, x, y) in view.npcs.items()
                   if npc_id == SNAKE and abs(x - view.x) + abs(y - view.y) <= 12]
        if barbers:
            return barbers[0]
        towards(c, view, {SNAKE})
    return None


def open_barber(c, label: str) -> bytes | None:
    """BARBER OPEN's data from a barber in reach, or None when none comes into reach. The snake walks between the
    refresh and the request, and a barber that has walked out of reach gets no answer from the original: a timeout
    looks again and asks once more, and says so."""
    for attempt in (1, 2):
        shop = find_barber(c)
        if shop is None:
            return None
        c.s.send(OP_BARBER, AC_OPEN, eo.enc_number(shop, 2))
        try:
            return c.s.expect(OP_BARBER, AC_OPEN)
        except TimeoutError:
            if attempt == 2:
                raise
            print(f"NOTE {label}: no BARBER OPEN from barber {shop} (it may have walked out of reach): looking again "
                  f"and asking once more", flush=True)
    return None


def barber(a) -> None:
    b = barber_root(a, SNAKE)
    columns = {"nav_map": 1, "nav_x": 12, "nav_y": 9, "level": 3, "invblob": "1:5000:EOF"}
    mixed = {"VERITY_GAME_CLIENTS": "0.0.28, 0.3.29"}
    try:
        for label, version, per_level in (("cut", (0, 3, 29), 20), ("oldcut", (0, 0, 28), 200)):
            server, c, db = session(b, label, mixed, columns, version=version)
            try:
                opened = open_barber(c, label)
                if opened is None:
                    check(False, f"{label}: a barber (snake) in reach")
                    continue
                fields = [eo.dec_number(opened[i:i + 2]) for i in (4, 6, 8)] if len(opened) == 10 else []
                if version == (0, 3, 29):
                    check(fields == [20, 0, 20], f"0.3: BARBER OPEN carries 20 styles, base 0 and 20 a level "
                                                 f"({opened.hex(' ')})")
                else:
                    check(len(opened) == 4, f"0.0.28: BARBER OPEN is the session alone ({opened.hex(' ')})")
                c.s.send(OP_BARBER, AC_BUY, eo.enc_number(7, 1) + eo.enc_number(2, 1) + opened[0:4])
                bought = c.s.expect(OP_BARBER, AC_UPDATE)
                left = eo.dec_number(bought[0:4])
                check(left == 5000 - 3 * per_level,
                      f"{label}: a level-3 haircut costs 3 x {per_level} ({5000 - left} paid)")
            except (ConnectionError, TimeoutError) as e:
                check(False, f"{label}: the barber answers ({type(e).__name__}: {e})")
            except BaseException:
                print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
                raise
            finally:
                server.stop()
                db.unlink(missing_ok=True)
    finally:
        shutil.rmtree(b.root, ignore_errors=True)


def listed(data: bytes) -> list[bytes]:
    """The names of a character list (CHARACTER REPLY OK): each slot's name before its break."""
    return [part for part in data.split(bytes([eo.BREAK]))
            if part and all(65 <= b <= 90 or 97 <= b <= 122 for b in part)]


def names(a) -> None:
    db = a.root / "data" / "walk_flow_names.sqlite"
    db.unlink(missing_ok=True)
    tool = subprocess.run([str(a.dbtool), "init", str(db)], capture_output=True, text=True)
    if tool.returncode != 0:
        raise SystemExit(f"dbtool init: {tool.stderr}")
    server = start(a, db.name, {"VERITY_GAME_CLIENTS": "0.0.28, 0.3.29"})
    try:
        made = {}
        for version, account, typed in (((0, 3, 29), b"namekay", [b"JoHnsmith", b"johnsmith", b"JOhnny", b"AbCdEf"]),
                                         ((0, 0, 28), b"nameold", [b"MaRy"])):
            s = eo.Session.websocket("127.0.0.1", server.ws)
            s.init(version=version)
            create(s, account, b"secret1")
            s.close()
            for name in typed:
                # one create a connection: after a refused one the original takes no other on it (pending_char_name)
                s = eo.Session.websocket("127.0.0.1", server.ws)
                s.init(version=version)
                if login(s, account, b"secret1", until_gone=True) != eo.LOGIN_OK:
                    raise SystemExit(f"login {account!r} failed")
                s.send(OP_CHARACTER, eo.AC_REQUEST, b"NEW")
                create_session = eo.dec_number(s.expect(OP_CHARACTER, AC_RESULT)[:2])
                form = (eo.enc_number(create_session, 2) + eo.enc_number(0, 2) + eo.enc_number(1, 2) +
                        eo.enc_number(0, 2) + eo.enc_number(0, 2) + bytes([eo.BREAK]) + name + bytes([eo.BREAK]))
                reply = s.request(OP_CHARACTER, AC_NEW, form, reply=(OP_CHARACTER, AC_RESULT))
                made[name] = (eo.dec_number(reply[:2]), listed(reply))
                s.close()
        check(made[b"JoHnsmith"][0] == CHARACTER_OK and b"JoHnsmith" in made[b"JoHnsmith"][1],
              f"0.3: JoHnsmith is saved and listed as typed ({made[b'JoHnsmith']})")
        check(made[b"johnsmith"][0] == CHARACTER_EXISTS,
              f"0.3: johnsmith is then taken, the name in any case ({made[b'johnsmith']})")
        check(made[b"AbCdEf"][0] == CHARACTER_OK and {b"johnny", b"abcdef"} <= set(made[b"AbCdEf"][1]),
              f"0.3: JOhnny and AbCdEf, which K's box would not give, are saved in lower case ({made[b'AbCdEf']})")
        check(made[b"MaRy"][0] == CHARACTER_OK and b"mary" in made[b"MaRy"][1] and b"MaRy" not in made[b"MaRy"][1],
              f"0.0.28: MaRy is saved as mary, as by the original ({made[b'MaRy']})")
    except BaseException:
        print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
        raise
    finally:
        server.stop()
        db.unlink(missing_ok=True)
    # the whisper: a 0.0.28 player types the name in lower case
    mixed = {"VERITY_GAME_CLIENTS": "0.0.28, 0.3.29"}
    place_at = {"nav_map": 1, "nav_x": 12, "nav_y": 9}
    server, kay, db = session(a, "kay", mixed, {**place_at, "name": "WalKerkay"}, version=(0, 3, 29))
    try:
        kay.s.answer_pings = True
        oldie = join(server, db, "olden", place_at)
        oldie.s.answer_pings = True
        oldie.s.send(OP_CHAT, AC_PRIVATE, b"walkerkay" + bytes([eo.BREAK]) + b"hello")
        heard = [d for f, act, d in kay.packets(QUIET_S) if (f, act) == (OP_CHAT, AC_PRIVATE)]
        kay.s.send(OP_CHAT, AC_PRIVATE, b"walkerolden" + bytes([eo.BREAK]) + b"hi")
        answered = [d for f, act, d in oldie.packets(QUIET_S) if (f, act) == (OP_CHAT, AC_PRIVATE)]
        check(heard == [b"walkerolden" + bytes([eo.BREAK]) + b"hello"] and
              answered == [b"WalKerkay" + bytes([eo.BREAK]) + b"hi"],
              f"0.0.28: a whisper to walkerkay reaches WalKerkay, whose answer comes under that name "
              f"(heard {heard}, answered {answered})")
    except BaseException:
        print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
        raise
    finally:
        server.stop()
        db.unlink(missing_ok=True)


def avatar_looks(data: bytes, name: bytes) -> tuple[int, int] | None:
    """(style, skin) of `name`'s avatar in a packet that carries avatars (Player_SerializeAvatar, Refresh_BuildReply):
    the name, a break, then the style 16 and the skin 18 bytes on."""
    at = data.find(name + bytes([eo.BREAK]))
    if at < 0:
        return None
    fields = at + len(name)
    return eo.dec_number(data[fields + 16:fields + 17]), eo.dec_number(data[fields + 18:fields + 19])


def looks(a) -> None:
    b = barber_root(a, SNAKE)
    env = {"VERITY_GAME_CLIENTS": "0.0.28, 0.3.29", "VERITY_V03_HAIR_STYLES": "30"}
    place_at = {"nav_map": 1, "nav_x": 12, "nav_y": 9}
    server, oldie, db = session(b, "olden", env, place_at)
    try:
        oldie.s.answer_pings = True
        mate = Watcher(join(server, db, "mate", place_at, version=(0, 3, 29)))
        kay = join(server, db, "kay", {**place_at, "hairmodal": 25, "skincolor": 5, "level": 1,
                                       "invblob": "1:5000:EOF"}, version=(0, 3, 29))
        kay.s.answer_pings = True
        arrived = [d for f, act, d in oldie.packets(QUIET_S) if (f, act) == (OP_PLAYERS, AC_UPDATE)]
        seen = [avatar_looks(d, kay.name) for d in arrived if kay.name + bytes([eo.BREAK]) in d]  # not the mate's
        check(seen == [(5, 0)], f"0.0.28: a 0.3 player with style 25 and skin 5 arrives with style 5 and skin 0 "
                                f"({seen})")
        oldie.s.send(OP_REFRESH, eo.AC_REQUEST, bytes([eo.BREAK]))
        refreshed = avatar_looks(oldie.s.expect(OP_REFRESH, AC_RESULT), kay.name)
        check(refreshed == (5, 0), f"0.0.28: its refresh shows them with style 5 and skin 0 ({refreshed})")
        watcher = Watcher(oldie)  # it reads from here on, while the 0.3 player finds a barber
        opened = open_barber(kay, "looks")
        if opened is None:
            raise SystemExit("no barber (snake) came into reach")
        kay.s.send(OP_BARBER, AC_BUY, eo.enc_number(23, 1) + eo.enc_number(0, 1) + opened[0:4])
        kay.s.expect(OP_BARBER, AC_UPDATE)
        kay.packets(QUIET_S)
        cut = [eo.dec_number(d[4:5]) for f, act, d in watcher.stop() if (f, act) == (OP_PLAYER, AC_UPDATE)]
        check(cut == [3], f"0.0.28: the haircut to style 23 shows as style 3 ({cut})")
        watched = mate.stop()
        mates = [avatar_looks(d, kay.name) for f, act, d in watched if (f, act) == (OP_PLAYERS, AC_UPDATE)]
        mate_cut = [eo.dec_number(d[4:5]) for f, act, d in watched if (f, act) == (OP_PLAYER, AC_UPDATE)]
        check(mates == [(25, 5)] and mate_cut == [23],
              f"0.3: another 0.3 player sees style 25, skin 5 and the haircut to 23 ({mates}, {mate_cut})")
        kay.s.close()
        s = eo.Session.websocket("127.0.0.1", server.ws)
        s.init()
        listed_at = s.request(eo.OP_LOGIN, eo.AC_REQUEST, eo.fields(b"walkkay", b"secret1"),
                              again_on=(eo.enc_number(5, 2),))  # LoggedIn: until the 0.3 connection is gone
        row = listed_at.find(kay.name + bytes([eo.BREAK]))
        fields = listed_at[row + len(kay.name) + 1:] if row >= 0 else b""
        shown = (eo.dec_number(fields[6:7]), eo.dec_number(fields[8:9])) if len(fields) > 8 else None
        check(shown == (3, 0), f"0.0.28: the same account's list shows the character with style 3 and skin 0 "
                               f"({shown})")
        s.close()
    except BaseException:
        print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
        raise
    finally:
        server.stop()
        db.unlink(missing_ok=True)
        shutil.rmtree(b.root, ignore_errors=True)


def captcha(a) -> None:
    b = bossed_root(a, SNAKE)
    env = {"VERITY_GAME_CLIENTS": "0.0.28, 0.3.29", "VERITY_V03_CAPTCHA_KILLS": "1",
           "VERITY_V03_CAPTCHA_REWARD_EXP": "77"}
    server, c, db = session(b, "quiz", env, {"nav_map": 1, "nav_x": 12, "nav_y": 9, **FIGHTER}, version=(0, 3, 29))
    try:
        c.s.answer_pings = True
        kills = []  # (the experience after the kill, the captcha packets with it)
        deadline = time.monotonic() + DEADLINE_S  # without an answered swing, as in boss_bar
        while len(kills) < 2 and time.monotonic() < deadline:
            view = c.view()
            near = beside(view, {SNAKE})
            if near is None:
                towards(c, view, {SNAKE})
                continue
            answers = c.swing(near[0])
            if any(f == OP_NPC and act in (AC_RESULT, AC_HIT, AC_CONFIRM) for f, act, _ in answers):
                deadline = time.monotonic() + DEADLINE_S
            for f, act, d in answers:
                if (f, act) in ((OP_NPC, AC_HIT), (OP_NPC, AC_CONFIRM)):
                    kills.append((eo.dec_number(d[18:22]), [(act2, d2) for f2, act2, d2 in answers
                                                            if f2 == OP_CAPTCHA]))
        if len(kills) < 2:
            check(False, f"two kills before {DEADLINE_S} s pass without an answered swing ({kills})")
            return
        (first_exp, first), (second_exp, second) = kills
        opened = [d for act, d in first if act == AC_OPEN_CAPTCHA]
        text = opened[0][6:11] if opened else b""
        check(len(opened) == 1 and eo.dec_number(opened[0][2:6]) == 77 and len(text) == 5 and text.isupper(),
              f"0.3: the first kill opens a captcha with reward 77 and five letters ({first})")
        check(second_exp == first_exp and not second,
              f"0.3: the next kill, the captcha open, gives no experience ({first_exp} -> {second_exp}, {second})")
        c.s.send(OP_CAPTCHA, AC_REQUEST, eo.enc_number(1, 2))
        renewed = c.s.expect(OP_CAPTCHA, AC_UPDATE)
        text = renewed[2:7]
        wrong = bytes([ord("A") + (text[0] - ord("A") + 1) % 26]) + text[1:]
        c.s.send(OP_CAPTCHA, AC_RESULT, eo.enc_number(2, 2) + wrong)
        again = c.s.expect(OP_CAPTCHA, AC_UPDATE)
        check(len(text) == 5 and len(again) == 7, f"0.3: a new picture's request and a wrong answer each get CAPTCHA "
                                                  f"UPDATE ({renewed!r}, {again!r})")
        c.s.send(OP_CAPTCHA, AC_RESULT, eo.enc_number(2, 2) + again[2:7].lower())
        closed = c.s.expect(OP_CAPTCHA, AC_CLOSE)
        check(eo.dec_number(closed[0:4]) == second_exp + 77,
              f"0.3: the right letters close the captcha with the experience plus 77 "
              f"({second_exp} -> {eo.dec_number(closed[0:4])})")
    except (ConnectionError, TimeoutError) as e:
        check(False, f"captcha: the connection answers ({type(e).__name__}: {e})")
    except BaseException:
        print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
        raise
    finally:
        server.stop()
        db.unlink(missing_ok=True)
        shutil.rmtree(b.root, ignore_errors=True)


def edf_drops(pub: Path) -> dict[int, list[tuple[int, int]]]:
    """Each npc's drops as (item, rate out of 64000), read as the server reads pub/dtd001.edf (Npcvalues.cpp): "EDF",
    then per npc its id (2) and count (2), each drop the item (2), the amounts (3 + 3) and the rate (2)."""
    data = (pub / "dtd001.edf").read_bytes()[3:]
    drops: dict[int, list[tuple[int, int]]] = {}
    while len(data) > 3:
        npc_id, count = eo.dec_number(data[0:2]), eo.dec_number(data[2:4])
        data = data[4:]
        for _ in range(count):
            drops.setdefault(npc_id, []).append((eo.dec_number(data[0:2]), eo.dec_number(data[8:10])))
            data = data[10:]
    return drops


def quest_gifts(quests: Path) -> tuple[int, set[bytes]]:
    """An item the first quest file that gives one gives (GiveItem), and the names of every quest that gives it."""
    files = sorted(quests.glob("*.txt"))
    texts = {f: f.read_bytes() for f in files}
    item = next(int(m.group(1)) for f in files for m in [re.search(rb"GiveItem\(\s*(\d+)", texts[f])] if m)
    named = set()
    for text in texts.values():
        if re.search(rb"GiveItem\(\s*" + str(item).encode() + rb"\s*[,)]", text):
            named.add(re.search(rb'questname\s*"([^"]*)"', text).group(1))
    return item, named


def esf_shops(pub: Path) -> list[tuple[bytes, list[tuple[int, int]], list[int]]]:
    """Each shop as (name, [(item, buy price)], [crafted item]), read as the server reads pub/dts001.esf
    (Shopvalues.cpp LoadShops): "ESF", then per shop its id (2), the name by a 1-byte length, the levels and class
    (3), the trade count (2) and craft count (1), each trade 9 bytes (item 2, buy 3, sell 3, most 1), each craft 14
    (item 2, then four ingredients of 2 + 1)."""
    data = (pub / "dts001.esf").read_bytes()[3:]
    shops = []
    while len(data) > 9:
        length = eo.dec_number(data[2:3])
        name = data[3:3 + length]
        trades_count = eo.dec_number(data[length + 6:length + 8])
        crafts_count = eo.dec_number(data[length + 8:length + 9])
        data = data[length + 9:]
        trades = [(eo.dec_number(data[9 * i:9 * i + 2]), eo.dec_number(data[9 * i + 2:9 * i + 5]))
                  for i in range(trades_count)]
        data = data[9 * trades_count:]
        crafts = [eo.dec_number(data[14 * i:14 * i + 2]) for i in range(crafts_count)]
        data = data[14 * crafts_count:]
        shops.append((name, trades, crafts))
    return shops


def shown_rate(rate: int) -> int:
    return min(64008, (rate * 10000 + 32000) // 64000)


def name_list(data: bytes) -> tuple[list[bytes], bytes]:
    count, data = eo.dec_number(data[0:1]), data[1:]
    out = []
    for _ in range(count):
        length = eo.dec_number(data[0:1])
        out.append(data[1:1 + length])
        data = data[1 + length:]
    return out, data


def admin_lookup(a) -> None:
    drops = edf_drops(a.root / "pub")
    item = next(item for npc in sorted(drops) for item, _ in drops[npc])
    want_item = [(npc, shown_rate(rate)) for npc in sorted(drops) for got, rate in drops[npc] if got == item]
    want_npc = [(got, shown_rate(rate)) for got, rate in drops.get(SNAKE, [])]
    mixed = {"VERITY_GAME_CLIENTS": "0.0.28, 0.3.29"}
    server, c, db = session(a, "look", mixed, {"nav_map": 1, "nav_x": 12, "nav_y": 9}, version=(0, 3, 29))
    try:
        c.s.answer_pings = True
        c.view()
        c.s.send(OP_ADMIN, AC_GET, eo.enc_number(1, 1) + eo.enc_number(item, 2))
        reply = c.s.expect(OP_ADMIN, AC_CONFIRM)
        count = eo.dec_number(reply[1:2])
        rest = reply[2 + 4 * count:]
        got = [(eo.dec_number(reply[2 + 4 * i:4 + 4 * i]), eo.dec_number(reply[4 + 4 * i:6 + 4 * i]))
               for i in range(count)]
        crafts, rest = name_list(rest)
        sellers, rest = name_list(rest)
        quests, rest = name_list(rest)
        check(eo.dec_number(reply[0:1]) == 1 and got == want_item and len(rest) == 4
              and eo.dec_number(rest[0:2]) == 0,
              f"0.3: #item {item} gets ADMIN CONFIRM with its drops {got} (the drop file: {want_item}), crafts "
              f"{crafts}, sellers {sellers}, quests {quests}, 0 gather spots and {eo.dec_number(rest[2:4])} chests, "
              f"to the last byte ({len(rest)} left for the counts)")
        gift, givers = quest_gifts(a.root / "quests")
        c.s.send(OP_ADMIN, AC_GET, eo.enc_number(1, 1) + eo.enc_number(gift, 2))
        reply = c.s.expect(OP_ADMIN, AC_CONFIRM)
        rest = reply[2 + 4 * eo.dec_number(reply[1:2]):]
        for _ in range(2):
            _, rest = name_list(rest)
        quests, rest = name_list(rest)
        check(set(quests) == givers and len(rest) == 4,
              f"0.3: #item {gift} lists the quests that give it {quests} (the quest files: {sorted(givers)})")
        shops = esf_shops(a.root / "pub")
        sold = next(item for _, trades, _ in shops for item, buy in trades if buy > 0)
        made = next((item for _, _, crafts in shops for item in crafts), None)
        for label, item, index, want in (
                ("sells", sold, 1, {name for name, trades, _ in shops if any(i == sold and b > 0 for i, b in trades)}),
                ("crafts", made, 0, {name for name, _, crafts in shops if made in crafts})):
            if item is None:
                check(False, f"the shop file has an item a shop {label}")
                continue
            c.s.send(OP_ADMIN, AC_GET, eo.enc_number(1, 1) + eo.enc_number(item, 2))
            reply = c.s.expect(OP_ADMIN, AC_CONFIRM)
            rest = reply[2 + 4 * eo.dec_number(reply[1:2]):]
            lists = []
            for _ in range(3):
                listed, rest = name_list(rest)
                lists.append(listed)
            check(set(lists[index]) == want and len(lists[index]) == len(want) and len(rest) == 4,
                  f"0.3: #item {item} lists the shops that {label[:-1]} it {lists[index]} (the shop file: "
                  f"{sorted(want)})")
        c.s.send(OP_ADMIN, AC_GET, eo.enc_number(2, 1) + eo.enc_number(SNAKE, 2))
        reply = c.s.expect(OP_ADMIN, AC_CONFIRM)
        count = eo.dec_number(reply[1:2])
        got = [(eo.dec_number(reply[2 + 4 * i:4 + 4 * i]), eo.dec_number(reply[4 + 4 * i:6 + 4 * i]))
               for i in range(count)]
        rest = reply[2 + 4 * count:]
        maps, spots = (eo.dec_number(rest[0:2]), eo.dec_number(rest[2:4])) if len(rest) == 4 else (0, 0)
        check(eo.dec_number(reply[0:1]) == 2 and got == want_npc and len(rest) == 4 and maps >= 1 and spots >= maps,
              f"0.3: #npc {SNAKE} gets ADMIN CONFIRM with its drops {got} (the drop file: {want_npc}), {maps} "
              f"spawn map(s) and {spots} spot(s)")
    except (ConnectionError, TimeoutError) as e:
        check(False, f"lookups: the connection answers ({type(e).__name__}: {e})")
    except BaseException:
        print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
        raise
    finally:
        server.stop()
        db.unlink(missing_ok=True)


def admin_replies(a) -> None:
    gm = {"nav_map": 1, "nav_x": 12, "nav_y": 9, "level": 0, "privilege": 3}
    server, new, db = session(a, "gm", {"VERITY_GAME_CLIENTS": "0.0.28, 0.3.29"}, gm, version=(0, 3, 29))
    try:
        new.s.answer_pings = True
        old = Watcher(join(server, db, "oldgm", gm))
        new.view()
        got = {}
        for label, c, other in (("0.3", new, b"walkeroldgm"), ("0.0.28", None, b"walkergm")):
            if c is None:
                old.stop()  # its client is read here from now on
                c = old.c
            c.s.send(OP_CHAT, AC_PUBLIC, b"$j " + other)
            jail = [(act, d) for f, act, d in c.packets(QUIET_S) if f == OP_CHAT]
            c.s.send(OP_CHAT, AC_PUBLIC, b"$g")
            toggle = [(act, d) for f, act, d in c.packets(QUIET_S) if f == OP_CHAT]
            got[label] = (jail, toggle)
        denied = b"Action denied: walkeroldgm is not level 5, and is protected against admin actions."
        (jail, toggle), (old_jail, old_toggle) = got["0.3"], got["0.0.28"]
        check(jail == [(AC_CHAT_ERROR, denied)] and len(toggle) == 1 and toggle[0][0] == AC_UPDATE
              and toggle[0][1].startswith(b"World communication changed to: "),
              f"0.3: a game master's refused $j gets CHAT ERROR and $g CHAT UPDATE, the original's texts "
              f"({got['0.3']})")
        check([act for act, _ in old_jail] == [AC_SYSTEM] and old_jail[0][1].startswith(b"Action denied: walkergm ")
              and [act for act, _ in old_toggle] == [AC_SYSTEM],
              f"0.0.28: the same commands get CHAT SYSTEM, as from the original ({got['0.0.28']})")
    except (ConnectionError, TimeoutError) as e:
        check(False, f"admin replies: the connection answers ({type(e).__name__}: {e})")
    except BaseException:
        print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
        raise
    finally:
        server.stop()
        db.unlink(missing_ok=True)


QUEST_LEVEL = """Main
{
	questname	"Verity level-up"
	version		7
}

state Begin
{
	desc		"Any event"
	rule		Always() goto Reward
}

state Reward
{
	desc		"Done"
	action		GiveExp(5000)
}
"""


def quest_root(a) -> argparse.Namespace:
    """A copy of the server folder beside it whose quest 1 (version 7) gives 5000 experience at any event."""
    root = a.root.with_name(a.root.name + "-v03quest")
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(a.root, root, ignore=shutil.ignore_patterns("*.sqlite*"))
    (root / "quests" / "00001.txt").write_text(QUEST_LEVEL, encoding="latin-1")
    return argparse.Namespace(**{**vars(a), "root": root})


def quest_level(a) -> None:
    b = quest_root(a)
    columns = {"nav_map": 1, "nav_x": 12, "nav_y": 9, "level": 0, "experience": 0, "invblob": "1:10:EOF",
               "questcache": "1:0:7:0:0:0:0:0:EOF"}
    mixed = {"VERITY_GAME_CLIENTS": "0.0.28, 0.3.29"}
    try:
        for label, version in (("quest", (0, 3, 29)), ("oldq", (0, 0, 28))):
            server, c, db = session(b, label, mixed, columns, version=version)
            try:
                c.s.answer_pings = True
                c.view()
                c.s.send(OP_ITEM, AC_JUNK, eo.enc_number(1, 2) + eo.enc_number(1, 3))
                bars = [d for f, act, d in c.packets(QUIET_S) if (f, act) == (OP_GAMEBAR, AC_RESULT)]
                bar = bars[0] if bars else b""
                level = eo.dec_number(bar[6:7]) if len(bar) > 6 else None
                if version == (0, 3, 29):
                    maxima = [eo.dec_number(bar[at:at + 2]) for at in (11, 13, 15)] if len(bar) == 17 else []
                    check(len(bars) == 1 and level and len(maxima) == 3 and all(m > 0 for m in maxima),
                          f"0.3: the quest's level-up GAMEBAR RESULT carries level {level} and max HP, TP and SP "
                          f"{maxima} ({bar.hex(' ')})")
                else:
                    check(len(bars) == 1 and level and len(bar) == 11,
                          f"0.0.28: the quest's level-up GAMEBAR RESULT is the original's 11 bytes, level {level} "
                          f"({bar.hex(' ')})")
            except (ConnectionError, TimeoutError) as e:
                check(False, f"{label}: the connection answers ({type(e).__name__}: {e})")
            except BaseException:
                print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
                raise
            finally:
                server.stop()
                db.unlink(missing_ok=True)
    finally:
        shutil.rmtree(b.root, ignore_errors=True)


def discover_root(a) -> argparse.Namespace:
    """A copy of the server folder beside it whose spell file gives DISCOVER_SPELL skill type 3: the record's 3 bytes
    at 11 behind its name and chant (Skillvalues.cpp Load: a 10-byte header, then each record as the name length, the
    chant length, the name, the chant and 51 bytes of fields)."""
    root = a.root.with_name(a.root.name + "-v03spell")
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(a.root, root, ignore=shutil.ignore_patterns("*.sqlite*"))
    esf = root / "pub" / "dsl001.esf"
    data = bytearray(esf.read_bytes())
    offset = 10
    for _ in range(1, DISCOVER_SPELL):
        offset += 2 + eo.dec_number(data[offset:offset + 1]) + eo.dec_number(data[offset + 1:offset + 2]) + 51
    fields = offset + 2 + eo.dec_number(data[offset:offset + 1]) + eo.dec_number(data[offset + 1:offset + 2])
    data[fields + 11:fields + 14] = eo.enc_number(3, 3)
    esf.write_bytes(bytes(data))
    return argparse.Namespace(**{**vars(a), "root": root})


def cast_at(c, spell_id: int, index: int) -> list[tuple[int, int, bytes]]:
    """A spell cast at npc `index` as the client sends it (PacketOperator::SendSpellChant, SendSpellCastOnNpc): MAGIC
    REQUEST with the spell and the time, then, after the cast time (2 for both spells: 0.6 s), MAGIC TARGET with the
    kind (2, an npc), the action tick, the spell, the index and the time."""
    c.s.send(OP_MAGIC, AC_REQUEST, eo.enc_number(spell_id, 2) + c.tick())
    time.sleep(0.1)  # past the cast time, which the server counts from the request's time
    tick = c.tick()
    c.s.send(OP_MAGIC, AC_TARGET, eo.enc_number(2, 1) + tick + eo.enc_number(spell_id, 2) +
             eo.enc_number(index, 2) + tick)
    return c.packets(ANSWER_S)


def discover_spell(a) -> None:
    b = discover_root(a)
    columns = {"nav_map": 1, "nav_x": 12, "nav_y": 9, "mp_max": 40, "mp_now": 40,
               "skillblob": f"{ATTACK_SPELL}:0:{DISCOVER_SPELL}:0:EOF"}
    server, c, db = session(b, "spell", {"VERITY_GAME_CLIENTS": "0.0.28, 0.3.29"}, columns, version=(0, 3, 29))
    try:
        c.s.answer_pings = True
        found = None
        deadline = time.monotonic() + DEADLINE_S
        while found is None and time.monotonic() < deadline:
            view = c.view()
            snakes = [(abs(x - view.x) + abs(y - view.y), index) for index, (npc_id, x, y) in view.npcs.items()
                      if npc_id == SNAKE]
            if not snakes or min(snakes)[0] > 10:  # room for a snake to wander and stay in view
                towards(c, view, {SNAKE})
                continue
            index = min(snakes)[1]
            discovered = cast_at(c, DISCOVER_SPELL, index)
            hit = cast_at(c, ATTACK_SPELL, index)
            answered = [d for f, act, d in hit if f == OP_M_NPC and act in (AC_RESULT, AC_HIT, AC_CONFIRM) and
                        eo.dec_number(d[0:2]) == ATTACK_SPELL and eo.dec_number(d[5:7]) == index]
            if answered:  # else the snake wandered out of view (a refresh) or died to another cast: try again
                found = (discovered, answered[0])
        check(found is not None, "0.3: Small Fire (type 1) cast at a snake in view gets the original's hit reply")
        if found is not None:
            discovered, answered = found
            replies = [(f, act) for f, act, _ in discovered if f in (OP_M_NPC, OP_MAGIC, OP_REFRESH)]
            check(not replies, f"0.3: the discover spell (type 3) cast at the same snake just before gets no reply and "
                               f"hurts nothing ({replies}; Small Fire's reply then {answered.hex(' ')})")
        after = c.view()
        check(True, f"the connection stays: the refresh still answers (the player at {after.x},{after.y})")
    except (ConnectionError, TimeoutError) as e:
        check(False, f"spell: the connection stays ({type(e).__name__}: {e})")
    except BaseException:
        print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
        raise
    finally:
        server.stop()
        db.unlink(missing_ok=True)
        shutil.rmtree(b.root, ignore_errors=True)


def view_range(a) -> None:
    b = bossed_root(a, SNAKE)  # only for its MaxClones: three players from 127.0.0.1
    server, kay, db = session(b, "kay", {"VERITY_GAME_CLIENTS": "0.0.28, 0.3.29"},
                              {"nav_map": 1, "nav_x": 12, "nav_y": 9}, version=(0, 3, 29))
    try:
        kay.s.answer_pings = True
        far = join(server, db, "far", {"nav_map": 1, "nav_x": 12, "nav_y": 21})
        far.s.answer_pings = True
        beyond = join(server, db, "beyond", {"nav_map": 1, "nav_x": 12, "nav_y": 22})
        beyond.s.answer_pings = True
        arrived = [d for f, act, d in kay.packets(QUIET_S) if (f, act) == (OP_PLAYERS, AC_UPDATE)]
        came = [name for name in (far.name, beyond.name) if any(name + bytes([eo.BREAK]) in d for d in arrived)]
        check(came == [far.name], f"0.3: a player entering 12 tiles away arrives, and one 13 away does not ({came})")
        kay.s.send(OP_REFRESH, eo.AC_REQUEST, bytes([eo.BREAK]))
        refresh = kay.s.expect(OP_REFRESH, AC_RESULT)
        listed_now = [name for name in (far.name, beyond.name) if name + bytes([eo.BREAK]) in refresh]
        check(listed_now == [far.name], f"0.3: the refresh lists the player 12 tiles away, not the one 13 away "
                                        f"({listed_now})")
    except (ConnectionError, TimeoutError) as e:
        check(False, f"view range: the connections stay ({type(e).__name__}: {e})")
    except BaseException:
        print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
        raise
    finally:
        server.stop()
        db.unlink(missing_ok=True)
        shutil.rmtree(b.root, ignore_errors=True)


def switches_off(a) -> None:
    mixed = {"VERITY_GAME_CLIENTS": "0.0.28, 0.3.29"}
    place_at = {"nav_map": 1, "nav_x": 12, "nav_y": 9}
    # item_lookup = off: #item is taken with no reply
    server, c, db = session(a, "nolook", {**mixed, "VERITY_V03_ITEM_LOOKUP": "off"}, place_at, version=(0, 3, 29))
    try:
        c.s.answer_pings = True
        c.view()
        c.s.send(OP_ADMIN, AC_GET, eo.enc_number(1, 1) + eo.enc_number(1, 2))
        answers = [(f, act) for f, act, _ in c.packets(QUIET_S) if f == OP_ADMIN]
        after = c.view()
        check(not answers, f"item_lookup = off: a 0.3 player's #item gets no reply, and the refresh still answers "
                           f"({answers}; the player at {after.x},{after.y})")
    except (ConnectionError, TimeoutError) as e:
        check(False, f"item_lookup = off: the connection stays ({type(e).__name__}: {e})")
    finally:
        server.stop()
        db.unlink(missing_ok=True)
    # hotswap = off: the original's refusal of an equip over a worn weapon
    worn, held = free_weapons(a.root / "pub")[:2]
    server, c, db = session(a, "noswap", {**mixed, "VERITY_V03_HOTSWAP": "off"},
                            {**place_at, "eq_weapon": worn, "invblob": f"{held}:1:EOF"}, version=(0, 3, 29))
    try:
        c.s.answer_pings = True
        c.view()
        answers = equip(c, held)
        c.s.send(OP_PAPERDOLL, AC_REQUEST, eo.enc_number(c.s.player_id, 2))
        doll = c.s.expect(OP_PAPERDOLL, AC_RESULT)
        check(not answers and eo.enc_number(worn, 2) in doll,
              f"hotswap = off: a 0.3 player's equip over a worn weapon gets no reply and {worn} stays on "
              f"({[(f, act) for f, act, _ in answers]})")
    except (ConnectionError, TimeoutError) as e:
        check(False, f"hotswap = off: the connection stays ({type(e).__name__}: {e})")
    finally:
        server.stop()
        db.unlink(missing_ok=True)
    # boss_bars = off: hits on a boss give no BOSS packet
    b = bossed_root(a, SNAKE)
    server, c, db = session(b, "nobar", {**mixed, "VERITY_V03_BOSS_BARS": "off"},
                            {**place_at, **FIGHTER}, version=(0, 3, 29))
    try:
        c.s.answer_pings = True
        hits, bars = 0, []
        deadline = time.monotonic() + DEADLINE_S
        while hits < 2 and time.monotonic() < deadline:
            view = c.view()
            near = beside(view, {SNAKE})
            if near is None:
                towards(c, view, {SNAKE})
                continue
            answers = c.swing(near[0])
            bars += [d for f, act, d in answers if f == OP_BOSS]
            if any(f == OP_NPC and act in (AC_RESULT, AC_HIT, AC_CONFIRM) for f, act, _ in answers):
                hits += 1
                deadline = time.monotonic() + DEADLINE_S
        bars += [d for f, act, d in c.packets(QUIET_S) if f == OP_BOSS]
        check(hits == 2 and not bars, f"boss_bars = off: a 0.3 player's hits on a boss give no BOSS packet "
                                      f"({hits} hit(s), {len(bars)} BOSS packet(s))")
    except (ConnectionError, TimeoutError) as e:
        check(False, f"boss_bars = off: the connection stays ({type(e).__name__}: {e})")
    finally:
        server.stop()
        db.unlink(missing_ok=True)
        shutil.rmtree(b.root, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True, type=Path)
    ap.add_argument("--dbtool", required=True, type=Path)
    ap.add_argument("--root", required=True, type=Path)
    a = ap.parse_args()
    in_game_pairs(a)
    paperdoll_swap(a)
    item_types(a)
    boss_bar(a)
    create_limits(a)
    barber(a)
    names(a)
    looks(a)
    captcha(a)
    admin_lookup(a)
    admin_replies(a)
    quest_level(a)
    discover_spell(a)
    view_range(a)
    switches_off(a)
    print("v03_flow: " + ("OK" if not failures else f"{len(failures)} check(s) failed"), flush=True)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
