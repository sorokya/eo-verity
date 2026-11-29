"""World fixtures for the world import (docs/server/EOSERV_IMPORT.md 10.1): a stand-in 0.0.28 GameServer folder and
an EOSERV (or etheos) server's world, written by the tests. Nothing here comes from the licensed game data: every
record is made up, laid out as the original's loaders and EOSERV's eodata.cpp read it, like the server tests' authored
world (tests/server/world/WorldData.h).

  python -I tests/tools/import_fixtures/world.py OUT   writes OUT/base (the GameServer folder), OUT/eoserv and
                                                       OUT/reoserv
  python -I tests/tools/import_fixtures/world.py --quest-goldens
                                                       writes the golden quests again from what the import makes of
                                                       the fixture quests (only for a change made on purpose)
"""

import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# The quests, made up for the tests in EOSERV's .eqf language (one per class the import gives), and what the import
# makes of them: the golden translations the database import's quest test loads (EOSERV_IMPORT.md 14.3, W3 and D3).
QUESTS = os.path.join(HERE, "..", "..", "fixtures", "import", "quests")
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "client", "tools"))

from worldimport import eo, pubs  # noqa: E402

KIND_FIXED = {"eif": 58, "enf": 39, "esf": 51, "ecf": 14}


def record(kind: str, name: bytes, fields: dict = None, shout: bytes = b"") -> bytes:
    """One record: its name (and shout), then the fixed bytes, every field 0 except `fields` (offset -> (value,
    width), 0-based in the fixed bytes)."""
    fixed = bytearray(eo.encode(0, 1) * KIND_FIXED[kind])
    for offset, (value, width) in (fields or {}).items():
        fixed[offset:offset + width] = eo.encode(value, width)
    if kind == "esf":
        return eo.encode(len(name), 1) + eo.encode(len(shout), 1) + name + shout + bytes(fixed)
    return eo.encode(len(name), 1) + name + bytes(fixed)


def header(kind: str, count: int, version: int = 1, rid=(7, 9)) -> bytes:
    return kind.upper().encode() + eo.encode(rid[0], 2) + eo.encode(rid[1], 2) + eo.encode(count, 2) + eo.encode(
        version, 1)


def write_pub(folder: str, file_name: str, kind: str, records: list, per_file: int = 0, version: int = 1) -> None:
    """A pub as EOSERV keeps it: one file, or (per_file) parts of that many records, each with the same header."""
    os.makedirs(folder, exist_ok=True)
    head = header(kind, len(records), version)
    if not per_file:
        chunks = [records]
    else:
        chunks = [records[i:i + per_file] for i in range(0, max(len(records), 1), per_file)]
    at = file_name.find("001")
    for number, chunk in enumerate(chunks, start=1):
        name = file_name if number == 1 else file_name[:at] + f"{number:03d}" + file_name[at + 3:]
        with open(os.path.join(folder, name), "wb") as handle:
            handle.write(head + b"".join(chunk))


def emf(width: int = 10, height: int = 10, npcs=()) -> bytes:
    """A map as Mapcontrol.cpp LoadMap reads it (WorldData.cpp EncodeMap): the 46-byte header, the npc spawns
    (x, y, npc), no keys, chests, special tiles or warps."""
    n = eo.encode
    head = bytearray(n(0, 1) * 46)
    head[0:3] = b"EMF"
    head[3:5] = n(1, 2)
    head[5:7] = n(1, 2)
    head[37:38] = n(width - 1, 1)
    head[38:39] = n(height - 1, 1)
    head[42:43] = n(1, 1)
    out = bytes(head) + n(len(npcs), 1)
    for x, y, npc in npcs:
        out += n(x, 1) + n(y, 1) + n(npc, 2) + n(7, 1) + n(1, 2) + n(1, 1)
    return out + n(0, 1) + n(0, 1) + n(0, 1) + n(0, 1)


def npc(name: bytes, npc_type: int = 0, vendor: int = 0) -> bytes:
    return record("enf", name, {pubs.ENF_TYPE[0]: (npc_type, 2), pubs.ENF_VENDOR[0]: (vendor, 2)})


def write_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(text.encode("latin-1"))


