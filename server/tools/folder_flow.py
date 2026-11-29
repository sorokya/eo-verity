"""A server folder without data/, logs/ and cache/, as a fresh clone or a new Docker volume has it: verity-dbtool init
makes data/ for the database (before, it failed with "cannot create"), and the server makes logs/ and cache/ and
starts (before, the original's first write to logs/boot.log faulted, and the process ended with code 3 and no
message; without cache/ every write of the kill counts failed, and the shut-down ended with code 1).

    python -I server/tools/folder_flow.py --exe <verity-server> --dbtool <verity-dbtool> --root <server folder>

The run copies <root> to a temporary folder without data/ and logs/, and makes its SQLite database there with
verity-dbtool init; listeners on 127.0.0.1 only, on proved-free high ports (never 8078), at below-normal CPU priority
(smoke_listeners.Server). Exit code 0 when every check passes.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from smoke_listeners import Server, free_port  # noqa: E402

failures: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        failures.append(what)


def without_logs(a) -> None:
    with tempfile.TemporaryDirectory(prefix="verity_folder_", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp) / "root"
        shutil.copytree(a.root, root, ignore=shutil.ignore_patterns("data", "logs", "cache"))
        check(not (root / "logs").exists() and not (root / "data").exists() and not (root / "cache").exists(),
              "the copy has no data, logs or cache folder")
        tool = subprocess.run([str(a.dbtool), "init", str(root / "data" / "folder.sqlite")], capture_output=True,
                              text=True)
        check(tool.returncode == 0 and (root / "data" / "folder.sqlite").is_file(),
              f"verity-dbtool init makes data/ and the database in it ({tool.returncode}: {tool.stderr.strip()})")
        tcp = free_port(set())
        ws = free_port({tcp})
        server = Server(a.exe, root, {
            "VERITY_NETWORK_TCP_BIND": "127.0.0.1", "VERITY_NETWORK_WS_BIND": "127.0.0.1",
            "VERITY_NETWORK_TCP_PORT": str(tcp), "VERITY_NETWORK_WS_PORT": str(ws),
            "VERITY_DATABASE_SQLITE_PATH": "data/folder.sqlite",
        })
        try:
            listening = server.wait_for("listening:")
            check(listening, "the server starts and listens (" + " | ".join(server.log[-3:]) + ")")
            check((root / "logs" / "boot.log").is_file(), "it made logs/ and wrote logs/boot.log there")
            check((root / "cache").is_dir(), "it made cache/")
            time.sleep(3)  # the kill counts are written every second or two
        finally:
            code = server.stop()
        check(code == 0, f"it stops with code 0 ({code})")
        errors = [line for line in server.log if "Cannot create file" in line]
        check(not errors, f"no write to cache/ failed ({errors[:2]})")
        check((root / "cache" / "kills.chk").is_file(), "the kill counts were written to cache/kills.chk")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True, type=Path)
    ap.add_argument("--dbtool", required=True, type=Path)
    ap.add_argument("--root", required=True, type=Path)
    without_logs(ap.parse_args())
    print("folder_flow: " + ("OK" if not failures else f"{len(failures)} check(s) failed"), flush=True)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
