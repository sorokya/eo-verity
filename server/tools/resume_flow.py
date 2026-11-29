"""The seamless reconnect on a live server (ADAPTATIONS.md A-RESUME, docs/server/PROTOCOL-EXT.md).

    python -I server/tools/resume_flow.py --exe <verity-server> --dbtool <verity-dbtool> --root <server folder>

WebSocket clients (server/tools/eoproto.py) play through the original packets, plus the extension's text frames:
  1. a dropped connection resumes: hello, resume, then the original INIT / LOGIN (empty password) / WELCOME, with a
     new token; the old token is then refused;
  2. an empty-password LOGIN fails as the original's (WrongUserPassword) with no resume, for another account than the
     token's, and a second time on the same connection;
  3. a resume while the character is still online gets the original's LoggedIn;
  4. a ban during the window: the resumed login gets the original's Banned;
  5. a planned restart under load: four players in the game and two TCP connections; the console `restart` closes
     every WebSocket with 4001 "restarting" and exits with 75; on a new server process every player resumes onto the
     position the shutdown saved, and the TCP clients see a plain close. A resume while the server saves, on a new
     connection or on one opened before the restart, is refused (shutting_down) or cannot connect, never ok; the same
     token then resumes on the new process.

Each run copies <root> to a temporary folder (MaxClones raised to 20 there) and uses a new SQLite database in it
(verity-dbtool init); listeners on 127.0.0.1 only, on proved-free high ports (never 8078), at below-normal CPU priority
(smoke_listeners.Server). Exit code 0 when every check passes.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eoproto as eo  # noqa: E402
from account_flow import create  # noqa: E402
from smoke_listeners import Server, free_port  # noqa: E402

OP_CHARACTER = 3
OP_PLAY = 5
AC_MSG = 15
LOGIN_BANNED = 4
LOGIN_LOGGED_IN = 5
LOGIN_BUSY = 6
CHARACTER_REPLY_OK = 5  # CharacterReply_Ok, Packets.h
COMPAT = "verity-0.0.28-r1"
WINDOW_S = 30  # [network] resume_window_s, the default
RESTARTING = 4001

failures: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        failures.append(what)


def start(a, db_name: str) -> tuple[Server, int, int]:
    tcp = free_port(set())
    ws = free_port({tcp})
    server = Server(a.exe, a.root, {
        "VERITY_NETWORK_TCP_BIND": "127.0.0.1", "VERITY_NETWORK_WS_BIND": "127.0.0.1",
        "VERITY_NETWORK_TCP_PORT": str(tcp), "VERITY_NETWORK_WS_PORT": str(ws),
        "VERITY_DATABASE_SQLITE_PATH": f"data/{db_name}",
        "VERITY_SERVER_ACTIVITY_LOG": "on",  # its lines show how each connection ended (step 6)
    })
    if not server.wait_for("listening:"):
        server.stop()
        raise SystemExit("server did not start:\n" + "\n".join(server.log))

    def drain() -> None:  # a full stderr pipe would stop the server
        for line in iter(server.proc.stderr.readline, b""):
            server.log.append(line.decode(errors="replace").rstrip())
            del server.log[:-200]

    threading.Thread(target=drain, daemon=True).start()
    return server, tcp, ws


def connect(ws: int, hello: bool = True) -> eo.Session:
    s = eo.Session.websocket("127.0.0.1", ws)
    if hello:
        s.send_text("hello ext=1 client=resume_flow")
        reply = s.recv_text()
        if not reply.startswith(f"hello ext=1 compat={COMPAT} resume=on"):
            raise SystemExit(f"hello: {reply}")
    return s


def login(s: eo.Session, name: bytes, password: bytes, retry_busy: bool = False,
          until_gone: bool = False) -> int:
    """`retry_busy`: asked again while the server answers Busy (its login queue is over its threshold); `until_gone`:
    while it answers LoggedIn, as it does until it has removed the account's last connection."""
    again = ((eo.enc_number(LOGIN_BUSY, 2),) if retry_busy else ()) + \
        ((eo.enc_number(LOGIN_LOGGED_IN, 2),) if until_gone else ())
    return eo.dec_number(s.request(eo.OP_LOGIN, eo.AC_REQUEST, eo.fields(name, password), again_on=again)[:2])


