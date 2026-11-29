"""The server pubs as the original's loaders read them (EOSERV_IMPORT.md section 5):

  pub/dts001.esf  shops          Shopvalues.cpp LoadShops
  pub/dsm001.emf  skill masters  Learnvalues.cpp LoadSkillMasters
  pub/din001.eid  inns           Innvalues.cpp LoadInns
  pub/dtd001.edf  drops          Npcvalues.cpp LoadDrops
  pub/ttd001.etf  npc talk       Npcvalues.cpp LoadTalk

Each file is three magic letters and the records, no count. The original finds a shop, a skill master and an inn by
its record's position, the NPC's vendor (behaviour) id - 1 (Shopvalues.cpp GetBuyPrice, Learnvalues.cpp GetSkill,
Packets.cpp's inn handler), so the writer is given the records in index order. The readers here follow the loaders
step for step, their loop conditions included, so `verify` sees what the original would load. With `eolib=True`
they read as eo-protocol's server pub structs do (REOSERV's own files: [P] xml/pub/server/protocol.xml, the same byte
layout): records while any bytes are left, none from an empty body.
"""

from dataclasses import dataclass, field

from . import eo

SHOPS = "dts001.esf"
MASTERS = "dsm001.emf"
INNS = "din001.eid"
DROPS = "dtd001.edf"
TALK = "ttd001.etf"


@dataclass
class Trade:
    item: int
    buy: int
    sell: int
    max_amount: int


@dataclass
class Craft:
    item: int
    ingredients: list  # four (item, amount)


@dataclass
class Shop:
    vendor: int
    name: bytes = b""
    min_level: int = 0
    max_level: int = 0
    class_req: int = 0
    trades: list = field(default_factory=list)
    crafts: list = field(default_factory=list)


@dataclass
class Skill:
    spell: int
    level_req: int
    class_req: int
    price: int
    spell_reqs: list  # four
    stat_reqs: list  # str, int, wis, agi, con, cha


@dataclass
class Master:
    vendor: int
    name: bytes = b""
    min_level: int = 0
    max_level: int = 0
    class_req: int = 0
    skills: list = field(default_factory=list)


@dataclass
class Inn:
    vendor: int
    name: bytes = b""
    spawn: tuple = (0, 0, 0)  # map, x, y
    sleep: tuple = (0, 0, 0)
    alternate_level: int = 0  # 0: no alternate spawn
    alternate: tuple = (0, 0, 0)
    questions: list = field(default_factory=lambda: [b"", b"", b""])
    answers: list = field(default_factory=lambda: [b"", b"", b""])


@dataclass
class Drop:
    item: int
    min_amount: int
    max_amount: int
    rate: int  # in 64,000


@dataclass
class Talk:
    npc: int
    rate: int
    messages: list


def _text(value: bytes) -> bytes:
    return eo.encode(len(value), 1) + value


def write_shops(shops: list) -> bytes:
    out = bytearray(b"ESF")
    for s in shops:
        out += eo.encode(s.vendor, 2) + _text(s.name) + eo.encode(s.min_level, 1) + eo.encode(s.max_level, 1)
        out += eo.encode(s.class_req, 1) + eo.encode(len(s.trades), 2) + eo.encode(len(s.crafts), 1)
        for t in s.trades:
            out += eo.encode(t.item, 2) + eo.encode(t.buy, 3) + eo.encode(t.sell, 3) + eo.encode(t.max_amount, 1)
        for c in s.crafts:
            out += eo.encode(c.item, 2)
            for item, amount in c.ingredients:
                out += eo.encode(item, 2) + eo.encode(amount, 1)
    return bytes(out)


def write_masters(masters: list) -> bytes:
    out = bytearray(b"EMF")
    for m in masters:
        out += eo.encode(m.vendor, 2) + _text(m.name) + eo.encode(m.min_level, 1) + eo.encode(m.max_level, 1)
        out += eo.encode(m.class_req, 1) + eo.encode(len(m.skills), 2)
        for s in m.skills:
            out += eo.encode(s.spell, 2) + eo.encode(s.level_req, 1) + eo.encode(s.class_req, 1)
            out += eo.encode(s.price, 4)
            for spell in s.spell_reqs:
                out += eo.encode(spell, 2)
            for stat in s.stat_reqs:
                out += eo.encode(stat, 2)
    return bytes(out)


def write_inns(inns: list) -> bytes:
    out = bytearray(b"EID")
    for i in inns:
        out += eo.encode(i.vendor, 2) + _text(i.name)
        for place in (i.spawn, i.sleep):
            out += eo.encode(place[0], 2) + eo.encode(place[1], 1) + eo.encode(place[2], 1)
        out += eo.encode(i.alternate_level, 1)
        out += eo.encode(i.alternate[0], 2) + eo.encode(i.alternate[1], 1) + eo.encode(i.alternate[2], 1)
        for question, answer in zip(i.questions, i.answers):
            out += _text(question) + _text(answer)
    return bytes(out)


def write_drops(drops: dict) -> bytes:
    """`drops`: npc id -> [Drop], written in npc id order."""
    out = bytearray(b"EDF")
    for npc in sorted(drops):
        out += eo.encode(npc, 2) + eo.encode(len(drops[npc]), 2)
        for d in drops[npc]:
            out += eo.encode(d.item, 2) + eo.encode(d.min_amount, 3) + eo.encode(d.max_amount, 3)
            out += eo.encode(d.rate, 2)
    return bytes(out)


