"""Parity of verity-worldtool's file formats (server/src/tools/world) with the Python world tool's (client/tools/
worldimport: eo.py, pubs.py, serverpubs.py), for as long as both exist.

    python -I tests/tools/parity/formats_parity.py PROBE [--work DIR] [--seed N] [--mutations N]

PROBE is the C++ build's world_formats_probe. The harness writes the fixture worlds (import_fixtures/world.py), runs
the Python world tool's import on each to get the pubs it writes, and makes a seeded corpus of broken files from
them (cut short, bytes changed, put in, counts and magic letters changed). Every job (a number to encode or
decode, a pub read and re-split and written, a part check, a part listing and removal, a server pub read in both
modes and written back, a part name tested) runs through the Python modules and through the probe, on the same
paths. Both must give the same output for every job, and the folders they write must be identical byte for byte.

What must be identical, and what may differ (the stated exceptions, counted in the log):
- identical: every value, record, byte and count; every file written; which jobs fail, and of what kind (a pub that
  is not one, a number that does not fit, a file that cannot be read); the messages the world tool words itself
  (a pub's problems, the part check's, a number that does not fit), paths in them compared with '/' between folders;
- free text: why a file cannot be read (Python's errno text against the C++ tool's own wording) is not compared;
- a rule of the C++ tool's own: a part file's three digits are ASCII digits, as the original's "%03d" names are.
  Python's str.isdigit() also took digits like a superscript two; for those names Python says yes and C++ no.
- a rule of the C++ tool's own: a server pub read as REOSERV's own file (eolib) decodes its numbers as eolib does,
  where a 0 byte is a digit 0 like 254 and the value wraps as an i32. A srv job in that mode that differs is
  counted when it is identical once Python's decode is swapped for eolib's.

Exit 0 when everything else is identical, 1 with the first differences when not.
"""

import argparse
import contextlib
import io
import os
import random
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "client", "tools"))
sys.path.insert(0, os.path.join(REPO, "tests", "tools", "import_fixtures"))

import verity_worldtool  # noqa: E402
import world  # noqa: E402
from worldimport import eo, pubs, serverpubs  # noqa: E402

SERVER_PUBS = {
    serverpubs.SHOPS: "shops",
    serverpubs.MASTERS: "masters",
    serverpubs.INNS: "inns",
    serverpubs.DROPS: "drops",
    serverpubs.TALK: "talk",
}
READERS = {
    "shops": (serverpubs.read_shops, serverpubs.write_shops),
    "masters": (serverpubs.read_masters, serverpubs.write_masters),
    "inns": (serverpubs.read_inns, serverpubs.write_inns),
    "drops": (serverpubs.read_drops, serverpubs.write_drops),
    "talk": (serverpubs.read_talk, serverpubs.write_talk),
}


# Part names where the C++ tool's rule (ASCII digits) differs from Python's str.isdigit(): Python says yes.
NON_ASCII_DIGIT_NAMES = ["dat00\u00b2.eif", "dat\u0661\u0662\u0663.eif", "dtn\uff10\uff10\uff11.enf"]


# -- the Python side of each job: the same blocks the probe writes --

def text(value: str) -> bytes:
    return value.encode("utf-8", "surrogateescape")


def h(data) -> str:
    return (data if isinstance(data, bytes) else text(data)).hex()


def generic(path: str) -> str:
    """A path with '/' between folders, as the probe writes paths."""
    return path.replace(os.sep, "/")


def dump_pub(pub, out):
    out.append(f"header {h(pub.header)} count {pub.count}")
    for part in pub.parts_read:
        out.append(f"read {h(generic(part))}")
    for i, rec in enumerate(pub.records):
        line = f"record {h(rec)} name {h(pub.name_of(i))} fixed {h(pub.fixed_of(i))}"
        if pub.kind.name == "enf":
            line += f" type {pub.field(i, pubs.ENF_TYPE)} vendor {pub.field(i, pubs.ENF_VENDOR)}"
        out.append(line)


