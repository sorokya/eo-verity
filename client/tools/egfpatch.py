"""Graphics updates for a later client: bitmaps put into an .egf library (a resource-only PE file of RT_BITMAPs).

The 0.3.x clients shipped without .egf files: each release's gfx-update/ folder holds the bitmaps it changes or adds
as LLL-IIIII.bmp (library LLL, resource id IIIII), which the release's own updater wrote into the player's existing
libraries. This module does the same with no program of the release run: it reads every resource of the library,
replaces or adds the bitmaps (a .bmp file's DIB: the file without its 14-byte header), and writes the resource tree
into a new last section that the resource directory then points at. The old resource section stays in the file,
unused, so no other section moves.

Usage as a module: patch_library(egf_bytes, {resource_id: dib_bytes}) -> new egf bytes; dib_from_bmp(bmp_bytes);
updates_in(folder) -> {library number: {resource_id: dib}}.
"""

from __future__ import annotations

import os
import re
import struct

RT_BITMAP = 2
UPDATE_NAME = re.compile(r"^(\d{3})-(\d{5})\.bmp$", re.IGNORECASE)


def dib_from_bmp(bmp: bytes) -> bytes:
    """The DIB of a .bmp file (what a RT_BITMAP resource holds): the info header, its masks or palette, the pixels."""
    if len(bmp) < 54 or bmp[:2] != b"BM":
        raise ValueError("not a BMP file")
    pixels_at = struct.unpack_from("<I", bmp, 10)[0]
    header_size, _w, _h, _planes, bits, compression = struct.unpack_from("<IiiHHI", bmp, 14)
    colors_used = struct.unpack_from("<I", bmp, 46)[0] if header_size >= 40 else 0
    masks = 12 if compression == 3 and header_size == 40 else 0
    palette = (colors_used or (1 << bits if bits <= 8 else 0)) * 4
    table_end = 14 + header_size + masks + palette
    if pixels_at < table_end or pixels_at > len(bmp):
        raise ValueError("BMP pixel offset is inside its header")
    return bmp[14:table_end] + bmp[pixels_at:]


def updates_in(folder: str) -> dict[int, dict[int, bytes]]:
    """The bitmaps of a gfx-update folder by library and resource id."""
    found: dict[int, dict[int, bytes]] = {}
    for name in sorted(os.listdir(folder)):
        match = UPDATE_NAME.match(name)
        if not match:
            continue
        with open(os.path.join(folder, name), "rb") as handle:
            dib = dib_from_bmp(handle.read())
        found.setdefault(int(match.group(1)), {})[int(match.group(2))] = dib
    return found


class _Pe:
    def __init__(self, data: bytes):
        self.data = data
        self.pe = struct.unpack_from("<I", data, 0x3C)[0]
        if data[self.pe:self.pe + 4] != b"PE\0\0":
            raise ValueError("not a PE file")
        self.sections = struct.unpack_from("<H", data, self.pe + 6)[0]
        self.optional_size = struct.unpack_from("<H", data, self.pe + 20)[0]
        self.optional = self.pe + 24
        magic = struct.unpack_from("<H", data, self.optional)[0]
        self.directories = self.optional + (96 if magic == 0x10B else 112)
        self.section_table = self.optional + self.optional_size
        self.section_align, self.file_align = struct.unpack_from("<II", data, self.optional + 32)
        self.headers_size = struct.unpack_from("<I", data, self.optional + 60)[0]
        self.table = []
        for index in range(self.sections):
            at = self.section_table + index * 40
            virtual_size, virtual_address, raw_size, raw_offset = struct.unpack_from("<IIII", data, at + 8)
            self.table.append((virtual_address, max(virtual_size, raw_size), raw_offset, raw_size))

    def offset_of(self, rva: int) -> int:
        for virtual_address, size, raw_offset, _raw_size in self.table:
            if virtual_address <= rva < virtual_address + size:
                return rva - virtual_address + raw_offset
        raise ValueError(f"rva {rva:#x} in no section")


Key = int | str  # a resource type or name: a number, or a name (a Delphi DLL's PACKAGEINFO, DVCLAL and so on)


def _resources(pe: _Pe) -> dict[Key, dict[Key, list[tuple[int, bytes, int]]]]:
    """Every resource: type -> id -> [(language, bytes, code page)]."""
    data = pe.data
    rva = struct.unpack_from("<I", data, pe.directories + 2 * 8)[0]
    base = pe.offset_of(rva)

    def entries(directory):
        named, numbered = struct.unpack_from("<HH", data, directory + 12)
        for index in range(named + numbered):
            key, target = struct.unpack_from("<II", data, directory + 16 + index * 8)
            if key & 0x80000000:
                at = base + (key & 0x7FFFFFFF)
                length = struct.unpack_from("<H", data, at)[0]
                key = data[at + 2:at + 2 + 2 * length].decode("utf-16-le")
            yield key, target

    tree: dict[Key, dict[Key, list[tuple[int, bytes, int]]]] = {}
    for type_id, type_target in entries(base):
        if not type_target & 0x80000000:
            raise ValueError("a resource type that is not a directory")
        for resource_id, id_target in entries(base + (type_target & 0x7FFFFFFF)):
            if not id_target & 0x80000000:
                raise ValueError("a resource that is not a directory")
            for language, data_target in entries(base + (id_target & 0x7FFFFFFF)):
                data_rva, size, code_page = struct.unpack_from("<III", data, base + data_target)
                start = pe.offset_of(data_rva)
                tree.setdefault(type_id, {}).setdefault(resource_id, []).append(
                    (language, data[start:start + size], code_page))
    return tree


