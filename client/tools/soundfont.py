"""The music bank for the asset step: GeneralUser GS (S. Christian Collins; its licence allows redistribution),
downloaded at a pinned commit and checked by hash, then cut down to what the game's MIDI files play.

Usage: python -I client/tools/soundfont.py [--bank FILE.sf2] [--out DIR]
  --bank  a local copy of GeneralUser-GS.sf2 (checked against the same hash) instead of the download
  --out   default assets/verity/music

A download is tried four times (a failed or timed-out one is retried after 5, 15 and 45 s); when all four fail, the
step stops and says how to go on without the network: download the bank once from BANK_URL and pass it with --bank
(assets.py: --music-bank). The licence text comes from beside this script when it is there (the release's tools
package carries it, checked by the same hash), else from the same commit.

Writes OUT/GeneralUser-GS.sf2 and OUT/LICENSE-GeneralUser-GS.txt. The cut keeps every preset a MIDI file in
assets/mfx and assets/jbox selects (after the synthesizer's own fallbacks: platform/src/audio/SoundFontSynth.cpp
asks TinySoundFont, whose lookup this follows), and of those only the zones whose key and velocity ranges take a
note the files play; samples nothing keeps are dropped. What is kept is unchanged, so the cut renders those notes
exactly as the whole bank does. The loudness of each instrument against the original is the synthesizer's
(platform/src/audio/GeneralUserVoicing.cpp).
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import os
import struct
import sys
import time
import urllib.error
import urllib.request

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ASSETS = os.path.join(REPO, "assets")
OUT = os.path.join(ASSETS, "verity", "music")
COMMIT = "684543d5e5efaef08d02be50dcda8d552478fa60"
BANK_URL = f"https://github.com/mrbumpy409/GeneralUser-GS/raw/{COMMIT}/GeneralUser-GS.sf2"
BANK_SHA256 = "9575028c7a1f589f5770fccc8cff2734566af40cd26ed836944e9a5152688cfe"
LICENSE_URL = f"https://raw.githubusercontent.com/mrbumpy409/GeneralUser-GS/{COMMIT}/documentation/LICENSE.txt"
LICENSE_SHA256 = "7b32efefdf95ce38a043799f0659853ddc00fbaa14d8c50f0aca16b9b8b405be"
BANK_NAME = "GeneralUser-GS.sf2"
LICENSE_NAME = "LICENSE-GeneralUser-GS.txt"

DRUM_CHANNEL = 9
DRUM_BANK = 128
GEN_KEY_RANGE = 43
GEN_VEL_RANGE = 44
GEN_INSTRUMENT = 41
GEN_SAMPLE = 53
SAMPLE_PAD = 46  # zero sample points after each sample (SoundFont 2.04, 7.10)


# --- what the music plays ---------------------------------------------------------------------------------------

def standard_midi(data: bytes) -> bytes:
    """The SMF in a file: itself, or an RMID's "data" chunk (platform/src/audio/Music.cpp, StandardMidiFile)."""
    if data[:4] == b"MThd":
        return data
    if data[:4] == b"RIFF" and data[8:12] == b"RMID":
        at = 12
        while at + 8 <= len(data):
            size = struct.unpack_from("<I", data, at + 4)[0]
            if data[at:at + 4] == b"data":
                return data[at + 8:at + 8 + size]
            at += 8 + size + (size & 1)
    raise ValueError("not a MIDI file")


def read_varlen(data: bytes, at: int) -> tuple[int, int]:
    value = 0
    while True:
        byte = data[at]
        at += 1
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return value, at


def channel_events(smf: bytes):
    """(tick, track, order, status, data bytes) of every channel message, in time order."""
    tracks = struct.unpack_from(">H", smf, 10)[0]
    at = 8 + struct.unpack_from(">I", smf, 4)[0]
    events = []
    for track in range(tracks):
        if smf[at:at + 4] != b"MTrk":
            break
        end = at + 8 + struct.unpack_from(">I", smf, at + 4)[0]
        at += 8
        tick, running, order = 0, 0, 0
        while at < end:
            delta, at = read_varlen(smf, at)
            tick += delta
            status = smf[at]
            if status == 0xFF:
                length, at = read_varlen(smf, at + 2)
                at += length
            elif status in (0xF0, 0xF7):
                length, at = read_varlen(smf, at + 1)
                at += length
            else:
                if status & 0x80:
                    running = status
                    at += 1
                else:
                    status = running
                count = 1 if status & 0xF0 in (0xC0, 0xD0) else 2
                events.append((tick, track, order, status, smf[at:at + count]))
                order += 1
                at += count
        at = end
    events.sort(key=lambda e: (e[0], e[1], e[2]))
    return events


