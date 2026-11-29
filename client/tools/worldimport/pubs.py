"""The client pubs (EIF, ENF, ESF, ECF; EOSERV_IMPORT.md 4.1, 4.2).

Every source keeps the original's record layout; only the parts differ. A pub is read here from its first part and
the parts after it (EOSERV's dat001.eif, dat002.eif ... or one file), and written as the original server and the
0.0.28 client read it: the same 10-byte header in every part, then the records in order, 900 a part (250 for
classes). `check_parts` is the server's own start-up rule for a mixed server (server/src/versions/Versions.cpp).
"""

import os
from dataclasses import dataclass

from . import eo

HEADER = 10
# A part a client lacks is sent over the protocol; a part over this many bytes of records cannot be
# (EOSERV src/eodata.cpp, the 63,992-byte check).
SEND_LIMIT = 63992


@dataclass(frozen=True)
class Kind:
    name: str  # eif, enf, esf, ecf
    prefix: str  # pub/<prefix>NNN.<name>
    fixed: int  # the bytes after the name (and the shout)
    per_part: int
    two_names: bool = False  # ESF: a name and a shout

    @property
    def magic(self) -> bytes:
        return self.name.upper().encode("ascii")

    def part_name(self, part: int) -> str:
        return f"{self.prefix}{part:03d}.{self.name}"


KINDS = {
    "eif": Kind("eif", "dat", 58, 900),
    "enf": Kind("enf", "dtn", 39, 900),
    "esf": Kind("esf", "dsl", 51, 900, two_names=True),
    "ecf": Kind("ecf", "dat", 14, 250),
}

# ENF fields (0-based in the bytes after the name), as Npcvalues.cpp and EOSERV's eodata.cpp read them.
ENF_TYPE = (7, 2)
ENF_VENDOR = (9, 2)
NPC_SHOP = 6
NPC_INN = 7
NPC_SKILLS = 14
NPC_QUEST = 15


class PubError(Exception):
    """A pub file that cannot be read as its kind."""


def record_size(kind: Kind, data: bytes, at: int) -> int:
    """The size of the record at `at`, or 0 when it runs past the end (Versions.cpp's recordSize)."""
    if kind.two_names:
        if at + 2 > len(data):
            return 0
        size = 2 + eo.decode(data[at:at + 1]) + eo.decode(data[at + 1:at + 2]) + kind.fixed
    else:
        if at + 1 > len(data):
            return 0
        size = 1 + eo.decode(data[at:at + 1]) + kind.fixed
    return size if at + size <= len(data) else 0


@dataclass
class Pub:
    kind: Kind
    header: bytes  # the first part's 10 bytes: magic, rid (4), count (2), version (1)
    records: list  # each record's bytes, in order
    parts_read: list  # the files read, in order

    @property
    def count(self) -> int:
        return eo.decode(self.header[7:9])

    def name_of(self, index: int) -> bytes:
        record = self.records[index]
        length = eo.decode(record[0:1])
        start = 2 if self.kind.two_names else 1
        return record[start:start + length]

    def fixed_of(self, index: int) -> bytes:
        record = self.records[index]
        return record[len(record) - self.kind.fixed:]

    def field(self, index: int, at: tuple) -> int:
        offset, width = at
        return eo.decode(self.fixed_of(index)[offset:offset + width])

    def set_field(self, index: int, at: tuple, value: int) -> None:
        offset, width = at
        record = bytearray(self.records[index])
        base = len(record) - self.kind.fixed
        record[base + offset:base + offset + width] = eo.encode(value, width)
        self.records[index] = bytes(record)


def source_parts(first: str) -> list:
    """The files of a source pub: the first, and when its name holds 001, the 002, 003 ... after it that exist
    (EOSERV's convert_pub_filename turns the first "001" of the name into the part number)."""
    folder, base = os.path.split(first)
    at = base.find("001")
    parts = [first]
    if at < 0:
        return parts
    for number in range(2, 1000):
        path = os.path.join(folder, base[:at] + f"{number:03d}" + base[at + 3:])
        if not os.path.isfile(path):
            break
        parts.append(path)
    return parts


