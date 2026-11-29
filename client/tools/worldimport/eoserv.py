"""The import of an EOSERV or etheos world (EOSERV_IMPORT.md sections 4, 5 and 8.3; step W1).

The source's own settings name its files (config.ini and what it includes, as EOSERV reads them, with EOSERV's
defaults). Everything is converted in memory first (`convert`), with every issue recorded in the report; only then is
anything written (`write`), into a new folder: a copy of the operator's 0.0.28 GameServer folder (--base) with the
converted world laid over it.

What the original needs and how it is made:
  pub/ client pubs    re-split into 900-record parts (250 for classes), the header copied (pubs.py)
  maps/               copied, NNNNN.emf, maps 1 to Maps
  pub/dts001.esf      shops.ini; a trade's max amount is min(MaxShopBuy, 100), since the original bans a player who
                      buys more than 100 at once [code: Packets.cpp AC_BUY]
  pub/dsm001.emf      skills.ini
  pub/dtd001.edf      drops.ini; odds as DropRateMode 3 gives them: one roll, at most one drop, in proportion
  pub/din001.eid      home.ini; the default inn is record 0; an inn's record is its innkeeper's vendor id - 1
  pub/ttd001.etf      etheos's speech.ini: each NPC's chance and phrases (empty for EOSERV, which has no npc talk)
  config/news.ini     news.txt's news lines (its first line is the welcome message: joinmessage)
  import/world-map.json, import/server.ini.proposed   for the database import, and the operator
  client-overlay/     the client pubs and maps again, byte for byte, for the site (assets.py --overlay)
  quests/NNNNN.txt    each .eqf quest the original can run, translated (quests.py), in place of the base's quests;
                      the rest, and every approximate one, also in quests-source/ as they were
"""

import hashlib
import json
import os
import re
import shutil

from . import eo, pubs, quests, serverpubs
from .eoserv_config import Config, ConfigError, explode, read_file, to_float, to_int
from .owneronly import write_owner_only
from .report import Report

# EOSERV's defaults for the keys the import reads ([E] src/eoserv_config.cpp; etheos's are the same).
DEFAULTS = {
    "EIF": "./data/pub/dat001.eif", "ENF": "./data/pub/dtn001.enf", "ESF": "./data/pub/dsl001.esf",
    "ECF": "./data/pub/dat001.ecf", "NewsFile": "./data/news.txt", "DropsFile": "./data/drops.ini",
    "ShopsFile": "./data/shops.ini", "ArenasFile": "./data/arenas.ini", "FormulasFile": "./data/formulas.ini",
    "HomeFile": "./data/home.ini", "SkillsFile": "./data/skills.ini", "SpeechFile": "./data/speech.ini",
    "MapDir": "./data/maps/", "Maps": "278", "QuestDir": "./data/quests/", "Quests": "0", "StartMap": "0",
    "StartX": "0", "StartY": "0", "JailMap": "76", "JailX": "6", "JailY": "7", "MaxShopBuy": "4",
    "DropRateMode": "3",
}
# The keys the world import carries or reads to carry something.
WORLD_KEYS = {"EIF", "ENF", "ESF", "ECF", "AutoSplitPubFiles", "NewsFile", "DropsFile", "ShopsFile", "ArenasFile",
              "FormulasFile", "HomeFile", "SkillsFile", "SpeechFile", "MapDir", "Maps", "QuestDir", "Quests",
              "ServerName", "Port", "MaxPlayers", "MaxConnections", "StartMap", "StartX", "StartY", "JailMap", "JailX",
              "JailY", "MaxShopBuy", "DropRateMode", "DropRate"}
# The keys the database import reads (verity-dbtool: the database, the password salt): not this report's to list.
DATABASE_KEYS = {"DBType", "DBHost", "DBUser", "DBPass", "DBName", "DBPort", "PasswordSalt", "SeoseCompat",
                 "SeoseCompatKey", "PasswordVersion", "BcryptWorkload"}

MAX_BUY_AT_ONCE = 100  # the original bans a player who buys more than this at once [code: Packets.cpp AC_BUY]
INT_MAX = 2 ** 31 - 1
DROP_TOTAL = 64000  # the original rolls once in 64,000 [code: Npcvalues.cpp GetDrop]


class SourceError(Exception):
    """The source cannot be read as the kind given (exit 5)."""


def _bytes(text: str) -> bytes:
    return text.encode("latin-1")


