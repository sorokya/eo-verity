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
5. The import from EOSERV (EOSERV_IMPORT.md 8, ADAPTATIONS.md A-IMPORTPW), with the synthetic source of
   tests/tools/import_fixtures/db.py: setup makes the target; every exit code of import-eoserv but 1 and 6 (D2's
   resume); --check, --dry-run and a lossy import without --accept-loss leave the target's bytes as they were and make
   no backup; the import writes its backup first and a second run changes nothing, and verify-import (10.3) finds
   the target equal to the source mapped again, from the SQLite file and from a mysqldump of it. Then a server under
   argon2id: the carried password logs in as typed ("Secret#1") and its lower-case form does not; that login stores
   the hash, the next start-up deletes the carried row, the lower-case form logs in, and verify-import names the
   account the login changed. set-password refuses a password given as an argument and takes one from stdin;
   ban-account's ban makes the login refuse the account, unban-account lifts it.
6. The same import into MariaDB, when VERITY_TEST_MYSQL=host:port names a throwaway server (VERITY_TEST_MYSQL_USER and
   VERITY_TEST_MYSQL_PASSWORD: its admin): setup --mysql makes the database, the tables and a user with SELECT,
   INSERT, UPDATE and DELETE only (--check before and after, a second run that changes nothing, --write-config), the
   import loads as that user with its backup first, verify-import finds its rows there, and verity-server starts as that user and logs the carried
   password in. With VERITY_TEST_MYSQL_CONTAINER (the server's container), the target is set as an interrupted load
   leaves it: exit 6 until --resume finishes it. The database and the user are dropped afterwards.
7. mysqldump sources, with VERITY_TEST_MYSQL_CONTAINER: EOSERV's install.sql (latin1 tables) with db.py's rows and
   REOSERV's MySQL migrations (utf8mb4) with rows of every kind are loaded into the server and dumped with
   mariadb-dump (DUMP_OPTIONS, utf8mb4 and for EOSERV also latin1). Each dump's --check report has the same counts,
   passwords and issues as the same rows read from SQLite; the REOSERV dump imports with --accept-loss (result
   accepted, each loss marked accepted), its text in Windows-1252 and its password carried, and verify-import finds it
   from the dump and from the SQLite file; without its SET NAMES
   header it is exit 2. setup ends with exit 0.
8. A CSV folder (csv:DIR), as an etheos database on SQL Server is exported: db.py's etheos rows written as TABLE.csv
   files have the same --check report as the SQLite file, and imported they are what verify-import finds from the
   SQLite file. With PowerShell 7 (pwsh), the same rows go through Export-Csv -Encoding utf8BOM -UseQuotes AsNeeded,
   the export the guide gives, and read the same way.

Each database and dump is made in <root>/data and removed afterwards; listeners on 127.0.0.1 only, on proved-free high
ports (never 8078), at below-normal CPU priority (smoke_listeners.Server). Exit code 0 when every check passes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eoproto as eo  # noqa: E402
from account_flow import create, start  # noqa: E402
import resume_flow  # noqa: E402
from account_flow import LOGIN_LOGGED_IN, login  # noqa: E402
from smoke_listeners import Server, free_port  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests" / "tools" / "import_fixtures"))
import db as import_source  # noqa: E402

LOGIN_BANNED = 4  # LoginReply_Banned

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


def import_eoserv(a, data: Path) -> None:
    source = data / "dbtool_flow_eoserv.sdb"
    salt = data / "dbtool_flow_salt.txt"
    target = data / "dbtool_flow_imported.sqlite"
    backup = data / "dbtool_flow_import_backup.sqlite"
    report = data / "dbtool_flow_import_report.json"
    empty = data / "dbtool_flow_not_eoserv.sdb"
    made = [source, salt, target, backup, report, empty, data / "dbtool_flow_missing.sqlite"]
    for path in made:
        path.unlink(missing_ok=True)
    try:
        import_source.build(source)
        salt.write_text(import_source.SALT + "\n", encoding="utf-8", newline="\n")
        common = ["--from", f"sqlite:{source}", "--salt-file", str(salt), "--backup", str(backup)]

        def run(*args: str) -> subprocess.CompletedProcess:
            return dbtool(a, "import-eoserv", *common, *args)

        tool = dbtool(a, "setup", "--sqlite", str(target))
        check(tool.returncode == 0 and "password_hash" in columns(target),
              f"import: setup makes the target (exit {tool.returncode})")
        before = target.read_bytes()
        for args, want, label in [
            (["--to", str(target), "--check"], 3, "--check finds the fixture's losses"),
            (["--to", str(target), "--dry-run"], 3, "--dry-run finds them too"),
            (["--to", str(target)], 3, "an import with losses and no --accept-loss"),
            (["--to", str(target), "--dry-run", "--accept-loss"], 0, "a dry run that accepts them"),
        ]:
            tool = run(*args)
            check(tool.returncode == want, f"import: {label}: exit {tool.returncode} (want {want})")
        check(target.read_bytes() == before and not backup.exists(),
              "import: none of them changed the target's bytes or made a backup")
        tool = run("--to", str(target), "--check", "--dry-run")
        check(tool.returncode == 2, f"import: --check with --dry-run is a usage error: exit {tool.returncode}")
        tool = run("--to", str(data / "dbtool_flow_missing.sqlite"))
        check(tool.returncode == 4 and "verity-dbtool setup" in tool.stdout,
              f"import: a missing target is exit 4 and names setup (exit {tool.returncode})")
        sqlite3.connect(str(empty)).close()
        tool = dbtool(a, "import-eoserv", "--from", f"sqlite:{empty}", "--salt-file", str(salt), "--to", str(target))
        check(tool.returncode == 5, f"import: a database that is not EOSERV's is exit 5 (exit {tool.returncode})")

        tool = run("--to", str(target), "--accept-loss", "--report", "json", "--report-file", str(report))
        result = json.loads(tool.stdout) if tool.returncode == 0 else {}
        check(tool.returncode == 0 and result.get("result") == "accepted" and report.exists(),
              f"import: the import with --accept-loss writes and reports (exit {tool.returncode}: "
              f"{(tool.stderr.strip().splitlines() or [''])[-1]})")
        con = sqlite3.connect(str(backup))
        try:
            backed = con.execute("SELECT COUNT(*) FROM endl_accounts").fetchone()[0]
        finally:
            con.close()
        check(backed == 0, f"import: the backup is the target as it was before the write ({backed} accounts)")
        text = report.read_text(encoding="utf-8") if report.exists() else ""
        check(import_source.SALT not in text and "@example.invalid" not in text and "$argon2id$" not in text,
              "import: the report names no salt, e-mail address or hash")
        after = target.read_bytes()
        backup.unlink()
        tool = run("--to", str(target), "--accept-loss")
        check(tool.returncode == 0 and "nothing to do" in tool.stdout and target.read_bytes() == after
              and not backup.exists(), f"import: a second run changes nothing (exit {tool.returncode})")
        # 10.3: the source mapped again equals the target, from the SQLite file and from a mysqldump of it
        dump = data / "dbtool_flow_eoserv_dump.sql"
        made += [dump, dump.with_suffix(".dump-source.sdb")]
        import_source.dump(dump)

        def verify_import(given: str, *more: str) -> subprocess.CompletedProcess:
            return dbtool(a, "verify-import", "--from", given, "--salt-file", str(salt), "--to", str(target), *more)

        for given in (f"sqlite:{source}", f"dump:{dump}"):
            tool = verify_import(given)
            differs = [line for line in tool.stdout.splitlines() if line.startswith("differs")]
            check(tool.returncode == 0 and "verified: the target holds the source's rows" in tool.stdout
                  and tool.stdout.rstrip().endswith("exit 0") and target.read_bytes() == after,
                  f"verify-import: the {given.split(':')[0]} source equals the target, row and field, and nothing is "
                  f"written (exit {tool.returncode}: {differs[:3]})")

        def carried() -> int:
            con = sqlite3.connect(str(target))
            try:
                return con.execute("SELECT COUNT(*) FROM endl_import_passwords").fetchone()[0]
            finally:
                con.close()

        passwords = carried()
        server, tcp, _ = start(a, target.name, "argon2id")
        try:
            s = eo.Session.tcp("127.0.0.1", tcp)
            s.init()
            lower = login(s, b"alice", b"secret1")
            typed = login(s, b"alice", b"Secret#1")
            s.close()
        finally:
            server.stop()
        check(lower["code"] == eo.LOGIN_WRONG_PASSWORD and typed["code"] == eo.LOGIN_OK,
              f"import: the carried password logs in as typed, not in the original's form ({lower}, {typed})")
        hashed = accounts(target)[0][-1] or b""
        check(hashed.startswith(b"$argon2id$"), "import: that login stored the account's hash")
        server, tcp, _ = start(a, target.name, "argon2id")
        try:
            s = eo.Session.tcp("127.0.0.1", tcp)
            s.init()
            again = login(s, b"alice", b"secret1", until_gone=True)
            s.close()
        finally:
            server.stop()
        check(carried() == passwords - 1, f"import: the next start-up deleted the carried row ({carried()} left of "
                                          f"{passwords})")
        check(again["code"] in (eo.LOGIN_OK, LOGIN_LOGGED_IN),
              f"import: from then on the original's form logs in ({again})")
        tool = verify_import(f"sqlite:{source}")
        check(tool.returncode == 1 and " password_hash: the source gives NULL" in tool.stdout
              and "a login, for one, sets password_hash" in tool.stdout,
              f"verify-import: after a login it names the changed account (exit {tool.returncode})")

        tool = subprocess.run([str(a.dbtool), "set-password", str(target), "bob", "newpass1"], input="newpass1\n",
                              capture_output=True, text=True)
        check(tool.returncode == 2 and "never an argument" in tool.stderr,
              f"set-password: a password given as an argument is refused (exit {tool.returncode})")
        tool = subprocess.run([str(a.dbtool), "set-password", str(target), "bob"], input="NewPass1\n",
                              capture_output=True, text=True)
        check(tool.returncode == 0 and carried() == passwords - 2,
              f"set-password: the password from stdin is set and the carried one dropped (exit {tool.returncode})")

        tool = dbtool(a, "ban-account", str(target), "bob")
        check(tool.returncode == 0, f"ban-account: bob is banned (exit {tool.returncode}: {tool.stderr.strip()})")
        server, tcp, _ = start(a, target.name, "argon2id")
        try:
            s = eo.Session.tcp("127.0.0.1", tcp)
            s.init()
            refused = login(s, b"bob", b"NewPass1")
            s.close()
        finally:
            server.stop()
        check(refused["code"] == LOGIN_BANNED, f"ban-account: the login refuses the banned account ({refused})")
        tool = dbtool(a, "unban-account", str(target), "bob")
        check(tool.returncode == 0, f"unban-account: the ban is lifted (exit {tool.returncode})")
        tool = dbtool(a, "ban-account", str(target), "nobody")
        check(tool.returncode == 1 and "no account nobody" in tool.stderr,
              f"ban-account: an unknown account is named (exit {tool.returncode})")

        # 14.2 --merge: a second server's account after the target's, its password carried; a name the target has
        # already is refused with nothing written
        second = data / "dbtool_flow_eoserv_second.sdb"
        made.append(second)
        import_source.build(second)
        con = sqlite3.connect(str(second))
        try:
            for sql in ["DELETE FROM accounts WHERE username <> 'alice'",
                        "DELETE FROM characters WHERE account <> 'alice'", "DELETE FROM guilds", "DELETE FROM bans",
                        "UPDATE characters SET name = 'z' || name, account = 'zed', guild = NULL, guild_rank = NULL, "
                        "guild_rank_string = NULL, partner = NULL, fiance = NULL"]:
                con.execute(sql)
            con.execute("UPDATE accounts SET username = 'zed', password = ?",
                        (import_source.eoserv_value("zed", "Secret#1"),))
            con.commit()
        finally:
            con.close()
        before = target.read_bytes()
        tool = dbtool(a, "import-eoserv", "--from", f"sqlite:{second}", "--salt-file", str(salt), "--to", str(target),
                      "--merge", "--replace", "--accept-loss")
        check(tool.returncode == 2 and target.read_bytes() == before,
              f"merge: --merge with --replace is a usage error (exit {tool.returncode})")
        tool = dbtool(a, "import-eoserv", "--from", f"sqlite:{second}", "--salt-file", str(salt), "--to", str(target),
                      "--merge", "--accept-loss", "--backup", str(backup))
        con = sqlite3.connect(str(target))
        try:
            # (the target's text columns compare under the server's MYSQL_CI collation, so the rows are sorted here)
            idents = dict((name, ident) for ident, name in con.execute("SELECT ident, account FROM endl_accounts"))
            owners = {owner for name, owner in con.execute("SELECT name, ident_account FROM endl_characters")
                      if name in ("zhero", "zsidekick")}
        finally:
            con.close()
        zed = idents.pop("zed", None)
        highest = max(idents.values(), default=0)
        check(tool.returncode == 0 and "merged after the target's rows" in tool.stdout and zed is not None
              and zed > highest and owners == {zed},
              f"merge: the second server's account comes after the target's, with its characters (exit "
              f"{tool.returncode}: {zed}, {highest}, {owners})")
        backup.unlink(missing_ok=True)
        tool = verify_import(f"sqlite:{second}", "--merge")
        check(tool.returncode == 0 and "verified: the target holds the source's rows" in tool.stdout
              and "not compared  " in tool.stdout,
              f"verify-import --merge: the merged rows are the second server's, under the recorded idents (exit "
              f"{tool.returncode}: {tool.stdout.strip().splitlines()[-3:]})")
        tool = verify_import(f"sqlite:{second}")
        check(tool.returncode == 1, f"verify-import: without --merge a merged target differs (exit {tool.returncode})")
        server, tcp, _ = start(a, target.name, "argon2id")
        try:
            s = eo.Session.tcp("127.0.0.1", tcp)
            s.init()
            merged = login(s, b"zed", b"Secret#1")
            s.close()
        finally:
            server.stop()
        check(merged["code"] == eo.LOGIN_OK, f"merge: the merged account logs in with its own password ({merged})")
        before = target.read_bytes()
        tool = run("--to", str(target), "--merge", "--accept-loss")
        check(tool.returncode == 4 and "duplicate_name" in tool.stdout and target.read_bytes() == before
              and not backup.exists(),
              f"merge: the first server again clashes on its names and nothing is written (exit {tool.returncode})")
    finally:
        for path in made:
            path.unlink(missing_ok=True)


def mysql_flow(a, data: Path) -> None:
    """Step 6: the same import into MariaDB, as an operator runs it (EOSERV_IMPORT.md 8.4, 9.1)."""
    server_at = os.environ.get("VERITY_TEST_MYSQL")
    if not server_at:
        print("SKIPPED: dbtool_flow's MariaDB half: needs VERITY_TEST_MYSQL=host:port", flush=True)
        return
    host, _, port = server_at.rpartition(":")
    unique = secrets.token_hex(4)
    database, user, password = f"verity_flow_{unique}", f"verity_f{unique}", secrets.token_hex(12)
    admin_env = {"VERITY_SETUP_ADMIN_PASSWORD": os.environ.get("VERITY_TEST_MYSQL_PASSWORD", "")}
    admin_user = os.environ.get("VERITY_TEST_MYSQL_USER", "root")
    source = data / "dbtool_flow_my_eoserv.sdb"
    salt = data / "dbtool_flow_my_salt.txt"
    ini = data / "dbtool_flow_my.ini"
    secret = data / "dbtool_flow_my_password"
    backups = data / "dbtool_flow_my_backups"
    made = [source, salt, ini, secret]
    for path in made:
        path.unlink(missing_ok=True)
    shutil.rmtree(backups, ignore_errors=True)

    def tool(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        full = {k: v for k, v in os.environ.items() if not k.startswith("VERITY_")}
        full.update(env or {})
        return subprocess.run([str(a.dbtool), *args], capture_output=True, text=True, env=full)

    setup = ["setup", "--mysql", "--host", host, "--port", port, "--database", database, "--user", user,
             "--admin-user", admin_user]
    user_env = {"VERITY_DB_PASSWORD_FILE": str(secret)}
    try:
        import_source.build(source)
        salt.write_text(import_source.SALT + "\n", encoding="utf-8", newline="\n")
        ran = tool(*setup, "--check", env=admin_env)
        check(ran.returncode == 4, f"mysql: setup --check on a new server is exit 4, not ready (exit {ran.returncode})")
        ran = tool(*setup, env=admin_env)
        check(ran.returncode == 2 and "--new-password-file" in ran.stderr,
              f"mysql: a new user with no password given is a usage error (exit {ran.returncode})")
        ran = tool(*setup, "--new-password-file", str(secret), "--write-config", str(ini), env=admin_env)
        check(ran.returncode == 0 and secret.exists() and "created" in ran.stdout,
              f"mysql: setup makes the database, the tables and the user (exit {ran.returncode}: "
              f"{ran.stderr.strip() or ran.stdout.strip()})")
        text = ini.read_text(encoding="utf-8") if ini.exists() else ""
        check("backend = mysql" in text and f"mysql_user = {user}" in text and "password_hash = argon2id" in text
              and secret.read_text(encoding="utf-8").strip() not in text,
              "mysql: --write-config writes the [database] and [security] keys, never the password")
        kept = secret.read_bytes() if secret.exists() else b""
        ran = tool(*setup, "--new-password-file", str(secret), env=admin_env)
        check(ran.returncode == 0 and secret.read_bytes() == kept,
              f"mysql: for a user that is there, --new-password-file is left as it is (exit {ran.returncode})")
        ran = tool(*setup, env=admin_env)
        check(ran.returncode == 0 and "there" in ran.stdout, f"mysql: a second setup changes nothing "
                                                             f"(exit {ran.returncode}: {ran.stdout.strip()})")
        ran = tool(*setup, "--check", env=admin_env)
        check(ran.returncode == 0 and "ready" in ran.stdout, f"mysql: setup --check finds it ready "
                                                             f"(exit {ran.returncode})")

        common = ["import-eoserv", "--from", f"sqlite:{source}", "--salt-file", str(salt), "--config", str(ini)]
        ran = tool(*common, "--dry-run", env=user_env)
        check(ran.returncode == 3, f"mysql: the dry run finds the fixture's losses (exit {ran.returncode})")
        ran = tool(*common, "--resume", "--accept-loss", "--backup", str(backups / "none.sql"), env=user_env)
        check(ran.returncode == 0 and "imported" in ran.stdout,
              f"mysql: --resume with no interrupted load imports as usual (exit {ran.returncode}: "
              f"{ran.stderr.strip() or ran.stdout.strip()})")
        backup = backups / "none.sql"
        check(backup.exists() and b"INSERT INTO `endl_accounts`" not in backup.read_bytes(),
              "mysql: the backup is written first, from the empty target")
        check(not list(backups.glob("*.staging.sqlite")), "mysql: the staging file is gone once the load is done")
        ran = tool(*common, "--accept-loss", "--backup", str(backups / "again.sql"), env=user_env)
        check(ran.returncode == 0 and "nothing to do" in ran.stdout and not (backups / "again.sql").exists(),
              f"mysql: a second run changes nothing (exit {ran.returncode})")
        ran = tool(*common, "--accept-loss", "--to", str(data / "x.sqlite"), env=user_env)
        check(ran.returncode == 2, f"mysql: --to with --config is a usage error (exit {ran.returncode})")
        ran = tool("verify-import", *common[1:], env=user_env)
        check(ran.returncode == 0 and "verified: the target holds the source's rows" in ran.stdout,
              f"mysql: verify-import finds the source's rows in MariaDB, field by field (exit {ran.returncode}: "
              f"{[line for line in ran.stdout.splitlines() if line.startswith('differs')][:3]})")

        # the server, as the user setup made (no CREATE right): the carried password logs in as typed
        tcp = free_port(set())
        ws = free_port({tcp})
        server = Server(a.exe, a.root, {
            "VERITY_NETWORK_TCP_BIND": "127.0.0.1", "VERITY_NETWORK_WS_BIND": "127.0.0.1",
            "VERITY_NETWORK_TCP_PORT": str(tcp), "VERITY_NETWORK_WS_PORT": str(ws),
            "VERITY_DATABASE_BACKEND": "mysql", "VERITY_DATABASE_MYSQL_HOST": host,
            "VERITY_DATABASE_MYSQL_PORT": port, "VERITY_DATABASE_MYSQL_DATABASE": database,
            "VERITY_DATABASE_MYSQL_USER": user, "VERITY_DB_PASSWORD_FILE": str(secret),
            "VERITY_SECURITY_PASSWORD_HASH": "argon2id"})
        try:
            up = server.wait_for("listening:")
            check(up, "mysql: verity-server starts on the database as setup's user" +
                  ("" if up else ":\n" + "\n".join(server.log[-10:])))
            if up:
                s = eo.Session.tcp("127.0.0.1", tcp)
                s.init()
                typed = login(s, b"alice", b"Secret#1")
                s.close()
                check(typed["code"] == eo.LOGIN_OK, f"mysql: the carried password logs in as typed ({typed})")
        finally:
            server.stop()

        container = os.environ.get("VERITY_TEST_MYSQL_CONTAINER")
        if not container:
            print("SKIPPED: dbtool_flow's interrupted MariaDB load: needs VERITY_TEST_MYSQL_CONTAINER (the "
                  "container's name, for its mariadb client)", flush=True)
            return
        # what a crash during the characters leaves: the run not done, the later rows not there
        sql = (f"UPDATE endl_import_runs SET phase = 'characters', last_ident = 1, finished = NULL; "
               f"DELETE FROM endl_characters WHERE ident > 1; DELETE FROM endl_banlist; "
               f"DELETE FROM endl_import_passwords;")
        ran = subprocess.run(["docker", "exec", "-e", f"MYSQL_PWD={admin_env['VERITY_SETUP_ADMIN_PASSWORD']}",
                              container, "mariadb", "-u", admin_user, database, "-e", sql],
                             capture_output=True, text=True, timeout=60)
        check(ran.returncode == 0, f"mysql: the target is set as an interrupted load leaves it ({ran.stderr.strip()})")
        ran = tool(*common, "--accept-loss", "--backup", str(backups / "waiting.sql"), env=user_env)
        check(ran.returncode == 6 and "--resume" in ran.stdout,
              f"mysql: an interrupted load is exit 6 and names --resume (exit {ran.returncode})")
        ran = tool(*common, "--accept-loss", "--resume", "--backup", str(backups / "resumed.sql"), env=user_env)
        check(ran.returncode == 0 and "interrupted load is finished" in ran.stdout,
              f"mysql: --resume finishes it (exit {ran.returncode}: {ran.stderr.strip() or ran.stdout.strip()})")
        ran = tool(*common, "--accept-loss", "--backup", str(backups / "after.sql"), env=user_env)
        check(ran.returncode == 0 and "nothing to do" in ran.stdout,
              f"mysql: after it, the target holds the import (exit {ran.returncode})")
    finally:
        for path in made:
            path.unlink(missing_ok=True)
        shutil.rmtree(backups, ignore_errors=True)
        container = os.environ.get("VERITY_TEST_MYSQL_CONTAINER")
        if container:
            subprocess.run(["docker", "exec", "-e", f"MYSQL_PWD={admin_env['VERITY_SETUP_ADMIN_PASSWORD']}",
                            container, "mariadb", "-u", admin_user, "-e",
                            f"DROP DATABASE IF EXISTS `{database}`; DROP USER IF EXISTS '{user}'@'%';"],
                           capture_output=True, text=True, timeout=60)
        else:
            print(f"note: drop the database {database} and the user {user} by hand (no container named)", flush=True)


# REOSERV rows for step 7, the same SQL into SQLite and MariaDB: UTF-8 text with and without a Windows-1252 form, a
# carried password (RustCrypto argon2 0.6.0, "alice" + "Secret#1"), a guild, lists, a permanent ban, quest progress
# with no world map, and a table the original has no place for.
REOSERV_ROWS = """
INSERT INTO `accounts` (`id`, `name`, `password_hash`, `email`, `real_name`, `location`, `computer`, `hdid`,
  `created_at`) VALUES
 (1, 'alice', '$argon2id$v=19$m=19456,t=2,p=1$cmVvc2VydmZpeHR1cmUwMQ$/I8S3CBmv2t/b2I14kkCPjGJhsjnJh2yHj0G0hBeLeo',
  'alice@example.invalid', 'Zoë Smith', 'Naïve € 日', 'PC-1', 111, '2025-03-04 05:06:07'),
 (2, 'bob', 'not-a-hash', 'bob@example.invalid', 'Bob', 'Here', 'PC-2', 222, '2025-03-05 05:06:07');
INSERT INTO `guilds` (`id`, `tag`, `name`, `description`, `bank`, `created_at`) VALUES
 (1, 'ABC', 'Gíld', 'about é', 500, '2025-01-02 00:00:00');
INSERT INTO `guild_ranks` (`guild_id`, `index`, `rank`) VALUES (1, 0, 'Leader'), (1, 1, 'Recruiter'), (1, 8, 'New');
INSERT INTO `characters` (`id`, `account_id`, `name`, `title`, `home`, `level`, `experience`, `karma`, `guild_id`,
  `guild_rank`, `guild_rank_string`, `boots`, `weapon`) VALUES
 (1, 1, 'hero', 'Señor', 'aeven', 10, 5000, 1500, 1, 1, 'Leader', 11, 19),
 (2, 2, 'sidekick', NULL, NULL, 1, 0, 1000, NULL, NULL, NULL, 0, 0);
INSERT INTO `character_inventory` (`character_id`, `item_id`, `quantity`) VALUES (1, 1, 500), (1, 20, 2);
INSERT INTO `character_bank` (`character_id`, `item_id`, `quantity`) VALUES (1, 30, 4);
INSERT INTO `character_spells` (`character_id`, `spell_id`, `level`) VALUES (1, 1, 0), (1, 2, 3);
INSERT INTO `character_quest_progress` (`character_id`, `quest_id`, `state`, `npc_kills`, `player_kills`, `done_at`,
  `completions`) VALUES (1, 7, 0, '{}', 0, NULL, 0);
INSERT INTO `bans` (`account_id`, `ip`, `duration`, `created_at`) VALUES (2, '10.0.0.2', NULL, '2026-01-01 00:00:00');
INSERT INTO `board_posts` (`board_id`, `character_id`, `subject`, `body`) VALUES (1, 1, 'hello', 'world');
"""

# The guide's mysqldump options (EOSERV_IMPORT.md 8.2), run here as MariaDB's mariadb-dump; --default-character-set
# is the one choice.
DUMP_OPTIONS = ["--single-transaction", "--hex-blob", "--no-tablespaces"]


def report_of(ran: subprocess.CompletedProcess) -> dict:
    try:
        return json.loads(ran.stdout)
    except ValueError:
        return {}


def comparable(report: dict) -> tuple:
    """What two reads of the same rows must agree on: the counts, the passwords and every issue."""
    issues = sorted((i["code"], i["table"], i["key"], i["field"], i["detail"]) for i in report.get("issues", []))
    return (report.get("source", {}).get("kind"), report.get("counts"), report.get("passwords"), issues)


def difference(read: dict, direct: dict) -> str:
    """What a dump's report has that its SQLite source's lacks (+) and the other way round (-), or "same"."""
    if not read or not direct:
        return "no report"
    out = []
    for name, a, b in zip(("kind", "counts", "passwords"), comparable(read)[:3], comparable(direct)[:3]):
        if a != b:
            out.append(f"{name} {a} vs {b}")
    ia, ib = comparable(read)[3], comparable(direct)[3]
    out += [f"+{i}" for i in ia if i not in ib] + [f"-{i}" for i in ib if i not in ia]
    return "; ".join(out) or "same"


def ebf(boards: dict[int, list[tuple[bytes, bytes, bytes]]]) -> bytes:
    """The original's pub/dbb001.ebf (Msgboardcontrol.cpp SaveBoards, BuildBoardData), for boards 1 to 8."""
    def number(value: int, width: int) -> bytes:
        digits = bytearray()
        while True:
            digits.append(value % 253 + 1)
            value //= 253
            if value == 0:
                break
        return bytes(digits) + b"\xfe" * (width - len(digits))

    lengths, contents = b"", b""
    for board in range(1, 9):
        posts = boards.get(board, [])
        data = number(len(posts), 2) + b"\xff"
        data += b"".join(number(len(part), 2) + b"\xff" for post in posts for part in post)
        data += b"".join(b"".join(post) for post in posts)
        lengths += number(len(data), 4)
        contents += data
    return lengths + contents


def dump_flow(a, data: Path) -> None:
    """Step 7: a real mysqldump of EOSERV's and REOSERV's MariaDB schemas reads as the same rows read from SQLite."""
    container = os.environ.get("VERITY_TEST_MYSQL_CONTAINER")
    if not os.environ.get("VERITY_TEST_MYSQL") or not container:
        print("SKIPPED: dbtool_flow's mysqldump sources: needs VERITY_TEST_MYSQL and VERITY_TEST_MYSQL_CONTAINER",
              flush=True)
        return
    admin = os.environ.get("VERITY_TEST_MYSQL_USER", "root")
    pwd = os.environ.get("VERITY_TEST_MYSQL_PASSWORD", "")
    fixtures = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "import" / "db"
    unique = secrets.token_hex(4)
    eoserv_db, reoserv_db = f"verity_dump_e{unique}", f"verity_dump_r{unique}"
    files = {name: data / f"dbtool_flow_dump_{name}" for name in
             ("eoserv.sdb", "eoserv.sql", "eoserv-latin1.sql", "reoserv.sdb", "reoserv.sql", "headerless.sql", "salt.txt",
              "target.sqlite", "backup.sqlite")}
    for path in files.values():
        path.unlink(missing_ok=True)

    def mariadb(sql: str, database: str = "") -> subprocess.CompletedProcess:
        command = ["docker", "exec", "-i", "-e", f"MYSQL_PWD={pwd}", container, "mariadb", "-u", admin]
        return subprocess.run(command + ([database] if database else []), input=sql.encode("utf-8"),
                              capture_output=True, timeout=120)

    def mysqldump(database: str, charset: str, out: Path) -> bool:
        ran = subprocess.run(["docker", "exec", "-e", f"MYSQL_PWD={pwd}", container, "mariadb-dump", "-u", admin,
                              f"--default-character-set={charset}", *DUMP_OPTIONS, database],
                             capture_output=True, timeout=120)
        out.write_bytes(ran.stdout)
        return ran.returncode == 0 and b"INSERT INTO" in ran.stdout

    def check_run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run([str(a.dbtool), "import-eoserv", *args, "--check", "--report", "json"],
                              capture_output=True, text=True, timeout=300)

    try:
        ran = subprocess.run([str(a.dbtool), "setup", "--sqlite", str(files["target.sqlite"])], capture_output=True,
                             text=True, timeout=120)
        check(ran.returncode == 0 and ran.stdout.rstrip().endswith("exit 0"),
              f"dump: setup makes the target, and says exit 0 last ({ran.stdout.strip()[-40:]})")
        # EOSERV 0.7.0 in latin1 tables, as EOSERV's install.sql makes them, with db.py's rows
        import_source.build(files["eoserv.sdb"])
        files["salt.txt"].write_text(import_source.SALT + "\n", encoding="utf-8", newline="\n")
        con = sqlite3.connect(str(files["eoserv.sdb"]))
        # Only rows a MySQL EOSERV can hold, in both sources: MySQL makes every PRIMARY KEY column NOT NULL, so a
        # ban's missing ip, hdid or username is 0 or '' (which the import reads as "none", the same as NULL), and
        # `expires` is a signed 32-bit INTEGER.
        con.executescript("UPDATE bans SET ip = 0 WHERE ip IS NULL; UPDATE bans SET hdid = 0 WHERE hdid IS NULL;"
                          "UPDATE bans SET username = '' WHERE username IS NULL;"
                          "UPDATE bans SET expires = 2147483647 WHERE expires > 2147483647;")
        con.commit()
        inserts = ["SET NAMES utf8mb4;"]
        for (table,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY rowid").fetchall():
            cursor = con.execute(f"SELECT * FROM `{table}`")
            names = ", ".join(f"`{d[0]}`" for d in cursor.description)
            for row in cursor.fetchall():
                inserts.append(f"INSERT INTO `{table}` ({names}) VALUES "
                               f"({', '.join(import_source._literal(v) for v in row)});")
        con.close()
        made = mariadb(f"CREATE DATABASE `{eoserv_db}` CHARACTER SET latin1;")
        made = made.returncode == 0 and mariadb((fixtures / "eoserv-install.sql").read_text(encoding="utf-8"),
                                                eoserv_db).returncode == 0
        loaded = mariadb("\n".join(inserts), eoserv_db)
        check(made and loaded.returncode == 0, f"dump: EOSERV's install.sql and db.py's rows load into MariaDB "
                                               f"({loaded.stderr.decode(errors='replace').strip()})")
        salt = ["--salt-file", str(files["salt.txt"]), "--to", str(files["target.sqlite"])]
        direct = report_of(check_run("--from", f"sqlite:{files['eoserv.sdb']}", *salt))
        for charset, out in (("utf8mb4", files["eoserv.sql"]), ("latin1", files["eoserv-latin1.sql"])):
            check(mysqldump(eoserv_db, charset, out), f"dump: mariadb-dump --default-character-set={charset} "
                                                      f"{' '.join(DUMP_OPTIONS)} dumps the EOSERV database")
            read = report_of(check_run("--from", f"dump:{out}", *salt))
            check(bool(direct) and comparable(read) == comparable(direct),
                  f"dump: the EOSERV {charset} dump reads as the same rows as its SQLite source "
                  f"({difference(read, direct)})")

        # REOSERV: its MySQL migrations in utf8mb4 tables, against its SQLite migrations, with the same rows
        con = sqlite3.connect(str(files["reoserv.sdb"]))
        con.executescript((fixtures / "reoserv-0001-bootstrap.sqlite.sql").read_text(encoding="utf-8") +
                          (fixtures / "reoserv-0003-unique-character-name.sql").read_text(encoding="utf-8") +
                          REOSERV_ROWS)
        con.commit()
        con.close()
        made = mariadb(f"CREATE DATABASE `{reoserv_db}` CHARACTER SET utf8mb4;")
        loaded = mariadb("SET NAMES utf8mb4;\n" +
                         (fixtures / "reoserv-0001-bootstrap.mysql.sql").read_text(encoding="utf-8") +
                         (fixtures / "reoserv-0003-unique-character-name.sql").read_text(encoding="utf-8") +
                         REOSERV_ROWS, reoserv_db)
        check(made.returncode == 0 and loaded.returncode == 0,
              f"dump: REOSERV's MySQL migrations and the rows load into MariaDB "
              f"({loaded.stderr.decode(errors='replace').strip()})")
        check(mysqldump(reoserv_db, "utf8mb4", files["reoserv.sql"]),
              f"dump: mariadb-dump --default-character-set=utf8mb4 {' '.join(DUMP_OPTIONS)} dumps the REOSERV database")
        target = ["--to", str(files["target.sqlite"])]
        direct = report_of(check_run("--from", f"sqlite:{files['reoserv.sdb']}", *target))
        read = report_of(check_run("--from", f"dump:{files['reoserv.sql']}", *target))
        check(bool(direct) and comparable(read) == comparable(direct) and direct["source"]["kind"] == "reoserv",
              f"dump: the REOSERV dump reads as the same rows as its SQLite source ({difference(read, direct)})")
        # the same dump without its SET NAMES header is refused before anything is written
        files["headerless.sql"].write_bytes(b"".join(
            line for line in files["reoserv.sql"].read_bytes().splitlines(keepends=True) if b"SET NAMES" not in line))
        before = files["target.sqlite"].read_bytes()
        ran = check_run("--from", f"dump:{files['headerless.sql']}", *target)
        check(ran.returncode == 2 and "has no character-set header (SET NAMES)" in ran.stderr and
              "mysqldump --single-transaction --default-character-set=utf8mb4" in ran.stderr and
              files["target.sqlite"].read_bytes() == before,
              f"dump: without its SET NAMES header it is exit 2 and says how to remake it (exit {ran.returncode})")
        # and imports: Windows-1252 text, the carried password, every loss accepted, its boards into a new folder
        boards = data / "dbtool_flow_dump_new" / "pub" / "dbb001.ebf"
        shutil.rmtree(boards.parent.parent, ignore_errors=True)
        boards.parent.mkdir(parents=True)
        ran = subprocess.run([str(a.dbtool), "import-eoserv", "--from", f"dump:{files['reoserv.sql']}", *target,
                              "--backup", str(files["backup.sqlite"]), "--accept-loss", "--report", "json",
                              "--boards-to", str(boards)],
                             capture_output=True, text=True, timeout=300)
        written = boards.read_bytes() if boards.exists() else b""
        shutil.rmtree(boards.parent.parent, ignore_errors=True)
        check(written == ebf({1: [(b"hero", b"hello", b"world")]}),
              f"dump: --boards-to writes REOSERV's board post as the original's pub/dbb001.ebf ({written!r})")
        report = report_of(ran)
        losses = [i for i in report.get("issues", []) if i["severity"] == "loss"]
        check(ran.returncode == 0 and report.get("result") == "accepted" and losses and
              all(i.get("accepted") is True and "accepted_entry" not in i for i in losses),
              f"dump: --accept-loss imports it, result accepted, each loss accepted (exit {ran.returncode})")
        for given in (f"dump:{files['reoserv.sql']}", f"sqlite:{files['reoserv.sdb']}"):
            ran = subprocess.run([str(a.dbtool), "verify-import", "--from", given, *target], capture_output=True,
                                 text=True, timeout=300)
            check(ran.returncode == 0 and "verified:" in ran.stdout,
                  f"dump: verify-import from the REOSERV {given.split(':')[0]} finds every row it gives (exit "
                  f"{ran.returncode}: {[line for line in ran.stdout.splitlines() if line.startswith('differs')][:3]})")
        con = sqlite3.connect(str(files["target.sqlite"]))
        row = con.execute("SELECT CAST(realname AS BLOB), CAST(location AS BLOB) FROM endl_accounts WHERE ident = 1")
        realname, location = row.fetchone() or (b"", b"")
        carried = con.execute("SELECT scheme, salt FROM endl_import_passwords").fetchall()
        con.close()
        check(realname == b"zo\xeb smith" and location == b"na\xefve \x80 ?",
              f"dump: UTF-8 text is the client's Windows-1252 ({realname!r}, {location!r})")
        check(carried == [("reoserv-argon2id", "alice")], f"dump: alice's password is carried ({carried})")
    finally:
        for path in files.values():
            path.unlink(missing_ok=True)
        mariadb(f"DROP DATABASE IF EXISTS `{eoserv_db}`; DROP DATABASE IF EXISTS `{reoserv_db}`;")


# The guide's export of one table (EOSERV_IMPORT.md 1.1), from the rows Invoke-Sqlcmd would give: here, from JSON.
# Export-Csv writes numbers in the current culture, so the machine's is made one with another minus sign first, and the
# guide's first line, the invariant culture, must undo it.
EXPORT_CSV = """param([string]$json, [string]$csv)
$local = [cultureinfo]::new('en-US'); $local.NumberFormat.NegativeSign = '~'
[System.Threading.Thread]::CurrentThread.CurrentCulture = $local
[System.Threading.Thread]::CurrentThread.CurrentCulture = [cultureinfo]::InvariantCulture
$rows = Get-Content -Raw -Encoding utf8 $json | ConvertFrom-Json
$rows | Export-Csv -Path $csv -NoTypeInformation -Encoding utf8BOM -UseQuotes AsNeeded
if (-not (Test-Path $csv)) { New-Item -ItemType File $csv | Out-Null }
"""


def csv_flow(a, data: Path) -> None:
    """Step 8: etheos on SQL Server, read through a folder of CSV files."""
    source = data / "dbtool_flow_csv_etheos.sdb"
    folder = data / "dbtool_flow_csv"
    exported = data / "dbtool_flow_csv_pwsh"
    salt = data / "dbtool_flow_csv_salt.txt"
    target = data / "dbtool_flow_csv_target.sqlite"
    script = data / "dbtool_flow_export_csv.ps1"
    empty = data / "dbtool_flow_csv_empty.sqlite"  # a target with no rows, for --check
    made = [source, salt, target, empty, script, data / "dbtool_flow_csv_backup.sqlite"]
    for path in made:
        path.unlink(missing_ok=True)
    for path in (folder, exported):
        shutil.rmtree(path, ignore_errors=True)
    try:
        import_source.build(source, "etheos-0.7.1")
        import_source.csv_folder(folder, "etheos-0.7.1")
        salt.write_text(import_source.SALT + "\n", encoding="utf-8", newline="\n")
        for path in (target, empty):
            tool = dbtool(a, "setup", "--sqlite", str(path))
            check(tool.returncode == 0, f"csv: setup makes {path.name} (exit {tool.returncode})")

        def report(given: str) -> dict:
            ran = dbtool(a, "import-eoserv", "--from", given, "--salt-file", str(salt), "--to", str(empty),
                         "--check", "--report", "json")
            return report_of(ran)

        direct = report(f"sqlite:{source}")
        read = report(f"csv:{folder}")
        check(read.get("source", {}).get("engine") == "csv" and difference(read, direct) == "same"
              and direct.get("source", {}).get("kind") == "etheos",
              f"csv: the folder's --check report is the SQLite file's ({difference(read, direct)})")
        tool = dbtool(a, "import-eoserv", "--from", f"csv:{folder}", "--salt-file", str(salt), "--to", str(target),
                      "--accept-loss", "--backup", str(data / "dbtool_flow_csv_backup.sqlite"))
        check(tool.returncode == 0, f"csv: the folder imports (exit {tool.returncode}: {tool.stdout[-200:]})")
        tool = dbtool(a, "verify-import", "--from", f"sqlite:{source}", "--salt-file", str(salt), "--to", str(target))
        check(tool.returncode == 0 and "verified" in tool.stdout,
              f"csv: verify-import from the SQLite file finds the folder's import (exit {tool.returncode})")
        tool = dbtool(a, "import-eoserv", "--from", f"csv:{data / 'dbtool_flow_csv_none'}", "--salt-file", str(salt),
                      "--to", str(target), "--check")
        check(tool.returncode == 5, f"csv: a folder that is not there is exit 5 (exit {tool.returncode})")

        pwsh = shutil.which("pwsh")
        if pwsh is None:
            print("SKIPPED: csv: the Export-Csv folder needs PowerShell 7 (pwsh)", flush=True)
            return
        script.write_text(EXPORT_CSV, encoding="utf-8", newline="\n")
        exported.mkdir(parents=True)
        con = sqlite3.connect(str(source))
        try:
            tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
            for table in tables:
                cursor = con.execute(f"SELECT * FROM `{table}`")
                names = [d[0] for d in cursor.description]
                rows = [dict(zip(names, row)) for row in cursor.fetchall()]
                (exported / f"{table}.json").write_text(json.dumps(rows), encoding="utf-8")
        finally:
            con.close()
        flags = 0x08000000 if os.name == "nt" else 0  # no console window
        for table in tables:
            ran = subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-File", str(script),
                                  str(exported / f"{table}.json"), str(exported / f"{table}.csv")],
                                 capture_output=True, text=True, timeout=120, creationflags=flags)
            (exported / f"{table}.json").unlink()
            check(ran.returncode == 0, f"csv: Export-Csv writes {table} (exit {ran.returncode}: {ran.stderr[-200:]})")
        read = report(f"csv:{exported}")
        check(difference(read, direct) == "same",
              f"csv: Export-Csv's folder reads as the SQLite file's rows ({difference(read, direct)})")
        # a negative number (etheos's columns are INTEGER, CHAR and VARCHAR only) keeps its ASCII minus
        probe = data / "dbtool_flow_csv_probe.json"
        made.append(probe)
        probe.write_text('[{"x": -5, "y": 1234567}]', encoding="utf-8")
        ran = subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-File", str(script), str(probe),
                              str(exported / "probe.csv")], capture_output=True, text=True, timeout=120,
                             creationflags=flags)
        written = (exported / "probe.csv").read_bytes() if (exported / "probe.csv").exists() else b""
        check(ran.returncode == 0 and written.replace(b"\r\n", b"\n") == b"\xef\xbb\xbfx,y\n-5,1234567\n",
              f"csv: under the invariant culture a number is written as SQL Server gives it ({written!r})")
    finally:
        for path in made:
            path.unlink(missing_ok=True)
        for path in (folder, exported):
            shutil.rmtree(path, ignore_errors=True)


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
        import_eoserv(a, data)
        mysql_flow(a, data)
        dump_flow(a, data)
        csv_flow(a, data)
    finally:
        for path in made:
            path.unlink(missing_ok=True)
    print("dbtool_flow: " + ("OK" if not failures else f"{len(failures)} check(s) failed"), flush=True)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
