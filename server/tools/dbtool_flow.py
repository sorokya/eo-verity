"""verity-dbtool's export and import round trip, with accounts a live server made (A-PWHASH, A-SQLTEXT).

    python -I server/tools/dbtool_flow.py --exe <verity-server> --dbtool <verity-dbtool> --root <server folder>

1. A database made by verity-dbtool init (it has endl_accounts.password_hash) gets two accounts from a live server: one
   created under [security] password_hash = legacy, one under argon2id. It is exported, and the dump imported into a
   new database: verity-dbtool verify finds every row equal, the accounts' rows equal the source's column for column
   (the legacy one with no hash, the argon2id one with its hash), and the new database exports to the same dump.
2. The same dump as mysqldump writes it, without column lists, imports the same way.
3. A 1.0.0 database (no password_hash column) with an account made by a legacy server: its dump has no such column,
   imports into a database without one, as before, and exports to the same dump.
4. The resume tokens (A-RESUME): a player enters the game over the WebSocket and drops, so the server holds a live
   token for the window. The database is exported then: the dump leaves endl_resume_tokens out, imports, verifies and
   exports to the same dump. The same dump with the token rows added, as 1.0.0's export and mysqldump write them,
   imports too: the table is made and holds the rows, verify finds them, and an export leaves them out again.

Each database and dump is made in <root>/data and removed afterwards; listeners on 127.0.0.1 only, on proved-free high
ports (never 8078), at below-normal CPU priority (smoke_listeners.Server). Exit code 0 when every check passes.
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eoproto as eo  # noqa: E402
from account_flow import create, start  # noqa: E402
import resume_flow  # noqa: E402

failures: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        failures.append(what)


def dbtool(a, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(a.dbtool), *args], capture_output=True, text=True)


def columns(db: Path, table: str = "endl_accounts") -> list[str]:
    con = sqlite3.connect(str(db))
    try:
        return [r[1] for r in con.execute(f"PRAGMA table_info({table})")]
    finally:
        con.close()


def accounts(db: Path) -> list[tuple]:
    con = sqlite3.connect(str(db))
    con.text_factory = bytes
    try:
        return con.execute("SELECT * FROM endl_accounts ORDER BY rowid").fetchall()
    finally:
        con.close()


def body(dump: Path) -> bytes:
    """The dump without its first line, which names the database it came from."""
    return dump.read_bytes().split(b"\n", 1)[1]


def make_accounts(a, db: Path, schemes: list[tuple[str, bytes]]) -> None:
    for scheme, name in schemes:
        server, _, ws = start(a, db.name, scheme)
        try:
            s = eo.Session.websocket("127.0.0.1", ws)
            s.init()
            made = create(s, name, b"secret1")
            check(made.get("create", {}).get("code") == eo.ACCOUNT_CREATED,
                  f"{scheme}: the server creates account {name!r} ({made})")
            s.close()
        finally:
            server.stop()


def round_trip(a, label: str, source: Path, dump: Path, target: Path, want_hash: bool, exported: Path) -> None:
    """`exported`: the dump the imported database must export to (an export always names its columns)."""
    tool = dbtool(a, "import", str(dump), str(target))
    check(tool.returncode == 0, f"{label}: the dump imports into a new database (exit {tool.returncode}: "
                                f"{tool.stderr.strip() or tool.stdout.strip()})")
    if tool.returncode != 0:
        return
    tool = dbtool(a, "verify", str(dump), str(target))
    check(tool.returncode == 0 and "verify: OK" in tool.stdout,
          f"{label}: verify finds every row of the dump in the database ({tool.stdout.strip().splitlines()[-1:]})")
    check(("password_hash" in columns(target)) == want_hash and columns(target) == columns(source),
          f"{label}: the imported endl_accounts has the source's columns ({columns(target)})")
    check(accounts(target) == accounts(source),
          f"{label}: the accounts equal the source's row for row ({len(accounts(target))} rows)")
    again = target.with_suffix(".again.sql")
    try:
        dbtool(a, "export", str(target), str(again))
        check(body(again) == body(exported), f"{label}: the imported database exports to the source's dump")
    finally:
        again.unlink(missing_ok=True)


def tokens(db: Path) -> list[tuple]:
    con = sqlite3.connect(str(db))
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'endl_resume_tokens'").fetchall():
            return []
        return con.execute("SELECT * FROM endl_resume_tokens ORDER BY rowid").fetchall()
    finally:
        con.close()


def token_inserts(rows: list[tuple], with_columns: bool) -> bytes:
    """The token rows as 1.0.0's export wrote them, or as mysqldump does (no column list)."""
    names = "(`token_hash`,`ident_account`,`ident_character`,`issued`,`expires`) " if with_columns else ""
    out = b""
    for h, account, character, issued, expires in rows:
        out += (f"INSERT INTO `endl_resume_tokens` {names}VALUES ('{h}',{account},{character},{issued},"
                f"{'NULL' if expires is None else expires});\n").encode()
    return out


