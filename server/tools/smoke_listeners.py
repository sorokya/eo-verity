"""The test server the migration tests start (tests/migration): free_port and Server, a verity-server on 127.0.0.1
with --forbid-port 8078, its log read until a line, its console, its stop. The listener smoke test itself is
`verity-flow listeners`.

Priority: a test server runs at BelowNormal on Windows, as the play watchdog starts the play server, while the
tool that drives it stays at Idle. At Idle a busy machine starves the server: its replies come seconds late and a
fixed wait for a reply fails for no fault of the code. BelowNormal still yields to every normal program. Elsewhere
the server keeps the driver's niceness: an unprivileged process cannot lower it.
"""

from __future__ import annotations

import os
import socket
import subprocess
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