def _align(value: int, to: int) -> int:
    return (value + to - 1) // to * to


def _order(keys):
    """A directory's entries as Windows keeps them: the names first (case-insensitively sorted), then the ids."""
    names = sorted((key for key in keys if isinstance(key, str)), key=str.upper)
    return names + sorted(key for key in keys if isinstance(key, int))


def _build(tree, section_rva: int) -> bytes:
    """A resource section for the tree at section_rva: the three directory levels, the name strings, the data
    entries, then the data."""
    def directory_size(count):
        return 16 + 8 * count

    types = _order(tree)
    size = directory_size(len(types))
    type_dirs = {}
    for type_id in types:
        type_dirs[type_id] = size
        size += directory_size(len(tree[type_id]))
    id_dirs = {}
    for type_id in types:
        for resource_id in _order(tree[type_id]):
            id_dirs[(type_id, resource_id)] = size
            size += directory_size(len(tree[type_id][resource_id]))
    names_at = {}
    for name in {key for key in types if isinstance(key, str)} | {
            key for type_id in types for key in tree[type_id] if isinstance(key, str)}:
        names_at[name] = size
        size += 2 + 2 * len(name)
    size = _align(size, 4)
    entries_at = {}
    for type_id in types:
        for resource_id in _order(tree[type_id]):
            for index in range(len(tree[type_id][resource_id])):
                entries_at[(type_id, resource_id, index)] = size
                size += 16
    data_at = {}
    for type_id in types:
        for resource_id in _order(tree[type_id]):
            for index, (_language, blob, _code_page) in enumerate(tree[type_id][resource_id]):
                size = _align(size, 8)
                data_at[(type_id, resource_id, index)] = size
                size += len(blob)
    out = bytearray(_align(size, 8))

    for name, at in names_at.items():
        struct.pack_into("<H", out, at, len(name))
        encoded = name.encode("utf-16-le")
        out[at + 2:at + 2 + len(encoded)] = encoded

    def put_directory(at, children):
        named = sum(1 for key, _target in children if isinstance(key, str))
        struct.pack_into("<IIHHHH", out, at, 0, 0, 0, 0, named, len(children) - named)
        for index, (key, target) in enumerate(children):
            entry = 0x80000000 | names_at[key] if isinstance(key, str) else key
            struct.pack_into("<II", out, at + 16 + index * 8, entry, target)

    put_directory(0, [(t, 0x80000000 | type_dirs[t]) for t in types])
    for type_id in types:
        put_directory(type_dirs[type_id],
                      [(r, 0x80000000 | id_dirs[(type_id, r)]) for r in _order(tree[type_id])])
        for resource_id in _order(tree[type_id]):
            languages = tree[type_id][resource_id]
            put_directory(id_dirs[(type_id, resource_id)],
                          [(language, entries_at[(type_id, resource_id, index)])
                           for index, (language, _blob, _cp) in enumerate(languages)])
            for index, (_language, blob, code_page) in enumerate(languages):
                key = (type_id, resource_id, index)
                struct.pack_into("<IIII", out, entries_at[key], section_rva + data_at[key], len(blob), code_page, 0)
                out[data_at[key]:data_at[key] + len(blob)] = blob
    return bytes(out)


def patch_library(egf: bytes, bitmaps: dict[int, bytes]) -> bytes:
    """The library with each bitmap of `bitmaps` (resource id -> DIB) replacing the one with that id (every
    language of it) or added (language 0)."""
    pe = _Pe(egf)
    tree = _resources(pe)
    bitmap_tree = tree.setdefault(RT_BITMAP, {})
    for resource_id, dib in bitmaps.items():
        languages = bitmap_tree.get(resource_id) or [(0, b"", 0)]
        bitmap_tree[resource_id] = [(language, dib, code_page) for language, _old, code_page in languages]
    if pe.section_table + (pe.sections + 1) * 40 > pe.headers_size:
        raise ValueError("no room for another section header")
    last_rva = max(virtual_address + size for virtual_address, size, _raw, _raw_size in pe.table)
    section_rva = _align(last_rva, pe.section_align)
    section = _build(tree, section_rva)
    raw_size = _align(len(section), pe.file_align)
    file_end = max(raw + raw_size_ for _va, _size, raw, raw_size_ in pe.table)
    raw_offset = _align(max(file_end, len(egf)), pe.file_align)
    out = bytearray(egf) + bytes(raw_offset - len(egf))
    out += section + bytes(raw_size - len(section))
    header = pe.section_table + pe.sections * 40
    # IMAGE_SCN_CNT_INITIALIZED_DATA | IMAGE_SCN_MEM_READ, as a resource section is.
    struct.pack_into("<8sIIIIIIHHI", out, header, b".rsrc2\0\0", len(section), section_rva, raw_size, raw_offset,
                     0, 0, 0, 0, 0x40000040)
    struct.pack_into("<H", out, pe.pe + 6, pe.sections + 1)
    struct.pack_into("<I", out, pe.optional + 56, _align(section_rva + len(section), pe.section_align))
    struct.pack_into("<II", out, pe.directories + 2 * 8, section_rva, len(section))
    return bytes(out)