def resume_tokens(a, data: Path) -> None:
    src, dump, dst = data / "dbtool_flow_tok.sqlite", data / "dbtool_flow_tok.sql", data / "dbtool_flow_tokin.sqlite"
    extra = [data / f"dbtool_flow_tok{n}" for n in ("old.sql", "old.sqlite", "plain.sql", "plain.sqlite")]
    for path in [src, dump, dst, *extra]:
        path.unlink(missing_ok=True)
    try:
        dbtool(a, "init", str(src))
        server, _, ws = resume_flow.start(a, src.name)
        try:
            player = resume_flow.make_player(ws, "dbtok")
            resume_flow.drop(player)  # the server gives the token its window
            live = tokens(src)
            check(len(live) == 1 and live[0][4] is not None,
                  f"tokens: a player who dropped leaves one live token ({len(live)} row(s))")
            dbtool(a, "export", str(src), str(dump))  # while the token is live
        finally:
            server.stop()
        check(b"endl_resume_tokens" not in dump.read_bytes(), "tokens: the export leaves endl_resume_tokens out")
        round_trip(a, "tokens: the dump of a live token", src, dump, dst, True, dump)
        for (old_dump, old_db), with_columns, label in (((extra[0], extra[1]), True, "1.0.0's export"),
                                                        ((extra[2], extra[3]), False, "mysqldump")):
            old_dump.write_bytes(dump.read_bytes() + token_inserts(live, with_columns))
            tool = dbtool(a, "import", str(old_dump), str(old_db))
            check(tool.returncode == 0, f"tokens: a dump with token rows, as {label} writes it, imports (exit "
                                        f"{tool.returncode}: {tool.stderr.strip() or tool.stdout.strip()})")
            if tool.returncode != 0:
                continue
            tool = dbtool(a, "verify", str(old_dump), str(old_db))
            check(tool.returncode == 0 and tokens(old_db) == live,
                  f"tokens: {label}: the table is made and holds the rows, verify OK "
                  f"({tool.stdout.strip().splitlines()[-1:]})")
            again = old_db.with_suffix(".again.sql")
            dbtool(a, "export", str(old_db), str(again))
            check(body(again) == body(dump), f"tokens: {label}: an export of it leaves the tokens out again")
            again.unlink(missing_ok=True)
    finally:
        for path in [src, dump, dst, *extra]:
            path.unlink(missing_ok=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True, type=Path)
    ap.add_argument("--dbtool", required=True, type=Path)
    ap.add_argument("--root", required=True, type=Path)
    a = ap.parse_args()
    data = a.root / "data"
    made = [data / f"dbtool_flow_{n}" for n in ("src.sqlite", "src.sql", "dst.sqlite", "plain.sql", "plain.sqlite",
                                                  "old.sqlite", "old.sql", "oldin.sqlite")]
    for path in made:
        path.unlink(missing_ok=True)
    src, dump, dst, plain_dump, plain, old, old_dump, old_in = made
    try:
        tool = dbtool(a, "init", str(src))
        if tool.returncode != 0:
            raise SystemExit(f"dbtool init: {tool.stderr}")
        make_accounts(a, src, [("legacy", b"dbleg"), ("argon2id", b"dbhash")])
        hashes = [row[-1] for row in accounts(src)]
        check(columns(src)[-1] == "password_hash" and hashes[0] is None and (hashes[1] or b"").startswith(b"$argon2id"),
              f"the source holds a legacy row with no hash and an argon2id one ({[h and h[:10] for h in hashes]})")
        dbtool(a, "export", str(src), str(dump))
        check(b"`password_hash`" in dump.read_bytes(), "the export names password_hash")
        round_trip(a, "init's database", src, dump, dst, True, dump)

        # mysqldump's own form: INSERT INTO `t` VALUES (...), no column list
        plain_dump.write_bytes(re.sub(rb"(INSERT INTO `[^`]+`) \([^)]*\)", rb"\1", dump.read_bytes()))
        round_trip(a, "without column lists", src, plain_dump, plain, True, dump)

        # a 1.0.0 database: no password_hash column
        dbtool(a, "init", str(old))
        con = sqlite3.connect(str(old))
        con.execute("ALTER TABLE endl_accounts DROP COLUMN password_hash")
        con.commit()
        con.close()
        make_accounts(a, old, [("legacy", b"dbold")])
        dbtool(a, "export", str(old), str(old_dump))
        check(b"password_hash" not in old_dump.read_bytes(), "a 1.0.0 database's dump has no password_hash")
        round_trip(a, "a 1.0.0 dump", old, old_dump, old_in, False, old_dump)
        resume_tokens(a, data)
    finally:
        for path in made:
            path.unlink(missing_ok=True)
    print("dbtool_flow: " + ("OK" if not failures else f"{len(failures)} check(s) failed"), flush=True)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