class WorldImport:
    def __init__(self, kind: str, source: str, base: str, report: Report, quests: str = "translate",
                 write_config: bool = False):
        self.kind = kind  # eoserv or etheos
        self.source = os.path.abspath(source)
        self.base = os.path.abspath(base)
        self.report = report
        self.quests_mode = quests
        self.write_config = write_config
        self.write_port = False  # --write-port: --write-config writes port as well
        self.files = {}  # path in the new folder -> bytes
        self.copies = []  # (source path, path in the new folder)
        self.used = set()  # source files read, for the fingerprint
        self.proposed = {}  # server.ini key -> value (str)
        self.world_map = {}
        self.quest_map = {}  # source quest id (str) -> the world map's entry
        self.quest_results = {}  # source file name -> quests.Translated
        self.map_count = 0

    # -- reading --

    def convert(self) -> None:
        r = self.report
        self.config = Config(self.source)
        try:
            self.config.read("config.ini", True)
        except ConfigError as error:
            raise SourceError(f"{self.source}: no EOSERV settings: {error}")
        self.used.update(os.path.join(self.source, f) for f in self.config.files)
        has_speech = "SpeechFile" in self.config.values or os.path.isfile(self._path("SpeechFile"))
        schema = "etheos-0.7" if has_speech else "eoserv-0.7"
        r.source = {"kind": self.kind, "schema": schema, "engine": "files", "path": self.source}
        if self.kind == "eoserv" and has_speech:
            r.add("schema_unknown", "the source has etheos's speech.ini: run with --source etheos")
            return
        if self.kind == "etheos" and not has_speech:
            r.add("schema_unknown", "the source has no speech.ini (etheos has one): run with --source eoserv")
            return
        self.pubs = {}
        for name, key in (("eif", "EIF"), ("enf", "ENF"), ("esf", "ESF"), ("ecf", "ECF")):
            path = self._path(key)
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
        self.npc_types = {i + 1: self.pubs["enf"].field(i, pubs.ENF_TYPE) for i in range(len(self.pubs["enf"].records))}
        self.convert_homes()
        self.convert_shops()
        self.convert_skills()
        self.convert_drops()
        self.convert_pubs()
        self.convert_maps()
        self.convert_news()
        self.convert_speech()
        self.convert_quests()
        self.report_not_carried()
        self.propose_config()
        self.finish()

    def finish(self) -> None:
        """world-map.json, the proposed server.ini and the source's fingerprint, once the world is converted."""
        r = self.report
        self.report_base_maps()
        self.world_map = {
            "format": 1,
            "source": self.kind,
            "default_home": 0,
            "homes": self.homes_index,
            "quests": self.quest_map,
            "pub_counts": {name: self.real_count(pub) for name, pub in self.pubs.items()},
        }
        self.files["import/world-map.json"] = (json.dumps(self.world_map, indent=2) + "\n").encode("utf-8")
        self.files["import/server.ini.proposed"] = self.proposed_text().encode("latin-1")
        r.source["fingerprint"] = "sha256:" + self.fingerprint()

    def report_base_maps(self) -> None:
        """The new folder's maps/ holds only the source's maps: each base map the source has no counterpart for is
        removed, and named here, so no map of another world stays behind."""
        folder = os.path.join(self.base, "maps")
        names = sorted(n for n in os.listdir(folder) if n.lower().endswith(".emf")) if os.path.isdir(folder) else []
        source = {rel[len("maps/"):].lower() for _, rel in self.copies if rel.startswith("maps/")}
        gone = [n for n in names if n.lower() not in source]
        if gone:
            shown = ", ".join(gone[:10]) + (f" and {len(gone) - 10} more" if len(gone) > 10 else "")
            self.report.add("defaulted", f"{len(gone)} of the base folder's maps have no counterpart in the source "
                            f"and are left out of the new folder: {shown}")

    def _path(self, key: str) -> str:
        return self.config.path(self.config.get(key, DEFAULTS.get(key, "")))

    def _rel(self, path: str) -> str:
        return os.path.relpath(path, self.source).replace(os.sep, "/")

    def _ini(self, key: str):
        """A world INI file named by `key`, or None when it is not there."""
        path = self._path(key)
        if not os.path.isfile(path):
            return None
        config = read_file(self.source, os.path.relpath(path, self.source))
        self.used.update(os.path.join(self.source, f) for f in config.files)
        return config

    def read_text(self, path: str) -> str:
        """A text file of the source, one character a byte: EOSERV's files are the bytes the original takes."""
        with open(path, "rb") as handle:
            return handle.read().decode("latin-1")

    @staticmethod
    def real_count(pub: pubs.Pub) -> int:
        """The records the game has: a version-0 file's trailing "eof" record is not one ([E] eodata.cpp)."""
        count = len(pub.records)
        if count and pub.header[9:10] and eo.decode(pub.header[9:10]) < 1 and pub.name_of(count - 1) == b"eof":
            count -= 1
        return count

    def clamp(self, value: int, width: int, what: str, file: str, key: str = None, low: int = 0, high: int = None):
        """`value` kept within the field the original reads (and at most `high`); a change is value_clamped."""
        top = eo.MAX[width] if high is None else min(high, eo.MAX[width])
        used = min(max(value, low), top)
        if used != value:
            self.report.add("value_clamped", f"{what}: {value} does not fit the original's field; {used} is used",
                            file=file, key=key, field=what, value=value, used=used)
        return used

    def text(self, value: str, what: str, file: str, key: str, limit: int = 252) -> bytes:
        data = _bytes(value)
        if len(data) > limit:
            self.report.add("text_truncated", f"{what}: {len(data)} characters, the original holds {limit}",
                            file=file, key=key, field=what)
            data = data[:limit]
        return data

    # -- vendors --

    def vendor_for(self, npc: int, wanted_type: int, file: str, taken: dict) -> int:
        """Version 1 files name NPC ids: the vendor id the original finds that NPC's record by. An NPC with vendor 0,
        or with one another NPC of the file already took, gets the next free vendor id (in the converted ENF too),
        reported as vendor_id_assigned."""
        if npc not in self.vendor_ids:
            self.report.add("defaulted", f"NPC {npc} is not in the ENF; EOSERV uses no entry for it either", file=file,
                            key=str(npc))
            return 0
        vendor = self.vendor_ids[npc]
        if vendor >= 1 and taken.get(vendor, npc) == npc:
            taken[vendor] = npc
            return vendor
        used = [v for n, v in self.vendor_ids.items() if self.npc_types.get(n) == wanted_type] + list(taken)
        new = max(used + [1]) + 1
        index = npc - 1
        self.pubs["enf"].set_field(index, pubs.ENF_VENDOR, new)
        self.vendor_ids[npc] = new
        taken[new] = npc
        self.report.add("vendor_id_assigned", f"NPC {npc} had vendor id {vendor}; it is given {new}", file=file,
                        npc=npc, vendor=new)
        return new

    # -- shops, skill masters --

    def keyed_entries(self, config: Config) -> dict:
        """The numeric ids an INI file has keys for ("12.name", "12.trade" ...), in file order."""
        ids = {}
        for key in config.values:
            head, dot, _tail = key.partition(".")
            if dot and head.isdigit():
                ids.setdefault(int(head), None)
        return ids

    def by_index(self, entries: dict, make_empty, write) -> list:
        """The records in index order: vendor V at V - 1, an empty record wherever no vendor has one. The loaders
        stop when 9 bytes or fewer are left, so a last record that small (a shop or master with no name and nothing
        to sell or teach) would not be read: it carries nothing, and is left off."""
        records = [entries.get(v) or make_empty(v) for v in range(1, max(entries, default=0) + 1)]
        while records and len(write(records[-1:])) - 3 <= 9:
            records.pop()
        return records

    def convert_shops(self) -> None:
        config = self._ini("ShopsFile")
        if config is None:
            self.files["pub/" + serverpubs.SHOPS] = serverpubs.write_shops([])
            return
        file = config.files[0]
        version = to_int(config.get("Version", "0"))
        max_buy = to_int(self.config.get("MaxShopBuy", DEFAULTS["MaxShopBuy"]))
        max_amount = self.clamp(max_buy, 1, "MaxShopBuy", self.config.where.get("MaxShopBuy", "config.ini"),
                                key="MaxShopBuy", high=MAX_BUY_AT_ONCE)
        shops = {}
        taken = {}
        for key_id in self.keyed_entries(config):
            self.report.count("shops", read=1)
            vendor = key_id if version >= 2 else self.vendor_for(key_id, pubs.NPC_SHOP, file, taken)
            if vendor < 1 or vendor > eo.MAX[2]:
                self.report.count("shops", skipped=1)
                continue
            shop = serverpubs.Shop(vendor, self.text(config.get(f"{key_id}.name", ""), "name", file, f"{key_id}.name"))
            trade = explode(",", config.get(f"{key_id}.trade", ""))
            craft = explode(",", config.get(f"{key_id}.craft", ""))
            if (len(trade) > 1 and len(trade) % 3) or (len(craft) > 1 and len(craft) % 9):
                self.report.add("field_dropped", "the trade or craft list is not whole, so EOSERV skips this shop's "
                                "lists, and so does the import: the shop sells and crafts nothing", file=file,
                                key=str(key_id))
                trade, craft = [], []
            where = f"{key_id}.trade"
            for i in range(0, len(trade) if len(trade) > 1 else 0, 3):
                shop.trades.append(serverpubs.Trade(
                    self.clamp(to_int(trade[i]), 2, "item", file, where),
                    self.clamp(to_int(trade[i + 1]), 3, "buy price", file, where),
                    self.clamp(to_int(trade[i + 2]), 3, "sell price", file, where), max_amount))
            where = f"{key_id}.craft"
            for i in range(0, len(craft) if len(craft) > 1 else 0, 9):
                ingredients = [(self.clamp(to_int(craft[i + 1 + 2 * n]), 2, "ingredient", file, where),
                                self.clamp(to_int(craft[i + 2 + 2 * n]), 1, "ingredient amount", file, where))
                               for n in range(4)]
                shop.crafts.append(serverpubs.Craft(self.clamp(to_int(craft[i]), 2, "item", file, where),
                                                    ingredients))
            if len(shop.trades) > eo.MAX[2] or len(shop.crafts) > eo.MAX[1]:
                self.report.add("value_clamped", "more trades or crafts than the original's counts hold",
                                file=file, key=str(key_id), field="trades", value=len(shop.trades),
                                used=min(len(shop.trades), eo.MAX[2]))
                shop.trades = shop.trades[:eo.MAX[2]]
                shop.crafts = shop.crafts[:eo.MAX[1]]
            shops[vendor] = shop
            self.report.count("shops", written=1)
        self.files["pub/" + serverpubs.SHOPS] = serverpubs.write_shops(
            self.by_index(shops, serverpubs.Shop, serverpubs.write_shops))

    def convert_skills(self) -> None:
        config = self._ini("SkillsFile")
        if config is None:
            self.files["pub/" + serverpubs.MASTERS] = serverpubs.write_masters([])
            return
        file = config.files[0]
        version = to_int(config.get("Version", "0"))
        masters = {}
        taken = {}
        for key_id in self.keyed_entries(config):
            self.report.count("skills", read=1)
            vendor = key_id if version >= 2 else self.vendor_for(key_id, pubs.NPC_SKILLS, file, taken)
            if vendor < 1 or vendor > eo.MAX[2]:
                self.report.count("skills", skipped=1)
                continue
            master = serverpubs.Master(vendor, self.text(config.get(f"{key_id}.name", ""), "name", file,
                                                         f"{key_id}.name"))
            learn = explode(",", config.get(f"{key_id}.learn", ""))
            if len(learn) > 1 and len(learn) % 14:
                self.report.add("field_dropped", "the learn list is not whole, so EOSERV skips it, and so does the "
                                "import: this skill master teaches nothing", file=file, key=str(key_id))
                learn = []
            where = f"{key_id}.learn"
            for i in range(0, len(learn) if len(learn) > 1 else 0, 14):
                v = [to_int(x) for x in learn[i:i + 14]]
                master.skills.append(serverpubs.Skill(
                    self.clamp(v[0], 2, "spell", file, where), self.clamp(v[2], 1, "level", file, where),
                    self.clamp(v[3], 1, "class", file, where), self.clamp(v[1], 4, "cost", file, where, high=INT_MAX),
                    [self.clamp(x, 2, "spell required", file, where) for x in v[4:8]],
                    [self.clamp(x, 2, "stat required", file, where) for x in v[8:14]]))
            masters[vendor] = master
            self.report.count("skills", written=1)
        self.files["pub/" + serverpubs.MASTERS] = serverpubs.write_masters(
            self.by_index(masters, serverpubs.Master, serverpubs.write_masters))

    # -- drops --

    def convert_drops(self) -> None:
        config = self._ini("DropsFile")
        drops = {}
        mode = to_int(self.config.get("DropRateMode", DEFAULTS["DropRateMode"]))
        file = config.files[0] if config else None
        scaled = 0  # npcs whose chances sum over 100%
        for npc in sorted(self.vendor_ids):
            value = config.get(str(npc)) if config else None
            if value is None:
                continue
            self.report.count("drops", read=1)
            parts = explode(",", value)
            if len(parts) <= 1:
                continue
            if len(parts) % 4:
                self.report.add("field_dropped", "the drop list is not whole, so EOSERV skips it, and so does the "
                                "import: this NPC drops nothing", file=file, key=str(npc), lost=value)
                self.report.count("drops", skipped=1)
                continue
            where = str(npc)
            rows = []
            for i in range(0, len(parts), 4):
                rows.append((self.clamp(to_int(parts[i]), 2, "item", file, where),
                             self.clamp(to_int(parts[i + 1]), 3, "min amount", file, where),
                             self.clamp(to_int(parts[i + 2]), 3, "max amount", file, where),
                             max(to_float(parts[i + 3]), 0.0)))
            scaled += sum(row[3] for row in rows) > 100.001
            drops[npc] = self.drop_rates(npc, rows, mode, file)
            self.report.count("drops", written=1)
        if mode in (1, 2) and drops:
            self.report.add("drop_odds_changed", f"DropRateMode {mode}: EOSERV rolled each drop separately, so a kill "
                            "could drop several items; the original picks at most one drop per kill, so an npc's items "
                            "now share one roll: each keeps its chance while they add up to 100% or less, and over "
                            "100% each is scaled down in proportion",
                            file=self.config.where.get("DropRateMode"), key="DropRateMode")
        elif drops:
            # Mode 3 is the original's own roll: once, at most one drop, in proportion. Said once, so the report
            # names the mode it kept.
            how = (f"chances over 100% scaled in proportion for {scaled} npc(s)" if scaled
                   else "no npc's chances sum over 100%, so no scaling was needed")
            self.report.add("drop_odds_kept", f"DropRateMode {mode}: EOSERV's odds kept (one roll, at most one drop "
                            f"per kill, as the original rolls); {how}",
                            file=self.config.where.get("DropRateMode"), key="DropRateMode")
        self.files["pub/" + serverpubs.DROPS] = serverpubs.write_drops(drops)

    def drop_rates(self, npc: int, rows: list, mode: int, file: str) -> list:
        """An npc's drops (item, min, max, chance in %) as the original's records. As DropRateMode 3 rolls them
        ([E] npc.cpp): one roll over max(100, the sum), each drop a share in proportion; a drop whose amount rolls 0
        ([E] util::rand(min, max)) gives nothing (abort_drop)."""
        total = sum(row[3] for row in rows)
        # EOSERV scales only a sum over 100.001% (npc_data.cpp LoadShopDrop); below that the roll is out of 100.
        # Modes 1 and 2 roll each drop on its own, which the original cannot: their chances get mode 3's odds, and
        # convert_drops reports that once for the whole file, not per drop.
        scale = DROP_TOTAL / (total if total > 100.001 else 100.0)
        drops = [serverpubs.Drop(item, low, high, 0) for item, low, high, _ in rows]
        quotas = [chance * scale * amount_share(low, high) for _, low, high, chance in rows]
        labels = [f"{chance}%" for *_, chance in rows]
        return self.original_drops(npc, drops, quotas, labels, file, mode not in (1, 2))

    def original_drops(self, npc: int, drops: list, quotas: list, labels: list, file: str, report: bool) -> list:
        """The original's records for drops whose exact chances, in 64,000, are `quotas` (EOSERV_IMPORT.md 13). The
        original rolls 0 to 63,999 once and gives the first drop whose running sum of rates reaches the roll
        (sum >= roll), and nothing when that drop's min amount is 0 [code: Npcvalues.cpp GetDrop]: so the first drop
        also takes roll 0 (its rate + 1 rolls), a min of 0 becomes 1 (its share of rolling 0 is in the quota), and a
        drop that can never come is left out. The rates are rounded by largest remainder; a chance moved by more than
        1% (relative) is drop_odds_changed when `report`."""
        kept = []
        for drop, quota, label in zip(drops, quotas, labels):
            if quota <= 0:
                self.report.add("defaulted", f"npc {npc} item {drop.item} ({label}) never drops in the source; it is "
                                "left out", file=file, key=str(npc))
                continue
            drop.min_amount = max(drop.min_amount, 1)
            drop.max_amount = max(drop.max_amount, drop.min_amount)
            kept.append((drop, quota, label))
        rates = share_out([quota for _, quota, _ in kept])
        if rates:
            rates[0] -= 1
        for i, ((drop, quota, label), rate) in enumerate(zip(kept, rates)):
            rolls = rate + (1 if i == 0 else 0)
            if report and abs(rolls - quota) / quota > 0.01:
                self.report.add("drop_odds_changed", f"npc {npc} item {drop.item}: {label} is {quota:.4g} rolls in "
                                f"64,000; the original's rate gives {rolls}, more than 1% off", file=file,
                                key=str(npc), value=label, used=rolls)
            drop.rate = self.clamp(rate, 2, "drop rate", file, str(npc))
        return [drop for drop, _, _ in kept]

    # -- homes and inns --

    def convert_homes(self) -> None:
        r = self.report
        config = self._ini("HomeFile")
        file = config.files[0] if config else None
        version = to_int(config.get("Version", "0")) if config else 0
        homes = {}  # home id -> fields, in file order
        tiers = []  # (level, home id), in file order
        races = []
        for key, value in (config.values.items() if config else []):
            parts = explode(".", key)
            if len(parts) < 2:
                continue
            if parts[0] == "level":
                tiers.append((to_int(parts[1]), value))
                homes.setdefault(value, {})
                continue
            if parts[0] == "race" and self.kind == "etheos":
                races.append((parts[1], value))
                homes.setdefault(value, {})
                continue
            homes.setdefault(parts[0], {})[parts[1]] = value
        if races:
            r.add("race_spawns_not_carried", f"{len(races)} race spawn line(s): an inn has one spawn and one "
                  "alternate by level", file=file, lost=[f"race.{race} = {home}" for race, home in races])
        for home_id in homes:
            r.count("homes", read=1)

        def place(home_id: str, field: str):
            fields = homes.get(home_id, {})
            if field not in fields:
                return None
            loc = explode(",", fields[field])
            where = f"{home_id}.{field}"
            return (self.clamp(to_int(loc[0]) if len(loc) >= 1 else 1, 2, "map", file, where),
                    self.clamp(to_int(loc[1]) if len(loc) >= 2 else 0, 1, "x", file, where),
                    self.clamp(to_int(loc[2]) if len(loc) >= 3 else 0, 1, "y", file, where))

        def location(home_id: str):
            return place(home_id, "location") or (1, 0, 0)  # EOSERV's Home(): map 1, 0, 0

        # The default spawn (a character with no home): EOSERV takes the home of the highest level tier at or below
        # the character's level, from homes with no tier (level -1) when no tier is low enough (World::GetHome).
        tiers.sort(key=lambda t: t[0])
        seen = set()
        chain = [t for t in tiers if not (t[1] in seen or seen.add(t[1]))]
        untiered = [h for h in homes if h not in seen]
        lost_tiers = []
        if chain and (chain[0][0] <= 0 or not untiered):
            default_id, alternate = chain[0][1], chain[1] if len(chain) > 1 else None
            lost_tiers = chain[2:]
        elif chain:
            default_id, alternate = untiered[0], chain[0]
            lost_tiers = chain[1:]
            r.add("defaulted", f"the lowest level tier is level {chain[0][0]}; below it EOSERV uses a home with no "
                  f"tier, and {default_id} is taken", file=file)
        elif homes:
            default_id, alternate = next(iter(homes)), None
            r.add("defaulted", f"no level tier: EOSERV picks any home for a character with none; {default_id} is "
                  "taken", file=file)
        else:
            default_id, alternate = None, None
            r.add("defaulted", "no home: the default inn spawns on map 1 at 0, 0, as EOSERV does", file=file)
        if lost_tiers:
            r.add("level_tiers_not_carried", f"{len(lost_tiers)} level tier(s) past the first two: an inn has one "
                  "spawn and one alternate by level", file=file,
                  lost=[f"level.{level} = {home}" for level, home in lost_tiers])

        # Each inn's record: the innkeeper's vendor id - 1.
        taken = {}
        index_of = {}
        for home_id in homes:
            keeper = homes[home_id].get("innkeeper")
            if keeper is None or to_int(keeper) < 1:
                continue
            if version >= 2:
                vendor = to_int(keeper)
            else:
                vendor = self.vendor_for(to_int(keeper), pubs.NPC_INN, file, {})
            if vendor < 1 or vendor > eo.MAX[2]:
                continue
            if vendor in taken:
                r.add("inn_index_conflict", f"{home_id} and {taken[vendor]} both name vendor {vendor} as innkeeper; "
                      f"{home_id} keeps no innkeeper", file=file, key=f"{home_id}.innkeeper")
                continue
            if vendor == 1 and home_id != default_id:
                r.add("inn_index_conflict", f"{home_id}'s innkeeper has vendor id 1, whose inn is the default inn "
                      f"(record 0); {home_id} keeps no innkeeper", file=file, key=f"{home_id}.innkeeper")
                continue
            taken[vendor] = home_id
            index_of[home_id] = vendor - 1
        inn_vendors = [v for n, v in self.vendor_ids.items() if self.npc_types.get(n) == pubs.NPC_INN]
        after = max([i + 1 for i in index_of.values()] + inn_vendors + [1])
        for home_id in homes:
            if home_id == default_id and home_id not in index_of:
                index_of[home_id] = 0
            elif home_id not in index_of:
                index_of[home_id] = after
                after += 1
        default_spawn = location(default_id) if default_id else (1, 0, 0)
        records = {}
        for home_id, index in index_of.items():
            fields = homes[home_id]
            inn = serverpubs.Inn(index + 1 if home_id in taken.values() else 0,
                                 self.text(fields.get("name", home_id), "name", file, f"{home_id}.name"),
                                 location(home_id), place(home_id, "sleep") or location(home_id))
            for n in range(3):
                inn.questions[n] = self.text(fields.get(f"question{n + 1}", ""), "question", file,
                                             f"{home_id}.question{n + 1}")
                inn.answers[n] = self.text(fields.get(f"answer{n + 1}", ""), "answer", file,
                                           f"{home_id}.answer{n + 1}")
            records[index] = inn
            r.count("homes", written=1)
        if 0 not in records:
            name = homes.get(default_id, {}).get("name", default_id or "") if default_id else ""
            records[0] = serverpubs.Inn(0, self.text(name, "name", file, f"{default_id}.name"), default_spawn,
                                        default_spawn)
        if alternate:
            level, alt_id = alternate
            records[0].alternate_level = self.clamp(level, 1, "level", file, f"level.{level}", low=1)
            records[0].alternate = location(alt_id)
        top = max(records)
        inns = [records.get(i) or serverpubs.Inn(i + 1, b"", default_spawn, (0, 0, 0)) for i in range(top + 1)]
        self.files["pub/" + serverpubs.INNS] = serverpubs.write_inns(inns)
        self.homes_index = dict(index_of)

    # -- pubs, maps, news, quests --

    def convert_pubs(self) -> None:
        for name, pub in self.pubs.items():
            self.report.count(name, read=len(pub.records))
            for number, data in enumerate(pubs.split(pub), start=1):
                part = pub.kind.part_name(number)
                self.files["pub/" + part] = data
                if len(data) - pubs.HEADER > pubs.SEND_LIMIT:
                    self.report.add("part_too_large_to_send", f"{len(data) - pubs.HEADER} bytes of records; a client "
                                    "that lacks it cannot be sent it (the site's own copy still works)", file=part)
            self.report.count(name, written=len(pub.records))

    def convert_maps(self) -> None:
        folder = self._path("MapDir")
        count = to_int(self.config.get("Maps", DEFAULTS["Maps"]))
        self.map_count = max(count, 0)
        for map_id in range(1, max(count, 0) + 1):
            name = f"{map_id:05d}.emf"
            path = os.path.join(folder, name)
            self.report.count("maps", read=1)
            if not os.path.isfile(path):
                self.report.add("source_missing", f"Maps = {count}, but the source has no map {map_id}: it is empty in "
                                "the new world", file=self._rel(path), key=str(map_id))
                self.report.count("maps", skipped=1)
                continue
            self.used.add(path)
            self.copies.append((path, "maps/" + name))
            self.report.count("maps", written=1)

    def convert_news(self) -> None:
        path = self._path("NewsFile")
        if not os.path.isfile(path):
            self.report.add("defaulted", "no news file: the base folder's config/news.ini is kept",
                            file=self._rel(path))
            return
        self.used.add(path)
        raw = self.read_text(path).replace("\r\n", "\n")
        # EOSERV sends nine lines: the first as the welcome message, the next eight as news ([E] handlers/Welcome.cpp),
        # each trimmed and padded to two characters. The original sends server.ini's joinmessage in that first place
        # (read in Settings.cpp LoadConfig: ReadIniString("joinmessage", ...); sent in Packets.cpp's Welcome enter-game
        # reply before news_control's 8 lines), and news.ini's first eight lines, after dropping lines of one character
        # or less and lines that start with # (Newscontrol). Only what the original cannot hold is changed: a line it
        # would drop is padded or starts with a space, and a carriage return (a line break to its TStringList) is a
        # space.
        lines = raw.split("\n")
        if raw.endswith("\n"):
            lines.pop()
        lines = [self.news_line(line) for line in lines[:9]]
        for i, line in enumerate(lines):
            if "\r" in line:
                self.report.add("defaulted", f"news line {i + 1} holds a carriage return, which would split it in the "
                                "original; it is a space", file=self._rel(path))
                lines[i] = line.replace("\r", " ")
        if lines and lines[0].lstrip(" =") == "":
            # ReadIniString skips the spaces and = after the key's =, and keeps the old value for an empty one.
            self.report.add("defaulted", "the welcome line is empty, which server.ini cannot hold: the base's "
                            "joinmessage stays", file=self._rel(path))
        elif lines:
            self.proposed["joinmessage"] = lines[0]
        news = []
        for line in lines[1:]:
            line = line.ljust(2)
            if line.startswith("#"):
                self.report.add("defaulted", "a news line starting with # would be dropped by the original; it "
                                "starts with a space", file=self._rel(path))
                line = " " + line
            news.append(line)
        self.files["config/news.ini"] = ("\r\n".join(news) + "\r\n").encode("latin-1") if news else b""
        # The welcome line goes to server.ini's joinmessage, the rest to news.ini: counted apart.
        if lines:
            self.report.count("welcome", read=1, written=1 if "joinmessage" in self.proposed else 0,
                              skipped=0 if "joinmessage" in self.proposed else 1)
        self.report.count("news", read=len(news), written=len(news))

    @staticmethod
    def news_line(line: str) -> str:
        """A news.txt line as EOSERV sends it: trimmed ([E] handlers/Welcome.cpp, util::trim)."""
        return line.strip(" \t\r\n\v\f")

    def convert_speech(self) -> None:
        """etheos's speech.ini as pub/ttd001.etf. etheos tries every `frequency` seconds and speaks when
        rand(0, 1) <= chance ([T] src/npc.cpp, npc_data.cpp); the original's talk timing is fixed and it speaks when
        rate > random(100), so rate = the chance in whole percent [code: Npcvalues.cpp RollTalk]. The phrases are
        id.speech.1, .2 ... up to the first missing one, as etheos reads them."""
        if self.kind != "etheos":
            return
        config = self._ini("SpeechFile")
        if config is None:
            return
        file = config.files[0]
        talk = []
        frequencies = []
        npc_count = len(self.pubs["enf"].records)
        for npc in sorted(self.keyed_entries(config)):
            self.report.count("speech", read=1)
            if f"{npc}.frequency" in config.values:
                frequencies.append(f"{npc}.frequency = {config.values[f'{npc}.frequency']}")
            phrases = []
            while f"{npc}.speech.{len(phrases) + 1}" in config.values:
                n = len(phrases) + 1
                phrases.append(self.text(config.values[f"{npc}.speech.{n}"], "phrase", file, f"{npc}.speech.{n}"))
            if not phrases:
                self.report.count("speech", skipped=1)
                continue
            if npc < 1 or npc > npc_count:
                self.report.add("defaulted", f"NPC {npc} is not in the ENF; etheos has no such NPC to speak either",
                                file=file, key=str(npc))
                self.report.count("speech", skipped=1)
                continue
            chance = to_float(config.get(f"{npc}.chance", "0"))
            rate = self.clamp(int(round(chance * 100)), 1, "speech chance", file, f"{npc}.chance", high=100)
            if len(phrases) > eo.MAX[1]:
                self.report.add("value_clamped", f"{len(phrases)} phrases; the original holds {eo.MAX[1]}", file=file,
                                key=f"{npc}.speech", field="phrases", value=len(phrases), used=eo.MAX[1])
                phrases = phrases[:eo.MAX[1]]
            talk.append(serverpubs.Talk(npc, rate, phrases))
            self.report.count("speech", written=1)
        if frequencies:
            self.report.add("speech_frequency_not_carried", f"{len(frequencies)} NPC speech frequency setting(s): the "
                            "original's talk timing is fixed", file=file, lost=frequencies)
        self.files["pub/" + serverpubs.TALK] = serverpubs.write_talk(talk)

    def quest_files(self, folder: str) -> tuple:
        """The quests the source server loads, [(id, file name)], and the .eqf files it does not, [(file name, why)]:
        EOSERV opens quests/NNNNN.eqf for quests 0 to the highest of Quests and the quest NPCs' vendor ids
        ([E] world.cpp), so a file named otherwise is never read."""
        loaded, ignored = [], []
        for name in sorted(os.listdir(folder)):
            if not name.lower().endswith(".eqf"):
                continue
            if re.fullmatch(r"[0-9]{5}\.eqf", name, re.IGNORECASE):
                loaded.append((int(name[:5]), name))
            else:
                ignored.append((name, f"{self.server_name()} loads only quests named NNNNN.eqf"))
        return loaded, ignored

    def server_name(self) -> str:
        return {"eoserv": "EOSERV", "etheos": "etheos", "reoserv": "REOSERV"}[self.kind]

    def convert_quests(self) -> None:
        """Each source quest translated into the original's language (quests.py), or left out with the reason. The
        world map gets each translated quest's id, version, state indexes and kill counter slots, for the database
        import's progress."""
        folder = self._path("QuestDir")
        if not os.path.isdir(folder):
            return
        loaded, ignored = self.quest_files(folder)
        r = self.report
        for name, why in ignored:
            path = os.path.join(folder, name)
            self.used.add(path)
            self.copies.append((path, "quests-source/" + name))
            r.count("quests", read=1, skipped=1)
            r.quests["untranslatable"] += 1
            r.add("quest_not_carried", f"{why}; copied to quests-source/", file=self._rel(path))
            self.quest_results[name] = quests.Translated("untranslatable", reason=why)
        vendors = {v for n, v in self.vendor_ids.items() if self.npc_types.get(n) == pubs.NPC_QUEST and v >= 1}
        for quest_id, name in loaded:
            path = os.path.join(folder, name)
            rel = self._rel(path)
            self.used.add(path)
            r.count("quests", read=1)
            if self.quests_mode == "skip":
                self.copies.append((path, "quests-source/" + name))
                r.count("quests", skipped=1)
                r.quests["skipped"] += 1
                r.add("quest_not_carried", "not translated (--quests skip); copied to quests-source/", file=rel,
                      key=str(quest_id))
                continue
            result = quests.translate(self.read_text(path), quest_id, self.kind, vendors, self.map_count)
            self.quest_results[name] = result
            r.quests[result.cls] += 1
            if result.cls == "untranslatable":
                self.copies.append((path, "quests-source/" + name))
                r.count("quests", skipped=1)
                r.add("quest_not_carried", f"{result.reason}; copied to quests-source/", file=rel, key=str(quest_id))
                continue
            self.files[f"quests/{quest_id:05d}.txt"] = result.text
            self.quest_map[str(quest_id)] = {"id": quest_id, "version": result.version, "states": result.states,
                                             "counters": result.counters, "source_states": result.source_states}
            r.count("quests", written=1)
            if result.cls == "approximate":
                self.copies.append((path, "quests-source/" + name))
                r.add("quest_approximate", f"translated with {len(result.differences)} difference(s) from "
                      f"{self.server_name()}: " + "; ".join(result.differences) + "; the source is in quests-source/",
                      file=rel, key=str(quest_id))
        if self.quest_map:
            top = max(int(q) for q in self.quest_map)
            self.proposed["maxquests"] = str(max(quests.DEFAULT_MAX_QUESTS, top))

    def report_not_carried(self) -> None:
        r = self.report
        for key, code, what in (("ArenasFile", "arenas_not_carried", "arenas"),
                                ("FormulasFile", "formulas_not_carried", "formulas")):
            config = self._ini(key)
            if config and config.values:
                r.add(code, f"{len(config.values)} {what} setting(s): the original's {what} are built in",
                      file=config.files[0], lost=sorted(config.values))
        lost = sorted(k for k in self.config.values if k not in WORLD_KEYS and k not in DATABASE_KEYS)
        if lost:
            r.add("config_not_carried", f"{len(lost)} setting(s) have no counterpart in the original's server.ini",
                  file="config.ini", lost=lost)

    def propose_config(self) -> None:
        c = self.config
        if "ServerName" in c.values:
            self.proposed["servername"] = c.values["ServerName"]
        for key, ini in (("Port", "port"), ("MaxPlayers", "maxplayers"), ("MaxConnections", "maxconnections")):
            if key in c.values:
                self.proposed[ini] = str(to_int(c.values[key]))
        self.proposed["maxmaps"] = str(to_int(c.get("Maps", DEFAULTS["Maps"])))
        start = to_int(c.get("StartMap", "0"))
        if start > 0:
            self.proposed.update(startmap=str(start), startx=str(to_int(c.get("StartX", "0"))),
                                 starty=str(to_int(c.get("StartY", "0"))))
        self.proposed.update(jailmap=str(to_int(c.get("JailMap", DEFAULTS["JailMap"]))),
                             jailx=str(to_int(c.get("JailX", DEFAULTS["JailX"]))),
                             jaily=str(to_int(c.get("JailY", DEFAULTS["JailY"]))))

    def proposed_text(self) -> str:
        lines = ["# server.ini keys the source server's settings give (verity-worldtool import). maxmaps and",
                 "# maxquests are always written into config/server.ini, since the world needs them; --write-config",
                 "# writes the rest too, all but port (--write-port adds it); without it, copy the ones you want."]
        lines += [f"{key}={value}" for key, value in self.proposed.items()]
        return "\r\n".join(lines) + "\r\n"

    def fingerprint(self) -> str:
        digest = hashlib.sha256()
        for path in sorted(self.used):
            digest.update(os.path.relpath(path, self.source).replace(os.sep, "/").encode("utf-8") + b"\0")
            with open(path, "rb") as handle:
                digest.update(handle.read())
        digest.update(f"\0{self.report.version}\0{self.kind}\0{self.quests_mode}\0{self.write_config}"
                      f"\0{self.write_port}".encode())
        return digest.hexdigest()

    # -- writing --

    def write(self, to: str) -> None:
        """The new folder: a copy of --base, its pub parts and maps replaced by the converted world."""
        shutil.copytree(self.base, to, dirs_exist_ok=True)
        pub_folder = os.path.join(to, "pub")
        os.makedirs(pub_folder, exist_ok=True)
        for kind in pubs.KINDS.values():
            pubs.remove_parts(kind, pub_folder)
        maps = os.path.join(to, "maps")
        if os.path.isdir(maps):
            for name in os.listdir(maps):
                if name.lower().endswith(".emf"):
                    os.remove(os.path.join(maps, name))
        self.files.setdefault("pub/" + serverpubs.TALK, serverpubs.write_talk([]))
        quest_folder = os.path.join(to, "quests")
        if self.quests_mode == "translate" and os.path.isdir(quest_folder):
            # The base's quests are its own world's (its NPCs' behaviour ids); the source's take their place.
            for name in os.listdir(quest_folder):
                if name.lower().endswith(".txt"):
                    os.remove(os.path.join(quest_folder, name))
        for rel, data in self.files.items():
            path = os.path.join(to, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if rel in PRIVATE:
                write_owner_only(path, data)
                continue
            with open(path, "wb") as handle:
                handle.write(data)
        for source, rel in self.copies:
            path = os.path.join(to, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            shutil.copyfile(source, path)
        if self.write_config:
            # Every proposed key but port: the source's port would silently become the TCP port, should TCP be
            # turned on; --write-port writes it.
            values = {k: v for k, v in self.proposed.items() if k != "port" or self.write_port}
        else:
            values = {k: v for k, v in self.proposed.items() if k in ALWAYS}
        if values:
            write_server_ini(os.path.join(to, "config", "server.ini"), values)
        write_overlay(to)


OVERLAY = "client-overlay"
# The files the import writes that hold the source's settings, which only their owner may open (owneronly.py).
PRIVATE = ("import/server.ini.proposed",)
# The server.ini keys the converted world needs, written whatever --write-config says: the map and quest counts.
ALWAYS = ("maxmaps", "maxquests")


def overlay_files(server: str) -> dict:
    """What a site must carry for the server folder `server`: every client pub part and every map, as
    {"pub/dat001.eif": path, "maps/00001.emf": path} (EOSERV_IMPORT.md 4.3)."""
    files = {}
    pub = os.path.join(server, "pub")
    for kind in pubs.KINDS.values():
        for part in pubs.part_files(kind, pub):
            files["pub/" + os.path.basename(part)] = part
    maps = os.path.join(server, "maps")
    for name in sorted(os.listdir(maps)) if os.path.isdir(maps) else []:
        if name.lower().endswith(".emf"):
            files["maps/" + name] = os.path.join(maps, name)
    return files


def write_overlay(to: str) -> None:
    """client-overlay/pub/ and client-overlay/maps/: the new folder's client pubs and maps again, byte for byte, which
    assets.py --overlay lays over the client's data, so a browser finds the server's world on the site."""
    for rel, path in overlay_files(to).items():
        target = os.path.join(to, OVERLAY, *rel.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(path, target)


def amount_share(low: int, high: int) -> float:
    """The share of a drop's amount rolls (low to high, both included) that are not 0: a 0 gives nothing."""
    if low > 0:
        return 1.0
    if high <= 0:
        return 0.0
    return high / (high + 1)


def share_out(quotas: list) -> list:
    """Whole rates in 64,000 for exact shares `quotas`: they sum to the rounded total (at most 64,000), and every
    non-zero share gets at least 1. Largest remainder: what the floors leave over goes to the largest fractions first;
    a sum over the total (from the minimum of 1) comes off the rates that rounding raised most, never below 1."""
    rates = [max(int(q), 1) if q > 0 else 0 for q in quotas]
    target = max(min(DROP_TOTAL, round(sum(quotas))), sum(1 for q in quotas if q > 0))
    up = sorted((i for i, q in enumerate(quotas) if q > 0), key=lambda i: (-(quotas[i] - rates[i]), i))
    down = sorted((i for i, q in enumerate(quotas) if q > 0), key=lambda i: (rates[i] - quotas[i], i), reverse=True)
    while sum(rates) < target and up:
        for i in up:
            if sum(rates) >= target:
                break
            rates[i] += 1
    while sum(rates) > target and any(rates[i] > 1 for i in down):
        for i in down:
            if sum(rates) <= target:
                break
            if rates[i] > 1:
                rates[i] -= 1
    return rates


def write_server_ini(path: str, values: dict) -> None:
    """Sets each key in the original's server.ini: the first line with that key (any case; the original reads the
    first) gets the new value, and a key with no line is added at the end."""
    try:
        with open(path, "rb") as handle:
            lines = handle.read().decode("latin-1").splitlines()
    except OSError:
        lines = []
    done = set()
    for i, line in enumerate(lines):
        name = line.split("=", 1)[0].replace(" ", "").lower() if "=" in line else None
        if name in values and name not in done:
            lines[i] = f"{name}={values[name]}"
            done.add(name)
    lines += [f"{key}={value}" for key, value in values.items() if key not in done]
    with open(path, "wb") as handle:
        handle.write(("\r\n".join(lines) + "\r\n").encode("latin-1"))
