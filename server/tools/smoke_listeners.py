"""Starts the built server once per listener combination and checks that each listener serves a 0.0.28 client's init
packet, and that bad settings stop it with the documented message (docs/server/CONFIG.md).

    python -I server/tools/smoke_listeners.py --exe <verity-server> --root <server folder> [--mysql HOST:PORT --mysql-container NAME]

With --mysql, one more run uses [database] backend = mysql on that server (user from VERITY_DATABASE_MYSQL_USER,
default root; password from VERITY_DB_PASSWORD): a database verity_smoke is created in the throwaway container NAME
from server/sql/schema.mysql.sql and dropped afterwards. Never point it at a server whose data you need.

The server folder holds the game's runtime files (config/server.ini, maps/, pub/, ...) and data/endless_db.sqlite
(verity-dbtool init). Nothing in it is changed: every setting is given through VERITY_* environment overrides.

Safety: listeners bind 127.0.0.1 only, on ports proven free just before (never 8078); a result counts only when the
PID listening on the port is the server this script started; every server runs with no window and is stopped
through its console (shutdown), or killed by its own PID if it does not end.

Priority: a test server runs at BelowNormal on Windows, as the play watchdog starts the play server, while the
tool that drives it stays at Idle. At Idle a busy machine starves the server: its replies come seconds late and a
flow's fixed waits (10 s for a reply) fail for no fault of the code. BelowNormal still yields to every normal
program. Elsewhere the server keeps the driver's niceness: an unprivileged process cannot lower it.
"""

from __future__ import annotations

import argparse
import base64
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

FORBIDDEN = 8078


def free_port(taken: set[int]) -> int:
    while True:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        if port >= 20000 and port != FORBIDDEN and port not in taken:  # high ports only
            taken.add(port)
            return port


def enc_number(value: int, width: int) -> bytes:
    out = []
    for _ in range(width):
        out.append(value % 253 + 1)
        value //= 253
    return bytes(out)


def init_packet() -> bytes:
    hdid = b"1234567890"
    payload = bytes([255, 255]) + enc_number(12345, 3) + bytes([1, 1, 29, 113]) + bytes([len(hdid) + 1]) + hdid
    return enc_number(len(payload), 2) + payload


def read_some(sock: socket.socket, wait: float = 2.0) -> bytes:
    sock.settimeout(0.2)
    data = b""
    end = time.time() + wait
    while time.time() < end:
        try:
            chunk = sock.recv(4096)
        except socket.timeout:
            if data:
                break
            continue
        if not chunk:
            break
        data += chunk
    return data


def tcp_init(port: int) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=3) as s:
        s.sendall(init_packet())
        return read_some(s)