def played(paths: list[str]) -> dict[tuple[int, int, bool], set[tuple[int, int]]]:
    """(TinySoundFont bank number, program, drum channel) -> the (key, velocity) pairs played with it."""
    keys: dict[tuple[int, int, bool], set[tuple[int, int]]] = {}
    for path in paths:
        with open(path, "rb") as file:
            smf = standard_midi(file.read())
        program = [0] * 16
        bank = [0] * 16
        for _tick, _track, _order, status, args in channel_events(smf):
            channel, kind = status & 0x0F, status & 0xF0
            if kind == 0xC0:
                program[channel] = args[0]
            elif kind == 0xB0 and args[0] == 0:
                bank[channel] = args[1]  # TinySoundFont: bank select MSB alone acts like the LSB
            elif kind == 0xB0 and args[0] == 32:
                bank[channel] = ((bank[channel] & 0x7F) << 7) | args[1]
            elif kind == 0x90 and args[1] > 0:
                keys.setdefault((bank[channel], program[channel], channel == DRUM_CHANNEL), set()).add(
                    (args[0], args[1]))
    return keys


# --- SoundFont 2 ----------------------------------------------------------------------------------------------

PDTA = {"phdr": "<20sHHHIII", "pbag": "<HH", "pmod": "<HHhHH", "pgen": "<HH", "inst": "<20sH", "ibag": "<HH",
        "imod": "<HHhHH", "igen": "<HH", "shdr": "<20sIIIIIBbHH"}


def chunks(data: bytes, at: int, end: int):
    while at + 8 <= end:
        cid = data[at:at + 4]
        size = struct.unpack_from("<I", data, at + 4)[0]
        yield cid, at + 8, size
        at += 8 + size + (size & 1)


def parse(data: bytes) -> dict:
    if data[:4] != b"RIFF" or data[8:12] != b"sfbk":
        raise ValueError("not a SoundFont 2 bank")
    bank = {}
    for cid, at, size in chunks(data, 12, len(data)):
        if cid != b"LIST":
            continue
        kind = data[at:at + 4]
        for sub, sat, ssize in chunks(data, at + 4, at + size):
            name = sub.decode("latin-1")
            if kind == b"INFO":
                bank.setdefault("info", []).append((sub, data[sat:sat + ssize]))
            elif kind == b"sdta" and sub == b"smpl":
                bank["smpl"] = data[sat:sat + ssize]
            elif kind == b"pdta" and name in PDTA:
                fmt = PDTA[name]
                step = struct.calcsize(fmt)
                bank[name] = [list(struct.unpack_from(fmt, data, sat + i)) for i in range(0, ssize, step)]
    return bank


def zones(bags: list, gens: list, mods: list, first: int, last: int):
    """The zones [first, last) as (generators, modulators) lists."""
    out = []
    for z in range(first, last):
        out.append(([tuple(g) for g in gens[bags[z][0]:bags[z + 1][0]]],
                    [tuple(m) for m in mods[bags[z][1]:bags[z + 1][1]]]))
    return out


def gen_value(gens, oper):
    for g in gens:
        if g[0] == oper:
            return g[1]
    return None


def key_range(gens) -> tuple[int, int]:
    value = gen_value(gens, GEN_KEY_RANGE)
    return (0, 127) if value is None else (value & 0xFF, value >> 8)


def reached(gens, notes: set[tuple[int, int]]) -> set[tuple[int, int]]:
    """The (key, velocity) pairs inside a zone's key and velocity ranges."""
    key_lo, key_hi = key_range(gens)
    value = gen_value(gens, GEN_VEL_RANGE)
    vel_lo, vel_hi = (0, 127) if value is None else (value & 0xFF, value >> 8)
    return {(k, v) for k, v in notes if key_lo <= k <= key_hi and vel_lo <= v <= vel_hi}


def resolve(presets: dict[tuple[int, int], int], bank: int, program: int, drum: bool) -> int | None:
    """TinySoundFont's tsf_channel_set_presetnumber lookup order."""
    order = [(DRUM_BANK | bank, program), (DRUM_BANK, program), (DRUM_BANK, 0), (bank, program)] if drum \
        else [(bank, program)]
    order.append((0, program))
    for key in order:
        if key in presets:
            return presets[key]
    return None


