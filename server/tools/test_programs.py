"""The two programs' own start-up work, run as processes on temporary folders: no server folder, game data, network
or port. verity-test's server half runs it with the build's programs; alone:

    VERITY_DBTOOL=<verity-dbtool> VERITY_SERVER=<verity-server> python -I server/tools/test_programs.py

(VERITY_FLOW=<verity-flow> too when it is not built beside verity-dbtool: its import-source makes the EOSERV source.)

1. verity-dbtool (CHANGELOG 1.1.0 and 1.0.1): init makes the database's folder and the password_hash column; a dump
   with a legacy account (no hash) and an argon2id one imports, verifies and exports to a dump that imports to the same
   rows, in our form and in mysqldump's (no column lists); a dump with resume-token rows imports them, and an export
   leaves endl_resume_tokens out; every command, run to success and to failure, ends with "exit N".
2. verity-server (CHANGELOG 1.0.1): a server folder without logs/ gets one before the settings are read. The run turns
   both listeners off, which the settings refuse (exit code 2, "nothing to listen on"), so the server stops before it
   opens a port; a file named logs stops it with its own message.

The live flows (verity-flow dbtool and folder, in verity-check --root) do the same with accounts and a token a
running server made, and a server that starts and listens.
"""

from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DBTOOL = os.environ.get("VERITY_DBTOOL", "")
SERVER = os.environ.get("VERITY_SERVER", "")
# verity-flow, for the import tests' EOSERV source (import-source): VERITY_FLOW, else the one built beside
# verity-dbtool (build/PRESET/server/verity-dbtool, build/PRESET/tools/flows/verity-flow).
FLOW = os.environ.get("VERITY_FLOW", "") or (
    str(Path(DBTOOL).parents[1] / "tools" / "flows" / ("verity-flow" + Path(DBTOOL).suffix)) if DBTOOL else "")
ARGON2_HASH = "$argon2id$v=19$m=19456,t=2,p=1$c2FsdHNhbHRzYWx0$aGFzaGhhc2hoYXNoaGFzaGhhc2hoYXNoaGFzaGhhc2g"
TOKEN_COLUMNS = ("token_hash", "ident_account", "ident_character", "issued", "expires")
TOKENS = [("a" * 64, 2, 5, 1700000000, 1700000300), ("b" * 64, 1, 3, 1700000010, None)]


def low_priority_kwargs() -> dict:
    """The lowest CPU priority (Idle on Windows, nice 19 elsewhere), with no console window."""
    if os.name == "nt":
        return {"creationflags": subprocess.IDLE_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW}
    return {"preexec_fn": lambda: os.nice(19)}  # noqa: PLW1509 - nice before exec is the point


def run(program: str, *args: str, cwd: Path | None = None, env: dict[str, str] | None = None,
        ) -> subprocess.CompletedProcess:
    return subprocess.run([program, *args], cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=120, **low_priority_kwargs())


def rows(db: Path, table: str) -> list[tuple]:
    con = sqlite3.connect(str(db))
    con.text_factory = bytes
    try:
        return con.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
    finally:
        con.close()


def columns(db: Path, table: str) -> list[str]:
    con = sqlite3.connect(str(db))
    try:
        return [r[1] for r in con.execute(f"PRAGMA table_info({table})")]
    finally:
        con.close()


def has_table(db: Path, table: str) -> bool:
    con = sqlite3.connect(str(db))
    try:
        return bool(con.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (table,)).fetchall())
    finally:
        con.close()


def body(dump: Path) -> bytes:
    """The dump without its first line, which names the database it came from."""
    return dump.read_bytes().split(b"\n", 1)[1]


def literal(value) -> str:
    return "NULL" if value is None else str(value) if isinstance(value, int) else "'" + value + "'"


