"""REOSERV's JSON pubs (Config.toml server.generate_pub = true; step W3), read as REOSERV reads them at start-up.

With generate_pub, REOSERV builds every pub from data/pub/<kind>/*.json each time it starts and writes the binary
files from them ([R] src/utils/load_*_file.rs, load_json): one record a file, the files in name order (glob), a
record's id its place in that order. The client pubs get an "eof" record at the end, version 0, and a rid that is the
CRC-32/CKSUM of the file from its count on, as eolib numbers. Drops and npc talk come from the npcs' files too
(`drops`, `talk_rate`, `talk_messages`), by the same place.

Each field is read as REOSERV reads it: a number that is not a whole number of 0 or more is 0 (as_u64, unwrap_or),
a missing text is empty, and a value is cut to 32 bits (as i32). What eolib cannot write stops REOSERV at start-up
(an `unwrap` or a failed save), and is reported as source_unreadable: a missing array, a fixed array of the wrong
length, a number past its field (0 to 253 a char, 253^2 a short, 253^3 a three; the top value written as 0, as
eolib's encode_number pads it), a file that is not JSON.

One thing is not copied: eolib writes a text's length as its UTF-8 bytes and the text in Windows-1252, so a name with
a character outside ASCII comes out one record off in REOSERV's own file. The pubs here hold the right length.
"""

import json
import os

from . import eo

# REOSERV's JSON key, and the field's width in bytes; (None, width, value) is a constant byte eo-protocol writes
# ([P] xml/pub/protocol.xml). The order is the record's.
EIF_FIELDS = (
    ("graphic_id", 2), ("type", 1), ("subtype", 1), ("special", 1), ("hp", 2), ("tp", 2), ("min_damage", 2),
    ("max_damage", 2), ("accuracy", 2), ("evade", 2), ("armor", 2), ("return_damage", 1), ("str", 1), ("intl", 1),
    ("wis", 1), ("agi", 1), ("con", 1), ("cha", 1), ("light_resistance", 1), ("dark_resistance", 1),
    ("earth_resistance", 1), ("air_resistance", 1), ("water_resistance", 1), ("fire_resistance", 1), ("spec1", 3),
    ("spec2", 1), ("spec3", 1), ("level_requirement", 2), ("class_requirement", 2), ("str_requirement", 2),
    ("int_requirement", 2), ("wis_requirement", 2), ("agi_requirement", 2), ("con_requirement", 2),
    ("cha_requirement", 2), ("element", 1), ("element_damage", 1), ("weight", 1), (None, 1, 0), ("size", 1),
)
ENF_FIELDS = (
    ("graphic_id", 2), ("race", 1), ("boss", 2, bool), ("child", 2, bool), ("type", 2), ("behavior_id", 2),
    ("hp", 3), ("tp", 2), ("min_damage", 2), ("max_damage", 2), ("accuracy", 2), ("evade", 2), ("armor", 2),
    ("return_damage", 1), ("element", 2), ("element_damage", 2), ("element_weakness", 2),
    ("element_weakness_damage", 2), ("level", 1), ("experience", 3),
)
ESF_FIELDS = (
    ("icon_id", 2), ("graphic_id", 2), ("tp_cost", 2), ("sp_cost", 2), ("cast_time", 1), ("nature", 1),
    (None, 1, 1), ("type", 3), ("element", 1), ("element_power", 2), ("target_restrict", 1), ("target_type", 1),
    ("target_time", 1), (None, 1, 0), ("max_skill_level", 2), ("min_damage", 2), ("max_damage", 2),
    ("accuracy", 2), ("evade", 2), ("armor", 2), ("return_damage", 1), ("heal_hp", 2), ("heal_tp", 2),
    ("heal_sp", 1), ("str", 2), ("intl", 2), ("wis", 2), ("agi", 2), ("con", 2), ("cha", 2),
)
ECF_FIELDS = (("parent", 1), ("stat_group", 1), ("str", 2), ("intl", 2), ("wis", 2), ("agi", 2), ("con", 2),
              ("cha", 2))
CLIENT = {  # pub kind -> (the folder under data/pub, its fields)
    "eif": ("items", EIF_FIELDS), "enf": ("npcs", ENF_FIELDS), "esf": ("spells", ESF_FIELDS),
    "ecf": ("classes", ECF_FIELDS),
}
SERVER = {"shops": "shops", "masters": "skill_masters", "inns": "inns", "drops": "npcs", "talk": "npcs"}

EOLIB_MAX = {1: 253, 2: 253 ** 2, 3: 253 ** 3}  # eolib's add_char/short/three take 0 to these, both included
EOLIB_INT = 253 ** 4  # encode_number refuses this and more


class JsonPubError(Exception):
    """What stops REOSERV at start-up: its message names the file and the field."""