def subset(data: bytes, keys: dict) -> tuple[bytes, dict]:
    """The bank with only the presets, zones and samples that `keys` (from played()) reach; nothing else changes,
    so the cut renders what the whole bank renders for those notes."""
    sf = parse(data)
    phdr, inst, shdr = sf["phdr"], sf["inst"], sf["shdr"]
    presets = {(p[2], p[1]): i for i, p in enumerate(phdr[:-1])}
    wanted: dict[int, set[int]] = {}
    for (bank, program, drum), used in keys.items():
        index = resolve(presets, bank, program, drum)
        if index is not None:
            wanted.setdefault(index, set()).update(used)
    # Presets: keep the zones (and the global zone) that reach a played key.
    kept_presets = []
    inst_keys: dict[int, set[int]] = {}
    for index in sorted(wanted):
        p = phdr[index]
        pz = zones(sf["pbag"], sf["pgen"], sf["pmod"], p[3], phdr[index + 1][3])
        out = []
        for gens, mods in pz:
            target = gen_value(gens, GEN_INSTRUMENT)
            if target is None:
                out.append((gens, mods))  # the global zone
                continue
            reach = reached(gens, wanted[index])
            if reach:
                out.append((gens, mods))
                inst_keys.setdefault(target, set()).update(reach)
        kept_presets.append((p, out, wanted[index]))
    # Instruments: likewise, by the keys their presets send them.
    kept_insts = {}
    sample_ids = set()
    for target in sorted(inst_keys):
        i = inst[target]
        iz = zones(sf["ibag"], sf["igen"], sf["imod"], i[1], inst[target + 1][1])
        out = []
        for gens, mods in iz:
            sample = gen_value(gens, GEN_SAMPLE)
            if sample is None:
                out.append((gens, mods))
                continue
            if reached(gens, inst_keys[target]):
                out.append((gens, mods))
                sample_ids.add(sample)
                link = shdr[sample][8]
                if shdr[sample][9] & 0x0E and link < len(shdr) - 1:
                    sample_ids.add(link)  # the other side of a stereo pair
        kept_insts[target] = (i, out)
    # Samples: copied into a new sample chunk with the padding the format asks for.
    new_shdr, sample_map, smpl = [], {}, bytearray()
    for old in sorted(sample_ids):
        s = list(shdr[old])
        start, end = s[1], s[2]
        base = len(smpl) // 2
        smpl += sf["smpl"][2 * start:2 * end] + bytes(2 * SAMPLE_PAD)
        s[3] = base + (s[3] - start)
        s[4] = base + (s[4] - start)
        s[1], s[2] = base, base + (end - start)
        sample_map[old] = len(new_shdr)
        new_shdr.append(s)
    for s in new_shdr:
        if s[9] & 0x0E:
            s[8] = sample_map.get(s[8], 0)
    new_shdr.append([b"EOS"] + [0] * 6 + [0, 0, 0])
    # Instruments, renumbered.
    inst_map = {old: n for n, old in enumerate(sorted(kept_insts))}
    new_inst, ibag, igen, imod = [], [], [], []
    for old in sorted(kept_insts):
        i, iz = kept_insts[old]
        new_inst.append([i[0], len(ibag)])
        for gens, mods in iz:
            ibag.append([len(igen), len(imod)])
            gens = [list(g) for g in gens]
            for g in gens:
                if g[0] == GEN_SAMPLE:
                    g[1] = sample_map[g[1]]
            igen.extend(gens)
            imod.extend(list(m) for m in mods)
    new_inst.append([b"EOI", len(ibag)])
    ibag.append([len(igen), len(imod)])
    igen.append([0, 0])
    imod.append([0, 0, 0, 0, 0])
    # Presets, renumbered.
    new_phdr, pbag, pgen, pmod = [], [], [], []
    report = {}
    for p, pz, used in kept_presets:
        report[f"{p[2]}:{p[1]}"] = {"name": p[0].rstrip(b"\0").decode("latin-1"), "notes": len(used)}
        new_phdr.append([p[0], p[1], p[2], len(pbag), p[4], p[5], p[6]])
        for gens, mods in pz:
            pbag.append([len(pgen), len(pmod)])
            gens = [list(g) for g in gens]
            for g in gens:
                if g[0] == GEN_INSTRUMENT:
                    g[1] = inst_map[g[1]]
            pgen.extend(gens)
            pmod.extend(list(m) for m in mods)
    new_phdr.append([b"EOP", 0, 0, len(pbag), 0, 0, 0])
    pbag.append([len(pgen), len(pmod)])
    pgen.append([0, 0])
    pmod.append([0, 0, 0, 0, 0])
    # Write it out.
    def chunk(cid: bytes, body: bytes) -> bytes:
        return cid + struct.pack("<I", len(body)) + body + (b"\0" if len(body) & 1 else b"")

    def table(name: str, rows) -> bytes:
        fmt = PDTA[name]
        return chunk(name.encode(), b"".join(struct.pack(fmt, *row) for row in rows))

    info = b"INFO" + b"".join(chunk(cid, body) for cid, body in sf["info"])
    sdta = b"sdta" + chunk(b"smpl", bytes(smpl))
    pdta = b"pdta" + table("phdr", new_phdr) + table("pbag", pbag) + table("pmod", pmod) + table("pgen", pgen) + \
        table("inst", new_inst) + table("ibag", ibag) + table("imod", imod) + table("igen", igen) + \
        table("shdr", new_shdr)
    body = b"sfbk" + chunk(b"LIST", info) + chunk(b"LIST", sdta) + chunk(b"LIST", pdta)
    return b"RIFF" + struct.pack("<I", len(body)) + body, report


