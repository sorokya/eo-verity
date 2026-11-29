"""The import of a REOSERV world (EOSERV_IMPORT.md 5 and 7.2; step W2).

REOSERV keeps its settings in config/Config.toml and its world under data/: the client pubs as single files
(data/pub/dat001.eif, dtn001.enf, dsl001.esf, dat001.ecf), the maps as data/maps/NNNNN.emf, news.txt, quests/, and
the five server pubs in the original's own byte layout (dts001.esf, dsm001.emf, din001.eid, dtd001.edf, ttd001.etf),
or in the older serv_*.epf files, which REOSERV reads first when they are there ([R] src/utils/load_*_file.rs).

What differs from the original, and how the import makes up for it:
  shops, skill masters, inns  REOSERV finds a record by its behaviour id; the original by its position, the NPC's
                              vendor id - 1. The records are laid out again by vendor id, as the EOSERV import does.
  inns, homes                 a character's home is an inn's name; new characters get Config.toml's
                              new_character.home, which becomes the default inn (record 0).
  drops                       REOSERV rolls each drop on its own, rarest first, and gives the first that hits
                              ([R] src/map/map/utils/attack_npc_replies.rs get_drop); the original rolls once over
                              the summed rates. Each drop's rate becomes REOSERV's chance of giving exactly that drop,
                              so the odds stay as they were.
  trades                      a trade's max amount over 100 is cut to 100: the original bans a player who buys more
                              at once.
  text                        REOSERV's text is UTF-8; the original's is Windows-1252 (3.1).
  quests                      the same .eqf language as EOSERV's, translated the same way (quests.py); REOSERV
                              loads any data/quests/N.eqf whose name before the dot is a number.
  pubs                        the binary files, or with generate_pub = true the JSON REOSERV builds them from at
                              start-up (reoserv_json.py), every pub, client and server.
The RON files have no counterpart.
"""

import math
import os
import re
import struct

try:
    import tomllib
except ImportError:  # Python 3.10: only the REOSERV import needs it
    tomllib = None

from . import eo, pubs, reoserv_json, serverpubs
from .eoserv import DROP_TOTAL, MAX_BUY_AT_ONCE, SourceError, WorldImport, amount_share

CLIENT_PUBS = (("eif", "dat001.eif"), ("enf", "dtn001.enf"), ("esf", "dsl001.esf"), ("ecf", "dat001.ecf"))
# REOSERV's older server pub files, read before the original's names when they are there.
EPF = {"shops": "serv_shops.epf", "masters": "serv_trainers.epf", "inns": "serv_inns.epf", "drops": "serv_drops.epf",
       "talk": "serv_chats.epf"}
# Config.toml keys the import carries, or reads to carry something; [database] is the database import's.
CARRIED = {"server.port", "server.max_players", "server.max_connections", "server.generate_pub", "server.min_version",
           "server.max_version", "sln.server_name", "new_character.spawn_map", "new_character.spawn_x",
           "new_character.spawn_y", "new_character.home", "jail.map", "jail.x", "jail.y"}
ROLLS = 64001  # rand_range(0..64000): eolib's range includes its end ([L] eolib-rs src/rng.rs:222-229)
RON_LOSSES = {"arenas.ron": ("arenas_not_carried", "arenas"), "formulas.ron": ("formulas_not_carried", "formulas")}


def flatten(table: dict, prefix: str = "") -> dict:
    """Config.toml as "section.key" -> value; an array of tables stays one key."""
    out = {}
    for key, value in table.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            out.update(flatten(value, name + "."))
        else:
            out[name] = value
    return out