# The original's pub/dbb001.ebf when no board holds a post (Msgboardcontrol.cpp, BuildBoardData): eight lengths of
# 3 in EncodeNumber's four bytes, then eight boards of no post (a count of 0, then the break byte). verity-dbtool's
# --boards-to replaces only this file, so the base holds it, as a 0.0.28 GameServer folder does.
EMPTY_BOARDS = bytes([4, 254, 254, 254]) * 8 + bytes([1, 254, 255]) * 8


def make_base(folder: str) -> None:
    """The stand-in 0.0.28 GameServer folder: config/server.ini and news.ini, its own pubs and server pubs, three
    maps, a quest and the files the import never writes (pub/dbb001.ebf, config/serial.ini), and the empty cache/
    folder the original's holds (the server writes its kill and player caches there). verity-server starts on what
    the import makes of it (tests/migration/)."""
    os.makedirs(os.path.join(folder, "cache"), exist_ok=True)
    write_text(os.path.join(folder, "config", "server.ini"),
               "servername=Base Server\r\nport=8090\r\nmaxplayers=100\r\nmaxmaps=3\r\nmaxquests=250\r\n"
               "joinmessage=Welcome to the base\r\nstartmap=1\r\nstartx=1\r\nstarty=1\r\n")
    write_text(os.path.join(folder, "config", "news.ini"), "base news one\r\nbase news two\r\n")
    write_text(os.path.join(folder, "config", "serial.ini"), "serial=base\r\n")
    pub = os.path.join(folder, "pub")
    write_pub(pub, "dat001.eif", "eif", [record("eif", f"Base item {i}".encode()) for i in range(1, 4)])
    write_pub(pub, "dat002.eif", "eif", [record("eif", b"Stale part")])
    write_pub(pub, "dtn001.enf", "enf", [npc(b"Base npc")])
    write_pub(pub, "dsl001.esf", "esf", [record("esf", b"Base spell", shout=b"base!")])
    write_pub(pub, "dat001.ecf", "ecf", [record("ecf", b"Base class")])
    for name, magic in (("dts001.esf", b"ESF"), ("dsm001.emf", b"EMF"), ("din001.eid", b"EID"),
                        ("dtd001.edf", b"EDF"), ("ttd001.etf", b"ETF")):
        with open(os.path.join(pub, name), "wb") as handle:
            handle.write(magic + b"base")
    with open(os.path.join(pub, "dbb001.ebf"), "wb") as handle:
        handle.write(EMPTY_BOARDS)
    os.makedirs(os.path.join(folder, "maps"), exist_ok=True)
    for map_id in (1, 2, 3):
        with open(os.path.join(folder, "maps", f"{map_id:05d}.emf"), "wb") as handle:
            handle.write(emf(5, 5))
    write_text(os.path.join(folder, "quests", "00001.txt"), "Main\r\n{\r\nquestname \"Base\"\r\nversion 1\r\n}\r\n")


# The EOSERV world: 1,000 items (two parts of 900 and 100 in the original's layout), npcs of every kind the import
# reads, spells, classes, maps 1 and 2 (3 is missing), and an INI file of each kind with the line forms EOSERV reads.
ITEMS = 1000
NPCS = [  # (name, type, vendor)
    (b"Rat", 1, 0),
    (b"Potion seller", pubs.NPC_SHOP, 3),
    (b"Smith", pubs.NPC_SHOP, 5),
    (b"Wise man", pubs.NPC_SKILLS, 2),
    (b"Innkeeper Aeven", pubs.NPC_INN, 3),
    (b"Innkeeper Newb", pubs.NPC_INN, 1),
    (b"Innkeeper Lost", pubs.NPC_INN, 0),
    (b"Goat", 1, 0),
    (b"Old man", pubs.NPC_QUEST, 1),  # quest NPCs: talking to one starts the quest numbered by its vendor id
    (b"Farmer", pubs.NPC_QUEST, 2),
    (b"Guard", pubs.NPC_QUEST, 3),
    (b"Hermit", pubs.NPC_QUEST, 4),
    (b"Scribe", pubs.NPC_QUEST, 6),
    (b"Hunter", pubs.NPC_QUEST, 7),
]