def new_character(s: eo.Session, name: bytes) -> int:
    s.send(OP_CHARACTER, eo.AC_REQUEST, b"NEW")
    asked = s.expect(OP_CHARACTER, eo.AC_RESULT)
    session = eo.dec_number(asked[:2])
    # The same create cooldown as an account's (account_flow.create), which an account made on this connection set:
    # waited out, and sent again only after a long silence, since a copy while the first is pending drops the
    # connection (pending_char_name, eoproto.SILENCE_S).
    form = eo.enc_number(session, 2) + bytes([1, 254, 2, 254, 1, 254, 1, 254, 255]) + name + bytes([255])
    time.sleep(eo.CREATE_COOLDOWN_S)
    started = time.time()
    data = s.request(OP_CHARACTER, AC_NEW, form, reply=(OP_CHARACTER, eo.AC_RESULT))
    resent = s.stale == (OP_CHARACTER, eo.AC_RESULT, data)  # request() keeps the reply it got after a resend
    if name + bytes([255]) not in data:
        # CHARACTER RESULT without the new name: its reply code (CharacterReply_*, Packets.cpp) says why. Ok (5)
        # without it: the INSERT failed, and the original answers with the list as it stands (A-DBERROR).
        code = eo.dec_number(data[:2])
        why = ("the server answered Ok but the character was not stored (see the database error in the server log)"
               if code == CHARACTER_REPLY_OK else f"reply code {code} (CharacterReply_*, Packets.h)")
        raise SystemExit(f"create {name!r}: {why}. CHARACTER RESULT (family {OP_CHARACTER}, action {eo.AC_RESULT}) "
                         f"after {time.time() - started:.1f} s{', sent again' if resent else ''}, data {data.hex()}; "
                         f"the NEW request's reply was {asked.hex()}")
    at = data.index(name + bytes([255])) + len(name) + 1
    return eo.dec_number(data[at:at + 4])


AC_NEW = eo.AC_NEW


def enter(s: eo.Session, character: int) -> str:
    """WELCOME REQUEST then WELCOME MSG; returns the resume line's content fields from the select reply."""
    s.send(OP_PLAY, eo.AC_REQUEST, eo.enc_number(character, 4))
    data = s.expect(OP_PLAY, eo.AC_RESULT)
    if eo.dec_number(data[:2]) != 1:
        raise SystemExit(f"select refused: {data[:2].hex()}")
    welcome = eo.dec_number(data[2:4])
    n = eo.dec_number
    fields = [n(data[8:10]), n(data[10:12]), n(data[12:14]), n(data[14:17])]
    pubs = [n(data[i:i + 2]) for i in range(17, 41, 2)]
    content = (f" item={pubs[0]},{pubs[1]},{pubs[2]} npc={pubs[3]},{pubs[4]},{pubs[5]}"
               f" spell={pubs[6]},{pubs[7]},{pubs[8]} class={pubs[9]},{pubs[10]},{pubs[11]}"
               f" map={fields[0]},{fields[1]},{fields[2]},{fields[3]}")
    s.send(OP_PLAY, AC_MSG, eo.enc_number(welcome, 3) + eo.enc_number(character, 4))
    data = s.expect(OP_PLAY, eo.AC_RESULT)
    if eo.dec_number(data[:2]) != 2:
        raise SystemExit(f"enter refused: {data[:2].hex()}")
    return content


def token_of(s: eo.Session) -> str:
    frame = s.recv_text()
    if not frame.startswith("token value="):
        raise SystemExit(f"expected a token, got {frame}")
    return frame.split()[1].split("=", 1)[1]


class Player:
    def __init__(self, name: str, character: int, content: str, token: str, session: eo.Session):
        self.name = name.encode()
        self.character = character
        self.content = content
        self.token = token
        self.session = session


def make_player(ws: int, name: str) -> Player:
    s = connect(ws)
    s.init()
    s.answer_pings = True  # the join may outlast two pings (eoproto.SILENCE_S), which the server would remove it for
    create(s, name.encode(), b"secret1")
    if login(s, name.encode(), b"secret1") != eo.LOGIN_OK:
        raise SystemExit(f"login {name} failed")
    character = new_character(s, (name + "c").encode())
    content = enter(s, character)
    return Player(name, character, content, token_of(s), s)


def resume(ws: int, token: str, content: str) -> tuple[eo.Session, str]:
    s = connect(ws)
    s.send_text(f"resume token={token} compat={COMPAT}{content}")
    return s, s.recv_text()


def resumed(ws: int, p: Player, retry_busy: bool = False) -> tuple[str, int | None]:
    """A full resume: the result line, then the login code (None when refused); in the game on success."""
    s, result = resume(ws, p.token, p.content)
    if not result.startswith("resume-result ok"):
        s.close()
        return result, None
    s.init()
    code = login(s, p.name, b"", retry_busy)
    if code == eo.LOGIN_OK:
        enter(s, p.character)
        p.token = token_of(s)
        p.session = s
    else:
        s.close()
    return result, code


def drop(p: Player) -> None:
    p.session.close()
    time.sleep(1)  # the server sees the close: the player is saved and removed, the token gets its window


