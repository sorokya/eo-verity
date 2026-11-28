"""Writes client/tools/startup-assets.json from a measured session: what the original asked for, in order, before its
menu and from the menu into the game (client/tools/assets.py turns each stage into one start-up pack).

Usage: python -I client/tools/learn_startup.py out/e2e-items/ld-cold-noprefetch-marks.json

The session is tests/e2e/flows/loading.steps, cold and without the idle prefetch, so every read the game makes is
logged (the page's verityAskedLog: path, bitmap id or null, time); its marks "menu" and "in-game" end the two stages.
A read already in an earlier stage is not repeated.
"""

import json
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT = os.path.join(REPO, "client", "tools", "startup-assets.json")
STAGES = (("menu", "menu"), ("game", "in-game"))


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    with open(sys.argv[1], encoding="utf-8") as handle:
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
        for path, bitmap_id, at in asked:
            key = (path, bitmap_id)
            if begin <= at < end and key not in seen:
                seen.add(key)
                items.append([path, bitmap_id])
        stages[stage] = items
        begin = end
    with open(OUT, "w", encoding="utf-8", newline="\n") as handle:
        handle.write('{"stages": {\n')
        for number, (stage, items) in enumerate(stages.items()):
            rows = ",\n".join(f"  {json.dumps(item)}" for item in items)
            handle.write(f' "{stage}": [\n{rows}\n ]{"," if number + 1 < len(stages) else ""}\n')
        handle.write("}}\n")
    print(", ".join(f"{stage}: {len(items)}" for stage, items in stages.items()))


if __name__ == "__main__":
    main()
