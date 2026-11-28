"""Marks in docs/server/features_status.tsv the FEATURES.md rows that a matched lockstep replay drives.

    python -I server/tools/replay_coverage.py [--oracle <oracle-out>] [--report] runA2_v3 runC_v3 ...

Name only runs that oracle_replay.py has just matched: every byte of the server's answers then equals the
original's, so each packet handler a client packet of the run reached, and each `#`/`$` chat command it sent, is
trace-confirmed. Database callback rows (D:) count when the run has a dbresult of that query type; L:Startup,
L:Init and L:Disconnect when the run loads its maps, receives an init and closes a connection; T:Npc_Tick when the
run's tick records carry the RNG state (every firing's draws, the NPC acts included, are then checked); T:Game_Tick
when it has a seed record (srand runs only in Connection_Ping, which Game_Tick calls); T:Logins_Tick when a client
connects from an address other than 127.0.0.1 (the address guard and its countdown); T:Players_Tick when a walk or
attack comes within 300 ms of the socket's last one (it is queued, and Players::Tick runs it); L:Shutdown when the
server sends Server_Shutdown's SYSTEM/CLOSE "r" (the replay then also checks the exit and the flushed cache). The status
written is `replay:<run>` (the first run named that reaches the row); rows already marked keep their status.

--report writes nothing: it prints, per run, the rows it reaches that no earlier run named reaches, then the rest.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eoproto as eo  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
FEATURES = REPO / "docs/server/FEATURES.md"
STATUS = REPO / "docs/server/features_status.tsv"
INIT = (255, 255)


def enum(path: Path, prefix: str) -> dict[int, str]:
    text = path.read_text(encoding="utf-8")
    return {int(v): n for n, v in re.findall(rf"\b({prefix}[A-Za-z0-9_]+) = (\d+)", text)}


def client_packets(trace: Path):
    """(family, action, data, sock, ms) of every client packet after the init, per socket, in order."""
    multiples: dict[int, int] = {}
    for line in trace.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r.get("ev") == "connect":
            multiples.pop(r["sock"], None)  # handles are reused: a new connection has new multiples
            continue
        if r.get("ev") not in ("in", "out") or "hex" not in r:
            continue
        raw = bytes.fromhex(r["hex"])
        while len(raw) >= 2:
            size = eo.dec_number(raw[:2])
            pkt, raw = raw[2:2 + size], raw[2 + size:]
            if r["ev"] == "out" and r["sock"] not in multiples and pkt[:2] == bytes(INIT) and len(pkt) > 6:
                multiples[r["sock"]] = pkt[6]  # the client's multiple, from the init reply
            elif r["ev"] == "in" and r["sock"] in multiples and pkt[:2] != bytes(INIT):
                plain = eo.deinterleave(multiples[r["sock"]], eo.flip(pkt))
                if len(plain) >= 3:
                    yield plain[1], plain[0], plain[3:], r["sock"], r["ms"]


def reached(trace: Path, rows: list[str], families: dict[int, str], actions: dict[int, str],
            queries: dict[int, str]) -> set[str]:
    keys: set[str] = set()
    last_action: dict[int, float] = {}
    for family, action, data, sock, ms in client_packets(trace):
        fam = families.get(family, "")
        act = actions.get(action, "")
        if fam in ("OP_MOVE", "OP_ATTACK"):
            # an action within 300 ms of the socket's last one is queued, and Players::Tick runs it later
            if ms - last_action.get(sock, -1e9) < 300:
                keys.add("T:Players_Tick")
            last_action[sock] = ms
        text = data.split(b"\xff")[0].decode("latin-1")
        word = text.split(" ")[0] if text[:1] in ("#", "$") else ""
        for key in rows:
            if key.startswith("H:"):
                _, kf, ka = key.split(":", 2)
                if kf == fam and (ka == "(any)" or act in ka.split("+")):
                    keys.add(key)
            elif key.startswith("C:") and word:
                if word.lower() in [w.strip().lower() for w in key[2:].split("/")]:
                    keys.add(key)
    events: set[str] = set()
    for line in trace.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        ev = r.get("ev")
        events.add(ev)
        if ev == "dbresult" and r.get("query_type") in queries:
            keys.add("D:" + queries[r["query_type"]])
        elif ev == "tick" and "rng" in r:
            events.add("tick_rng")
        elif ev == "connect" and r.get("addr") != "127.0.0.1":
            events.add("guarded_connect")
        elif ev == "out" and "hex" in r:
            plain = eo.flip(bytes.fromhex(r["hex"])[2:])
            if len(plain) == 3 and set(plain) == {14, 35, ord("r")}:
                events.add("shutdown")  # Server_Shutdown's SYSTEM/CLOSE "r": the window was closed
    for ev, key in (("mapload", "L:Startup"), ("in", "L:Init"), ("disconnect", "L:Disconnect"),
                    ("tick_rng", "T:Npc_Tick"), ("seed", "T:Game_Tick"), ("guarded_connect", "T:Logins_Tick"),
                    ("shutdown", "L:Shutdown")):
        if ev in events:
            keys.add(key)
    # Timed systems whose packets only a session built for them shows (oracle-out README, "Coverage runs E, F, G"):
    # the door answering again after Door_Tick closed it, the chest refilled by Chest_Tick, the hp/tp/quake maps and
    # the arena launch, the wedding ceremony's steps.
    for name, session_rows in SESSION_ROWS.items():
        if any(trace.parent.glob(f"s[0-9]*_{name}.jsonl")):
            keys.update(session_rows)
    # files the replay compares at the end: the chat logs, and (a run made with its own RefreshTime, replayed with
    # --status-tsv) the endl_server row
    if any((trace.parent / "server_logs").glob("chat*.log")):
        keys.add("L:ChatLog")
    if (trace.parent / "server_logs" / "server.ini_used").is_file() and (
            trace.parent / "endl_server_at_end.tsv").is_file():
        keys.add("T:Status_Tick")
    return keys & set(rows)


SESSION_ROWS = {
    "chest_door_board_jukebox": ("T:Door_Tick", "T:Chest_Tick"),
    "map_effects_arena": ("T:Effect_Tick", "T:Event_Tick"),
    "marriage_wedding": ("T:Wedding_Tick",),
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--oracle", type=Path, default=REPO.parent / "oracle-out")
    ap.add_argument("--report", action="store_true", help="print the rows each run adds; write nothing")
    ap.add_argument("runs", nargs="+")
    a = ap.parse_args()
    families = enum(REPO / "server/src/game/Playercommand.h", "OP_")
    actions = enum(REPO / "server/src/game/Packets.h", "AC_")
    queries = enum(REPO / "server/src/game/Mysqltask.h", "DbQueryType_")
    rows = re.findall(r"^\| ([HCDTL]:[^|]+?) \|", FEATURES.read_text(encoding="utf-8"), re.M)
    status: dict[str, str] = {}
    lines = STATUS.read_text(encoding="utf-8").splitlines() if STATUS.exists() else []
    for line in lines:
        if line and not line.startswith("#"):
            key, value = line.split("\t", 1)
            status[key] = value
    for run in a.runs:
        keys = reached(a.oracle / "runs" / run / "full_trace.jsonl", rows, families, actions, queries)
        new = sorted(k for k in keys if k not in status)
        for k in new:
            status[k] = f"replay:{run}"
        if a.report:
            print(f"{run}: +{len(new)}")
            for k in new:
                print(f"  {k}")
    if a.report:
        left = [k for k in rows if k not in status]
        print(f"not reached: {len(left)} of {len(rows)}")
        for k in left:
            print(f"  {k}")
        return 0
    header = "# key<TAB>status. Keys come from FEATURES.md. Missing key = untested."
    out = [header] + [f"{k}\t{v}" for k, v in sorted(status.items())]
    STATUS.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(status)} of {len(rows)} rows have a status")
    return 0


if __name__ == "__main__":
    sys.exit(main())