def insert(table: str, names: list[str], values: list, with_columns: bool = True) -> str:
    listed = " (" + ",".join(f"`{n}`" for n in names) + ")" if with_columns else ""
    return f"INSERT INTO `{table}`{listed} VALUES ({','.join(literal(v) for v in values)});\n"


@unittest.skipUnless(DBTOOL, "needs VERITY_DBTOOL (the built verity-dbtool; verity-test's server half sets it)")
class Dbtool(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="verity_dbtool_", ignore_cleanup_errors=True)
        self.folder = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def dbtool(self, *args: str) -> subprocess.CompletedProcess:
        return run(DBTOOL, *args)

    def ok(self, *args: str) -> subprocess.CompletedProcess:
        done = self.dbtool(*args)
        self.assertEqual(done.returncode, 0, f"verity-dbtool {' '.join(args)}: {done.stderr or done.stdout}")
        return done

    def accounts_dump(self, with_columns: bool = True) -> Path:
        """A dump with a legacy account (no hash) and an argon2id one, its columns those of init's endl_accounts."""
        made = self.folder / "columns.sqlite"
        if not made.exists():
            self.ok("init", str(made))
        names = columns(made, "endl_accounts")
        text = "-- a dump\n"
        for ident, account, hashed in ((1, "legacy", None), (2, "hashed", ARGON2_HASH)):
            values = {"ident": ident, "account": account, "password": "", "realname": "Real Name",
                      "location": "Here", "email": f"{account}@example.org", "type": "", "signup": None,
                      "lastvisit": None, "serial_c": None, "serial_h": None, "ipaddress": "127.0.0.1", "banned": 0,
                      "password_hash": hashed}
            text += insert("endl_accounts", names, [values[n] for n in names], with_columns)
        dump = self.folder / ("accounts.sql" if with_columns else "accounts-plain.sql")
        dump.write_text(text, encoding="utf-8", newline="\n")
        return dump

    def test_init_makes_the_databases_folder_and_the_hash_column(self):
        db = self.folder / "data" / "endless_db.sqlite"
        self.ok("init", str(db))
        self.assertTrue(db.is_file())
        self.assertEqual(columns(db, "endl_accounts")[-1], "password_hash")

    def test_the_accounts_round_trip_with_and_without_a_hash(self):
        for with_columns in (True, False):
            with self.subTest(form="ours" if with_columns else "mysqldump's"):
                dump = self.accounts_dump(with_columns)
                db = dump.with_suffix(".sqlite")
                self.ok("import", str(dump), str(db))
                self.assertIn("verify: OK", self.ok("verify", str(dump), str(db)).stdout)
                got = rows(db, "endl_accounts")
                self.assertEqual([(r[0], r[1].rstrip(b" "), r[-1]) for r in got],
                                 [(1, b"legacy", None), (2, b"hashed", ARGON2_HASH.encode())])
                exported = dump.with_suffix(".export.sql")
                self.ok("export", str(db), str(exported))
                self.assertIn(b"`password_hash`", exported.read_bytes())
                again = dump.with_suffix(".again.sqlite")
                self.ok("import", str(exported), str(again))
                self.assertIn("verify: OK", self.ok("verify", str(exported), str(again)).stdout)
                self.assertEqual(rows(again, "endl_accounts"), got)
                twice = dump.with_suffix(".twice.sql")
                self.ok("export", str(again), str(twice))
                self.assertEqual(body(twice), body(exported))

    def test_the_resume_tokens_import_and_the_export_leaves_them_out(self):
        accounts = self.accounts_dump()
        for with_columns in (True, False):
            with self.subTest(form="1.0.0's export" if with_columns else "mysqldump's"):
                dump = self.folder / f"tokens-{int(with_columns)}.sql"
                dump.write_text(accounts.read_text(encoding="utf-8") + "".join(
                    insert("endl_resume_tokens", list(TOKEN_COLUMNS), list(t), with_columns) for t in TOKENS),
                    encoding="utf-8", newline="\n")
                db = dump.with_suffix(".sqlite")
                self.ok("import", str(dump), str(db))
                self.assertIn("verify: OK", self.ok("verify", str(dump), str(db)).stdout)
                self.assertEqual(columns(db, "endl_resume_tokens"), list(TOKEN_COLUMNS))
                self.assertEqual([tuple(v.decode() if isinstance(v, bytes) else v for v in r)
                                  for r in rows(db, "endl_resume_tokens")], TOKENS)
                exported = dump.with_suffix(".export.sql")
                self.ok("export", str(db), str(exported))
                self.assertNotIn(b"endl_resume_tokens", exported.read_bytes())
                self.assertIn(b"`endl_accounts`", exported.read_bytes())

    def test_every_command_ends_with_its_exit_code(self):
        """Each command, run to success and to failure, ends with "exit N": the last line of stdout, or of stderr
        when import-eoserv --report json keeps stdout for the report. Only --version prints nothing more."""
        db, target = self.folder / "data" / "endless_db.sqlite", self.folder / "target.sqlite"
        source, salt = self.folder / "eoserv.sdb", self.folder / "salt.txt"
        dump, password = self.accounts_dump(), self.folder / "password.txt"
        made = run(FLOW, "import-source", "--out", str(self.folder / "source"), "--schema", "eoserv-0.7.0", cwd=REPO)
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        (self.folder / "source" / "eoserv-0.7.0.sdb").replace(source)
        (self.folder / "source" / "salt.txt").replace(salt)
        password.write_text("NewSecret#9\n", encoding="utf-8", newline="\n")
        missing = str(self.folder / "missing" / "none.sqlite")
        eoserv = ["--from", f"sqlite:{source}", "--salt-file", str(salt), "--to", str(target)]
        runs = [  # in order: each success leaves what the next one needs
            ("init", str(db)), ("init",),
            ("import", str(dump), str(self.folder / "imported.sqlite")), ("import", missing, str(self.folder / "no.sqlite")),
            ("export", str(db), str(self.folder / "out.sql")), ("export", missing, str(self.folder / "no.sql")),
            ("verify", str(dump), str(self.folder / "imported.sqlite")), ("verify", str(dump), str(db)),
            ("upgrade-schema", str(db)), ("upgrade-schema", missing),
            ("migrate-passwords", str(db), "--backup", str(self.folder / "backup.sql")),
            ("migrate-passwords", str(db)),
            ("restore-accounts", str(db), str(self.folder / "backup.sql")), ("restore-accounts", missing, missing),
            ("setup", "--sqlite", str(target)), ("setup",),
            ("import-eoserv", *eoserv, "--accept-loss"), ("import-eoserv", *eoserv, "--check", "--dry-run"),
            ("set-password", str(target), "alice"), ("set-password", str(target), "nobody"),
            ("ban-account", str(target), "bob"), ("ban-account", str(target), "nobody"),
            ("unban-account", str(target), "bob"), ("unban-account", str(target), "nobody"),
            (), ("frobnicate",),
        ]
        env = dict(os.environ, VERITY_SET_PASSWORD_FILE=str(password))
        codes = set()
        for args in runs:
            with self.subTest(command=" ".join(args[:1]) or "(none)", args=args[1:]):
                done = run(DBTOOL, *args, env=env)
                codes.add((args[:1], done.returncode == 0))
                self.assertEqual(done.stdout.splitlines()[-1:], [f"exit {done.returncode}"], done.stderr)
        # the runs above cover a success and a failure of every command
        commands = {a[:1] for a in runs if a and a[0] != "frobnicate"}
        self.assertEqual({c for c, good in codes if good} & commands, commands)
        self.assertEqual({c for c, good in codes if not good} & commands, commands)
        # --report json: stdout is the report alone, and the exit line ends stderr
        done = run(DBTOOL, "import-eoserv", *eoserv, "--check", "--report", "json")
        self.assertTrue(done.stdout.rstrip().endswith("}"), done.stdout[-80:])
        self.assertEqual(done.stderr.splitlines()[-1:], [f"exit {done.returncode}"])
        self.assertEqual(self.ok("--version").stdout.splitlines()[-1].split()[0], "verity-dbtool")

    def test_a_missing_input_is_named_and_nothing_is_made(self):
        """A dump, database or backup that is not there: exit 5 for what the command reads, 4 for the database it
        changes (import-eoserv's codes), a message naming the path, and no file made at that path or the output's."""
        db, dump = self.folder / "endless_db.sqlite", self.accounts_dump()
        self.ok("init", str(db))
        gone, out = self.folder / "gone" / "none.sqlite", self.folder / "out"
        cases = [
            (("import", str(gone), str(out)), 5), (("export", str(gone), str(out)), 5),
            (("verify", str(gone), str(db)), 5), (("verify", str(dump), str(gone)), 5),
            (("upgrade-schema", str(gone)), 4), (("migrate-passwords", str(gone), "--backup", str(out)), 4),
            (("restore-accounts", str(gone), str(dump)), 4), (("restore-accounts", str(db), str(gone)), 5),
        ]
        for args, code in cases:
            with self.subTest(args=args):
                done = self.dbtool(*args)
                self.assertEqual(done.returncode, code, done.stderr)
                self.assertIn(f"{gone} does not exist", done.stderr)
                self.assertFalse(gone.exists() or gone.parent.exists() or out.exists())

    def test_a_database_without_the_tokens_table_exports(self):
        db = self.folder / "plain.sqlite"
        self.ok("init", str(db))
        self.assertFalse(has_table(db, "endl_resume_tokens"))
        out = self.folder / "plain.sql"
        self.ok("export", str(db), str(out))
        self.assertTrue(out.read_bytes().startswith(b"-- verity-dbtool export of "))


