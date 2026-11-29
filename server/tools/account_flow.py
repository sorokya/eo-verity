"""Drives the account flow of a live server (create, wrong password, login, password change, login again) and records
what the server answered and what it stored, as JSON.

    python -I server/tools/account_flow.py --exe <verity-server> --root <server folder> --dbtool <verity-dbtool>
        [--mode legacy|argon2id|upgrade] [--setup-legacy-hash] [--golden FILE] [--write-golden FILE]

Modes:
    legacy     the original's storage. With --golden: every reply and every stored byte equals the recording
               (tests/server/golden/account_flow_legacy.json); --setup-legacy-hash runs it on a database that has the
               password_hash column, which must change nothing.
    argon2id   [security] password_hash = argon2id. With --golden (the legacy recording): every reply is the same,
               and the stored account holds an Argon2id hash and an empty legacy value instead.
    upgrade    an account made by a legacy server logs in to an argon2id server (upgrade_on_login = on): after the
               login it holds a hash and no legacy value, and its password still works.

Each run uses a new SQLite database in <root>/data (made with verity-dbtool init, removed afterwards), listeners on
127.0.0.1 only, on proved-free high ports (never 8078), at below-normal CPU priority (smoke_listeners.Server). --golden
compares the run with a recorded one: the legacy path must stay byte-identical (SEMANTICS.md S-PWHASH). Expected bytes
are derived from the original code paths, not yet trace-confirmed.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eoproto as eo  # noqa: E402
from smoke_listeners import FORBIDDEN, Server, free_port  # noqa: E402

LOGIN_LOGGED_IN = 5  # LoginReply_LoggedIn

def reply_code(data: bytes) -> dict:
    return {"code": eo.dec_number(data[:2]), "tail": data[-2:].decode("latin-1")}


def create(s: eo.Session, name: bytes, password: bytes) -> dict:
    check = s.request(eo.OP_ACCOUNT, eo.AC_REQUEST, name)
    if check.endswith(b"NO"):
        return {"check": reply_code(check)}
    session_id = eo.dec_number(check[:2])
    form = (eo.enc_number(session_id, 2) + bytes([eo.BREAK]) +
            eo.fields(name, password, b"Real Name", b"Location", b"mail@example.com", b"serialc", b"serialh"))
    # account_create_cooldown is 6 after the request and must be down to 4 when the create's query returns, or the
    # original drops the create without a word (Packets.cpp, DbQueryType_AccountCreate): the create waits it out
    # (eoproto.CREATE_COOLDOWN_S), and is sent again only after a long silence (eoproto Session.request). A copy that
    # comes after the account is made would drop the connection: its query finds the account (RecordCount > 0).
    time.sleep(eo.CREATE_COOLDOWN_S)
    return {"check": {"tail": "OK"},
            "create": reply_code(s.request(eo.OP_ACCOUNT, eo.AC_NEW, form, reply=(eo.OP_ACCOUNT, eo.AC_RESULT)))}


def settle() -> None:
    # The database queue drops a query of the same type from the same player until 25 ms after the last one ended
    # (mySQLbuffer::EnqueueTask, MySQLthread's Sleep(25)). The tools that replay packets as they were captured
    # (fuzz_packets, oracle_replay) space them so; the flows send requests instead (eoproto Session.request).
    time.sleep(0.3)


def login(s: eo.Session, name: bytes, password: bytes, until_gone: bool = False) -> dict:
    """`until_gone`: asked again while the server says LoggedIn, as it does until it has removed the account's last
    connection."""
    again = (eo.enc_number(LOGIN_LOGGED_IN, 2),) if until_gone else ()
    data = s.request(eo.OP_LOGIN, eo.AC_REQUEST, eo.fields(name, password), again_on=again)
    return {"code": eo.dec_number(data[:2])}


def change(s: eo.Session, name: bytes, old: bytes, new: bytes) -> dict:
    return reply_code(s.request(eo.OP_ACCOUNT, eo.AC_UPDATE, eo.fields(name, old, new)))


def stored(db: Path, name: str) -> dict:
    con = sqlite3.connect(str(db))
    # The server's collation (case-insensitive latin1, trailing spaces ignored), for the schema's CHAR columns.
    con.create_collation("MYSQL_CI", lambda x, y: (x.rstrip(" ").lower() > y.rstrip(" ").lower()) -
                         (x.rstrip(" ").lower() < y.rstrip(" ").lower()))
    con.text_factory = bytes  # stored bytes as they are (ENCODE output is binary)
    try:
        cols = [r[1].decode() for r in con.execute("PRAGMA table_info(endl_accounts)")]
        row = con.execute("SELECT * FROM endl_accounts WHERE account = ?", (name,)).fetchone()
    finally:
        con.close()
    if row is None:
        return {"exists": False}
    values = dict(zip(cols, row))
    pw = values.get("password") or b""
    out = {"exists": True, "password_hex": pw.hex() if isinstance(pw, bytes) else str(pw)}
    h = (values.get("password_hash") or b"").decode("latin-1")
    if h:  # an empty or missing column is the legacy layout: nothing is added, so the golden still compares
        out["password_hash"] = h.split("$")[1] if h.startswith("$") else "?"  # the scheme only, never the hash
    return out


def new_database(a, mode: str, with_column: bool) -> tuple[str, Path]:
    db_name = f"account_flow_{mode}.sqlite"
    db = a.root / "data" / db_name
    db.unlink(missing_ok=True)
    tool = subprocess.run([str(a.dbtool), "init", str(db)], capture_output=True, text=True)
    if tool.returncode != 0:
        raise SystemExit(f"dbtool init: {tool.stderr}")
    if with_column:
        tool = subprocess.run([str(a.dbtool), "upgrade-schema", str(db)], capture_output=True, text=True)
        if tool.returncode != 0:
            raise SystemExit(f"dbtool upgrade-schema: {tool.stderr}")
    return db_name, db


def start(a, db_name: str, scheme: str) -> tuple[Server, int, int]:
    tcp = free_port(set())
    ws = free_port({tcp})
    env = {
        "VERITY_NETWORK_TCP_BIND": "127.0.0.1", "VERITY_NETWORK_WS_BIND": "127.0.0.1",
        "VERITY_NETWORK_TCP_PORT": str(tcp), "VERITY_NETWORK_WS_PORT": str(ws),
        "VERITY_DATABASE_SQLITE_PATH": f"data/{db_name}",
    }
    if scheme != "legacy":
        env["VERITY_SECURITY_PASSWORD_HASH"] = scheme
    server = Server(a.exe, a.root, env)
    if not server.wait_for("listening:"):
        server.stop()
        raise SystemExit("server did not start:\n" + "\n".join(server.log))
    return server, tcp, ws


def run_upgrade(a) -> dict:
    db_name, db = new_database(a, "upgrade", True)
    result: dict = {"mode": "upgrade"}
    try:
        server, tcp, _ = start(a, db_name, "legacy")
        try:
            s = eo.Session.tcp("127.0.0.1", tcp)
            s.init()
            result["create_legacy"] = create(s, b"tester1", b"secret12")
            s.close()
        finally:
            result["exit_legacy"] = server.stop()
        result["stored_legacy"] = stored(db, "tester1")
        server, tcp, _ = start(a, db_name, "argon2id")
        try:
            s = eo.Session.tcp("127.0.0.1", tcp)
            s.init()
            result["login_wrong"] = login(s, b"tester1", b"wrong12")
            result["login_ok"] = login(s, b"tester1", b"secret12")
            s.close()
            result["stored_after_login"] = stored(db, "tester1")
            s = eo.Session.tcp("127.0.0.1", tcp)
            s.init()
            # wrong first: a logged-in session; asked again until the first session's player is gone
            result["login_wrong_again"] = login(s, b"tester1", b"other99", until_gone=True)
            result["login_again"] = login(s, b"tester1", b"secret12")  # takes no second login
            s.close()
        finally:
            result["exit_argon2id"] = server.stop()
    finally:
        db.unlink(missing_ok=True)
    return result


UPGRADE_EXPECTED = {
    "mode": "upgrade",
    "create_legacy": {"check": {"tail": "OK"}, "create": {"code": 3, "tail": "GO"}},
    "exit_legacy": 0,
    "stored_legacy": {"exists": True, "password_hex": "39ddc075a7a05eb5"},
    "login_wrong": {"code": 2},
    "login_ok": {"code": 3},
    "stored_after_login": {"exists": True, "password_hex": "", "password_hash": "argon2id"},
    "login_again": {"code": 3},
    "login_wrong_again": {"code": 2},
    "exit_argon2id": 0,
}


def argon2id_expected(golden: dict) -> dict:
    """The legacy recording with the storage argon2id is designed to have: the same replies, a hash, no legacy value."""
    out = json.loads(json.dumps(golden))
    out["mode"] = "argon2id"
    for key in ("stored_after_create", "stored_after_change"):
        out[key] = {"exists": True, "password_hex": "", "password_hash": "argon2id"}
    return out


def run(a, mode: str) -> dict:
    db_name, db = new_database(a, mode, mode != "legacy" or a.setup_legacy_hash)
    server, tcp, ws = start(a, db_name, mode)
    result: dict = {"mode": mode}
    try:
        s = eo.Session.tcp("127.0.0.1", tcp)
        s.init()
        result["create"] = create(s, b"tester1", b"secret12")
        result["create_again"] = create(s, b"tester1", b"other")
        s.close()
        time.sleep(1.0)
        result["stored_after_create"] = stored(db, "tester1")

        s = eo.Session.websocket("127.0.0.1", ws)
        s.init()
        result["login_unknown"] = login(s, b"nobody1", b"secret12")
        result["login_wrong"] = login(s, b"tester1", b"wrong12")
        result["login_ok"] = login(s, b"tester1", b"secret12")
        result["change_wrong_old"] = change(s, b"tester1", b"nope", b"newpass9")
        result["change_ok"] = change(s, b"tester1", b"secret12", b"newpass9")
        s.close()
        time.sleep(1.0)
        result["stored_after_change"] = stored(db, "tester1")

        s = eo.Session.tcp("127.0.0.1", tcp)
        s.init()
        result["login_old_after_change"] = login(s, b"tester1", b"secret12")
        result["login_new_after_change"] = login(s, b"tester1", b"newpass9")
        s.close()
    finally:
        result["exit"] = server.stop()
        db.unlink(missing_ok=True)
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True, type=Path)
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--dbtool", required=True, type=Path)
    ap.add_argument("--mode", default="legacy")
    ap.add_argument("--setup-legacy-hash", action="store_true", help="legacy mode on a database with password_hash")
    ap.add_argument("--golden", type=Path)
    ap.add_argument("--write-golden", type=Path)
    a = ap.parse_args()
    assert FORBIDDEN == 8078
    result = run_upgrade(a) if a.mode == "upgrade" else run(a, a.mode)
    text = json.dumps(result, indent=2, sort_keys=True)
    print(text)
    if a.write_golden:
        a.write_golden.write_text(text + "\n", encoding="utf-8")
    expected = None
    if a.mode == "upgrade":
        expected = UPGRADE_EXPECTED
    elif a.golden:
        expected = json.loads(a.golden.read_text(encoding="utf-8"))
        if a.mode == "argon2id":
            expected = argon2id_expected(expected)
    if expected is not None:
        same = expected == result
        print(f"{a.mode}: {'identical to the expected result' if same else 'DIFFERENT from the expected result'}")
        return 0 if same else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