def write_talk(talk: list) -> bytes:
    out = bytearray(b"ETF")
    for t in talk:
        out += eo.encode(t.npc, 2) + eo.encode(t.rate, 1) + eo.encode(len(t.messages), 1)
        for message in t.messages:
            out += _text(message)
    return bytes(out)


class _Reader:
    """AnsiString's SubString and Delete over the file's bytes after the magic, 1-based as the loaders use them.
    A SubString past the end gives what is there (maybe nothing), as AnsiString does."""

    def __init__(self, data: bytes):
        self.data = data

    def sub(self, start: int, length: int) -> bytes:
        return self.data[start - 1:start - 1 + length]

    def num(self, start: int, length: int) -> int:
        return eo.decode(self.sub(start, length))

    def delete(self, length: int) -> None:
        self.data = self.data[length:]


def _body(data: bytes, magic: bytes):
    if data[:3] != magic:
        return None
    return _Reader(data[3:])


def read_shops(data: bytes, eolib: bool = False):
    """LoadShops; None when the file does not start ESF (the original loads no shop)."""
    r = _body(data, b"ESF")
    if r is None:
        return None
    shops = []
    while r.data or not eolib:
        vendor = r.num(1, 2)
        n = r.num(3, 1)
        shop = Shop(vendor, r.sub(4, n), r.num(n + 4, 1), r.num(n + 5, 1), r.num(n + 6, 1))
        trades = r.num(n + 7, 2)
        crafts = r.num(n + 9, 1)
        r.delete(n + 9)
        for _ in range(trades):
            shop.trades.append(Trade(r.num(1, 2), r.num(3, 3), r.num(6, 3), r.num(9, 1)))
            r.delete(9)
        for _ in range(crafts):
            shop.crafts.append(Craft(r.num(1, 2), [(r.num(3, 2), r.num(5, 1)), (r.num(6, 2), r.num(8, 1)),
                                                   (r.num(9, 2), r.num(11, 1)), (r.num(12, 2), r.num(14, 1))]))
            r.delete(14)
        shops.append(shop)
        if len(r.data) <= 9 and not eolib:
            break
    return shops


def read_masters(data: bytes, eolib: bool = False):
    """LoadSkillMasters; None when the file does not start EMF."""
    r = _body(data, b"EMF")
    if r is None:
        return None
    masters = []
    while r.data or not eolib:
        vendor = r.num(1, 2)
        n = r.num(3, 1)
        master = Master(vendor, r.sub(4, n), r.num(n + 4, 1), r.num(n + 5, 1), r.num(n + 6, 1))
        count = r.num(n + 7, 2)
        r.delete(n + 8)
        for _ in range(count):
            master.skills.append(Skill(r.num(1, 2), r.num(3, 1), r.num(4, 1), r.num(5, 4),
                                       [r.num(9 + 2 * i, 2) for i in range(4)],
                                       [r.num(17 + 2 * i, 2) for i in range(6)]))
            r.delete(28)
        masters.append(master)
        if len(r.data) <= 9 and not eolib:
            break
    return masters


def read_inns(data: bytes, eolib: bool = False):
    """LoadInns; None when the file does not start EID."""
    r = _body(data, b"EID")
    if r is None:
        return None
    inns = []
    while r.data or not eolib:
        vendor = r.num(1, 2)
        n = r.num(3, 1)
        inn = Inn(vendor, r.sub(4, n), (r.num(n + 4, 2), r.num(n + 6, 1), r.num(n + 7, 1)),
                  (r.num(n + 8, 2), r.num(n + 10, 1), r.num(n + 11, 1)), r.num(n + 12, 1),
                  (r.num(n + 13, 2), r.num(n + 15, 1), r.num(n + 16, 1)))
        for i in range(3):
            q = r.num(n + 17, 1)
            inn.questions[i] = r.sub(n + 18, q) if q > 0 else b""
            n += q + 1
            a = r.num(n + 17, 1)
            inn.answers[i] = r.sub(n + 18, a) if a > 0 else b""
            n += a + 1
        r.delete(n + 16)
        inns.append(inn)
        if len(r.data) <= 15 and not eolib:
            break
    return inns


def read_drops(data: bytes, eolib: bool = False):
    """LoadDrops: npc id -> [Drop] (an npc's later records add to its list); None when the file does not start EDF."""
    r = _body(data, b"EDF")
    if r is None:
        return None
    drops = {}
    while r.data or not eolib:
        npc = r.num(1, 2)
        count = r.num(3, 2)
        r.delete(4)
        for _ in range(count):
            drops.setdefault(npc, []).append(Drop(r.num(1, 2), r.num(3, 3), r.num(6, 3), r.num(9, 2)))
            r.delete(10)
        if len(r.data) <= 3 and not eolib:
            break
    return drops


def read_talk(data: bytes, eolib: bool = False):
    """LoadTalk; None when the file does not start ETF."""
    r = _body(data, b"ETF")
    if r is None:
        return None
    talk = []
    while r.data or not eolib:
        npc = r.num(1, 2)
        rate = r.num(3, 1)
        count = r.num(4, 1)
        r.delete(4)
        messages = []
        for _ in range(count):
            length = r.num(1, 1)
            messages.append(r.sub(2, length))
            r.delete(length + 1)
        talk.append(Talk(npc, rate, messages))
        if len(r.data) <= 3 and not eolib:
            break
    return talk
