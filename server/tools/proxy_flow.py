"""The original's per-address rules behind a proxy ([network] trusted_proxies, docs/server/CONFIG.md), on a live
server: Logins::HandleAddress lets an address other than 127.0.0.1 connect once per 12 of the game's "seconds",
each 100 game ticks: 18.75 s at the default tick_ms of 15.625, the rate the original ran at (SEMANTICS.md S-TIMER).
With 127.0.0.1 as the trusted proxy, the rule must apply per forwarded client address, not per proxy.

    python -I server/tools/proxy_flow.py --exe <verity-server> --root <server folder>

Listeners on 127.0.0.1 only, proved-free high ports (never 8078), below-normal CPU priority (smoke_listeners.Server).
Expected behaviour derived from Logins.cpp, not yet trace-confirmed.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eoproto as eo  # noqa: E402
from smoke_listeners import FORBIDDEN, Server, free_port  # noqa: E402


def proxy_v1(source: str) -> bytes:
    return f"PROXY TCP4 {source} 127.0.0.1 51234 8078\r\n".encode()


def connects(open_session) -> bool:
    try:
        s = open_session()
        s.init()
        s.close()
        return True
    except (ConnectionError, OSError):
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True, type=Path)
    ap.add_argument("--root", required=True, type=Path)
    a = ap.parse_args()
    assert FORBIDDEN == 8078
    tcp = free_port(set())
    ws = free_port({tcp})
    env = {
        "VERITY_NETWORK_TCP_BIND": "127.0.0.1", "VERITY_NETWORK_WS_BIND": "127.0.0.1",
        "VERITY_NETWORK_TCP_PORT": str(tcp), "VERITY_NETWORK_WS_PORT": str(ws),
        "VERITY_NETWORK_TRUSTED_PROXIES": "127.0.0.1", "VERITY_NETWORK_TCP_PROXY_PROTOCOL": "v1",
        "VERITY_SERVER_LOG_LEVEL": "debug",
    }
    failures = 0

    def check(name: str, ok: bool) -> None:
        nonlocal failures
        failures += 0 if ok else 1
        print(("PASS " if ok else "FAIL ") + name)

    def via_ws(client: str | None):
        return lambda: eo.Session.websocket("127.0.0.1", ws, headers={"X-Forwarded-For": client} if client else None)

    def via_tcp(client: str):
        return lambda: eo.Session.tcp("127.0.0.1", tcp, preface=proxy_v1(client))

    server = Server(a.exe, a.root, env)
    try:
        if not server.wait_for("listening:"):
            print("server did not start:\n" + "\n".join(server.log))
            return 1
        check("ws, client A: accepted", connects(via_ws("203.0.113.5")))
        check("ws, client A again within 12 s: refused (the original's guard, per client)",
              not connects(via_ws("203.0.113.5")))
        check("ws, client B through the same proxy: accepted", connects(via_ws("203.0.113.6")))
        check("ws, a client's own spoofed hop is skipped: client B again, refused",
              not connects(via_ws("10.9.9.9, 203.0.113.6")))
        check("tcp PROXY v1, client C: accepted", connects(via_tcp("198.51.100.7")))
        check("tcp PROXY v1, client C again: refused", not connects(via_tcp("198.51.100.7")))
        check("ws without a header: the proxy itself (127.0.0.1, exempt): accepted", connects(via_ws(None)))
        check("ws without a header, again: accepted", connects(via_ws(None)))
        time.sleep(25)
        check("ws, client A after the guard ran out: accepted again", connects(via_ws("203.0.113.5")))
    finally:
        code = server.stop()
    log = "\n".join(server.log) + server.proc.stderr.read().decode(errors="replace")
    check("debug log names the forwarded client", "ws client 203.0.113.5 (via proxy 127.0.0.1)" in log)
    check("debug log names the PROXY client", "tcp client 198.51.100.7 (PROXY header from 127.0.0.1)" in log)
    check("no log line carries a password or a hash", "argon2id$" not in log)
    check("server exits 0", code == 0)
    print(f"{failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