def resume_while_saving(ws: int, p: Player, opened: eo.Session | None = None) -> str:
    """A resume while the server shuts down, on a new connection or on `opened` (connected before the shutdown):
    what the client got. Anything but a `resume-result ok` line is a refusal."""
    try:
        s = opened if opened is not None else connect(ws)
        s.send_text(f"resume token={p.token} compat={COMPAT}{p.content}")
        result = s.recv_text(5)
    except (OSError, TimeoutError, SystemExit, ConnectionError) as e:
        return f"no resume ({type(e).__name__})"
    s.close()
    return result


def position(db: Path, character: int) -> tuple:
    con = sqlite3.connect(str(db))
    try:
        return con.execute("SELECT nav_map, nav_x, nav_y FROM endl_characters WHERE ident = ?", (character,)).fetchone()
    finally:
        con.close()


def set_banned(db: Path, account: str, banned: int) -> None:
    con = sqlite3.connect(str(db), timeout=10, isolation_level=None)
    con.create_collation("MYSQL_CI", lambda x, y: (x.lower() > y.lower()) - (x.lower() < y.lower()))
    # The table's update trigger re-applies the server's MySQL rules through functions only the server registers (and
    # the ENCODE bytes in `password` are no UTF-8 for Python's). An integer flag needs none of them: the trigger is
    # set aside for this one write, in one transaction, and put back as it was.
    try:
        (trigger,) = con.execute("SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = "
                                 "'endl_accounts_mysql_update'").fetchone()
        con.execute("BEGIN IMMEDIATE")
        con.execute("DROP TRIGGER endl_accounts_mysql_update")
        con.execute("UPDATE endl_accounts SET banned = ? WHERE account = ?", (banned, account))
        con.execute(trigger)
        con.execute("COMMIT")
    finally:
        con.close()


