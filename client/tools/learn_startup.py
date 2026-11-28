"""Writes client/tools/startup-assets.json from a measured session: what the original asked for, in order, before its
menu and from the menu into the game (client/tools/assets.py turns each stage into one start-up pack).

Usage: python -I client/tools/learn_startup.py [--version 0.3.29k] out/e2e-items/ld-cold-noprefetch-marks.json

The session is tests/e2e/flows/loading.steps (0.3.29K: k-loading.steps), cold and without the idle prefetch, so every
read the game makes is logged (the page's verityAskedLog: path, bitmap id or null, time); its marks "menu" and
"in-game" end the two stages. A read already in an earlier stage is not repeated. --version 0.3.29k writes
client/tools/startup-assets-0.3.29k.json, the list assets.py --version 0.3.29k reads.
"""

import json
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
VERSIONS = ("0.0.28", "0.3.29k")
STAGES = (("menu", "menu"), ("game", "in-game"))


def out_file(version):
    name = "startup-assets.json" if version == "0.0.28" else f"startup-assets-{version}.json"
    return os.path.join(REPO, "client", "tools", name)


def main():
    args = sys.argv[1:]
    version = "0.0.28"
    if len(args) == 3 and args[0] == "--version" and args[1] in VERSIONS:
        version = args[1]
        args = args[2:]
    if len(args) != 1:
        sys.exit(__doc__)
    with open(args[0], encoding="utf-8") as handle:
        session = json.load(handle)
    asked = session.get("asked")
    if not asked:
        sys.exit("the session has no asked log (an older page?)")
    ends = {mark["name"]: mark["at"] for mark in session["marks"]}
    seen = set()
    stages = {}
    begin = float("-inf")
    for stage, mark in STAGES:
        end = ends[mark]
        items = []
        for path, bitmap_id, at, *_ in asked:  # a row may carry more (the time the read was answered)
            key = (path, bitmap_id)
            if begin <= at < end and key not in seen:
                seen.add(key)
                items.append([path, bitmap_id])
        stages[stage] = items
        begin = end
    with open(out_file(version), "w", encoding="utf-8", newline="\n") as handle:
        handle.write('{"stages": {\n')
        for number, (stage, items) in enumerate(stages.items()):
            rows = ",\n".join(f"  {json.dumps(item)}" for item in items)
            handle.write(f' "{stage}": [\n{rows}\n ]{"," if number + 1 < len(stages) else ""}\n')
        handle.write("}}\n")
    print(", ".join(f"{stage}: {len(items)}" for stage, items in stages.items()))


if __name__ == "__main__":
    main()