# --- the asset step -------------------------------------------------------------------------------------------

RETRY_WAITS_S = (5, 15, 45)  # between the four tries of a download
READ_TIMEOUT_S = 120  # one stalled read fails the try; a slow but moving download does not
PACKAGED_LICENSE = os.path.join(os.path.dirname(os.path.abspath(__file__)), LICENSE_NAME)


def fetch(url: str, sha256: str, way_out: str = "") -> bytes:
    """`url`'s bytes, which must hash to `sha256`; tried again on a network error. `way_out`: what to say when every
    try failed."""
    for attempt in range(len(RETRY_WAITS_S) + 1):
        try:
            with urllib.request.urlopen(url, timeout=READ_TIMEOUT_S) as response:
                data = response.read()
            break
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as error:
            if attempt == len(RETRY_WAITS_S):
                sys.exit(f"could not download {url} ({error}) after {attempt + 1} tries. {way_out}".rstrip())
            print(f"download failed ({error}); trying again in {RETRY_WAITS_S[attempt]} s", flush=True)
            time.sleep(RETRY_WAITS_S[attempt])
    digest = hashlib.sha256(data).hexdigest()
    if digest != sha256:
        sys.exit(f"{url}: SHA-256 {digest}, expected {sha256}")
    return data


def licence_text() -> bytes:
    """The bank's licence: the tools package's copy when it has the pinned one, else downloaded."""
    if os.path.isfile(PACKAGED_LICENSE):
        with open(PACKAGED_LICENSE, "rb") as file:
            data = file.read()
        if hashlib.sha256(data).hexdigest() == LICENSE_SHA256:
            return data
    return fetch(LICENSE_URL, LICENSE_SHA256)


def music_files() -> list[str]:
    return sorted(glob.glob(os.path.join(ASSETS, "mfx", "*.mid")) + glob.glob(os.path.join(ASSETS, "jbox", "*.mid")))


def make_bank(local: str | None, out: str) -> None:
    """Writes the cut bank and its licence to `out`; without `local`, skipped when they are there and newer than
    every MIDI file (no second download)."""
    target = os.path.join(out, BANK_NAME)
    paths = music_files()
    if not paths:
        sys.exit("no music in assets/mfx or assets/jbox: run the asset step's data copy first")
    fresh = os.path.isfile(target) and os.path.isfile(os.path.join(out, LICENSE_NAME)) and \
        os.path.getmtime(target) >= max(os.path.getmtime(p) for p in paths)
    if not local and fresh:
        print(f"music bank: {target} is up to date")
        return
    if local:
        with open(local, "rb") as file:
            data = file.read()
        if hashlib.sha256(data).hexdigest() != BANK_SHA256:
            sys.exit(f"{local} is not GeneralUser GS at {COMMIT}")
    else:
        data = fetch(BANK_URL, BANK_SHA256, f"Download it yourself from {BANK_URL} (any browser) and run the step "
                     "again with --music-bank <that file> (soundfont.py: --bank); it is checked by its SHA-256.")
    licence = licence_text()
    cut, report = subset(data, played(paths))
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, BANK_NAME), "wb") as file:
        file.write(cut)
    with open(os.path.join(out, LICENSE_NAME), "wb") as file:
        file.write(licence)
    print(f"music bank: {len(report)} presets, {len(cut) / 1e6:.1f} MB (from {len(data) / 1e6:.1f} MB) in {out}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bank")
    parser.add_argument("--out", default=OUT)
    args = parser.parse_args()
    make_bank(args.bank, args.out)


if __name__ == "__main__":
    main()
