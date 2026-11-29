"""Source databases for the EOSERV and etheos import tests (docs/server/EOSERV_IMPORT.md 10.1).

    python -I tests/tools/import_fixtures/db.py --out DIR [--schema NAME ...]

Each source is made from the public schema scripts in tests/fixtures/import/db/ (EOSERV's and etheos's install.sql
and upgrades, zlib licence: THIRD_PARTY_NOTICES.md), with synthetic rows: no real player data and no game data. The
rows hold the edge cases the import must handle (EOSERV_IMPORT.md 1.2 to 1.6): a carried password with characters the
original drops, a long bank list, a gold stack past the original's limit, a level past 250, a guild founder, an orphan
character, a fourth character, each kind of ban. Every value comes from SEED, so two runs write the same bytes.

For DIR it writes, per schema, NAME.sdb (SQLite, as EOSERV's sqlite driver keeps it) and NAME.sql (a mysqldump of it,
`SET NAMES utf8mb4`), and salt.txt. Other tools import this module: build(), dump() and csv_folder() take a path and a
schema.
"""

from __future__ import annotations

import argparse
import hashlib
import random
import re
import sqlite3
import sys
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "import" / "db"
SEED = 1300
SALT = "pepper"

SCHEMAS = ("eoserv-0.7.0", "eoserv-0.5.3", "eoserv-0.5.2", "etheos-0.7.1")

# Each account's password as its player types it. EOSERV keeps every character and the case.
PASSWORDS = {"alice": "Secret#1", "bob": "hunter22", "carol": "Pa55word", "dave": "dave1234", "erin": "x(y)z=w"}

# What etheos stores for a bcrypt account (password_version 2): bcrypt(SALT + username + password) at cost 4, made
# once with Ubuntu 24.04's libxcrypt (perl's crypt()), since Python has no bcrypt of its own.
ETHEOS_BCRYPT = {"erin": "$2b$04$EtheosFixtureSaltErin.6rq7Brtu1IJJ3PRBzepxlAY3rcbNS6O"}


def eoserv_value(username: str, password: str, salt: str = SALT) -> str:
    """What EOSERV stores for a password (World::LoginCheck: sha256(PasswordSalt + username + password))."""
    return hashlib.sha256((salt + username + password).encode("latin-1")).hexdigest()


def schema_sql(schema: str) -> str:
    """The schema's CREATE statements, from the public scripts: an older EOSERV is 0.7.0 less its upgrades' columns."""
    if schema == "etheos-0.7.1":
        return (FIXTURES / "etheos-install.sql").read_text(encoding="utf-8")
    if schema not in SCHEMAS:
        raise SystemExit(f"unknown schema {schema} (one of {', '.join(SCHEMAS)})")
    return (FIXTURES / "eoserv-install.sql").read_text(encoding="utf-8")


# The columns and tables the upgrade scripts add, read from the scripts themselves.
def _upgrade_adds(name: str) -> tuple[list[str], list[str]]:
    text = (FIXTURES / name).read_text(encoding="utf-8")
    return re.findall(r"ADD COLUMN `(\w+)`", text), re.findall(r"CREATE TABLE `(\w+)`", text)


def _downgrade(con: sqlite3.Connection, schema: str) -> None:
    steps = {"eoserv-0.5.3": ["eoserv-upgrade-0.6.2_to_0.7.0.sql"],
             "eoserv-0.5.2": ["eoserv-upgrade-0.6.2_to_0.7.0.sql", "eoserv-upgrade-0.5.2_to_0.5.3.sql"]}
    for step in steps.get(schema, []):
        columns, tables = _upgrade_adds(step)
        for column in columns:
            con.execute(f"ALTER TABLE characters DROP COLUMN `{column}`")
        for table in tables:
            con.execute(f"DROP TABLE `{table}`")