def run_in(a) -> None:
    db_name = "resume_flow.sqlite"
    db = a.root / "data" / db_name
    db.unlink(missing_ok=True)
    tool = subprocess.run([str(a.dbtool), "init", str(db)], capture_output=True, text=True)
    if tool.returncode != 0:
        raise SystemExit(f"dbtool init: {tool.stderr}")
    server, tcp, ws = start(a, db_name)
    try:
        alice = make_player(ws, "ralice")
        check(len(alice.token) == 43, "entering the game gives a 43-character token")

        # 1. a dropped connection resumes, and the token rotates
        drop(alice)
        old = alice.token
        result, code = resumed(ws, alice)
        check(result == f"resume-result ok account=ralice character={alice.character}", f"resume after a drop: {result}")
        check(code == eo.LOGIN_OK, f"the resumed LOGIN with an empty password is accepted: {code}")
        check(alice.token != old, "the resumed connection gets a new token")
        s, result = resume(ws, old, alice.content)
        check(result == "resume-result refused reason=invalid", f"the old token is refused: {result}")
        s.close()

        # 2. an empty password without a valid grant fails as the original's
        bob = make_player(ws, "rbob")
        s = connect(ws, hello=False)
        s.init()
        check(login(s, b"ralice", b"") == eo.LOGIN_WRONG_PASSWORD, "an empty password without a resume is refused")
        s.close()
        drop(bob)
        s, result = resume(ws, bob.token, bob.content)
        check(result.startswith("resume-result ok"), f"bob resumes: {result}")
        s.init()
        check(login(s, b"ralice", b"") == eo.LOGIN_WRONG_PASSWORD,
              "an empty password for another account than the token's is refused")
        check(login(s, b"rbob", b"") == eo.LOGIN_WRONG_PASSWORD, "the grant is used up by the first LOGIN")
        s.close()
        time.sleep(1)

        # 3. a resume while the character is still online gets the original's LoggedIn
        result, code = resumed(ws, alice)
        check(result.startswith("resume-result ok"), f"a live token is accepted: {result}")
        check(code == LOGIN_LOGGED_IN, f"the account is online: the original's LoggedIn: {code}")

        # 4. a ban during the window
        drop(alice)
        set_banned(db, "ralice", 1)
        result, code = resumed(ws, alice)
        check(result.startswith("resume-result ok") and code == LOGIN_BANNED,
              f"a ban during the window: the original's Banned ({result}, {code})")
        set_banned(db, "ralice", 0)
        time.sleep(1)

        # 5. a planned restart under load
        result, code = resumed(ws, alice)
        check(code == eo.LOGIN_OK, f"alice is back in the game: {code}")
        result, code = resumed(ws, bob)
        check(code == eo.LOGIN_OK, f"bob is back in the game: {code}")
        players = [alice, bob, make_player(ws, "rcarol"), make_player(ws, "rdave")]
        idle = []
        for _ in range(2):
            t = eo.Session.tcp("127.0.0.1", tcp)
            t.init()
            idle.append(t)
        eve = make_player(ws, "reve")
        drop(eve)  # her token has its window: she resumes during the save, and again on the next process
        waiting = connect(ws)  # connected before the restart, resumes during it
        reply = server.command("restart")
        check(reply.startswith("restarting:"), f"console restart: {reply}")
        for result in (resume_while_saving(ws, eve), resume_while_saving(ws, eve, waiting)):
            check(not result.startswith("resume-result ok") and
                  (result.startswith("no resume") or result == "resume-result refused reason=shutting_down"),
                  f"a resume while the server saves is refused or cannot connect: {result}")
        for p in players:
            p.session.wait_closed(30)
            check(p.session.close_code == RESTARTING and p.session.close_reason == "restarting",
                  f"{p.name.decode()}: closed with {p.session.close_code} {p.session.close_reason!r}")
        try:
            code = server.proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            server.proc.kill()  # our own PID only
            code = server.proc.wait()
        check(code == 75, f"restart exits with 75: {code}")
        for t in idle:
            t.wait_closed(5)
            check(t.close_code is None, "a TCP client sees a plain close")
        saved = {p.character: position(db, p.character) for p in players}
        server, _, ws = start(a, db_name)
        for p in players:
            result, code = resumed(ws, p, retry_busy=True)
            check(result.startswith("resume-result ok") and code == eo.LOGIN_OK,
                  f"{p.name.decode()} resumes after the restart ({result}, {code})")
            check(position(db, p.character) == saved[p.character], f"{p.name.decode()} is where the shutdown saved")
        result, code = resumed(ws, eve, retry_busy=True)
        check(result.startswith("resume-result ok") and code == eo.LOGIN_OK,
              f"the resume refused during the save succeeds on the new process ({result}, {code})")

        # 6. a deliberate exit and a drop, on the new process, in the activity log: `logout` then the close
        # releases the token, and the log has a plain logout; a close without it is held for resume, and the
        # window's end, unresumed, is the logout
        quitter = make_player(ws, "rquit")
        quitter.session.send_text("logout")
        quitter.session.close()
        dropper = make_player(ws, "rdrop")
        drop(dropper)
        time.sleep(1)
        log = list(server.log)
        quit_lines = [x for x in log if "account=rquit " in x or x.endswith("account=rquit")]
        check(any(" logout #" in x and "character=rquitc" in x for x in quit_lines) and
              any(" disconnect #" in x and "closed by the client" in x and "held for resume" not in x
                  for x in quit_lines), "activity log: a WebSocket logout is a logout: " + " | ".join(quit_lines))
        s, result = resume(ws, quitter.token, quitter.content)
        check(result == "resume-result refused reason=invalid", f"the logged-out token is gone: {result}")
        s.close()
        drop_lines = [x for x in log if "account=rdrop " in x]
        check(not any(" logout #" in x for x in drop_lines) and
              any(" disconnect #" in x and x.endswith(", held for resume") for x in drop_lines),
              "activity log: a drop is held for resume, no logout: " + " | ".join(drop_lines))
        time.sleep(WINDOW_S + 2)
        expired = [x for x in server.log if " logout #" in x and "account=rdrop " in x]
        check(len(expired) == 1 and expired[0].endswith(", resume window expired"),
              "activity log: the window's end is the drop's logout: " + " | ".join(expired))
    except BaseException:
        print("server log (last lines):\n  " + "\n  ".join(server.log[-25:]), flush=True)
        raise
    finally:
        server.stop()
        db.unlink(missing_ok=True)


def run(a) -> None:
    """On a copy of the server folder whose server.ini allows enough connections from one address (MaxClones): the
    load step has six at once from 127.0.0.1, and the original refuses more than MaxClones."""
    with tempfile.TemporaryDirectory(prefix="verity_resume_", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp) / "root"
        shutil.copytree(a.root, root, ignore=shutil.ignore_patterns("*.sqlite", "*.sqlite-*", "logs"))
        (root / "logs").mkdir(exist_ok=True)
        (root / "data").mkdir(exist_ok=True)
        ini = root / "config" / "server.ini"
        text = ini.read_text(encoding="latin-1")
        ini.write_text(re.sub(r"(?mi)^MaxClones\s*=.*$", "MaxClones = 20", text), encoding="latin-1")
        a.root = root
        run_in(a)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True, type=Path)
    ap.add_argument("--dbtool", required=True, type=Path)
    ap.add_argument("--root", required=True, type=Path)
    a = ap.parse_args()
    run(a)
    print("resume_flow: " + ("OK" if not failures else f"{len(failures)} check(s) failed"), flush=True)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