def dump_server(kind, value, out):
    if kind == "shops":
        for s in value:
            out.append(f"shop {s.vendor} {h(s.name)} {s.min_level} {s.max_level} {s.class_req}")
            for t in s.trades:
                out.append(f" trade {t.item} {t.buy} {t.sell} {t.max_amount}")
            for c in s.crafts:
                out.append(" craft " + " ".join(str(v) for v in [c.item] + [x for pair in c.ingredients for x in pair]))
    elif kind == "masters":
        for m in value:
            out.append(f"master {m.vendor} {h(m.name)} {m.min_level} {m.max_level} {m.class_req}")
            for s in m.skills:
                out.append(" skill " + " ".join(str(v) for v in [s.spell, s.level_req, s.class_req, s.price] +
                                                list(s.spell_reqs) + list(s.stat_reqs)))
    elif kind == "inns":
        for i in value:
            line = f"inn {i.vendor} {h(i.name)} " + " ".join(str(v) for v in i.spawn + i.sleep)
            line += f" {i.alternate_level} " + " ".join(str(v) for v in i.alternate)
            for q, a in zip(i.questions, i.answers):
                line += f" {h(q)}/{h(a)}"
            out.append(line)
    elif kind == "drops":
        for npc, drops in value.items():
            out.append(f"npc {npc}")
            for d in drops:
                out.append(f" drop {d.item} {d.min_amount} {d.max_amount} {d.rate}")
    else:
        for t in value:
            out.append(f"talk {t.npc} {t.rate}" + "".join(f" {h(m)}" for m in t.messages))


def run_python(args, out):
    cmd = args[0].decode()
    a = [x.decode("utf-8", "surrogateescape") for x in args]
    if cmd == "enc":
        out.append(h(eo.encode(int(a[1]), int(a[2]))))
    elif cmd == "dec":
        out.append(str(eo.decode(args[1])))
    elif cmd == "size":
        out.append(str(pubs.record_size(pubs.KINDS[a[1]], args[2], int(a[3]))))
    elif cmd == "srcparts":
        out.extend(h(generic(p)) for p in pubs.source_parts(a[1]))
    elif cmd == "pub":
        pub = pubs.read_source(pubs.KINDS[a[1]], a[2])
        dump_pub(pub, out)
        for part in pubs.split(pub):
            out.append(f"split {h(part)}")
        if len(a) > 3:
            for name, size in pubs.write_parts(pub, a[3]):
                out.append(f"wrote {name} {size}")
    elif cmd == "setfield":
        pub = pubs.read_source(pubs.KINDS[a[1]], a[2])
        if int(a[3]) >= len(pub.records):
            out.append("no such record")
            return
        pub.set_field(int(a[3]), (int(a[4]), int(a[5])), int(a[6]))
        dump_pub(pub, out)
    elif cmd == "check":
        out.extend(h(p) for p in pubs.check_parts(a[1]))
    elif cmd == "parts":
        out.extend(h(generic(p)) for p in pubs.part_files(pubs.KINDS[a[1]], a[2]))
    elif cmd == "rmparts":
        pubs.remove_parts(pubs.KINDS[a[1]], a[2])
        out.extend(h(n) for n in sorted(os.listdir(a[2])))
    elif cmd == "ispart":
        out.append(str(pubs.is_part(pubs.KINDS[a[1]], a[2])))
    elif cmd == "srv":
        with open(a[2], "rb") as handle:
            data = handle.read()
        read, write = READERS[a[1]]
        value = read(data, eolib=a[3] == "1")
        if value is None:
            out.append("none")
            return
        dump_server(a[1], value, out)
        try:
            out.append(f"written {h(write(value))}")
        except ValueError as error:
            out.append(f"RangeError: {error}")
    else:
        out.append("unknown command")


def eolib_decode(data):
    """eolib's decode_number (the C++ DecodeEolibNumber): each of the first four bytes a digit, 0 and 254 both 0,
    in i32. The same rule import_parity.py puts into Python."""
    value = 0
    for i, scale in enumerate((1, 253, 253 ** 2, 253 ** 3)):
        digit = data[i] if i < len(data) and data[i] != 0 else 254
        value += (1 if digit == 254 else digit) * scale - scale
    value &= 0xFFFFFFFF
    return value - 2 ** 32 if value >= 2 ** 31 else value


class _EolibEo:
    """The eo module with eolib's decode."""

    decode = staticmethod(eolib_decode)

    def __getattr__(self, name):
        return getattr(eo, name)


def python_eolib(job):
    """One srv job through Python with eolib's decode put in."""
    saved = serverpubs.eo
    serverpubs.eo = _EolibEo()
    try:
        return python_side([job])
    finally:
        serverpubs.eo = saved


def python_side(jobs):
    out = []
    for job in jobs:
        try:
            run_python(job, out)
        except ValueError as error:
            out.append(f"RangeError: {error}")
        except pubs.PubError as error:
            out.append(f"PubError: {error}")
        except OSError as error:
            out.append(f"FileError: {error}")
        except Exception as error:  # noqa: BLE001 - shows as a difference
            out.append(f"Python exception: {type(error).__name__}: {error}")
        out.append(".")
    return out