def rows(schema: str) -> dict[str, list[dict]]:
    """The synthetic rows, by table, for `schema` (columns the schema lacks are left out when written)."""
    r = random.Random(SEED)
    etheos = schema.startswith("etheos")
    accounts = []
    for n, (name, password) in enumerate(PASSWORDS.items()):
        created = 1700000000 + n * 86400
        row = {"username": name, "password": eoserv_value(name, password), "fullname": f"Player {name.title()}",
               "location": "Somewhere", "email": f"{name}@example.invalid", "computer": f"PC-{r.randrange(1000)}",
               "hdid": 1000 + n * 111, "regip": f"10.0.{n}.1", "lastip": f"10.0.{n}.2" if n % 2 == 0 else None,
               "created": created, "lastused": created + 3600}
        if etheos:
            row["password_version"] = 1
        accounts.append(row)
    if etheos:
        # a bcrypt account (password_version 2), carried as it is
        accounts[-1]["password_version"] = 2
        accounts[-1]["password"] = ETHEOS_BCRYPT[accounts[-1]["username"]]

    def character(name: str, account: str | None, **values) -> dict:
        c = {"name": name, "account": account, "title": None, "home": "Aeven", "class": 1, "gender": r.randrange(2),
             "race": r.randrange(4), "hairstyle": r.randrange(1, 21), "haircolor": r.randrange(10),
             "map": 5, "x": r.randrange(5, 30), "y": r.randrange(5, 30), "direction": r.randrange(4),
             "level": r.randrange(1, 60), "exp": r.randrange(100000), "hp": 50, "tp": 40,
             "str": r.randrange(20), "int": r.randrange(20), "wis": r.randrange(20), "agi": r.randrange(20),
             "con": r.randrange(20), "cha": r.randrange(20), "statpoints": 0, "skillpoints": 0,
             "karma": 1000 + r.randrange(-200, 200), "inventory": "1,250;", "bank": "", "spells": "1,1;",
             "paperdoll": ",".join(str(r.randrange(0, 300)) for _ in range(15)) + ",", "goldbank": r.randrange(5000),
             "usage": r.randrange(10000)}
        c.update(values)
        return c

    long_bank = "".join(f"{1000 + i},{100000 + i};" for i in range(60))
    characters = [
        character("hero", "alice", guild="ABC", guild_rank=0, guild_rank_string="Leader", title="Founder"),
        character("sidekick", "alice", guild="ABC", guild_rank=4, guild_rank_string="Member", bank=long_bank),
        character("rich", "bob", inventory="1,5000000;7,2;"),
        character("veteran", "bob", level=300, karma=2500),
        character("wanderer", "carol", home="Nowhere", partner="hero", fiance="sidekick", hidden=1),
        character("one", "dave"), character("two", "dave"), character("three", "dave"), character("four", "dave"),
        character("ghost", "nobody"),
    ]
    if schema != "eoserv-0.5.2":
        characters[0]["quest"] = "1,begin,{};"
        characters[0]["vars"] = "x=1"
    guilds = [{"tag": "ABC", "name": "The Guild", "description": "Made for the tests", "created": 1700000000,
               "ranks": "Leader,Second,Third,Fourth,Fifth,Sixth,Seventh,Eighth,Ninth,", "bank": 250}]
    ip = (10 << 24) | (20 << 16) | (30 << 8) | 40
    bans = [
        {"ip": None, "hdid": None, "username": "erin", "setter": "hero", "expires": 0},  # the account ban
        {"ip": ip, "hdid": 999, "username": None, "setter": "hero", "expires": 0},  # a ban row with its hdid
        {"ip": None, "hdid": 1000 + 2 * 111, "username": None, "setter": "hero", "expires": 0},  # hdid only: carol's
        {"ip": None, "hdid": None, "username": "bob", "setter": "hero", "expires": 4000000000},  # timed, years ahead
        {"ip": None, "hdid": None, "username": "carol", "setter": "hero", "expires": 1600000000},  # run out long ago
    ]
    out = {"accounts": accounts, "characters": characters, "guilds": guilds, "bans": bans}
    if schema in ("eoserv-0.7.0", "etheos-0.7.1"):
        out["reports"] = [{"reporter": "bob", "reported": "rich", "reason": "a test", "time": 1700000500,
                           "chat_log": "hello"}]
    return out