def as_i32(value) -> int:
    """`v.as_u64().unwrap_or(0) as i32`: a whole number from 0 to 2^64 - 1, cut to 32 bits; anything else 0."""
    if type(value) is not int or value < 0 or value >= 2 ** 64:
        return 0
    value &= 0xFFFFFFFF
    return value - 2 ** 32 if value >= 2 ** 31 else value


def eolib_number(value: int, width: int, where: str) -> bytes:
    """eolib's add_char/add_short/add_three/add_int: the first `width` bytes of encode_number."""
    if width < 4:
        if not 0 <= value <= EOLIB_MAX[width]:
            raise JsonPubError(f"{where}: {value} does not fit its {width}-byte field")
    elif value < 0:
        value = -value + 2 ** 31 - 1  # encode_number's negative i32
    if value >= EOLIB_INT:
        raise JsonPubError(f"{where}: {value} does not fit its 4-byte field")
    out = [254, 254, 254, 254]
    rest = value
    for place in (3, 2, 1):
        if value >= 253 ** place:
            out[place] = rest // 253 ** place + 1
            rest %= 253 ** place
    out[0] = rest + 1
    return bytes(out[:width])


def cksum(data: bytes) -> int:
    """CRC-32/CKSUM (the crc crate's CRC_32_CKSUM): poly 0x04C11DB7, no reflection, init 0, out xor 0xFFFFFFFF."""
    crc = 0
    for byte in data:
        crc ^= byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x04C11DB7) & 0xFFFFFFFF if crc & 0x80000000 else (crc << 1) & 0xFFFFFFFF
    return crc ^ 0xFFFFFFFF


def rid_for(after_rid: bytes) -> tuple:
    """REOSERV's rid for a client pub whose bytes from the count on are `after_rid`: the checksum as an i32, encoded
    as 4 eolib bytes, read back as two shorts. None when encode_number refuses it (REOSERV stops at start-up)."""
    value = cksum(after_rid)
    if value >= 2 ** 31:
        value = (2 ** 32 - value) + 2 ** 31 - 1
    if value >= EOLIB_INT:
        return None
    return value % (253 * 253), value // (253 * 253)


def load_folder(folder: str, label: str) -> list:
    """[(file name, the JSON object)] for data/pub/<label>/*.json in glob's order; REOSERV reads each file as UTF-8
    and parses it as strict JSON."""
    if not os.path.isdir(folder):
        return []
    out = []
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(folder, name)
        try:
            with open(path, "rb") as handle:
                text = handle.read().decode("utf-8")
            value = json.loads(text, parse_constant=_no_constant)
        except (UnicodeDecodeError, ValueError) as error:
            raise JsonPubError(f"{label}/{name}: not JSON as REOSERV reads it ({error})")
        out.append((name, value))
    return out


def _no_constant(name: str):
    raise ValueError(f"{name} is not JSON")


def get(value, key: str):
    """v[key] as serde_json's Value indexes it: Null for a missing key or a value that is not an object."""
    return value.get(key) if isinstance(value, dict) else None


def array(value, key: str, where: str, length: int = None) -> list:
    """v[key].as_array().unwrap() (and try_into().unwrap() for a fixed length)."""
    items = get(value, key)
    if not isinstance(items, list):
        raise JsonPubError(f"{where}: {key} is not an array")
    if length is not None and len(items) != length:
        raise JsonPubError(f"{where}: {key} has {len(items)} entries, REOSERV takes exactly {length}")
    return items


def text(value, key: str) -> str:
    item = get(value, key)
    return item if isinstance(item, str) else ""


def flag(value, key: str) -> bool:
    item = get(value, key)
    return item if isinstance(item, bool) else False


def number(value, key: str, width: int, where: str) -> int:
    """A number as REOSERV keeps it in memory, refused (REOSERV stops) when eolib cannot write it."""
    result = as_i32(get(value, key))
    eolib_number(result, width, f"{where}: {key}")
    return result


def utf8_length(value: str, where: str) -> None:
    if len(value.encode("utf-8")) > EOLIB_MAX[1]:
        raise JsonPubError(f"{where}: {len(value.encode('utf-8'))} bytes of text; eolib's length is one byte")


def record_fields(value, fields: tuple, where: str) -> tuple:
    """The fixed bytes of a client pub record as eolib writes them, and the fields whose value the bytes do not hold
    (a top value written as 0): [(key, value, what is written)]."""
    out = bytearray()
    changed = []
    for spec in fields:
        if spec[0] is None:
            out += eo.encode(spec[2], spec[1])
            continue
        key, width = spec[0], spec[1]
        if len(spec) > 2:  # bool:short
            item = 1 if flag(value, key) else 0
        else:
            item = as_i32(get(value, key))
        data = eolib_number(item, width, f"{where}: {key}")
        if eo.decode(data) != item:
            changed.append((key, item, eo.decode(data)))
        out += data
    return bytes(out), changed