# -- the corpus --

def arg(value) -> str:
    return "x" + (value if isinstance(value, bytes) else text(str(value))).hex()


def number_jobs(rng):
    jobs = []
    for width in (1, 2, 3, 4):
        top = eo.MAX[width]
        values = set(range(0, 300)) | {-2, -1, top - 1, top, top + 1, top + 2}
        for k in (1, 2, 3, 4):
            values |= {253 ** k + d for d in (-2, -1, 0, 1, 2)}
        values |= {rng.randint(0, top + 10) for _ in range(500)}
        jobs += [(b"enc", str(v).encode(), str(width).encode()) for v in sorted(values)]
    jobs += [(b"dec", bytes([a, b])) for a in range(256) for b in range(256)]
    jobs += [(b"dec", b"")]
    jobs += [(b"dec", bytes(rng.randrange(256) for _ in range(rng.randint(1, 5)))) for _ in range(5000)]
    return jobs


def mutate(rng, data: bytes) -> bytes:
    data = bytearray(data)
    for _ in range(rng.randint(1, 3)):
        how = rng.randrange(7)
        if how == 0 and data:
            del data[rng.randrange(len(data)):]
        elif how == 1 and data:
            data[rng.randrange(len(data))] = rng.randrange(256)
        elif how == 2:
            data.insert(rng.randint(0, len(data)), rng.randrange(256))
        elif how == 3 and len(data) > 9:
            data[7:9] = bytes(rng.choice([(1, 254), (254, 254), (0, 0), (rng.randrange(256), rng.randrange(256))]))
        elif how == 4:
            data += bytes(rng.randrange(256) for _ in range(rng.randint(1, 40)))
        elif how == 5 and len(data) >= 3:
            data[rng.randrange(3)] = rng.randrange(65, 91)
        elif how == 6 and data:
            at = rng.randrange(len(data))
            data[at:at] = bytes([rng.choice([0, 1, 252, 253, 254, 255])] * rng.randint(1, 4))
    return bytes(data)


def build_worlds(work):
    worlds = os.path.join(work, "worlds")
    world.make_base(os.path.join(worlds, "base"))
    world.make_eoserv(os.path.join(worlds, "eoserv"))
    world.make_eoserv(os.path.join(worlds, "etheos"), "etheos")
    world.make_reoserv(os.path.join(worlds, "reoserv"))
    world.make_reoserv(os.path.join(worlds, "reoserv-json"), json_pubs=True)
    for kind in ("eoserv", "etheos", "reoserv"):
        out = os.path.join(worlds, f"out-{kind}")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = verity_worldtool.main(["import", "--source", kind, "--from", os.path.join(worlds, kind), "--base",
                                          os.path.join(worlds, "base"), "--to", out, "--accept-loss", "--report",
                                          "json"])
        if code != 0 or not os.path.isdir(out):
            raise SystemExit(f"the Python import of the {kind} fixture exits {code}")
    return worlds


def pub_files(root):
    found = []
    for folder, dirs, names in os.walk(root):
        dirs.sort()
        for name in sorted(names):
            if any(pubs.is_part(kind, name) for kind in pubs.KINDS.values()) or name in SERVER_PUBS:
                found.append(os.path.join(folder, name))
    return found