def _columns(con: sqlite3.Connection, table: str) -> list[str]:
    return [c[1] for c in con.execute(f"PRAGMA table_info(`{table}`)")]


def build(path: Path, schema: str = "eoserv-0.7.0") -> Path:
    """A new SQLite source at `path` (replaced if it is there)."""
    path.unlink(missing_ok=True)
    con = sqlite3.connect(str(path))
    try:
        con.executescript(schema_sql(schema))
        _downgrade(con, schema)
        for table, table_rows in rows(schema).items():
            have = _columns(con, table)
            for row in table_rows:
                names = [k for k in row if k in have]
                con.execute(f"INSERT INTO `{table}` ({', '.join(f'`{n}`' for n in names)}) VALUES "
                            f"({', '.join('?' for _ in names)})", [row[n] for n in names])
        con.commit()
    finally:
        con.close()
    return path


def _literal(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, int):
        return str(value)
    text = str(value).replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n").replace("\r", "\\r")
    return "'" + text + "'"


def dump(path: Path, schema: str = "eoserv-0.7.0") -> Path:
    """A mysqldump-style script of the same source: utf8mb4, the CREATE TABLE statements, one INSERT per table."""
    sdb = path.with_suffix(".dump-source.sdb")
    build(sdb, schema)
    con = sqlite3.connect(str(sdb))
    try:
        lines = ["-- a mysqldump-style dump made by tests/tools/import_fixtures/db.py (synthetic rows)",
                 "/*!40101 SET NAMES utf8mb4 */;", ""]
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY rowid")]
        for table in tables:
            create = con.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()[0]
            lines += [f"DROP TABLE IF EXISTS `{table}`;", create.replace("CREATE TABLE IF NOT EXISTS", "CREATE TABLE")
                      + " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;"]
            values = [f"({','.join(_literal(v) for v in row)})" for row in con.execute(f"SELECT * FROM `{table}`")]
            if values:
                lines.append(f"INSERT INTO `{table}` VALUES " + ",".join(values) + ";")
            lines.append("")
    finally:
        con.close()
        sdb.unlink(missing_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return path


def _csv_field(value) -> str:
    """RFC 4180, as Export-Csv -UseQuotes AsNeeded writes it; NULL is an empty field without quotes."""
    if value is None:
        return ""
    text = str(value)
    if text == "" or any(c in text for c in ',"\r\n'):
        return '"' + text.replace('"', '""') + '"'
    return text


def csv_folder(folder: Path, schema: str = "etheos-0.7.1") -> Path:
    """The same source as a folder of TABLE.csv files, as SQL Server's tools export etheos's tables (UTF-8 with the
    byte order mark, CRLF, a header row; a table with no rows is an empty file, as Export-Csv leaves it)."""
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.csv"):
        old.unlink()
    sdb = folder / "csv-source.sdb"
    build(sdb, schema)
    con = sqlite3.connect(str(sdb))
    try:
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY rowid")]
        for table in tables:
            cursor = con.execute(f"SELECT * FROM `{table}`")
            rows = cursor.fetchall()
            text = ""
            if rows:
                lines = [",".join(_csv_field(d[0]) for d in cursor.description)]
                lines += [",".join(_csv_field(v) for v in row) for row in rows]
                text = "\r\n".join(lines) + "\r\n"
            (folder / f"{table}.csv").write_bytes(text.encode("utf-8-sig"))
    finally:
        con.close()
        sdb.unlink(missing_ok=True)
    return folder


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--schema", action="append", choices=SCHEMAS)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "salt.txt").write_text(SALT + "\n", encoding="utf-8", newline="\n")
    for schema in a.schema or SCHEMAS:
        build(a.out / f"{schema}.sdb", schema)
        dump(a.out / f"{schema}.sql", schema)
        print(f"{schema}: {a.out / (schema + '.sdb')}, {a.out / (schema + '.sql')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