def copy_quests(folder: str, rename: dict = None) -> None:
    """The source quests into `folder` (a server's quest folder), under the names `rename` gives."""
    os.makedirs(folder, exist_ok=True)
    source = os.path.join(QUESTS, "source")
    for name in sorted(os.listdir(source)):
        shutil.copyfile(os.path.join(source, name), os.path.join(folder, (rename or {}).get(name, name)))


def eoserv_config(kind: str) -> dict:
    """The source's config files: config.ini includes config/*.ini, and a config_local file overrides one key."""
    files = {
        "config.ini": "# EOSERV settings\nINCLUDE = ./config/server.ini\nINCLUDE = ./config/files.ini\n"
                      "INCLUDE = ./config/misc.ini\nINCLUDE_NOWARN = ./config_local/server.ini\n"
                      "INCLUDE_NOWARN = ./config_local/missing.ini\n",
        "config/server.ini": "Host = 0.0.0.0\nPort = 8079\nMaxPlayers = 150\nMaxConnections = 300\n"
                             "PasswordSalt = not-for-the-report\nTimedSave = 5m\n",
        "config_local/server.ini": "MaxPlayers = 175\n",
        "config/files.ini": "EIF = ./data/pub/dat001.eif\nENF = ./data/pub/dtn001.enf\nESF = ./data/pub/dsl001.esf\n"
                            "ECF = ./data/pub/dat001.ecf\nAutoSplitPubFiles = yes\nMaps = 3\n",
        "config/misc.ini": "StartMap = 2\nStartX = 4\nStartY = 5\nJailMap = 2\nJailX = 1\nJailY = 1\n"
                           "MaxShopBuy = 250\nDropRateMode = 3\n",
    }
    if kind == "etheos":
        files["config/files.ini"] += "SpeechFile = ./data/speech.ini\n"
    return files


SHOPS = """# Shop information
Version = 2
3.name = Potion Shop
3.trade = 2,100,50, 3,200,100, 4, 20000000, 10
3.craft = 4,2,5,3,1,0,0,0,0
5.name=  Smithy
5.trade = 7,1k,500
"""
SKILLS = """Version = 2
2.name = Anundo Skill Master
2.learn = 3,2000,5,2,7,0,0,0,0,12,4,0,0,0, 4,9000000000,300,0,0,0,0,0,0,0,0,0,0,0
"""
DROPS = """# NPC drop information
1 = 2,3,4,0.5, 1,1,10,100
8 = 5,1,1,60, 6,1,1,60
2 = 1,1,1
"""
HOMES = """Version = 2
newbland.name = Wanderer
newbland.location = 1, 3,4
newbland.innkeeper = 1
newbland.question1 = Is this the start?
newbland.answer1 = yes
aeven.name = Aeven
aeven.location = 2,5,6
aeven.innkeeper = 3
aeven.question1 = Q1
aeven.answer1 = A1
aeven.question2 = Q2
aeven.answer2 = A2
aeven.question3 = Q3
aeven.answer3 = A3
camp.name = Camp
camp.location = 2,1,1
level.0 = newbland
level.10 = aeven
level.20 = camp
"""
NEWS = "Welcome to the source server!\nFirst news\n\n# not a comment\nSecond news\n"