def file_jobs(work, worlds, rng, mutations):
    jobs = []
    files = pub_files(worlds)
    corpus = os.path.join(work, "corpus")
    os.makedirs(corpus)
    serial = 0
    sources = []  # (kind, first part)
    servers = list(f for f in files if os.path.basename(f) in SERVER_PUBS)
    for path in files:
        name = os.path.basename(path)
        for kind in pubs.KINDS.values():
            if pubs.is_part(kind, name) and name.lower().endswith("001." + kind.name):
                sources.append((kind, path))
    # broken copies: a folder each, so the parts after a first part are found as EOSERV finds them
    for kind, first in list(sources):
        parts = pubs.source_parts(first)
        for _ in range(mutations):
            serial += 1
            folder = os.path.join(corpus, f"m{serial:05d}")
            os.makedirs(folder)
            victim = rng.randrange(len(parts))
            for i, part in enumerate(parts):
                with open(part, "rb") as handle:
                    data = handle.read()
                with open(os.path.join(folder, os.path.basename(part)), "wb") as handle:
                    handle.write(mutate(rng, data) if i == victim else data)
            sources.append((kind, os.path.join(folder, os.path.basename(first))))
    for path in list(servers):
        for _ in range(mutations):
            serial += 1
            folder = os.path.join(corpus, f"s{serial:05d}")
            os.makedirs(folder)
            with open(path, "rb") as handle:
                data = handle.read()
            target = os.path.join(folder, os.path.basename(path))
            with open(target, "wb") as handle:
                handle.write(mutate(rng, data))
            servers.append(target)
    written = os.path.join(work, "written")
    for n, (kind, first) in enumerate(sources):
        out = os.path.join(written, f"w{n:05d}")
        os.makedirs(out)
        jobs.append((b"srcparts", text(first)))
        jobs.append((b"pub", text(kind.name), text(first), text(out)))
        jobs.append((b"pub", text(kind.name), text(first)))
        jobs.append((b"check", text(out)))
        if kind.name == "enf":
            jobs.append((b"setfield", b"enf", text(first), b"0", b"9", b"2", str(rng.randint(0, 64010)).encode()))
    for path in servers:
        with open(path, "rb") as handle:
            data = handle.read()
        for kind in READERS:  # every reader on every file: the others mostly find no magic
            for eolib in (b"0", b"1"):
                jobs.append((b"srv", kind.encode(), text(path), eolib))
        for at in (0, 1, 3, 10, len(data) - 1, len(data)):
            for kind in pubs.KINDS:
                jobs.append((b"size", kind.encode(), data, str(max(at, 0)).encode()))
    folders = sorted({os.path.dirname(f) for f in files} | {os.path.dirname(f) for _, f in sources})
    for folder in folders:
        jobs.append((b"check", text(folder)))
        for kind in pubs.KINDS:
            jobs.append((b"parts", kind.encode(), text(folder)))
    # removal, on a copy of each folder that holds parts (made anew before each side runs)
    removal = []
    for n, folder in enumerate(f for f in folders if not f.startswith(corpus)):
        removal.append((folder, os.path.join(work, "removal", f"r{n:03d}")))
        for kind in pubs.KINDS:
            jobs.append((b"rmparts", kind.encode(), text(removal[-1][1])))
    jobs.append((b"check", text(os.path.join(work, "no such folder"))))
    jobs.append((b"pub", b"eif", text(os.path.join(work, "no such folder", "dat001.eif"))))
    jobs.append((b"pub", b"eif", text(os.path.join(work, "corpus"))))  # a folder
    names = NON_ASCII_DIGIT_NAMES + ["dat001.eif", "DAT001.EIF", "dat01.eif", "dat0001.eif", "dat001.eif.bak",
             "dat001.e\u0130f", "\u0130at001.eif", "dtn999.enf", "dsl000.esf",
             "dat123.ecf", "dat12a.ecf", "DaT001.EcF", "dat001.\u212aif", "dat001eif", "", "dat001.eif\u00a0"]
    for name in names:
        for kind in pubs.KINDS:
            jobs.append((b"ispart", kind.encode(), text(name)))
    return jobs, removal


def fresh_side(work, removal):
    for name in ("written",):
        path = os.path.join(work, name)
        for entry in sorted(os.listdir(path)):
            shutil.rmtree(os.path.join(path, entry))
            os.makedirs(os.path.join(path, entry))
    shutil.rmtree(os.path.join(work, "removal"), ignore_errors=True)
    for source, copy in removal:
        shutil.copytree(source, copy)