@unittest.skipUnless(SERVER, "needs VERITY_SERVER (the built verity-server; verity-test's server half sets it)")
class ServerFolder(unittest.TestCase):
    def start(self, root: Path) -> subprocess.CompletedProcess:
        # Only these settings: none of the caller's VERITY_ variables (a port, a database) reaches the run.
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("VERITY_")}
        env.update(VERITY_NETWORK_TCP_ENABLED="off", VERITY_NETWORK_WS_ENABLED="off")
        return run(SERVER, "--root", str(root), cwd=root, env=env)

    def test_a_folder_without_logs_or_cache_gets_both_before_the_settings(self):
        with tempfile.TemporaryDirectory(prefix="verity_folder_", ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            done = self.start(root)
            self.assertEqual(done.returncode, 2, done.stderr)
            self.assertIn("nothing to listen on", done.stderr)
            self.assertTrue((root / "logs").is_dir(), "logs/ was made")
            self.assertTrue((root / "cache").is_dir(), "cache/ was made")
            self.assertEqual(sorted(p.name for p in root.iterdir()), ["cache", "logs"], "and nothing else")

    def test_a_file_named_logs_stops_it_with_a_message(self):
        with tempfile.TemporaryDirectory(prefix="verity_folder_", ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            (root / "logs").write_text("not a folder\n", encoding="utf-8")
            done = self.start(root)
            self.assertEqual(done.returncode, 2, done.stderr)
            self.assertTrue(re.search(r"cannot make the logs folder .*logs", done.stderr), done.stderr)

    def test_a_file_named_cache_stops_it_with_a_message(self):
        with tempfile.TemporaryDirectory(prefix="verity_folder_", ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            (root / "cache").write_text("not a folder\n", encoding="utf-8")
            done = self.start(root)
            self.assertEqual(done.returncode, 2, done.stderr)
            self.assertTrue(re.search(r"cannot make the cache folder .*cache", done.stderr), done.stderr)


if __name__ == "__main__":
    unittest.main()