def make_eoserv(folder: str, kind: str = "eoserv") -> None:
    """An EOSERV (or etheos) server folder with the world above."""
    for rel, text in eoserv_config(kind).items():
        write_text(os.path.join(folder, rel), text)
    data = os.path.join(folder, "data")
    pub = os.path.join(data, "pub")
    items = [record("eif", f"Item {i}".encode(), {0: (i % 300, 2)}) for i in range(1, ITEMS + 1)]
    write_pub(pub, "dat001.eif", "eif", items, per_file=0)
    write_pub(pub, "dtn001.enf", "enf", [npc(name, t, v) for name, t, v in NPCS], per_file=5)
    write_pub(pub, "dsl001.esf", "esf", [record("esf", f"Spell {i}".encode(), {0: (i, 2)}, f"shout {i}".encode())
                                         for i in range(1, 6)])
    write_pub(pub, "dat001.ecf", "ecf", [record("ecf", f"Class {i}".encode()) for i in range(1, 4)] +
              [record("ecf", b"eof")], version=0)
    for map_id in (1, 2):
        os.makedirs(os.path.join(data, "maps"), exist_ok=True)
        with open(os.path.join(data, "maps", f"{map_id:05d}.emf"), "wb") as handle:
            handle.write(emf(8, 8, [(1, 1, 1)]))
    write_text(os.path.join(data, "shops.ini"), SHOPS)
    write_text(os.path.join(data, "skills.ini"), SKILLS)
    write_text(os.path.join(data, "drops.ini"), DROPS)
    write_text(os.path.join(data, "home.ini"), HOMES + ("race.0 = aeven\naeven.sleep = 2,7,7\n"
                                                        if kind == "etheos" else ""))
    write_text(os.path.join(data, "news.txt"), NEWS)
    write_text(os.path.join(data, "arenas.ini"), "# arenas\nenabled = yes\narena1.map = 2\n")
    write_text(os.path.join(data, "formulas.ini"), "# formulas\n")
    copy_quests(os.path.join(data, "quests"))
    if kind == "etheos":
        write_text(os.path.join(data, "speech.ini"), "8.frequency = 60s\n8.chance = 90%\n8.speech.1 = Beh\n")


# The REOSERV world: the same client pubs as single files, the server pubs in the original's byte layout (eolib's)
# with their records in REOSERV's order (any order: it finds them by behaviour id), maps named as REOSERV loads them,
# UTF-8 text, and its Config.toml and RON files.
REOSERV_TOML = """# made up for the tests, in REOSERV's Config.toml layout
[server]
host = "0.0.0.0"
port = "8077"
max_connections = 300
max_players = 120
generate_pub = false
min_version = "0.0.28"
max_version = "0.3.29"

[database]
driver = "sqlite"
password = "not-for-the-report"

[sln]
enabled = false
server_name = "Café Reo"

[new_character]
spawn_map = 2
spawn_x = 6
spawn_y = 7
spawn_direction = 0
home = "Wanderer"

[jail]
map = 2
x = 1
y = 2

[world]
drop_distance = 2
exp_multiplier = 1

[combat]
weapon_ranges = [
  { weapon = 297, range = 5, arrows = true },
]
"""
REOSERV_NEWS = "Welcome to Reo ★\r\nFirst news, café\r\nSecond news\r\n"


def reoserv_server_pubs() -> dict:
    """The five server pubs, in REOSERV's order: shops and inns not by vendor id, the default inn with id 0."""
    from worldimport import serverpubs as sp  # noqa: PLC0415

    return {
        sp.SHOPS: sp.write_shops([sp.Shop(5, b"Smithy", trades=[sp.Trade(7, 1000, 500, 200)]),
                                  sp.Shop(3, b"Potion Shop", trades=[sp.Trade(2, 100, 50, 10)],
                                          crafts=[sp.Craft(4, [(2, 5), (3, 1), (0, 0), (0, 0)])])]),
        sp.MASTERS: sp.write_masters([sp.Master(2, b"Anundo", skills=[sp.Skill(3, 5, 2, 2000, [0, 0, 0, 0],
                                                                                [12, 4, 0, 0, 0, 0])])]),
        sp.INNS: sp.write_inns([sp.Inn(3, b"Aeven", (2, 5, 6), (2, 7, 7), questions=[b"Q1", b"Q2", b"Q3"],
                                       answers=[b"A1", b"A2", b"A3"]),
                                sp.Inn(0, b"Wanderer", (1, 3, 4), (1, 3, 4), 1, (2, 5, 6)),
                                sp.Inn(0, b"Camp", (2, 1, 1), (2, 1, 1))]),
        sp.DROPS: sp.write_drops({1: [sp.Drop(1, 1, 10, 32000), sp.Drop(2, 3, 4, 320)],
                                  8: [sp.Drop(5, 1, 1, 6400)]}),
        sp.TALK: sp.write_talk([sp.Talk(8, 90, [b"Beh", b"Behhh"])]),
    }