def ws_init(port: int, path: str = "/") -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=3) as s:
        key = base64.b64encode(os.urandom(16)).decode()
        s.sendall(
            (
                f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = s.recv(1)
            if not chunk:
                break
            head += chunk
        if b" 101 " not in head.split(b"\r\n")[0]:
            return b"HTTP " + head.split(b"\r\n")[0]
        payload = init_packet()
        mask = os.urandom(4)
        s.sendall(bytes([0x82, 0x80 | len(payload)]) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
        raw = read_some(s)
        if len(raw) < 2 or raw[0] != 0x82:
            return b"FRAME " + raw[:8]
        n = raw[1] & 0x7F
        return raw[2 : 2 + n]


def mysql_setup(container: str, user: str, create: bool) -> None:
    """Creates (or drops) the verity_smoke database with the server's own schema file, through the mariadb client
    inside the throwaway container (docker exec; the password goes in the environment, not the command line)."""
    sql = "DROP DATABASE IF EXISTS verity_smoke;"
    if create:
        schema = (Path(__file__).resolve().parents[1] / "sql" / "schema.mysql.sql").read_text(encoding="utf-8")
        sql += "CREATE DATABASE verity_smoke DEFAULT CHARACTER SET latin1; USE verity_smoke;\n" + schema
    env = dict(os.environ)
    env["MYSQL_PWD"] = os.environ.get("VERITY_DB_PASSWORD", "")
    kwargs = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    r = subprocess.run(["docker", "exec", "-i", "-e", "MYSQL_PWD", container, "mariadb", f"-u{user}"],
                       input=sql.encode(), capture_output=True, env=env, **kwargs)
    if r.returncode != 0:
        raise SystemExit("mysql setup failed: " + r.stderr.decode(errors="replace"))


def listening_pid(port: int) -> int | None:
    if os.name != "nt":
        return None
    out = subprocess.run(
        ["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW
    ).stdout
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[3] == "LISTENING" and parts[1].endswith(f":{port}"):
            return int(parts[4])
    return None


class Server:
    def __init__(self, exe: Path, root: Path, env: dict[str, str], config: Path | None = None):
        args = [str(exe), "--root", str(root), "--forbid-port", str(FORBIDDEN)]
        if config:
            args += ["--config", str(config)]
        full_env = {k: v for k, v in os.environ.items() if not k.startswith("VERITY_") or k == "VERITY_DB_PASSWORD"}
        full_env.update(env)
        kwargs: dict = {}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
        self.proc = subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=full_env, **kwargs
        )
        self.log: list[str] = []

    def wait_for(self, text: str, timeout: float = 60) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            line = self.proc.stderr.readline().decode(errors="replace")
            if not line:
                return False
            self.log.append(line.rstrip())
            if text in line:
                return True
        return False

    def command(self, line: str) -> str:
        self.proc.stdin.write((line + "\n").encode())
        self.proc.stdin.flush()
        return self.proc.stdout.readline().decode(errors="replace").rstrip()

    def stop(self) -> int:
        try:
            self.proc.stdin.write(b"shutdown\n")
            self.proc.stdin.flush()
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            return self.proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.proc.kill()  # our own PID only
            return self.proc.wait()

    def finish(self, timeout: float = 60) -> tuple[int, str]:
        try:
            _, err = self.proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            _, err = self.proc.communicate()
        return self.proc.returncode, err.decode(errors="replace")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True, type=Path)
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--mysql", help="HOST:PORT of a throwaway MariaDB/MySQL server for the mysql backend run")
    ap.add_argument("--mysql-container", help="the docker container of that server (for creating the schema)")
    a = ap.parse_args()
    failures = 0
    taken: set[int] = set()

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'} {name}{(': ' + detail) if detail and not ok else ''}")
        failures += 0 if ok else 1

    base = {
        "VERITY_NETWORK_TCP_BIND": "127.0.0.1",
        "VERITY_NETWORK_WS_BIND": "127.0.0.1",
        "VERITY_DATABASE_SQLITE_PATH": "data/endless_db.sqlite",
    }
    runs = [(True, True, None), (True, False, None), (False, True, None)]
    if a.mysql:
        runs.append((True, True, a.mysql))
    for tcp_on, ws_on, mysql in runs:
        name = "+".join(n for n, on in (("tcp", tcp_on), ("ws", ws_on)) if on) + (" on mysql" if mysql else "")
        tcp_port, ws_port = free_port(taken), free_port(taken)
        env = dict(base)
        env.update(
            {
                "VERITY_NETWORK_TCP_ENABLED": "on" if tcp_on else "off",
                "VERITY_NETWORK_TCP_PORT": str(tcp_port),
                "VERITY_NETWORK_WS_ENABLED": "on" if ws_on else "off",
                "VERITY_NETWORK_WS_PORT": str(ws_port),
                "VERITY_NETWORK_WS_PATH": "/eo",
            }
        )
        db_line = "database: sqlite data/endless_db.sqlite"
        if mysql:
            host, port = mysql.rsplit(":", 1)
            user = os.environ.get("VERITY_DATABASE_MYSQL_USER", "root")
            mysql_setup(a.mysql_container, user, create=True)
            env.update({"VERITY_DATABASE_BACKEND": "mysql", "VERITY_DATABASE_MYSQL_HOST": host,
                        "VERITY_DATABASE_MYSQL_PORT": port, "VERITY_DATABASE_MYSQL_USER": user,
                        "VERITY_DATABASE_MYSQL_DATABASE": "verity_smoke"})
            db_line = f"database: mysql {user}@{host}:{port}/verity_smoke"
        server = Server(a.exe, a.root, env)
        try:
            up = server.wait_for("listening:")
            check(f"{name}: starts", up, "\n".join(server.log))
            if not up:
                continue
            for port, on in ((tcp_port, tcp_on), (ws_port, ws_on)):
                pid = listening_pid(port)
                if on:
                    check(f"{name}: port {port} is ours", pid in (None, server.proc.pid), f"pid {pid}")
                else:
                    check(f"{name}: port {port} closed", pid is None, f"pid {pid}")
            tcp_reply = tcp_init(tcp_port) if tcp_on else b""
            ws_reply = ws_init(ws_port, "/eo") if ws_on else b""
            if tcp_on:
                check(f"{name}: tcp init reply", len(tcp_reply) > 4 and tcp_reply[2:4] == b"\xff\xff", tcp_reply.hex())
            if ws_on:
                check(f"{name}: ws init reply", len(ws_reply) > 4 and ws_reply[2:4] == b"\xff\xff", ws_reply.hex())
                check(f"{name}: ws other path refused", ws_init(ws_port, "/").startswith(b"HTTP"))
            if tcp_on and ws_on:
                check(f"{name}: same reply layout", tcp_reply[:4] == ws_reply[:4] and len(tcp_reply) == len(ws_reply))
            status = server.command("status")
            want = []
            if tcp_on:
                want.append(f"tcp 127.0.0.1:{tcp_port}")
            if ws_on:
                want.append(f"ws 127.0.0.1:{ws_port}/eo")
            want.append(db_line)
            line = status + " | " + server.proc.stdout.readline().decode(errors="replace").rstrip()
            check(f"{name}: status names listeners and database", all(w in line for w in want), line)
            password = os.environ.get("VERITY_DB_PASSWORD", "")
            if mysql and password:
                check(f"{name}: password never shown", password not in line and
                      all(password not in entry for entry in server.log))
        finally:
            code = server.stop()
            check(f"{name}: stops cleanly", code == 0, f"exit {code}")
            if mysql:
                mysql_setup(a.mysql_container, user, create=False)

    # Bad settings: the server stops before listening, with the documented message and exit code.
    port = free_port(taken)
    # argon2id on a database without the password_hash column: a copy of the folder's without it (verity-dbtool init
    # makes a new database with the column)
    no_column = a.root / "data" / "smoke_no_password_hash.sqlite"
    shutil.copyfile(a.root / "data" / "endless_db.sqlite", no_column)
    con = sqlite3.connect(str(no_column))
    try:
        if "password_hash" in [row[1] for row in con.execute("PRAGMA table_info(endl_accounts)")]:
            con.execute("ALTER TABLE endl_accounts DROP COLUMN password_hash")
            con.commit()
    finally:
        con.close()
    cases = [
        ("both listeners off", {"VERITY_NETWORK_TCP_ENABLED": "off", "VERITY_NETWORK_WS_ENABLED": "off"}, 2,
         "nothing to listen on"),
        ("port clash", {"VERITY_NETWORK_TCP_PORT": str(port), "VERITY_NETWORK_WS_PORT": str(port)}, 2,
         f"tcp_port and ws_port are both {port}"),
        ("forbidden port", {"VERITY_NETWORK_WS_PORT": str(FORBIDDEN)}, 2, f"ws_port {FORBIDDEN} is in forbid_ports"),
        ("forbidden tcp port", {"VERITY_NETWORK_TCP_PORT": str(FORBIDDEN)}, 2,
         f"tcp_port {FORBIDDEN} is in forbid_ports"),
        ("bad value", {"VERITY_NETWORK_WS_ENABLED": "maybe"}, 2, "VERITY_NETWORK_WS_ENABLED: expected on or off"),
        ("no database", {"VERITY_DATABASE_SQLITE_PATH": "data/missing.sqlite"}, 2, "does not exist"),
        ("bad argon2id parameter", {"VERITY_SECURITY_MEMORY_KIB": "1024"}, 2,
         "[security] memory_kib must be from 8192 to 1048576, got 1024"),
        ("argon2id without the column", {"VERITY_SECURITY_PASSWORD_HASH": "argon2id",
                                         "VERITY_DATABASE_SQLITE_PATH": f"data/{no_column.name}"}, 2,
         "needs the password_hash column; add it with: verity-dbtool upgrade-schema"),
    ]
    for name, extra, want_code, want_text in cases:
        env = dict(base)
        env.update({"VERITY_NETWORK_TCP_PORT": str(free_port(taken)), "VERITY_NETWORK_WS_PORT": str(free_port(taken))})
        env.update(extra)
        code, err = Server(a.exe, a.root, env).finish()
        check(f"bad settings, {name}: exit {want_code} with message", code == want_code and want_text in err,
              f"exit {code}: {err.strip()}")
    no_column.unlink(missing_ok=True)

    # A port already taken by another listener: the server says so and stops (as the original's Terminate did).
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen()
        busy = holder.getsockname()[1]
        env = dict(base)
        env.update({"VERITY_NETWORK_TCP_PORT": str(busy), "VERITY_NETWORK_WS_PORT": str(free_port(taken))})
        code, err = Server(a.exe, a.root, env).finish()
        check("port in use: exit 3 with message", code == 3 and f"cannot listen: tcp 127.0.0.1:{busy}" in err,
              f"exit {code}: {err.strip()}")

    print(f"{failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