def f32(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", value))[0]


class _Cursor:
    """eolib's EoReader over a file: numbers and strings in order; past the end a number is 0 and a string empty."""

    def __init__(self, data: bytes):
        self.data = data
        self.at = 0

    def take(self, length: int) -> bytes:
        piece = self.data[self.at:self.at + length]
        self.at += length
        return piece

    def num(self, width: int) -> int:
        return eo.decode(self.take(width))

    def text(self) -> bytes:
        return self.take(self.num(1))


def _epf(data: bytes, magic: bytes):
    """An .epf file's records cursor and count: the magic, two shorts, the count, a char ([R] load_pub)."""
    if data[:3] != magic:
        return None, 0
    c = _Cursor(data)
    c.take(3)
    c.num(2)
    c.num(2)
    count = c.num(2)
    c.num(1)
    return c, count


def read_epf_shops(data: bytes):
    c, count = _epf(data, b"ESF")
    if c is None:
        return None
    shops = []
    for _ in range(count):
        shop = serverpubs.Shop(c.num(2), c.text(), c.num(2), c.num(2), c.num(1))
        trades, crafts = c.num(2), c.num(1)
        shop.trades = [serverpubs.Trade(c.num(2), c.num(3), c.num(3), c.num(1)) for _ in range(trades)]
        shop.crafts = [serverpubs.Craft(c.num(2), [(c.num(2), c.num(1)) for _ in range(4)]) for _ in range(crafts)]
        shops.append(shop)
    return shops


def read_epf_masters(data: bytes):
    c, count = _epf(data, b"ETF")  # serv_trainers.epf starts ETF ([R] load_skill_master_file.rs)
    if c is None:
        return None
    masters = []
    for _ in range(count):
        master = serverpubs.Master(c.num(2), c.text(), c.num(2), c.num(2), c.num(1))
        for _ in range(c.num(2)):
            master.skills.append(serverpubs.Skill(c.num(2), c.num(2), c.num(1), c.num(3), [c.num(2) for _ in range(4)],
                                                  [c.num(2) for _ in range(6)]))
        masters.append(master)
    return masters


def read_epf_inns(data: bytes):
    """Inns and each one's sleep cost (which the original has no field for)."""
    c, count = _epf(data, b"EID")
    if c is None:
        return None
    inns = []
    for _ in range(count):
        vendor, name = c.num(2), c.text()
        cost = c.num(3)
        sleep = (c.num(2), c.num(1), c.num(1))
        spawn = (c.num(2), c.num(1), c.num(1))
        enabled = c.num(2) != 0
        inn = serverpubs.Inn(vendor, name, spawn, sleep, 1 if enabled else 0, (c.num(2), c.num(1), c.num(1)))
        for i in range(min(c.num(1), 3)):
            inn.questions[i] = c.text()
            inn.answers[i] = c.text()
        inns.append((inn, cost))
    return inns


def read_epf_drops(data: bytes):
    """[(npc id, [Drop])], a record each; the rate is stored in 10,000 and REOSERV reads it as
    floor(rate / 10,000 x 64,000) in f32."""
    c, count = _epf(data, b"EDF")
    if c is None:
        return None
    records = []
    for _ in range(count):
        npc, drops = c.num(2), []
        for _ in range(c.num(2)):
            item, low, high = c.num(2), c.num(3), c.num(3)
            rate = math.floor(f32(f32(f32(float(c.num(2))) / f32(10000.0)) * f32(64000.0)))
            drops.append(serverpubs.Drop(item, low, high, rate))
        records.append((npc, drops))
    return records


def read_drop_records(data: bytes, eolib: bool = True):
    """dtd001.edf as eolib's DropFile reads it: [(npc id, [Drop])], a record each, while any bytes are left."""
    if data[:3] != b"EDF":
        return None
    c = _Cursor(data)
    c.take(3)
    records = []
    while c.at < len(data):
        npc, drops = c.num(2), []
        for _ in range(c.num(2)):
            drops.append(serverpubs.Drop(c.num(2), c.num(3), c.num(3), c.num(2)))
        records.append((npc, drops))
    return records


def read_epf_talk(data: bytes):
    c, count = _epf(data, b"ETF")
    if c is None:
        return None
    talk = []
    for _ in range(count):
        npc = c.num(2)
        c.num(1)
        rate = c.num(1)
        talk.append(serverpubs.Talk(npc, rate, [c.text() for _ in range(c.num(1))]))
    return talk


class ReoservImport(WorldImport):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.pub_folder = os.path.join(self.source, "data", "pub")
        self.json = None  # with generate_pub: what -> REOSERV's records of each server pub, from the JSON

    def _path(self, key: str) -> str:
        return os.path.join(self.source, "data", {"NewsFile": "news.txt", "QuestDir": "quests",
                                                  "MapDir": "maps"}[key])

    def read_text(self, path: str) -> str:
        """REOSERV's text is UTF-8: each character becomes its Windows-1252 byte (as a one-byte character here), and
        one Windows-1252 lacks becomes "?", reported as text_unmappable."""
        with open(path, "rb") as handle:
            text = handle.read().decode("utf-8", errors="replace")
        return self.to_original(text, "text", self._rel(path))

    def to_original(self, text: str, what: str, file: str, key: str = None) -> str:
        data = text.encode("cp1252", errors="replace")
        if data.count(b"?") != text.count("?"):
            self.report.add("text_unmappable", f"{what}: a character Windows-1252 does not have becomes ?", file=file,
                            key=key, field=what)
        return data.decode("latin-1")

    @staticmethod
    def news_line(line: str) -> str:
        """A news.txt line as REOSERV sends it: untrimmed, the line ending gone ([R] enter_game.rs get_news,
        tokio's lines())."""
        return line

    # -- reading --

    def convert(self) -> None:
        r = self.report
        r.source = {"kind": "reoserv", "schema": "reoserv", "engine": "files", "path": self.source}
        path = os.path.join(self.source, "config", "Config.toml")
        if not os.path.isfile(path):
            raise SourceError(f"{self.source}: no REOSERV settings (config/Config.toml)")
        if tomllib is None:
            raise SourceError("reading REOSERV's config/Config.toml needs Python 3.11 or later (tomllib)")
        self.used.add(path)
        try:
            with open(path, "rb") as handle:
                self.settings = flatten(tomllib.loads(handle.read().decode("utf-8")))
        except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
            r.add("source_unreadable", f"config/Config.toml: {error}", file="config/Config.toml")
            return
        self.pubs = {}
        if self.settings.get("server.generate_pub") is True:
            if not self.json_pubs():
                return
        for name, file in CLIENT_PUBS if self.json is None else ():
            path = os.path.join(self.pub_folder, file)
            if not os.path.isfile(path):
                r.add("source_unreadable", f"data/pub/{file} is not there", file=f"data/pub/{file}")
                continue
            try:
                pub = pubs.read_source(pubs.KINDS[name], path)
            except (OSError, pubs.PubError) as error:
                r.add("source_unreadable", str(error), file=self._rel(path))
                continue
            self.used.update(pub.parts_read)
            self.pubs[name] = pub
        if len(self.pubs) < 4:
            return
        enf = self.pubs["enf"]
        self.vendor_ids = {i + 1: enf.field(i, pubs.ENF_VENDOR) for i in range(len(enf.records))}
        self.npc_types = {i + 1: enf.field(i, pubs.ENF_TYPE) for i in range(len(enf.records))}
        self.convert_shops()
        self.convert_skills()
        self.convert_homes()
        self.convert_drops()
        self.convert_talk()
        self.convert_pubs()
        self.convert_maps()
        self.convert_news()
        self.convert_quests()
        self.report_not_carried()
        self.propose_config()
        self.finish()

    def server_pub(self, what: str, name: str, read, read_epf):
        """REOSERV's records of one server pub ([] when it has none), from serv_*.epf when that is there, as REOSERV
        reads it, else from the original's file name; None when the file cannot be read. With generate_pub, the
        records REOSERV builds from the JSON."""
        if self.json is not None:
            return reoserv_json.SERVER[what] + "/", self.json[what]
        for file, reader in ((EPF[what], read_epf), (name, lambda data: read(data, eolib=True))):
            path = os.path.join(self.pub_folder, file)
            if not os.path.isfile(path):
                continue
            self.used.add(path)
            with open(path, "rb") as handle:
                records = reader(handle.read())
            if records is None:
                self.report.add("source_unreadable", f"data/pub/{file} does not start as REOSERV reads it; REOSERV "
                                "does not start with it either", file=f"data/pub/{file}")
            return file, records
        return None, []

    # -- generate_pub: the JSON --

    def json_pubs(self) -> bool:
        """Every pub from data/pub's JSON, as REOSERV builds them at start-up (reoserv_json.py); False, with
        source_unreadable, when REOSERV would stop there."""
        J = reoserv_json
        self.json = {}
        try:
            for kind, (folder, fields) in J.CLIENT.items():
                self.pubs[kind] = self.json_client_pub(kind, folder, fields)
            self.json["shops"] = [self.json_shop(v, f"shops/{n}") for n, v in self.json_files("shops")]
            self.json["masters"] = [self.json_master(v, f"skill_masters/{n}")
                                    for n, v in self.json_files("skill_masters")]
            self.json["inns"] = [self.json_inn(v, f"inns/{n}") for n, v in self.json_files("inns")]
            self.json["drops"], self.json["talk"] = [], []
            for npc, (name, v) in enumerate(self.json_files("npcs"), start=1):  # (1..).zip(glob(...))
                where = f"npcs/{name}"
                drops = [serverpubs.Drop(self.json_number(d, "item_id", 2, where),
                                         self.json_number(d, "min_amount", 3, where),
                                         self.json_number(d, "max_amount", 3, where),
                                         self.json_number(d, "rate", 2, where)) for d in J.array(v, "drops", where)]
                J.eolib_number(len(drops), 2, f"{where}: drops")
                if drops:
                    self.json["drops"].append((npc, drops))
                messages = [self.json_text(m, "message", where) for m in J.array(v, "talk_messages", where)]
                J.eolib_number(len(messages), 1, f"{where}: talk_messages")
                if messages:
                    self.json["talk"].append(serverpubs.Talk(npc, self.json_number(v, "talk_rate", 1, where),
                                                             messages))
        except J.JsonPubError as error:
            self.report.add("source_unreadable", f"data/pub/{error}: REOSERV stops at start-up with it (generate_pub "
                            "= true builds the pubs from this JSON)", file="data/pub")
            return False
        return True

    def json_files(self, folder: str) -> list:
        files = reoserv_json.load_folder(os.path.join(self.pub_folder, folder), folder)
        self.used.update(os.path.join(self.pub_folder, folder, name) for name, _ in files)
        return files

    def json_text(self, value, key: str, where: str) -> bytes:
        text = reoserv_json.text(value, key)
        reoserv_json.utf8_length(text, f"{where}: {key}")
        return self.text(self.to_original(text, key, f"data/pub/{where}", key), key, f"data/pub/{where}", key)

    def json_number(self, value, key: str, width: int, where: str) -> int:
        """A number REOSERV keeps in memory, within the original's field (value_clamped when it is not)."""
        number = reoserv_json.number(value, key, width, where)
        return self.clamp(number, width, key, f"data/pub/{where}", key)

    def json_client_pub(self, kind: str, folder: str, fields: tuple) -> pubs.Pub:
        """A client pub as REOSERV writes it: the records in file order, then "eof", version 0, its rid the checksum
        of the file from the count on."""
        J = reoserv_json
        records = []
        for name, value in self.json_files(folder) + [("eof", {"name": "eof"})]:
            where = f"{folder}/{name}"
            fixed, changed = J.record_fields(value, fields, where)
            for key, item, used in changed:
                self.report.add("value_clamped", f"{key}: {item} is written as {used} (eolib's encoding of the top "
                                "value), as REOSERV sends it", file=f"data/pub/{where}", key=key, field=key,
                                value=item, used=used)
            title = self.json_text(value, "name", where)
            if kind == "esf":
                chant = self.json_text(value, "chant", where)
                records.append(eo.encode(len(title), 1) + eo.encode(len(chant), 1) + title + chant + fixed)
            else:
                records.append(eo.encode(len(title), 1) + title + fixed)
        if len(records) > eo.MAX[2]:
            raise J.JsonPubError(f"{folder}: {len(records)} records, more than a pub's count holds")
        after = eo.encode(len(records), 2) + eo.encode(0, 1)
        rid = J.rid_for(after + b"".join(records))
        if rid is None:
            check = J.cksum(after + b"".join(records))
            rid = (check % 64009, check // 64009 % 64009)
            self.report.add("defaulted", f"{folder}: the checksum does not fit eolib's number (REOSERV stops at "
                            "start-up); the pub's id is made from it another way", file=f"data/pub/{folder}")
        header = pubs.KINDS[kind].magic + eo.encode(rid[0], 2) + eo.encode(rid[1], 2) + after
        return pubs.Pub(pubs.KINDS[kind], header, records, [])

    def json_shop(self, v, where: str) -> serverpubs.Shop:
        J, n = reoserv_json, self.json_number
        trades, crafts = J.array(v, "trades", where), J.array(v, "crafts", where)
        J.eolib_number(len(trades), 2, f"{where}: trades")
        J.eolib_number(len(crafts), 1, f"{where}: crafts")
        shop = serverpubs.Shop(n(v, "behavior_id", 2, where), self.json_text(v, "name", where),
                               n(v, "min_level", 1, where), n(v, "max_level", 1, where),
                               n(v, "class_requirement", 1, where))
        shop.trades = [serverpubs.Trade(n(t, "item_id", 2, where), n(t, "buy_price", 3, where),
                                        n(t, "sell_price", 3, where), n(t, "max_amount", 1, where)) for t in trades]
        shop.crafts = [serverpubs.Craft(n(c, "itemId", 2, where),
                                        [(n(i, "item_id", 2, where), n(i, "amount", 1, where))
                                         for i in J.array(c, "ingredients", where, 4)]) for c in crafts]
        return shop

    def json_master(self, v, where: str) -> serverpubs.Master:
        J, n = reoserv_json, self.json_number
        skills = J.array(v, "skills", where)
        J.eolib_number(len(skills), 2, f"{where}: skills")
        master = serverpubs.Master(n(v, "behavior_id", 2, where), self.json_text(v, "name", where),
                                   n(v, "min_level", 1, where), n(v, "max_level", 1, where),
                                   n(v, "class_requirement", 1, where))
        for s in skills:
            needs = [self.json_number({"v": x}, "v", 2, f"{where}: skill_requirements")
                     for x in J.array(s, "skill_requirements", where, 4)]
            master.skills.append(serverpubs.Skill(
                n(s, "id", 2, where), n(s, "level_requirement", 1, where), n(s, "class_requirement", 1, where),
                n(s, "price", 4, where), needs,
                [n(s, f"{stat}_requirement", 2, where) for stat in ("str", "int", "wis", "agi", "con", "cha")]))
        return master

    def json_inn(self, v, where: str) -> serverpubs.Inn:
        J, n = reoserv_json, self.json_number
        questions = J.array(v, "questions", where, 3)

        def place(prefix: str) -> tuple:
            return n(v, f"{prefix}_map", 2, where), n(v, f"{prefix}_x", 1, where), n(v, f"{prefix}_y", 1, where)

        return serverpubs.Inn(n(v, "behavior_id", 2, where), self.json_text(v, "name", where), place("spawn"),
                              place("sleep"), 1 if J.flag(v, "alternate_spawn_enabled") else 0,
                              place("alternate_spawn"), [self.json_text(q, "question", where) for q in questions],
                              [self.json_text(q, "answer", where) for q in questions])

    def by_vendor(self, what: str, records: list, file: str) -> dict:
        """Records by behaviour (vendor) id; REOSERV takes the first of two with one id, and none has id 0."""
        found = {}
        for record in records:
            self.report.count(what, read=1)
            if record.vendor < 1 or record.vendor in found:
                why = "behaviour id 0, which no NPC of a kind that uses it has" if record.vendor < 1 else \
                    f"a second record for behaviour id {record.vendor}; REOSERV uses the first"
                self.report.add("defaulted", f"{what}: {why}; it is left out", file=file, key=str(record.vendor))
                self.report.count(what, skipped=1)
                continue
            found[record.vendor] = record
            self.report.count(what, written=1)
        return found

    def levels(self, record, file: str, what: str) -> None:
        for field in ("min_level", "max_level", "class_req"):
            where = f"{what} {record.vendor} {field.replace('_', ' ')}"
            setattr(record, field, self.clamp(getattr(record, field), 1, field.replace("_", " "), file, where))

    # -- shops, skill masters --

    def convert_shops(self) -> None:
        file, shops = self.server_pub("shops", serverpubs.SHOPS, serverpubs.read_shops, read_epf_shops)
        shops = self.by_vendor("shops", shops or [], file and f"data/pub/{file}")
        most = 0
        cut = 0
        for shop in shops.values():
            self.levels(shop, f"data/pub/{file}", "shop")
            for trade in shop.trades:
                if trade.max_amount > MAX_BUY_AT_ONCE:
                    most, cut = max(most, trade.max_amount), cut + 1
                    trade.max_amount = MAX_BUY_AT_ONCE
        if cut:
            self.report.add("value_clamped", f"{cut} trade(s) sell up to {most} at once; the original bans a player "
                            f"who buys more than {MAX_BUY_AT_ONCE}, so {MAX_BUY_AT_ONCE} is used",
                            file=f"data/pub/{file}", field="max amount", value=most, used=MAX_BUY_AT_ONCE)
        self.files["pub/" + serverpubs.SHOPS] = serverpubs.write_shops(
            self.by_index(shops, serverpubs.Shop, serverpubs.write_shops))

    def convert_skills(self) -> None:
        file, masters = self.server_pub("masters", serverpubs.MASTERS, serverpubs.read_masters, read_epf_masters)
        masters = self.by_vendor("skills", masters or [], file and f"data/pub/{file}")
        for master in masters.values():
            self.levels(master, f"data/pub/{file}", "skill master")
            for skill in master.skills:
                where = f"skill master {master.vendor} spell {skill.spell}"
                skill.level_req = self.clamp(skill.level_req, 1, "level requirement", f"data/pub/{file}", where)
        self.files["pub/" + serverpubs.MASTERS] = serverpubs.write_masters(
            self.by_index(masters, serverpubs.Master, serverpubs.write_masters))

    # -- inns and homes --

    def convert_homes(self) -> None:
        """Each inn at its innkeeper's vendor id - 1; the default inn (new_character.home) at record 0, as the EOSERV
        import places home.ini's homes (inn_index_conflict for an inn that cannot have its place)."""
        r = self.report
        file, inns = self.server_pub("inns", serverpubs.INNS, serverpubs.read_inns, read_epf_inns)
        where = file and f"data/pub/{file}"
        costs = []
        if inns and isinstance(inns[0], tuple):  # serv_inns.epf: (inn, sleep cost)
            costs = [f"{inn.name.decode('cp1252', 'replace')}: {cost}" for inn, cost in inns if cost]
            inns = [inn for inn, _ in inns]
        inns = inns or []
        if costs:
            r.add("config_not_carried", f"{len(costs)} inn sleep cost(s): the original's sleep has no cost field",
                  file=where, lost=costs)
        default_name = str(self.settings.get("new_character.home", ""))
        default_bytes = self.to_original(default_name, "home", "config/Config.toml",
                                         "new_character.home").encode("latin-1")
        default = next((inn for inn in inns if inn.name == default_bytes), None)
        if default is None:
            r.add("defaulted", f"new_character.home is {default_name!r}, which no inn is: the default inn spawns at "
                  "new_character's spawn point", file="config/Config.toml", key="new_character.home")
        index_of = {}
        taken = {}
        for inn in inns:
            r.count("homes", read=1)
            label = inn.name.decode("cp1252", "replace")
            if inn.vendor < 1:
                continue
            if inn.vendor in taken:
                r.add("inn_index_conflict", f"{label} and {taken[inn.vendor]} both have behaviour id {inn.vendor}; "
                      f"{label} keeps no innkeeper", file=where, key=label)
                continue
            if inn.vendor == 1 and inn is not default:
                r.add("inn_index_conflict", f"{label}'s innkeeper has vendor id 1, whose inn is the default inn "
                      f"(record 0); {label} keeps no innkeeper", file=where, key=label)
                continue
            taken[inn.vendor] = label
            index_of[id(inn)] = inn.vendor - 1
        inn_vendors = [v for n, v in self.vendor_ids.items() if self.npc_types.get(n) == pubs.NPC_INN]
        after = max([i + 1 for i in index_of.values()] + inn_vendors + [1])
        homes = {}
        records = {}
        for inn in inns:
            label = inn.name.decode("cp1252", "replace")
            if label in homes:
                r.add("defaulted", f"a second inn named {label}; REOSERV finds a home by name and takes the first",
                      file=where, key=label)
            placed = id(inn) in index_of  # at its innkeeper's vendor id - 1
            if not placed:
                index_of[id(inn)] = 0 if inn is default else after
                after += inn is not default
            index = index_of[id(inn)]
            inn.vendor = index + 1 if placed else 0
            homes.setdefault(label, index)
            records[index] = inn
            r.count("homes", written=1)
        start = (self.number("new_character.spawn_map", 2), self.number("new_character.spawn_x", 1),
                 self.number("new_character.spawn_y", 1))
        if 0 not in records:
            source = default or serverpubs.Inn(0, b"", start, start)
            records[0] = serverpubs.Inn(0, source.name, source.spawn, source.sleep, source.alternate_level,
                                        source.alternate, list(source.questions), list(source.answers))
        top = max(records)
        spawn = records[0].spawn
        inns = [records.get(i) or serverpubs.Inn(i + 1, b"", spawn, (0, 0, 0)) for i in range(top + 1)]
        self.files["pub/" + serverpubs.INNS] = serverpubs.write_inns(inns)
        self.homes_index = homes

    def number(self, key: str, width: int) -> int:
        value = self.settings.get(key, 0)
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = 0
        return self.clamp(value, width, key, "config/Config.toml", key)

    # -- drops, talk --

    def convert_drops(self) -> None:
        """REOSERV finds an NPC's first drop record (drop_db.npcs.iter().find), sorts its drops by rate and, rarest
        first, rolls rand_range(0..64000) for each, which eolib makes inclusive: 64,001 values, 0 to 64,000
        ([L] src/rng.rs:222-229, the same at 3.2.0, the version REOSERV's Cargo.lock pins). A roll <= rate hits, so
        a drop hits with (rate + 1) / 64,001; then its amount is rand_range(min..max), and an amount of 0 moves on to
        the next drop ([R] get_drop). Drop i therefore comes with its hit chance times the chance that every rarer
        one gave nothing, and that, in 64,000, is what the original's record gets (original_drops)."""
        file, records = self.server_pub("drops", serverpubs.DROPS, read_drop_records, read_epf_drops)
        where = file and f"data/pub/{file}"
        first = {}
        for npc, drops in records or []:
            self.report.count("drops", read=1)
            if npc in first:
                self.report.add("field_dropped", f"npc {npc}: a second drop record ({len(drops)} drop(s): items "
                                f"{', '.join(str(d.item) for d in drops) or 'none'}); REOSERV uses the first, so it is "
                                "left out", file=where, key=str(npc))
                self.report.count("drops", skipped=1)
                continue
            first[npc] = drops
        out = {}
        for npc in sorted(first):
            order = sorted(first[npc], key=lambda d: d.rate)  # stable, as Rust's sort_by_key
            nothing_yet = 1.0
            quotas = []
            for drop in order:
                hit = min(max(drop.rate, 0) + 1, ROLLS) / ROLLS
                gives = hit * amount_share(drop.min_amount, drop.max_amount)
                quotas.append(DROP_TOTAL * gives * nothing_yet)
                nothing_yet *= 1 - gives
            labels = [f"rate {d.rate}" for d in order]
            kept = self.original_drops(npc, order, quotas, labels, where, True)
            if kept:
                out[npc] = kept
                self.report.count("drops", written=1)
        self.files["pub/" + serverpubs.DROPS] = serverpubs.write_drops(out)

    def convert_talk(self) -> None:
        file, talk = self.server_pub("talk", serverpubs.TALK, serverpubs.read_talk, read_epf_talk)
        talk = sorted(talk or [], key=lambda t: t.npc)
        for t in talk:
            t.rate = self.clamp(t.rate, 1, "speech chance", file and f"data/pub/{file}", str(t.npc), high=100)
        self.report.count("speech", read=len(talk), written=len(talk))
        self.files["pub/" + serverpubs.TALK] = serverpubs.write_talk(talk)

    # -- maps, the rest --

    def convert_maps(self) -> None:
        """Every data/maps/N.emf, as REOSERV loads them (a name of digits before the first dot), as maps/NNNNN.emf."""
        folder = self._path("MapDir")
        self.max_map = 0
        names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
        for name in names:
            stem = name.split(".")[0]
            if not name.lower().endswith(".emf") or not stem or not stem.isdigit():
                continue
            self.report.count("maps", read=1)
            map_id = int(stem)
            if map_id < 1 or map_id > eo.MAX[2] or map_id > 99999:
                self.report.add("field_dropped", f"map {map_id}: past the original's map ids; left out",
                                file=f"data/maps/{name}", key=str(map_id))
                self.report.count("maps", skipped=1)
                continue
            path = os.path.join(folder, name)
            self.used.add(path)
            self.copies.append((path, f"maps/{map_id:05d}.emf"))
            self.max_map = max(self.max_map, map_id)
            self.report.count("maps", written=1)
        self.map_count = self.max_map

    def quest_files(self, folder: str) -> tuple:
        """REOSERV loads every data/quests/*.eqf whose name before the first dot parses as a number, the later of
        two with one id winning ([R] src/utils/load_quests.rs: glob order, a HashMap insert)."""
        found, ignored = {}, []
        for name in sorted(os.listdir(folder)):
            if not name.lower().endswith(".eqf"):
                continue
            stem = name.split(".")[0]
            if not re.fullmatch(r"[+-]?[0-9]+", stem) or not -2 ** 31 <= int(stem) < 2 ** 31:
                ignored.append((name, "REOSERV loads only quests whose file name is a number"))
                continue
            quest_id = int(stem)
            if quest_id in found:
                ignored.append((found[quest_id], f"a second file for quest {quest_id}; REOSERV uses {name}"))
            found[quest_id] = name
        return sorted(found.items()), ignored

    def report_not_carried(self) -> None:
        r = self.report
        config = os.path.join(self.source, "config")
        other = []
        for name in sorted(os.listdir(config)):
            path = os.path.join(config, name)
            if name.lower() in RON_LOSSES:
                code, what = RON_LOSSES[name.lower()]
                r.add(code, f"config/{name}: the original's {what} are built in", file=f"config/{name}")
            elif name.lower().endswith(".ron"):
                other.append(f"config/{name}")
            elif os.path.isdir(path):
                other.append(f"config/{name}/")
        if other:
            r.add("config_not_carried", f"{len(other)} REOSERV setting file(s) have no counterpart in the original",
                  file="config", lost=other)
        lost = sorted(k for k in self.settings if k not in CARRIED and not k.startswith("database."))
        if lost:
            r.add("config_not_carried", f"{len(lost)} Config.toml setting(s) have no counterpart in the original's "
                  "server.ini", file="config/Config.toml", lost=lost)
        top = str(self.settings.get("server.max_version", ""))
        if top.startswith("0.3"):
            r.notes.append(f"clients  REOSERV serves clients up to {top}: set [game] clients = 0.0.28, 0.3.29 in "
                           "config/verity.ini to serve them")

    def propose_config(self) -> None:
        s = self.settings
        if "sln.server_name" in s:
            self.proposed["servername"] = self.to_original(str(s["sln.server_name"]), "server name",
                                                           "config/Config.toml", "sln.server_name")
        for key, ini in (("server.port", "port"), ("server.max_players", "maxplayers"),
                         ("server.max_connections", "maxconnections")):
            if key in s:
                try:
                    self.proposed[ini] = str(int(s[key]))
                except (TypeError, ValueError):
                    self.report.add("defaulted", f"{key} is not a number; not proposed", file="config/Config.toml",
                                    key=key)
        self.proposed["maxmaps"] = str(self.max_map)
        if self.settings.get("new_character.spawn_map"):
            self.proposed.update(startmap=str(self.number("new_character.spawn_map", 2)),
                                 startx=str(self.number("new_character.spawn_x", 1)),
                                 starty=str(self.number("new_character.spawn_y", 1)))
        if "jail.map" in s:
            self.proposed.update(jailmap=str(self.number("jail.map", 2)), jailx=str(self.number("jail.x", 1)),
                                 jaily=str(self.number("jail.y", 1)))