def reoserv_json_pubs(pub: str) -> None:
    """The same world as REOSERV's JSON pubs (generate_pub = true): a file a record, under data/pub/<kind>/, with
    the drops and npc talk in the npcs' files ([R] src/utils/load_*_file.rs, load_json)."""
    from worldimport import serverpubs as sp  # noqa: PLC0415

    server = reoserv_server_pubs()

    def put(kind: str, number: int, value: dict) -> None:
        os.makedirs(os.path.join(pub, kind), exist_ok=True)
        with open(os.path.join(pub, kind, f"{number:05d}.json"), "wb") as handle:
            handle.write(json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8"))

    for i in range(1, ITEMS + 1):
        put("items", i, {"name": f"Item {i}", "graphic_id": i % 300})
    drops = dict(sp.read_drops(server[sp.DROPS], eolib=True))
    talk = {t.npc: t for t in sp.read_talk(server[sp.TALK], eolib=True)}
    for i, (name, npc_type, vendor) in enumerate(NPCS, start=1):
        put("npcs", i, {"name": name.decode("latin-1"), "type": npc_type, "behavior_id": vendor,
                        "drops": [{"item_id": d.item, "min_amount": d.min_amount, "max_amount": d.max_amount,
                                   "rate": d.rate} for d in drops.get(i, [])],
                        "talk_rate": talk[i].rate if i in talk else 0,
                        "talk_messages": [{"message": m.decode("latin-1")} for m in talk[i].messages] if i in talk
                        else []})
    for i in range(1, 6):
        put("spells", i, {"name": f"Spell {i}", "chant": f"shout {i}", "icon_id": i})
    for i in range(1, 4):
        put("classes", i, {"name": f"Class {i}"})
    for i, shop in enumerate(sp.read_shops(server[sp.SHOPS], eolib=True), start=1):
        put("shops", i, {"behavior_id": shop.vendor, "name": shop.name.decode("latin-1"),
                         "trades": [{"item_id": t.item, "buy_price": t.buy, "sell_price": t.sell,
                                     "max_amount": t.max_amount} for t in shop.trades],
                         "crafts": [{"itemId": c.item, "ingredients": [{"item_id": item, "amount": amount}
                                                                       for item, amount in c.ingredients]}
                                    for c in shop.crafts]})
    for i, master in enumerate(sp.read_masters(server[sp.MASTERS], eolib=True), start=1):
        put("skill_masters", i, {"behavior_id": master.vendor, "name": master.name.decode("latin-1"),
                                 "skills": [dict({"id": k.spell, "level_requirement": k.level_req,
                                                  "class_requirement": k.class_req, "price": k.price,
                                                  "skill_requirements": k.spell_reqs},
                                                 **{f"{stat}_requirement": value for stat, value in
                                                    zip(("str", "int", "wis", "agi", "con", "cha"), k.stat_reqs)})
                                            for k in master.skills]})
    for i, inn in enumerate(sp.read_inns(server[sp.INNS], eolib=True), start=1):
        value = {"behavior_id": inn.vendor, "name": inn.name.decode("latin-1"),
                 "alternate_spawn_enabled": inn.alternate_level > 0,
                 "questions": [{"question": q.decode("latin-1"), "answer": a.decode("latin-1")}
                               for q, a in zip(inn.questions, inn.answers)]}
        for prefix, place in (("spawn", inn.spawn), ("sleep", inn.sleep), ("alternate_spawn", inn.alternate)):
            value.update({f"{prefix}_map": place[0], f"{prefix}_x": place[1], f"{prefix}_y": place[2]})
        put("inns", i, value)


def make_reoserv(folder: str, json_pubs: bool = False) -> None:
    """A REOSERV server folder with the world above; with json_pubs, its pubs as JSON (generate_pub = true)."""
    os.makedirs(os.path.join(folder, "config"), exist_ok=True)
    with open(os.path.join(folder, "config", "Config.toml"), "wb") as handle:
        toml = REOSERV_TOML.replace("generate_pub = false", "generate_pub = true") if json_pubs else REOSERV_TOML
        handle.write(toml.encode("utf-8"))
    for name in ("Arenas.ron", "Formulas.ron", "GlobalDrops.ron", "Commands.ron"):
        write_text(os.path.join(folder, "config", name), "(\n)\n")
    write_text(os.path.join(folder, "config", "lang", "en.ron"), "(\n)\n")
    data = os.path.join(folder, "data")
    pub = os.path.join(data, "pub")
    if json_pubs:
        reoserv_json_pubs(pub)
    else:
        items = [record("eif", f"Item {i}".encode(), {0: (i % 300, 2)}) for i in range(1, ITEMS + 1)]
        write_pub(pub, "dat001.eif", "eif", items)
        write_pub(pub, "dtn001.enf", "enf", [npc(name, t, v) for name, t, v in NPCS])
        write_pub(pub, "dsl001.esf", "esf", [record("esf", f"Spell {i}".encode(), {0: (i, 2)},
                                                    f"shout {i}".encode()) for i in range(1, 6)])
        write_pub(pub, "dat001.ecf", "ecf", [record("ecf", f"Class {i}".encode()) for i in range(1, 4)])
        for name, payload in reoserv_server_pubs().items():
            with open(os.path.join(pub, name), "wb") as handle:
                handle.write(payload)
    os.makedirs(os.path.join(data, "maps"), exist_ok=True)
    for name in ("00001.emf", "00002.emf", "5.emf"):
        with open(os.path.join(data, "maps", name), "wb") as handle:
            handle.write(emf(8, 8, [(1, 1, 1)]))
    with open(os.path.join(data, "news.txt"), "wb") as handle:
        handle.write(REOSERV_NEWS.encode("utf-8"))
    copy_quests(os.path.join(data, "quests"), {"00007.eqf": "7.eqf"})  # REOSERV reads any number as the name


def quest_expectations(world) -> dict:
    """What the database import's quest test (D3) expects of each fixture quest, from an import's results: its
    class, and for a translated one its file, id, version, state indexes and kill counter slots (world-map.json's
    entry), or the reason it is not."""
    out = {}
    for name, result in sorted(world.quest_results.items()):
        entry = {"class": result.cls}
        if result.cls == "untranslatable":
            entry["reason"] = result.reason
        else:
            quest = world.quest_map[str(int(name[:5]))]
            entry.update(file=f"translated/{quest['id']:05d}.txt", id=quest["id"], version=quest["version"],
                         states=quest["states"], counters=quest["counters"])
            if result.differences:
                entry["differences"] = result.differences
        out[name] = entry
    return out


def write_quest_goldens() -> None:
    """tests/fixtures/import/quests/translated/ and expected.json, from an import of the EOSERV fixture world."""
    import tempfile  # noqa: PLC0415

    from worldimport.eoserv import WorldImport  # noqa: PLC0415
    from worldimport.report import Report  # noqa: PLC0415

    with tempfile.TemporaryDirectory(prefix="quest-goldens-") as tmp:
        make_base(os.path.join(tmp, "base"))
        make_eoserv(os.path.join(tmp, "eoserv"))
        world = WorldImport("eoserv", os.path.join(tmp, "eoserv"), os.path.join(tmp, "base"),
                            Report("verity-worldtool import", "golden", "import"))
        world.convert()
        translated = os.path.join(QUESTS, "translated")
        shutil.rmtree(translated, ignore_errors=True)
        os.makedirs(translated)
        for rel, data in world.files.items():
            if rel.startswith("quests/"):
                with open(os.path.join(translated, rel[len("quests/"):]), "wb") as handle:
                    handle.write(data)
        expected = {"about": "The fixture quests (source/, EOSERV's .eqf), what verity-worldtool import makes of "
                             "each (translated/, the original's quests/NNNNN.txt, CR LF), and each one's class, "
                             "state indexes and counter slots as import/world-map.json gives them. Written by "
                             "tests/tools/import_fixtures/world.py --quest-goldens; tests/tools/test_worldtool.py "
                             "checks the import still makes exactly these.",
                    "quests": quest_expectations(world)}
        with open(os.path.join(QUESTS, "expected.json"), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(expected, indent=2) + "\n")


def main(argv) -> int:
    if argv[1:] == ["--quest-goldens"]:
        write_quest_goldens()
        return 0
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    make_base(os.path.join(argv[1], "base"))
    make_eoserv(os.path.join(argv[1], "eoserv"))
    make_reoserv(os.path.join(argv[1], "reoserv"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