def read_source(kind: Kind, first: str) -> Pub:
    """A source pub: the header of its first part, then records from each part (after its own 10-byte header)
    until the header's count is read, as EOSERV's read_pub_files does. Bytes after the last counted record are
    ignored, as EOSERV ignores them."""
    paths = source_parts(first)
    header = None
    records = []
    used = []
    for path in paths:
        with open(path, "rb") as handle:
            data = handle.read()
        if len(data) < HEADER or data[:3] != kind.magic:
            if header is None:
                raise PubError(f"{path}: not an {kind.name.upper()} file (no {kind.magic.decode()} header)")
            break
        if header is None:
            header = data[:HEADER]
        used.append(path)
        total = eo.decode(header[7:9])
        at = HEADER
        while len(records) < total and at < len(data):
            size = record_size(kind, data, at)
            if size == 0:
                raise PubError(f"{path}: record {len(records) + 1} runs past the end of the file")
            records.append(data[at:at + size])
            at += size
        if len(records) >= total:
            break
    total = eo.decode(header[7:9])
    if len(records) < total:
        raise PubError(f"{paths[0]}: the header counts {total} records, the files hold {len(records)}")
    return Pub(kind, header, records, used)


def split(pub: Pub) -> list:
    """The parts as the original writes them: each the 10-byte header, then up to per_part records."""
    parts = []
    per = pub.kind.per_part
    for start in range(0, max(len(pub.records), 1), per):
        parts.append(pub.header + b"".join(pub.records[start:start + per]))
    return parts


def write_parts(pub: Pub, folder: str) -> list:
    """Writes pub/<prefix>001.<kind> ... into `folder`; returns [(file name, bytes of records)]."""
    written = []
    for number, data in enumerate(split(pub), start=1):
        name = pub.kind.part_name(number)
        with open(os.path.join(folder, name), "wb") as handle:
            handle.write(data)
        written.append((name, len(data) - HEADER))
    return written


def is_part(kind: Kind, name: str) -> bool:
    """A part file of `kind` (<prefix>NNN.<kind>, any case)."""
    lower = name.lower()
    return (lower.startswith(kind.prefix) and lower.endswith("." + kind.name) and len(lower) == len(kind.prefix) + 7
            and lower[len(kind.prefix):len(kind.prefix) + 3].isdigit())


def part_files(kind: Kind, folder: str) -> list:
    """Every part file of `kind` in `folder`, by name."""
    if not os.path.isdir(folder):
        return []
    return [os.path.join(folder, name) for name in sorted(os.listdir(folder)) if is_part(kind, name)]


def remove_parts(kind: Kind, folder: str) -> None:
    """Removes every part of `kind` from `folder` (a base folder's own, before the import writes its parts)."""
    for path in part_files(kind, folder):
        os.remove(path)


def check_parts(folder: str) -> list:
    """The server's start-up check of a mixed server's pubs (Versions.cpp CheckPubParts), word for word: the
    problems, or [] when the 0.0.28 client reads every part."""
    problems = []
    for kind in KINDS.values():
        problems += _check_kind(folder, kind)
    return problems


def _read(path: str):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


def _check_kind(folder: str, kind: Kind) -> list:
    first = os.path.join(folder, kind.part_name(1))
    data = _read(first)
    if data is None or len(data) < HEADER or data[:3] != kind.magic:
        return []
    total = eo.decode(data[7:9])
    parts = []
    part = 1
    while True:
        path = os.path.join(folder, kind.part_name(part))
        if part > 1:
            data = _read(path)
            if data is None or len(data) < HEADER or data[:3] != kind.magic:
                break
        records = 0
        at = HEADER
        while at < len(data):
            size = record_size(kind, data, at)
            if size == 0:
                return [f"{_generic(path)}: record {records + 1} runs past the end of the file"]
            at += size
            records += 1
        parts.append((path, records))
        part += 1
    loaded = 0
    for i, (path, records) in enumerate(parts):
        if loaded >= total:
            break
        last = i + 1 == len(parts)
        if records > kind.per_part or (not last and records != kind.per_part):
            return [f"{_generic(path)}: {records} records, and the 0.0.28 client reads {kind.per_part} from each "
                    f"part but the last, up to {kind.per_part} from the last (a 0.3 Pub Studio file: save it with "
                    f"the 0.0.28 Pub Studio)"]
        loaded += records
    if loaded < total:
        return [f"{_generic(first)}: the header counts {total} records, the parts hold {loaded}"]
    return []


def _generic(path: str) -> str:
    return path.replace(os.sep, "/")