def snapshot(root):
    files = {}
    for folder, dirs, names in os.walk(root):
        dirs.sort()
        for name in names:
            path = os.path.join(folder, name)
            with open(path, "rb") as handle:
                files[os.path.relpath(path, root)] = handle.read()
        if not names and not dirs:
            files[os.path.relpath(folder, root) + os.sep] = None
    return files


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("probe")
    parser.add_argument("--work")
    parser.add_argument("--seed", type=int, default=28)
    parser.add_argument("--mutations", type=int, default=40)
    args = parser.parse_args(argv)
    work = args.work or tempfile.mkdtemp(prefix="formats-parity-")
    if os.path.exists(work) and os.listdir(work):
        raise SystemExit(f"{work}: not empty")
    os.makedirs(work, exist_ok=True)
    rng = random.Random(args.seed)
    worlds = build_worlds(work)
    files, removal = file_jobs(work, worlds, rng, args.mutations)
    jobs = number_jobs(rng) + files
    with open(os.path.join(work, "jobs.txt"), "w", encoding="ascii", newline="\n") as handle:
        for job in jobs:
            handle.write(" ".join(arg(x) for x in job) + "\n")

    fresh_side(work, removal)
    expected = python_side(jobs)
    py_written = {"written": snapshot(os.path.join(work, "written")),
                  "removal": snapshot(os.path.join(work, "removal"))}

    fresh_side(work, removal)
    probe = [os.path.abspath(args.probe), os.path.join(work, "jobs.txt"), os.path.join(work, "probe-out.txt")]
    result = subprocess.run(probe, capture_output=True, timeout=1500)
    if result.returncode != 0:
        print(result.stderr.decode(errors="replace"))
        print(f"the probe exits {result.returncode}")
        return 1
    with open(os.path.join(work, "probe-out.txt"), encoding="utf-8", errors="surrogateescape", newline="\n") as f:
        got = f.read().split("\n")[:-1]
    cpp_written = {"written": snapshot(os.path.join(work, "written")),
                   "removal": snapshot(os.path.join(work, "removal"))}

    blocks = {"py": split_blocks(expected), "cpp": split_blocks(got)}
    differ = []
    if len(blocks["py"]) != len(jobs) or len(blocks["cpp"]) != len(jobs):
        differ.append(f"blocks: {len(jobs)} jobs, Python {len(blocks['py'])}, C++ {len(blocks['cpp'])}")
    by_command = {}
    stated = {"why a file cannot be read": 0, "a part name with digits that are not ASCII": 0,
              "eolib's numbers in REOSERV's own server pubs": 0}
    for n, (a, b) in enumerate(zip(blocks["py"], blocks["cpp"])):
        a, b = normalise(a, stated), normalise(b, None)
        if jobs[n][0] == b"ispart" and jobs[n][2].decode() in NON_ASCII_DIGIT_NAMES:
            if (a, b) == (["True"], ["False"]) or (a, b) == (["False"], ["False"]):
                stated["a part name with digits that are not ASCII"] += a != b
                continue
        if a != b and jobs[n][0] == b"srv" and jobs[n][3] == b"1":
            if normalise(split_blocks(python_eolib(jobs[n]))[0], None) == b:
                stated["eolib's numbers in REOSERV's own server pubs"] += 1
                continue
        if a != b:
            command = jobs[n][0].decode()
            by_command[command] = by_command.get(command, 0) + 1
            if by_command[command] <= 5:
                differ.append(f"job {n} {command}: Python {a[:3]} C++ {b[:3]}")
    if by_command:
        differ.insert(0, "jobs that differ: " + ", ".join(f"{k} {v}" for k, v in sorted(by_command.items())))
    for name in ("written", "removal"):
        if py_written[name] != cpp_written[name]:
            keys = sorted(set(py_written[name]) ^ set(cpp_written[name]))
            keys += sorted(k for k in set(py_written[name]) & set(cpp_written[name])
                           if py_written[name][k] != cpp_written[name][k])
            differ.append(f"{name}: {len(keys)} file(s) differ, first {keys[:5]}")
    kinds = {}
    for job in jobs:
        kinds[job[0].decode()] = kinds.get(job[0].decode(), 0) + 1
    errors = sum(1 for line in expected if line.split(":")[0] in ("RangeError", "PubError", "FileError"))
    print(f"Python {sys.version.split()[0]}")
    print(f"formats parity: {len(jobs)} jobs ({', '.join(f'{k} {v}' for k, v in sorted(kinds.items()))})")
    print(f"  {errors} of them end in an error on both sides; {len(py_written['written'])} written file(s), "
          f"{len(py_written['removal'])} left after removal")
    if any(line.startswith("Python exception") for line in expected):
        differ.append("a job raised an exception the probe does not model")
    if differ:
        print(f"DIFFERENT: {len(differ)}")
        for line in differ[:30]:
            print("  " + line)
        return 1
    print("IDENTICAL: every job's output and every written file, apart from the stated exceptions:")
    for what, count in stated.items():
        print(f"  {what}: {count} job(s)")
    if not args.work:
        shutil.rmtree(work, ignore_errors=True)
    return 0


def normalise(block, stated):
    """A job's lines with the free text taken out: why a file cannot be read, and the separators in a message's
    paths."""
    out = []
    for line in block:
        if line.startswith("FileError: "):
            if stated is not None:
                stated["why a file cannot be read"] += 1
            line = "FileError"
        elif line.startswith("PubError: "):
            line = line.replace("\\", "/")
        out.append(line)
    return out


def split_blocks(lines):
    blocks, current = [], []
    for line in lines:
        if line == ".":
            blocks.append(current)
            current = []
        else:
            current.append(line)
    return blocks


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
