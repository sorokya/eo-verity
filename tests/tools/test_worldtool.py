"""verity-worldtool (server/src/tools/world/; docs/server/EOSERV_IMPORT.md 8.3, 10.2), the built program run as an
operator runs it: the pub re-split, the INI files as EOSERV reads them, etheos's speech.ini, REOSERV's world, each
converted server pub as the original's loader reads it, the report's issues and exit codes, verify, the client overlay
a site is built with (verify --site), the quests translated into the original's language, and REOSERV's JSON pubs.
Every fixture is written by tests/tools/import_fixtures/world.py (the quests are tests/fixtures/import/quests/source);
nothing comes from the licensed game data. The pieces inside the program have their own C++ tests (tests/tools/cpp/).

The program is VERITY_WORLDTOOL (a path, from the repository when relative), else the first build of it that exists
(build/windows-clang-release, windows-clang, linux-gcc-release, linux-gcc); without one, every test here skips."""

import json
import os
import random
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "import_fixtures"))

import world  # noqa: E402

GOLDEN = os.path.join(REPO, "tests", "fixtures", "import", "world")
QUESTS = os.path.join(REPO, "tests", "fixtures", "import", "quests")
BUILDS = ("windows-clang-release", "windows-clang", "linux-gcc-release", "linux-gcc")
TIMEOUT = 300  # seconds for one run of the program


def find_tool():
    """The program to test, and why there is none when there is none."""
    exe = "verity-worldtool.exe" if os.name == "nt" else "verity-worldtool"
    given = os.environ.get("VERITY_WORLDTOOL")
    if given:
        path = given if os.path.isabs(given) else os.path.join(REPO, given)
        return (path, None) if os.path.isfile(path) else (None, f"VERITY_WORLDTOOL={given}: no such file")
    for build in BUILDS:
        path = os.path.join(REPO, "build", build, "server", "src", "tools", "world", exe)
        if os.path.isfile(path):
            return path, None
    return None, (f"no verity-worldtool built (build/{{{','.join(BUILDS)}}}/server/src/tools/world/{exe}); build it, "
                  "or set VERITY_WORLDTOOL")


TOOL, NO_TOOL = find_tool()


def run_tool(*args):
    """One run of the program, at the lowest priority and with no console: (exit code, stdout, stderr)."""
    options = dict(stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                   timeout=TIMEOUT)
    if os.name == "nt":
        options["creationflags"] = 0x40 | 0x08000000  # IDLE_PRIORITY_CLASS, CREATE_NO_WINDOW
    else:
        options["preexec_fn"] = lambda: os.nice(19)
    done = subprocess.run([TOOL] + [str(a) for a in args], **options)
    return done.returncode, done.stdout, done.stderr


def verify_problems(folder):
    """verify's problems for a server folder ([] when it finds none), from its output."""
    code, out, err = run_tool("verify", "--server", folder)
    if code == 0:
        return []
    lines = out.strip().splitlines()
    return [line for line in lines if not line.startswith(("verify: ", "exit "))] or [f"exit {code}: {out}{err}"]


# -- the original's files, read as the original reads them (the test's own readers) ----------------------------

def decode(data: bytes) -> int:
    """DecodeNumber: base 253, each digit + 1, in order; a 254 (or a 0) ends the number."""
    value, scale = 0, 1
    for digit in data:
        if digit in (254, 0):
            break
        value += (digit - 1) * scale
        scale *= 253
    return value


# The client pubs: kind -> (the part's name prefix, the bytes after the name (and shout), a name and a shout).
KINDS = {"eif": ("dat", 58, False), "enf": ("dtn", 39, False), "esf": ("dsl", 51, True), "ecf": ("dat", 14, False)}


def part_name(kind: str, part: int) -> str:
    return f"{KINDS[kind][0]}{part:03d}.{kind}"


def record_size(kind: str, data: bytes, at: int) -> int:
    """The size of the record at `at`, or 0 when it runs past the end (the server's Versions.cpp recordSize)."""
    _, fixed, two_names = KINDS[kind]
    if two_names:
        size = 2 + decode(data[at:at + 1]) + decode(data[at + 1:at + 2]) + fixed if at + 2 <= len(data) else 0
    else:
        size = 1 + decode(data[at:at + 1]) + fixed if at + 1 <= len(data) else 0
    return size if size and at + size <= len(data) else 0


def records_in(kind: str, path: str) -> int:
    """The number of whole records in one part file, after its 10-byte header."""
    with open(path, "rb") as handle:
        data = handle.read()
    count, at = 0, 10
    while at < len(data):
        size = record_size(kind, data, at)
        assert size, f"{path}: record {count + 1} runs past the end of the file"
        count, at = count + 1, at + size
    return count


class Pub:
    """A client pub read from its first part and the parts after it until its header's count, as EOSERV reads one."""

    def __init__(self, kind: str, folder: str):
        self.kind, self.header, self.records, self.parts_read = kind, None, [], []
        for part in range(1, 1000):
            path = os.path.join(folder, part_name(kind, part))
            if not os.path.isfile(path):
                break
            with open(path, "rb") as handle:
                data = handle.read()
            if self.header is None:
                self.header = data[:10]
            self.parts_read.append(path)
            at = 10
            while len(self.records) < decode(self.header[7:9]) and at < len(data):
                size = record_size(kind, data, at)
                assert size, f"{path}: record {len(self.records) + 1} runs past the end of the file"
                self.records.append(data[at:at + size])
                at += size
            if len(self.records) >= decode(self.header[7:9]):
                break

    def name_of(self, index: int) -> bytes:
        record = self.records[index]
        start = 2 if KINDS[self.kind][2] else 1
        return record[start:start + decode(record[0:1])]

    def field(self, index: int, at: tuple) -> int:
        fixed = self.records[index][-KINDS[self.kind][1]:]
        return decode(fixed[at[0]:at[0] + at[1]])


class _Reader:
    """AnsiString's SubString and Delete over a server pub's bytes after the magic, 1-based as the loaders use them;
    a SubString past the end gives what is there."""

    def __init__(self, data: bytes):
        self.data = data

    def sub(self, start: int, length: int) -> bytes:
        return self.data[start - 1:start - 1 + length]

    def num(self, start: int, length: int) -> int:
        return decode(self.sub(start, length))

    def delete(self, length: int) -> None:
        self.data = self.data[length:]


def read_shops(data: bytes):
    """Shopvalues.cpp LoadShops, step for step (its loop ends when 9 bytes or fewer are left)."""
    if data[:3] != b"ESF":
        return None
    r, shops = _Reader(data[3:]), []
    while True:
        n = r.num(3, 1)
        shop = world.Shop(r.num(1, 2), r.sub(4, n), r.num(n + 4, 1), r.num(n + 5, 1), r.num(n + 6, 1))
        trades, crafts = r.num(n + 7, 2), r.num(n + 9, 1)
        r.delete(n + 9)
        for _ in range(trades):
            shop.trades.append(world.Trade(r.num(1, 2), r.num(3, 3), r.num(6, 3), r.num(9, 1)))
            r.delete(9)
        for _ in range(crafts):
            shop.crafts.append(world.Craft(r.num(1, 2), [(r.num(3 + 3 * i, 2), r.num(5 + 3 * i, 1)) for i in range(4)]))
            r.delete(14)
        shops.append(shop)
        if len(r.data) <= 9:
            return shops


def read_masters(data: bytes):
    """Learnvalues.cpp LoadSkillMasters."""
    if data[:3] != b"EMF":
        return None
    r, masters = _Reader(data[3:]), []
    while True:
        n = r.num(3, 1)
        master = world.Master(r.num(1, 2), r.sub(4, n), r.num(n + 4, 1), r.num(n + 5, 1), r.num(n + 6, 1))
        count = r.num(n + 7, 2)
        r.delete(n + 8)
        for _ in range(count):
            master.skills.append(world.Skill(r.num(1, 2), r.num(3, 1), r.num(4, 1), r.num(5, 4),
                                             [r.num(9 + 2 * i, 2) for i in range(4)],
                                             [r.num(17 + 2 * i, 2) for i in range(6)]))
            r.delete(28)
        masters.append(master)
        if len(r.data) <= 9:
            return masters


def read_inns(data: bytes):
    """Innvalues.cpp LoadInns (its loop ends when 15 bytes or fewer are left)."""
    if data[:3] != b"EID":
        return None
    r, inns = _Reader(data[3:]), []
    while True:
        n = r.num(3, 1)
        inn = world.Inn(r.num(1, 2), r.sub(4, n), (r.num(n + 4, 2), r.num(n + 6, 1), r.num(n + 7, 1)),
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
        if len(r.data) <= 15:
            return inns


def read_drops(data: bytes):
    """Npcvalues.cpp LoadDrops: npc id -> [Drop] (an npc's later records add to its list)."""
    if data[:3] != b"EDF":
        return None
    r, drops = _Reader(data[3:]), {}
    while True:
        npc, count = r.num(1, 2), r.num(3, 2)
        r.delete(4)
        for _ in range(count):
            drops.setdefault(npc, []).append(world.Drop(r.num(1, 2), r.num(3, 3), r.num(6, 3), r.num(9, 2)))
            r.delete(10)
        if len(r.data) <= 3:
            return drops


def read_talk(data: bytes):
    """Npcvalues.cpp LoadTalk."""
    if data[:3] != b"ETF":
        return None
    r, talk = _Reader(data[3:]), []
    while True:
        npc, rate, count = r.num(1, 2), r.num(3, 1), r.num(4, 1)
        r.delete(4)
        messages = []
        for _ in range(count):
            length = r.num(1, 1)
            messages.append(r.sub(2, length))
            r.delete(length + 1)
        talk.append(world.Talk(npc, rate, messages))
        if len(r.data) <= 3:
            return talk


# The original's quest reader (Questengine.cpp LoadQuest's tokenizer and ParseToken), for reading back what the
# import writes: the words it registers, and its 4 arguments an action or rule.
ACTIONS = ("AddNpcText", "AddNpcInput", "AddNpcChat", "SetMap", "GiveItem", "RemoveItem", "End", "Reset", "SetClass",
           "PlayMusic", "PlaySound", "ShowHint", "GiveExp", "RemoveExp", "GiveKarma", "RemoveKarma", "Quake",
           "EffectOnPlayer", "EffectOnCoord", "ResetDaily")
RULES = ("TalkedToNpc", "InputNpc", "GotItems", "LostItems", "Die", "Disconnect", "TimeElapsed", "KilledNpcs",
         "KilledPlayers", "EnterCoord", "EnterMap", "LeaveMap", "Always", "DoneDaily")
ARG_SLOTS = 4
COUNTER_SLOTS = 5  # Playerquest.h QUEST_COUNTER_SLOTS
INT_MAX = 2 ** 31 - 1


class OriginalState:
    def __init__(self, name):
        self.name, self.desc, self.actions, self.rules = name, "", [], []  # [name, [4]], [name, [4], goto]


class OriginalQuest:
    def __init__(self):
        self.name, self.version, self.states = None, None, []


def original_tokens(text: str) -> list:
    """The tokens as LoadQuest cuts them: at a space, tab, comma, ; or line end (which also drops the character
    before the \\n), with ( ) { } on their own, "a text" as one token (none when empty), // to the line end skipped."""
    out = []
    s, pos, n = 0, 1, len(text)
    in_quote = in_comment = False
    while n - s > 0:
        left = n - s
        c = text[s + pos - 1]
        if in_quote:
            if c == '"' or c == "\n":
                in_quote = False
                keep = pos - 1 if c == '"' else pos - 2
                if keep > 0:
                    out.append(text[s:s + keep])
                s, pos = s + pos, 1
            elif left == pos:
                break
            else:
                pos += 1
        elif in_comment:
            if c == "\n":
                in_comment = False
                s, pos = s + pos, 1
            elif left == pos:
                break
            else:
                pos += 1
        elif c == '"':
            in_quote = True
            s, pos = s + pos, 1
        elif c == "/" and left != pos and text[s + pos] == "/":
            in_comment = True
            s, pos = s + pos + 1, 1
        elif c in " ,;\t":
            if pos > 1:
                out.append(text[s:s + pos - 1])
            s, pos = s + pos, 1
        elif c in "(){}":
            if pos > 1:
                out.append(text[s:s + pos - 1])
            out.append(c)
            s, pos = s + pos, 1
        elif c == "\n":
            if pos > 2:
                out.append(text[s:s + pos - 2])
            s, pos = s + pos, 1
        elif left == pos:
            out.append(text[s:])
            break
        else:
            pos += 1
    return out


def read_original(text: str) -> OriginalQuest:
    """A quest file as the original's ParseToken builds it (Questengine.cpp:270-460)."""
    q = OriginalQuest()
    st = dict(in_state=False, action=None, in_action_args=False, rule=None, in_rule_args=False, expect_goto=False,
              expect_goto_name=False, expect_desc=False, expect_name=False, expect_version=False, expect_brace=False,
              expect_state_name=False)
    current = {"state": None, "action": None, "rule": None}
    for token in original_tokens(text):
        if st["in_state"]:
            state = current["state"]
            if st["action"]:
                if token == ")":
                    st["action"], st["in_action_args"] = None, False
                    continue
                if st["in_action_args"] and "" in current["action"][1]:
                    data = current["action"][1]
                    data[data.index("")] = token
                    continue
                if token == "(":
                    current["action"] = [st["action"], [""] * ARG_SLOTS]
                    state.actions.append(current["action"])
                    st["in_action_args"] = True
                    continue
            if st["expect_goto"]:
                if st["expect_goto_name"]:
                    current["rule"][2] = token
                    st["expect_goto"] = False
                    continue
                if token == "goto":
                    st["expect_goto_name"] = True
                    continue
                st["expect_goto"] = False
            if st["rule"]:
                if token == ")":
                    st["rule"], st["in_rule_args"], st["expect_goto"] = None, False, True
                    continue
                if st["in_rule_args"] and "" in current["rule"][1]:
                    data = current["rule"][1]
                    data[data.index("")] = token
                    continue
                if token == "(":
                    current["rule"] = [st["rule"], [""] * ARG_SLOTS, ""]
                    state.rules.append(current["rule"])
                    st["in_rule_args"], st["expect_goto_name"], st["expect_goto"] = True, False, False
                    continue
            if token.lower() == "desc":
                st["expect_desc"] = True
                continue
            if st["expect_desc"]:
                state.desc = token
                st["expect_desc"] = False
                continue
            if len(token) >= 3 and token in ACTIONS:
                st["action"], st["in_action_args"] = token, False
                continue
            if len(token) >= 3 and token in RULES:
                st["rule"], st["in_rule_args"] = token, False
                continue
        low = token.lower()
        if low == "questname":
            st["expect_name"] = True
            continue
        if low == "version":
            st["expect_version"] = True
            continue
        if low == "state":
            st["expect_brace"] = st["expect_state_name"] = True
            continue
        if st["expect_name"]:
            q.name = token
            st["expect_name"] = False
        if st["expect_version"]:
            try:
                value = int(token, 10)
                if -2 ** 31 <= value <= INT_MAX:
                    q.version = value
            except ValueError:
                pass
            st["expect_version"] = False
        if st["expect_state_name"]:
            current["state"] = OriginalState(token)
            st["expect_state_name"] = False
        if token == "{":
            st["in_state"] = st["expect_brace"]
            st["expect_brace"] = False
        elif token == "}" and st["in_state"]:
            q.states.append(current["state"])
            st["expect_desc"] = st["in_state"] = False
    return q


def golden_quest(name: str) -> bytes:
    with open(os.path.join(QUESTS, "translated", name), "rb") as handle:
        return handle.read()


def expected_quests() -> dict:
    with open(os.path.join(QUESTS, "expected.json"), encoding="utf-8") as handle:
        return json.load(handle)["quests"]


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    def _fn(dll, name, restype, *argtypes):
        function = getattr(dll, name)
        function.restype, function.argtypes = restype, argtypes
        return function

    _GetCurrentProcess = _fn(_kernel, "GetCurrentProcess", wintypes.HANDLE)
    _CloseHandle = _fn(_kernel, "CloseHandle", wintypes.BOOL, wintypes.HANDLE)
    _LocalFree = _fn(_kernel, "LocalFree", ctypes.c_void_p, ctypes.c_void_p)
    _OpenProcessToken = _fn(_advapi, "OpenProcessToken", wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD,
                            ctypes.POINTER(wintypes.HANDLE))
    _GetTokenInformation = _fn(_advapi, "GetTokenInformation", wintypes.BOOL, wintypes.HANDLE, ctypes.c_int,
                               ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
    _EqualSid = _fn(_advapi, "EqualSid", wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p)
    _GetSecurityDescriptorControl = _fn(_advapi, "GetSecurityDescriptorControl", wintypes.BOOL, ctypes.c_void_p,
                                        ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.DWORD))
    _GetNamedSecurityInfoW = _fn(_advapi, "GetNamedSecurityInfoW", wintypes.DWORD, wintypes.LPCWSTR, ctypes.c_int,
                                 wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                                 ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))
    _GetAce = _fn(_advapi, "GetAce", wintypes.BOOL, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))

    def is_owner_only(path: str) -> bool:
        """True when the file's access list is protected (SE_DACL_PROTECTED) and allows the current user alone."""
        token = wintypes.HANDLE()
        if not _OpenProcessToken(_GetCurrentProcess(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
            raise OSError(ctypes.get_last_error(), "cannot read the current user's token")
        try:
            size = wintypes.DWORD(0)
            _GetTokenInformation(token, 1, None, 0, ctypes.byref(size))  # TokenUser
            user = ctypes.create_string_buffer(size.value)
            if not _GetTokenInformation(token, 1, user, size, ctypes.byref(size)):
                raise OSError(ctypes.get_last_error(), "cannot read the current user's token")
        finally:
            _CloseHandle(token)
        sid = ctypes.c_void_p.from_buffer(user).value
        dacl, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
        if _GetNamedSecurityInfoW(os.path.abspath(path), 1, 0x4, None, None, ctypes.byref(dacl), None,
                                  ctypes.byref(descriptor)) != 0:  # SE_FILE_OBJECT, DACL_SECURITY_INFORMATION
            return False
        try:
            control, revision = wintypes.WORD(), wintypes.DWORD()
            if not dacl.value or not _GetSecurityDescriptorControl(descriptor, ctypes.byref(control),
                                                                   ctypes.byref(revision)):
                return False
            count = ctypes.c_uint16.from_address(dacl.value + 4).value  # ACL's AceCount
            if not control.value & 0x1000 or count == 0:
                return False
            for index in range(count):
                ace = ctypes.c_void_p()
                if not _GetAce(dacl, index, ctypes.byref(ace)):
                    return False
                if ctypes.c_ubyte.from_address(ace.value).value == 0 and not _EqualSid(ace.value + 8, sid):
                    return False  # an ACCESS_ALLOWED_ACE for someone else (its SID follows the header and the mask)
            return True
        finally:
            _LocalFree(descriptor)
else:
    def is_owner_only(path: str) -> bool:
        """True when only the file's owner, the current user, has any access to it."""
        info = os.stat(path)
        return info.st_uid == os.geteuid() and not stat.S_IMODE(info.st_mode) & 0o077


@unittest.skipUnless(TOOL, NO_TOOL)
class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="worldtool-test-")
        self.base = os.path.join(self.tmp, "base")
        self.src = os.path.join(self.tmp, "eoserv")
        self.to = os.path.join(self.tmp, "out")
        world.make_base(self.base)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def source(self, kind="eoserv"):
        world.make_eoserv(self.src, kind)

    def write(self, rel, text):
        world.write_text(os.path.join(self.src, rel), text)

    def run_import(self, *extra, kind="eoserv"):
        code, out, err = run_tool("import", "--source", kind, "--from", self.src, "--base", self.base, "--to",
                                  self.to, "--report", "json", *extra)
        report = json.loads(out) if out.strip() else None
        return code, report, err

    def issues(self, report, code):
        return [i for i in report["issues"] if i["code"] == code]

    def read(self, rel):
        with open(os.path.join(self.to, rel), "rb") as handle:
            return handle.read()

    def proposed(self):
        """import/server.ini.proposed's keys and values."""
        lines = self.read("import/server.ini.proposed").decode("latin-1").split("\r\n")
        return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


class ConfigTest(Folder):
    """EOSERV's Config::Read and util::tdparse, one line form at a time, as the settings the import proposes show
    them (a value through server.ini.proposed, a key through config_not_carried's list)."""

    def config(self, files):
        self.source()
        for rel, text in files.items():
            self.write(rel, text)
        code, report, err = self.run_import("--accept-loss")
        self.assertEqual(code, 0, err)
        lost = [x for i in self.issues(report, "config_not_carried") if i["file"] == "config.ini" for x in i["lost"]]
        return self.proposed(), lost

    def test_line_forms(self):
        proposed, lost = self.config({"config.ini": "  # a comment\n\nno equals sign\nServerName=value\n"
                                                    "  MaxPlayers   =   12  \nEmpty =\nServerName = x\\ty\\\\z\\q\n"
                                                    "Eq = a=b\r\nINCLUDE = ./config/files.ini\n"})
        self.assertEqual(proposed["servername"], "x\ty\\z\\q")  # the later line wins; \t and \\ read as EOSERV reads
        self.assertEqual(proposed["maxplayers"], "12")  # spaces round the key and the value are trimmed
        self.assertEqual(lost, ["Empty", "Eq"])  # an empty value is a value; the key ends at the first =
        self.assertNotIn("no equals sign", lost)

    def test_includes(self):
        proposed, _ = self.config({"config.ini": "MaxPlayers = 1\nINCLUDE = ./sub/one.ini\n"
                                                 "INCLUDE_NOWARN = ./sub/missing.ini\nMaxConnections = 3\n"
                                                 "INCLUDE = ./config/files.ini\n",
                                   "sub/one.ini": "MaxPlayers = 2\nPort = 2\n"})
        self.assertEqual((proposed["maxplayers"], proposed["port"], proposed["maxconnections"]), ("2", "2", "3"))
        shutil.rmtree(self.to)
        self.write("config.ini", "REQUIRE = ./nowhere.ini\n")
        code, _, err = self.run_import("--accept-loss")
        self.assertEqual(code, 5)
        self.assertIn("nowhere.ini: cannot read it", err)

    def test_long_line_is_read_in_pieces(self):
        proposed, _ = self.config({"config.ini": "INCLUDE = ./config/files.ini\nServerName = " + "x" * 5000 + "\n"})
        self.assertEqual(len(proposed["servername"]), 4095 - len("ServerName = "))

    def test_numbers(self):
        # util::tdparse's units, then static_cast<int> (toward zero), through the settings read as numbers.
        proposed, _ = self.config({"config.ini": "INCLUDE = ./config/files.ini\nPort = 1k\nMaxPlayers = 5m\n"
                                                 "MaxConnections = 1h30m\nStartMap =  3 \nStartX = 2.9\n"
                                                 "StartY = -2.9\nJailMap = abc\nJailX = -2.5\nJailY = 250ms\n"})
        self.assertEqual([proposed[k] for k in ("port", "maxplayers", "maxconnections", "startmap", "startx",
                                                "starty", "jailmap", "jailx", "jaily")],
                         ["1000", "300", "5400", "3", "2", "-2", "0", "-2", "0"])


class PubTest(Folder):
    def test_resplit_into_the_clients_parts(self):
        self.source()
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(code, 0)
        part1, part2 = self.read("pub/dat001.eif"), self.read("pub/dat002.eif")
        self.assertFalse(os.path.exists(os.path.join(self.to, "pub", "dat003.eif")))
        with open(os.path.join(self.src, "data", "pub", "dat001.eif"), "rb") as handle:
            source = handle.read()
        self.assertEqual(part1[:10], source[:10])  # the header (rid, count, version) in every part
        self.assertEqual(part2[:10], source[:10])
        self.assertEqual(part1[10:] + part2[10:], source[10:])  # the records, joined again, are the source's
        joined = Pub("eif", os.path.join(self.to, "pub"))
        self.assertEqual((len(joined.records), len(joined.parts_read)), (world.ITEMS, 2))
        self.assertEqual(verify_problems(self.to), [])  # the server's own rule for the parts among verify's checks
        self.assertEqual(report["counts"]["eif"], {"read": 1000, "written": 1000, "skipped": 0})

    def test_source_in_parts_and_the_eof_record(self):
        self.source()
        enf = Pub("enf", os.path.join(self.src, "data", "pub"))
        self.assertEqual(len(enf.parts_read), 3)  # written five a part
        self.assertEqual([enf.name_of(i) for i in range(len(enf.records))], [n for n, _, _ in world.NPCS])
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(code, 0)
        self.assertEqual(report["counts"]["enf"], {"read": 14, "written": 14, "skipped": 0})  # all three parts read
        ecf = Pub("ecf", os.path.join(self.to, "pub"))
        self.assertEqual(ecf.name_of(len(ecf.records) - 1), b"eof")  # kept: the header's count decides
        with open(os.path.join(GOLDEN, "world-map.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["pub_counts"]["ecf"], 3)  # the game's classes, without it

    def test_classes_250_a_part(self):
        self.source()
        world.write_pub(os.path.join(self.src, "data", "pub"), "dat001.ecf", "ecf",
                        [world.record("ecf", f"C{i}".encode()) for i in range(600)])
        self.assertEqual(self.run_import("--accept-loss")[0], 0)
        pub = os.path.join(self.to, "pub")
        self.assertEqual([records_in("ecf", os.path.join(pub, part_name("ecf", part))) for part in (1, 2, 3)],
                         [250, 250, 100])
        self.assertFalse(os.path.exists(os.path.join(pub, part_name("ecf", 4))))
        self.assertEqual(len(Pub("ecf", pub).records), 600)
        self.assertEqual(verify_problems(self.to), [])

    def test_check_parts_is_the_servers_rule(self):
        # verify reads the client pubs as the server's start-up check does (Versions.cpp CheckPubParts).
        self.source()
        self.assertEqual(self.run_import("--accept-loss")[0], 0)
        pub = os.path.join(self.to, "pub")
        for name in ("dat001.eif", "dat002.eif"):
            os.remove(os.path.join(pub, name))
        world.write_pub(pub, "dat001.eif", "eif", [world.record("eif", b"x")] * 1000)  # one part of 1,000
        # the server's pub problem first; the client overlay, which still holds the import's parts, no longer matches
        problems = [p for p in verify_problems(self.to) if not p.startswith("client-overlay: ")]
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("1000 records, and the 0.0.28 client reads 900", problems[0])
        world.write_pub(pub, "dat001.eif", "eif", [world.record("eif", b"x")] * 800, per_file=400)
        self.assertIn("400 records", verify_problems(self.to)[0])  # a part before the last must be full
        with open(os.path.join(pub, "dat001.eif"), "r+b") as handle:  # a count past what the parts hold
            handle.seek(7)
            handle.write(world.encode(900, 2))
        os.remove(os.path.join(pub, "dat002.eif"))
        self.assertIn("the header counts 900 records, the parts hold 400", verify_problems(self.to)[0])

    def test_unreadable_source_pubs(self):
        self.source()
        path = os.path.join(self.src, "data", "pub", "dsl001.esf")
        with open(path, "rb") as handle:
            data = handle.read()
        with open(path, "wb") as handle:
            handle.write(data[:-20])  # the last record cut short
        code, report, _ = self.run_import()
        self.assertEqual(code, 1)
        self.assertEqual(self.issues(report, "source_unreadable")[0]["file"], "data/pub/dsl001.esf")
        self.assertFalse(os.path.exists(self.to))

    def test_part_too_large_to_send(self):
        self.source()
        big = [world.record("eif", b"n" * 200) for _ in range(300)]  # 260 bytes a record: 78,000 in one part
        world.write_pub(os.path.join(self.src, "data", "pub"), "dat001.eif", "eif", big)
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(code, 0)
        self.assertEqual(self.issues(report, "part_too_large_to_send")[0]["file"], "dat001.eif")


class ImportTest(Folder):
    def test_exit_codes_and_modes(self):
        self.source()
        code, report, err = self.run_import("--check")
        self.assertEqual((code, report["exit_code"], report["result"], report["mode"]), (3, 3, "loss", "check"))
        self.assertEqual(err.strip().splitlines()[-1], "exit 3")
        self.assertFalse(os.path.exists(self.to))
        code, report, _ = self.run_import("--dry-run")
        self.assertEqual(code, 3)
        self.assertFalse(os.path.exists(self.to))
        code, report, _ = self.run_import("--dry-run", "--accept-loss")
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(self.to))  # a dry run writes nothing
        code, report, _ = self.run_import()
        self.assertEqual(code, 3)  # losses stop the run before anything is written
        self.assertFalse(os.path.exists(self.to))
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual((code, report["result"]), (0, "accepted"))  # every loss accepted
        found = [i for i in report["issues"] if i["severity"] == "loss"]
        self.assertTrue(found and all(i["accepted"] is True and "accepted_entry" not in i for i in found))
        self.assertFalse(any("accepted" in i for i in report["issues"] if i["severity"] != "loss"))
        self.assertTrue(os.path.isfile(os.path.join(self.to, "import", "world-map.json")))
        code, _, err = self.run_import("--accept-loss")
        self.assertEqual(code, 4)  # never into a folder that is not empty
        self.assertIn("not empty", err)

    def test_a_dry_run_writes_and_verifies_whatever_its_losses(self):
        self.source()
        work = os.path.join(self.tmp, "work")
        os.makedirs(work)
        code, report, err = self.run_import("--dry-run", "--work-dir", work)
        self.assertEqual(code, 3)  # losses: a real run would need them accepted
        self.assertIn("a real run needs --accept-loss", err)
        self.assertIn(f"written to a scratch folder in {work} and checked: verify found 0 problems", err)
        self.assertEqual(os.listdir(work), [])  # and removed
        self.assertFalse(os.path.exists(self.to))
        # A world that fails verify: the base's quests stay (--quests skip), and one of them, written as the
        # import writes its own, has LF line ends. Accepting the losses would not help.
        world.write_text(os.path.join(self.base, "quests", "00009.txt"),
                         "// Quest 9 from EOSERV, translated by verity-worldtool import\nMain\n{\n}\n")
        code, report, err = self.run_import("--dry-run", "--work-dir", work, "--quests", "skip")
        self.assertEqual(code, 1)
        self.assertIn("quests/00009.txt: a line ends without a carriage return", err)
        self.assertEqual(os.listdir(work), [])
        os.remove(os.path.join(self.base, "quests", "00009.txt"))
        # Without --work-dir: beside --report-file, else beside --to; never the system's temporary folder.
        reports = os.path.join(self.tmp, "reports")
        code, _, err = self.run_import("--dry-run", "--report-file", os.path.join(reports, "dry.json"))
        self.assertIn(f"written to a scratch folder in {reports} and checked", err)
        code, _, err = self.run_import("--dry-run")
        self.assertIn(f"written to a scratch folder in {self.tmp} and checked", err)
        self.assertEqual(sorted(os.listdir(self.tmp)), ["base", "eoserv", "reports", "work"])
        code, _, err = self.run_import("--dry-run", "--work-dir", os.path.join(self.tmp, "nowhere"))
        self.assertEqual(code, 2)
        os.makedirs(self.to)
        code, _, err = self.run_import("--dry-run", "--work-dir", self.to)
        self.assertEqual(code, 2)  # inside --to

    def test_an_accept_loss_file(self):
        self.source()
        code, report, _ = self.run_import("--check")
        losses = [i for i in report["issues"] if i["severity"] == "loss"]
        accept = os.path.join(self.tmp, "accept.json")

        def write(entries):
            with open(accept, "w", encoding="utf-8") as handle:
                json.dump({"format": 1, "accept": entries}, handle)

        write([{"code": c} for c in sorted({i["code"] for i in losses})])
        code, report, _ = self.run_import("--check", "--accept-loss-file", accept)
        self.assertEqual(code, 0)
        clamped = [i for i in losses if i["code"] == "value_clamped"]
        others = sorted({i["code"] for i in losses} - {"value_clamped"})
        write([{"code": c} for c in others] + [{"code": "value_clamped", "key": clamped[0]["key"]}])
        code, report, err = self.run_import("--accept-loss-file", accept)
        self.assertEqual(code, 3)  # the other clamped values are not listed: nothing is written
        self.assertFalse(os.path.exists(self.to))
        self.assertIn(f"not accepted: {len(clamped) - 1} loss(es) {accept} does not list:", err)
        self.assertIn("  value_clamped", err)
        self.assertEqual(report["accepted_by"], accept)
        self.assertEqual([u["code"] for u in report["uncovered"]], ["value_clamped"] * (len(clamped) - 1))
        self.assertNotIn(clamped[0]["key"], [u.get("key") for u in report["uncovered"]])
        self.assertEqual(report["result"], "loss")
        marked = [(i.get("key"), i.get("accepted_entry")) for i in report["issues"] if i["code"] == "value_clamped"]
        named = [entry for key, entry in marked if key == clamped[0]["key"]]
        self.assertTrue(named and all(e == len(others) for e in named))  # the entry naming its key, by its index
        self.assertEqual(sum(e is None for _, e in marked), len(marked) - len(named))  # the rest are not marked
        self.assertEqual(len(report["uncovered"]), len(marked) - len(named))
        write([{"code": c} for c in sorted({i["code"] for i in losses})])
        code, report, _ = self.run_import("--accept-loss-file", accept)
        self.assertEqual((code, report["accepted_by"], report["result"]), (0, accept, "accepted"))
        kept = [i for i in report["issues"] if i["severity"] == "loss"]
        self.assertEqual(len(kept), len(losses))  # all kept, each marked with its entry
        entries = sorted({i["code"] for i in losses})
        self.assertTrue(all(i["accepted"] and entries[i["accepted_entry"]] == i["code"] for i in kept))
        shutil.rmtree(self.to)
        for bad in ([{"code": "defaulted"}], [{"code": "no_such_code"}], [{"code": "value_clamped", "key": [1]}],
                    [{"code": "value_clamped", "detail": "x"}]):
            write(bad)
            self.assertEqual(self.run_import("--check", "--accept-loss-file", accept)[0], 2, bad)
        for data in ({"accept": []}, {"format": 2, "accept": []}, {"format": 1, "accept": [], "note": "x"},
                     {"format": 1, "tool": "verity-dbtool import-eoserv", "accept": []}):
            with open(accept, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            self.assertEqual(self.run_import("--check", "--accept-loss-file", accept)[0], 2, data)
        with open(accept, "w", encoding="utf-8") as handle:
            json.dump({"format": 1, "tool": "verity-worldtool import", "accept": []}, handle)
        self.assertEqual(self.run_import("--check", "--accept-loss-file", accept)[0], 3)  # its own tool: read
        with open(accept, "w", encoding="utf-8") as handle:
            handle.write("not json")
        self.assertEqual(self.run_import("--check", "--accept-loss-file", accept)[0], 2)
        self.assertEqual(self.run_import("--check", "--accept-loss", "--accept-loss-file", accept)[0], 2)

    def test_wrong_arguments_and_sources(self):
        self.source()
        code, _, err = run_tool("import", "--source", "eoserv")
        self.assertEqual(code, 2)
        self.assertEqual(err.strip().splitlines()[-1], "exit 2")
        code, _, _ = run_tool("import", "--source", "seose", "--from", self.src, "--base", self.base, "--to",
                              self.to)
        self.assertEqual(code, 2)
        code, report, _ = self.run_import(kind="reoserv")  # an EOSERV folder given as REOSERV: no Config.toml
        self.assertEqual(code, 5)
        code, _, _ = run_tool("import", "--source", "eoserv", "--from", self.src, "--base", self.tmp, "--to", self.to)
        self.assertEqual(code, 2)  # --base is no GameServer folder
        empty = os.path.join(self.tmp, "nothing")
        os.makedirs(empty)
        code, _, err = run_tool("import", "--source", "eoserv", "--from", empty, "--base", self.base, "--to", self.to)
        self.assertEqual(code, 5)
        code, report, _ = self.run_import(kind="etheos")  # an EOSERV folder given as etheos
        self.assertEqual(code, 5)
        self.assertEqual(report["issues"][0]["code"], "schema_unknown")

    def test_the_new_folder(self):
        self.source()
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(code, 0)
        self.assertEqual(self.read("pub/dbb001.ebf"), world.EMPTY_BOARDS)  # the base's own files stay
        self.assertEqual(self.read("config/serial.ini"), b"serial=base\r\n")
        self.assertTrue(self.read("quests/00001.txt").startswith(b"// Quest 1 from EOSERV"))  # the source's
        self.assertFalse(os.path.isfile(os.path.join(self.to, "quests-source", "00001.eqf")))  # exact: not copied
        self.assertTrue(os.path.isfile(os.path.join(self.to, "quests-source", "00003.eqf")))
        self.assertEqual(sorted(os.listdir(os.path.join(self.to, "maps"))), ["00001.emf", "00002.emf"])
        self.assertEqual(report["counts"]["maps"], {"read": 3, "written": 2, "skipped": 1})
        # Maps = 3, but the source has no map 3: a loss that names it; the base's own map 3 does not stay.
        missing = self.issues(report, "source_missing")
        self.assertEqual([(i["severity"], i["file"], i["key"]) for i in missing],
                         [("loss", "data/maps/00003.emf", "3")])
        base_maps = [i["detail"] for i in self.issues(report, "defaulted") if "base folder's maps" in i["detail"]]
        self.assertEqual(len(base_maps), 1)
        self.assertIn("00003.emf", base_maps[0])
        # The world's own counts go into server.ini even without --write-config; the rest only with it.
        ini = self.read("config/server.ini").decode("latin-1")
        self.assertIn("maxmaps=3\r\n", ini)
        self.assertIn("servername=Base Server", ini)
        self.assertFalse(os.path.exists(os.path.join(self.to, "pub", "dat003.eif")))
        self.assertEqual(self.read("pub/ttd001.etf"), b"ETF")  # EOSERV has no npc talk
        self.assertEqual(report["quests"], {"exact": 2, "approximate": 1, "untranslatable": 5, "skipped": 0})
        self.assertEqual(self.issues(report, "quest_not_carried")[0]["file"], "data/quests/00000.eqf")
        code, out, _ = run_tool("verify", "--server", self.to)
        self.assertEqual(code, 0)
        self.assertEqual(out.strip().splitlines()[-1], "exit 0")

    def test_world_map_matches_the_golden_file(self):
        # tests/fixtures/import/world/world-map.json is the database import's input for this world (lane A).
        self.source()
        self.assertEqual(self.run_import("--accept-loss")[0], 0)
        with open(os.path.join(GOLDEN, "world-map.json"), encoding="utf-8") as handle:
            golden = json.load(handle)
        self.assertEqual(json.loads(self.read("import/world-map.json")), golden)
        self.assertEqual(golden["format"], 1)

    def test_the_report_holds_no_secret(self):
        self.source()
        report_file = os.path.join(self.tmp, "report.json")
        code, report, _ = self.run_import("--accept-loss", "--report-file", report_file)
        with open(report_file, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(json.loads(text), report)
        self.assertNotIn("not-for-the-report", text)
        self.assertNotIn("PasswordSalt", text)
        lost = self.issues(report, "config_not_carried")[0]["lost"]
        self.assertEqual(lost, ["Host", "TimedSave"])
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(report_file).st_mode), 0o600)
        self.assertTrue(is_owner_only(report_file))  # on Windows too: a protected access list, the user alone
        self.assertTrue(is_owner_only(os.path.join(self.to, "import", "server.ini.proposed")))  # the settings

    def test_a_report_that_cannot_be_written_is_said(self):
        self.source()
        folder = os.path.join(self.tmp, "a-folder")
        os.makedirs(folder)
        code, _, err = self.run_import("--check", "--accept-loss", "--report-file", folder)
        self.assertEqual(code, 1)
        self.assertIn(f"the report could not be written to {folder}", err)


class OwnerOnlyTest(Folder):
    """As verity-dbtool's OwnerOnlyFile.OnlyAFileItWroteIsOwnerOnly: the check is real (an ordinary file in the
    temporary folder is not owner-only), and the report the program writes over an ordinary file is made anew, so
    it is owner-only."""

    def test_only_a_file_it_wrote_is_owner_only(self):
        ordinary = os.path.join(self.tmp, "ordinary.json")
        with open(ordinary, "wb") as handle:
            handle.write(b"{}")
        self.assertFalse(is_owner_only(ordinary))
        self.source()
        code, report, _ = self.run_import("--check", "--accept-loss", "--report-file", ordinary)
        self.assertEqual(code, 0)
        self.assertTrue(is_owner_only(ordinary))
        with open(ordinary, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), report)


class ShopTest(Folder):
    def shops(self):
        return read_shops(self.read("pub/dts001.esf"))

    def test_version_2_by_vendor_id(self):
        self.source()
        code, report, _ = self.run_import("--accept-loss")
        shops = self.shops()
        self.assertEqual([s.vendor for s in shops], [1, 2, 3, 4, 5])  # vendor V at index V - 1
        potion = shops[2]
        self.assertEqual(potion.name, b"Potion Shop")
        self.assertEqual([(t.item, t.buy, t.sell, t.max_amount) for t in potion.trades],
                         [(2, 100, 50, 100), (3, 200, 100, 100), (4, 16194276, 10, 100)])
        self.assertEqual(potion.crafts[0].ingredients, [(2, 5), (3, 1), (0, 0), (0, 0)])
        self.assertEqual(shops[4].trades[0].buy, 1000)  # "1k"
        self.assertEqual(shops[0].trades, [])
        clamped = {(i["field"], i["value"], i["used"]) for i in self.issues(report, "value_clamped")}
        self.assertIn(("MaxShopBuy", 250, 100), clamped)
        self.assertIn(("buy price", 20000000, 16194276), clamped)

    def test_version_1_by_npc_id(self):
        self.source()
        self.write("data/shops.ini", "Version = 1\n2.name = Potions\n2.trade = 2,10,5\n3.name = Smith\n"
                                     "3.trade = 7,1,1\n1.name = Rat shop\n1.trade = 9,9,9\n")
        self.write("config/misc.ini", "MaxShopBuy = 4\n")
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(code, 0)
        shops = self.shops()
        self.assertEqual(shops[2].name, b"Potions")  # NPC 2 has vendor 3
        self.assertEqual(shops[4].name, b"Smith")  # NPC 3 has vendor 5
        self.assertEqual(shops[2].trades[0].max_amount, 4)
        assigned = self.issues(report, "vendor_id_assigned")  # NPC 1 (vendor 0) gets a vendor of its own
        self.assertEqual([(i["npc"], i["vendor"]) for i in assigned], [(1, 6)])
        self.assertEqual(shops[5].name, b"Rat shop")
        enf = Pub("enf", os.path.join(self.to, "pub"))
        self.assertEqual(enf.field(0, world.ENF_VENDOR), 6)  # in the converted ENF too

    def test_a_last_shop_the_loader_would_not_read(self):
        # Found by the mutation run: a last shop with no name and no trades is 9 bytes, which the loader never reads.
        self.source()
        self.write("data/shops.ini", "Version = 2\n3.name = Potions\n3.trade = 2,10,5\n5.name =\n")
        self.assertEqual(self.run_import("--accept-loss")[0], 0)
        self.assertEqual([s.vendor for s in self.shops()], [1, 2, 3])

    def test_a_list_that_is_not_whole(self):
        self.source()
        self.write("data/shops.ini", "Version = 2\n3.name = Broken\n3.trade = 2,100\n")
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(self.shops()[2].trades, [])
        dropped = [i for i in self.issues(report, "field_dropped") if i["file"] == "data/shops.ini"]
        self.assertEqual([(i["severity"], i["key"]) for i in dropped], [("loss", "3")])
        self.assertIn("sells and crafts nothing", dropped[0]["detail"])

    def test_a_drop_list_that_is_not_whole_is_a_loss(self):
        self.source()
        self.write("data/drops.ini", "3 = 9,1,3\n")
        code, report, _ = self.run_import()
        self.assertEqual(code, 3)  # not accepted: a loss
        dropped = [i for i in self.issues(report, "field_dropped") if i.get("key") == "3"]
        self.assertEqual(len(dropped), 1)
        self.assertEqual((dropped[0]["severity"], dropped[0]["lost"]), ("loss", "9,1,3"))
        self.assertIn("drops nothing", dropped[0]["detail"])


class DropTest(Folder):
    def drops(self):
        return read_drops(self.read("pub/dtd001.edf"))

    def test_mode_3_odds(self):
        self.source()
        self.write("data/drops.ini", "1 = 2,3,4,0.5, 1,1,10,50\n8 = 5,1,1,60, 6,1,1,60, 7,1,1,0.0001\n"
                                     "2 = 1,1,1,33.3333\n")
        code, report, _ = self.run_import("--accept-loss")
        drops = self.drops()
        # The original's first drop also takes roll 0 (sum >= roll, Npcvalues.cpp GetDrop): its rate is one less.
        self.assertEqual([d.rate for d in drops[1]], [319, 32000])  # under 100%: x 640, nothing else drops
        self.assertEqual(sum(d.rate for d in drops[8]), 63999)  # over 100%: scaled to all 64,000 rolls, one roll
        self.assertEqual([d.rate for d in drops[8]][:2], [31999, 31999])  # the minimum of 1 comes off a tie
        self.assertEqual(drops[8][2].rate, 1)  # a chance stays a chance
        self.assertEqual(drops[2][0].rate, 21332)  # 21,333 rolls
        changed = self.issues(report, "drop_odds_changed")
        self.assertEqual([(i["key"], i["value"]) for i in changed], [("8", "0.0001%")])  # 1 in 64,000 is 10x that
        kept = self.issues(report, "drop_odds_kept")  # the mode, said once
        self.assertEqual([(i["severity"], i["key"]) for i in kept], [("info", "DropRateMode")])
        self.assertIn("DropRateMode 3: EOSERV's odds kept", kept[0]["detail"])
        self.assertIn("chances over 100% scaled in proportion for 1 npc(s)", kept[0]["detail"])
        self.write("data/drops.ini", "1 = 2,3,4,0.5, 1,1,10,50\n")
        shutil.rmtree(self.to)
        code, report, _ = self.run_import("--accept-loss")
        self.assertIn("no scaling was needed", self.issues(report, "drop_odds_kept")[0]["detail"])

    def test_an_amount_of_0_and_a_chance_of_0(self):
        # EOSERV gives nothing when the amount rolls 0 (abort_drop), and the original nothing for a min of 0: a min
        # of 0 becomes 1 and the chance loses the share of rolling 0. A drop that can never come is left out.
        self.source()
        self.write("data/drops.ini", "3 = 9,0,3,40, 8,1,1,0, 7,0,0,10, 6,2,2,10\n")
        code, report, _ = self.run_import("--accept-loss")
        drop = self.drops()[3]
        self.assertEqual([(d.item, d.min_amount, d.max_amount, d.rate) for d in drop], [(9, 1, 3, 19199),
                                                                                       (6, 2, 2, 6400)])
        left_out = [i["detail"] for i in self.issues(report, "defaulted") if i.get("key") == "3"]
        self.assertEqual(len(left_out), 2)
        self.assertIn("item 8 (0.0%) never drops", left_out[0])

    def test_modes_1_and_2_change_the_odds(self):
        self.source()
        self.write("config/misc.ini", "DropRateMode = 1\n")
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(len(self.issues(report, "drop_odds_changed")), 1)
        self.assertEqual(self.issues(report, "drop_odds_kept"), [])  # the mode is a loss here, not kept
        changed = self.issues(report, "drop_odds_changed")[0]
        self.assertEqual(changed["key"], "DropRateMode")
        self.assertIn("EOSERV rolled each drop separately", changed["detail"])
        self.assertIn("at most one drop per kill", changed["detail"])
        self.assertEqual([d.rate for d in self.drops()[1]], [317, 63682])  # 0.5% and 100%: over 100%, one roll


class HomeTest(Folder):
    def inns(self):
        return read_inns(self.read("pub/din001.eid"))

    def world_map(self):
        return json.loads(self.read("import/world-map.json"))

    def test_inns_by_vendor_and_the_level_tiers(self):
        self.source()
        code, report, _ = self.run_import("--accept-loss")
        inns = self.inns()
        self.assertEqual(self.world_map()["homes"], {"newbland": 0, "aeven": 2, "camp": 3})
        self.assertEqual((inns[0].name, inns[0].spawn, inns[0].alternate_level, inns[0].alternate),
                         (b"Wanderer", (1, 3, 4), 10, (2, 5, 6)))  # level.0, then level.10 from level 10 on
        self.assertEqual(inns[0].questions[0], b"Is this the start?")
        self.assertEqual((inns[1].name, inns[1].spawn), (b"", (1, 3, 4)))  # no inn for vendor 2
        self.assertEqual((inns[2].vendor, inns[2].name, inns[2].answers), (3, b"Aeven", [b"A1", b"A2", b"A3"]))
        self.assertEqual(inns[3].name, b"Camp")
        lost = self.issues(report, "level_tiers_not_carried")
        self.assertEqual(lost[0]["lost"], ["level.20 = camp"])

    def test_conflicts(self):
        self.source()
        self.write("data/home.ini", "Version = 2\nhome.location = 1,1,1\nhome.innkeeper = 3\na.location = 2,2,2\n"
                                    "a.innkeeper = 3\nb.location = 3,3,3\nb.innkeeper = 1\nlevel.0 = home\n")
        code, report, _ = self.run_import("--accept-loss")
        conflicts = self.issues(report, "inn_index_conflict")
        self.assertEqual([i["key"] for i in conflicts], ["a.innkeeper", "b.innkeeper"])
        homes = self.world_map()["homes"]
        self.assertEqual(homes["home"], 2)  # the default home's citizens: its inn, vendor 3
        self.assertGreater(homes["a"], 2)
        inns = self.inns()
        self.assertEqual(inns[0].spawn, (1, 1, 1))  # the default spawn: a copy of the default home's

    def test_version_1_innkeeper_with_vendor_0(self):
        self.source()
        self.write("data/home.ini", "Version = 1\nlost.location = 2,9,9\nlost.innkeeper = 7\nlevel.0 = lost\n")
        code, report, _ = self.run_import("--accept-loss")
        assigned = self.issues(report, "vendor_id_assigned")
        self.assertEqual([(i["npc"], i["vendor"]) for i in assigned], [(7, 4)])  # past the inns' vendors 3 and 1
        self.assertEqual(self.world_map()["homes"], {"lost": 3})
        self.assertEqual(self.inns()[3].spawn, (2, 9, 9))

    def test_etheos_sleep_and_race_spawns(self):
        self.source("etheos")
        code, report, _ = self.run_import("--accept-loss", kind="etheos")
        self.assertEqual(code, 0)
        self.assertEqual(report["source"]["schema"], "etheos-0.7")
        self.assertEqual(self.inns()[2].sleep, (2, 7, 7))
        self.assertEqual(self.issues(report, "race_spawns_not_carried")[0]["lost"], ["race.0 = aeven"])


class NewsAndConfigTest(Folder):
    def test_news_and_the_welcome_message(self):
        self.source()
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(self.read("config/news.ini"), b"First news\r\n  \r\n # not a comment\r\nSecond news\r\n")
        self.assertEqual(report["counts"]["welcome"], {"read": 1, "written": 1, "skipped": 0})  # joinmessage
        self.assertEqual(report["counts"]["news"], {"read": 4, "written": 4, "skipped": 0})  # news.ini's lines
        proposed = self.read("import/server.ini.proposed").decode("latin-1")
        self.assertIn("joinmessage=Welcome to the source server!\r\n", proposed)
        self.assertIn("maxplayers=175\r\n", proposed)  # config_local overrides config
        self.assertIn("startmap=2\r\n", proposed)
        self.assertIn("servername=Base Server", self.read("config/server.ini").decode())  # not written without the flag

    def test_write_config(self):
        self.source()
        world.write_text(os.path.join(self.base, "config", "server.ini"),
                         "ServerName=Base\r\nPORT = 8090\r\nport=1\r\nother=keep\r\n")
        code, report, _ = self.run_import("--accept-loss", "--write-config")
        lines = self.read("config/server.ini").decode("latin-1").split("\r\n")
        # Not port: it would become the TCP port, should TCP be turned on.
        self.assertEqual(lines[:4], ["ServerName=Base", "PORT = 8090", "port=1", "other=keep"])
        self.assertIn("maxplayers=175", lines)
        self.assertIn("joinmessage=Welcome to the source server!", lines)
        self.assertIn("port=8079\r\n", self.read("import/server.ini.proposed").decode("latin-1"))  # still proposed
        shutil.rmtree(self.to)
        code, report, _ = self.run_import("--accept-loss", "--write-config", "--write-port")
        lines = self.read("config/server.ini").decode("latin-1").split("\r\n")
        self.assertEqual(lines[:4], ["ServerName=Base", "port=8079", "port=1", "other=keep"])
        shutil.rmtree(self.to)
        code, _, err = self.run_import("--accept-loss", "--write-port")
        self.assertEqual(code, 2)  # --write-port goes with --write-config
        self.assertEqual(err.strip().splitlines()[-1], "exit 2")


class VerifyTest(Folder):
    def test_verify_finds_a_changed_byte(self):
        self.source()
        self.assertEqual(self.run_import("--accept-loss")[0], 0)
        self.assertEqual(run_tool("verify", "--server", self.to)[0], 0)
        path = os.path.join(self.to, "pub", "dat002.eif")
        with open(path, "r+b") as handle:  # the first record's name length: 200 more bytes than there are
            handle.seek(10)
            handle.write(bytes([201]))
        code, out, _ = run_tool("verify", "--server", self.to)
        self.assertEqual(code, 1)
        self.assertRegex(out, r"dat002.eif: record [0-9]+ runs past the end of the file")
        last = out.strip().splitlines()[-2:]
        self.assertRegex(last[0], r"^verify: [1-9][0-9]* problem\(s\) in ")
        self.assertEqual(last[1], "exit 1")
        code, out, err = run_tool("verify", "--server", os.path.join(self.tmp, "nowhere"))
        self.assertEqual((code, out.strip().splitlines()[-1]), (2, "exit 2"))

    def test_verify_finds_a_server_pub_the_loader_reads_differently(self):
        self.source()
        self.assertEqual(self.run_import("--accept-loss")[0], 0)
        path = os.path.join(self.to, "pub", "din001.eid")
        with open(path, "ab") as handle:
            handle.write(b"trailing bytes beyond the last inn")
        code, out, _ = run_tool("verify", "--server", self.to)
        self.assertEqual(code, 1)
        self.assertIn("din001.eid", out)


class OverlayTest(Folder):
    """client-overlay/ (EOSERV_IMPORT.md 4.3), the server's client pubs and maps for the site (verity-assets
    --overlay), and verify --site, which compares a site's assets folder with the server's byte for byte."""

    def test_the_overlay_is_the_servers_files(self):
        self.source()
        self.assertEqual(self.run_import("--accept-loss")[0], 0)
        overlay = os.path.join(self.to, "client-overlay")
        self.assertEqual(sorted(os.listdir(os.path.join(overlay, "pub"))),
                         ["dat001.ecf", "dat001.eif", "dat002.eif", "dsl001.esf", "dtn001.enf"])
        self.assertEqual(sorted(os.listdir(os.path.join(overlay, "maps"))), ["00001.emf", "00002.emf"])
        self.assertEqual(self.read("client-overlay/pub/dat002.eif"), self.read("pub/dat002.eif"))
        code, out, _ = run_tool("verify", "--server", self.to, "--site", overlay)
        self.assertEqual(code, 0, out)  # the overlay itself is a site with exactly the server's files
        self.assertIn("verify: 0 problem(s)", out)
        with open(os.path.join(overlay, "maps", "00002.emf"), "ab") as handle:
            handle.write(b"x")
        code, out, _ = run_tool("verify", "--server", self.to)
        self.assertEqual(code, 1)
        self.assertIn("client-overlay: maps/00002.emf: the site's copy differs", out)

    def test_verify_site_names_each_difference(self):
        self.source()
        self.assertEqual(self.run_import("--accept-loss")[0], 0)
        site = os.path.join(self.tmp, "site")
        shutil.copytree(os.path.join(self.to, "client-overlay"), site)
        os.remove(os.path.join(site, "maps", "00001.emf"))
        with open(os.path.join(site, "pub", "dat001.eif"), "r+b") as handle:
            handle.seek(12)
            handle.write(b"Z")
        with open(os.path.join(site, "pub", "dat003.eif"), "wb") as handle:
            handle.write(b"EIF")
        code, out, _ = run_tool("verify", "--server", self.to, "--site", site)
        self.assertEqual(code, 1)
        self.assertIn("site: maps/00001.emf: the site does not have it", out)
        self.assertIn("site: pub/dat001.eif: the site's copy differs", out)
        self.assertIn("site: pub/dat003.eif: on the site but not on the server", out)
        self.assertEqual(run_tool("verify", "--server", self.to, "--site", os.path.join(self.tmp, "nowhere"))[0], 2)
        self.assertEqual(run_tool("verify", "--server", self.to, "--site", "")[0], 0)  # empty: not given


def corrupt(rng, path):
    """One seeded corruption of a file: cut short, bytes flipped, or garbage added. Returns how."""
    with open(path, "rb") as handle:
        data = bytearray(handle.read())
    how = rng.choice(("truncate", "flip", "garbage"))
    if how == "truncate" and data:
        data = data[:rng.randrange(len(data))]
    elif how == "flip" and data:
        for _ in range(rng.randint(1, 8)):
            data[rng.randrange(len(data))] = rng.randrange(256)
    else:
        data += bytes(rng.randrange(256) for _ in range(rng.randint(1, 64)))
    with open(path, "wb") as handle:
        handle.write(data)
    return how


class MutationTest(Folder):
    """Seeded corruption of the source (10.4): a clean exit code and a report, never a crash or a partial write."""

    def test_corrupted_sources(self):
        rng = random.Random(1300)
        self.source()
        pristine = os.path.join(self.tmp, "pristine")
        shutil.copytree(self.src, pristine)
        targets = ["data/pub/dat001.eif", "data/pub/dtn001.enf", "data/pub/dsl001.esf", "data/pub/dat001.ecf",
                   "data/shops.ini", "data/skills.ini", "data/drops.ini", "data/home.ini", "data/news.txt",
                   "config.ini", "data/quests/00001.eqf", "data/quests/00002.eqf", "data/quests/00007.eqf"]
        for run in range(80):
            shutil.rmtree(self.src)
            shutil.copytree(pristine, self.src)
            rel = rng.choice(targets)
            how = corrupt(rng, os.path.join(self.src, rel))
            if os.path.exists(self.to):
                shutil.rmtree(self.to)
            code, report, err = self.run_import("--accept-loss")  # a crash is an exit code outside these
            self.assertIn(code, (0, 1, 3, 5), f"run {run} ({how} {rel}): {err}")
            self.assertEqual(err.strip().splitlines()[-1], f"exit {code}", f"run {run} ({how} {rel})")
            if code != 0:
                self.assertFalse(os.path.exists(self.to), f"run {run} ({how} {rel}): exit {code}, then {err}")
            else:
                self.assertEqual(verify_problems(self.to), [], f"run {run} ({how} {rel})")


class SpeechTest(Folder):
    """etheos's speech.ini as pub/ttd001.etf (EOSERV_IMPORT.md 5)."""

    def talk(self):
        return read_talk(self.read("pub/ttd001.etf"))

    def test_chance_phrases_and_frequency(self):
        self.source("etheos")
        self.write("data/speech.ini", "8.frequency = 60s\n8.chance = 90%\n8.speech.1 = Beh\n8.speech.2 = Behhh\n"
                                      "8.speech.4 = never read: 3 is missing\n2.chance = 0.255\n2.speech.1 = Potions!\n"
                                      "1.chance = 150%\n1.speech.1 = Squeak\n5.frequency = 2m\n5.chance = 10%\n"
                                      "40.chance = 50%\n40.speech.1 = no such npc\n")
        code, report, _ = self.run_import("--accept-loss", kind="etheos")
        self.assertEqual(code, 0)
        self.assertEqual(self.talk(), [world.Talk(1, 100, [b"Squeak"]), world.Talk(2, 26, [b"Potions!"]),
                                       world.Talk(8, 90, [b"Beh", b"Behhh"])])
        lost = self.issues(report, "speech_frequency_not_carried")[0]["lost"]
        self.assertEqual(lost, ["5.frequency = 2m", "8.frequency = 60s"])
        self.assertIn(("speech chance", 150, 100),
                      {(i["field"], i["value"], i["used"]) for i in self.issues(report, "value_clamped")})
        self.assertTrue(any(i.get("key") == "40" for i in self.issues(report, "defaulted")))
        self.assertEqual(report["counts"]["speech"], {"read": 5, "written": 3, "skipped": 2})

    def test_eoserv_has_no_talk(self):
        self.source()
        self.assertEqual(self.run_import("--accept-loss")[0], 0)
        self.assertEqual(self.read("pub/ttd001.etf"), b"ETF")


def epf(magic: bytes, count: int, body: bytes) -> bytes:
    """A serv_*.epf file as REOSERV's load_pub reads one: the magic, two shorts, the count, a char, the records."""
    return magic + world.encode(1, 2) + world.encode(1, 2) + world.encode(count, 2) + world.encode(0, 1) + body


class ReoservTest(Folder):
    """REOSERV's world (EOSERV_IMPORT.md 5 and 7.2): Config.toml, the server pubs laid out again by vendor id, drops
    converted to the original's single roll, UTF-8 text, the RON files reported."""

    def setUp(self):
        super().setUp()
        self.src = os.path.join(self.tmp, "reoserv")
        world.make_reoserv(self.src)

    def reo(self, *extra):
        return self.run_import("--accept-loss", *extra, kind="reoserv")

    def pub_path(self, name):
        return os.path.join(self.src, "data", "pub", name)

    def test_world_map_matches_the_golden_file(self):
        code, report, _ = self.reo()
        self.assertEqual(code, 0)
        with open(os.path.join(GOLDEN, "world-map-reoserv.json"), encoding="utf-8") as handle:
            golden = json.load(handle)
        self.assertEqual(json.loads(self.read("import/world-map.json")), golden)
        self.assertEqual(golden["homes"], {"Aeven": 2, "Wanderer": 0, "Camp": 3})
        self.assertEqual(run_tool("verify", "--server", self.to)[0], 0)

    def test_server_pubs_by_vendor_id(self):
        code, report, _ = self.reo()
        shops = read_shops(self.read("pub/dts001.esf"))
        self.assertEqual([(s.vendor, s.name) for s in shops], [(1, b""), (2, b""), (3, b"Potion Shop"), (4, b""),
                                                               (5, b"Smithy")])
        self.assertEqual(shops[4].trades[0].max_amount, 100)  # 200 at once: the original bans over 100
        clamped = self.issues(report, "value_clamped")[0]
        self.assertEqual((clamped["field"], clamped["value"], clamped["used"]), ("max amount", 200, 100))
        masters = read_masters(self.read("pub/dsm001.emf"))
        self.assertEqual(masters[1].name, b"Anundo")
        inns = read_inns(self.read("pub/din001.eid"))
        self.assertEqual([(i.name, i.vendor) for i in inns], [(b"Wanderer", 0), (b"", 2), (b"Aeven", 3), (b"Camp", 0)])
        self.assertEqual((inns[0].alternate_level, inns[0].alternate), (1, (2, 5, 6)))  # REOSERV: level > 0
        self.assertEqual(inns[1].spawn, (1, 3, 4))
        self.assertEqual(read_talk(self.read("pub/ttd001.etf")), [world.Talk(8, 90, [b"Beh", b"Behhh"])])

    def test_drops_keep_reoservs_odds(self):
        # REOSERV rolls the rarest (320) first: rand_range(0..64000) has 64,001 values (eolib-rs src/rng.rs, its end
        # included), so it hits with 321 / 64,001, giving 320.995 of the original's 64,000 rolls. The 32000 drop
        # comes only after a miss: 64,000 x 32,001/64,001 x 63,680/64,001 = 31,839.99999. Rounded, 321 and 31,840
        # rolls, and the original's first drop takes roll 0 as well: rates 320 and 31,840.
        code, report, _ = self.reo()
        drops = read_drops(self.read("pub/dtd001.edf"))
        self.assertEqual([(d.item, d.rate) for d in drops[1]], [(2, 320), (1, 31840)])
        self.assertEqual([(d.item, d.rate) for d in drops[8]], [(5, 6400)])  # 6,401 / 64,001 x 64,000 = 6,400.9
        self.assertEqual(self.issues(report, "drop_odds_changed"), [])

    def write_drops(self, data):
        with open(self.pub_path(world.DROPS_FILE), "wb") as handle:
            handle.write(data)

    def test_the_roll_bounds(self):
        # Rate 0 still hits once in 64,001 (roll 0): one of the original's rolls, which its first drop takes with
        # rate 0. Rate 64,000 always hits: every roll, rate 63,999. A min of 0 rolls an amount of 0 (nothing, and on
        # to the next drop) once in max + 1.
        self.write_drops(world.write_drops({1: [world.Drop(2, 1, 1, 0)], 2: [world.Drop(3, 1, 1, 64000)],
                                            8: [world.Drop(4, 0, 3, 64000), world.Drop(5, 1, 1, 64000)]}))
        code, report, _ = self.reo()
        drops = read_drops(self.read("pub/dtd001.edf"))
        self.assertEqual([d.rate for d in drops[1]], [0])
        self.assertEqual([d.rate for d in drops[2]], [63999])
        self.assertEqual([(d.item, d.min_amount, d.rate) for d in drops[8]], [(4, 1, 47999), (5, 1, 16000)])

    def test_a_second_drop_record_for_an_npc(self):
        first = world.write_drops({8: [world.Drop(5, 1, 1, 6400)]})
        second = world.write_drops({8: [world.Drop(6, 2, 2, 100), world.Drop(7, 1, 1, 50)]})
        self.write_drops(first + second[3:])
        code, report, _ = self.reo()
        drops = read_drops(self.read("pub/dtd001.edf"))
        self.assertEqual([(d.item, d.rate) for d in drops[8]], [(5, 6400)])  # REOSERV finds the first record
        dropped = [i for i in self.issues(report, "field_dropped") if i.get("key") == "8"]
        self.assertEqual(len(dropped), 1)
        self.assertIn("npc 8: a second drop record (2 drop(s): items 6, 7)", dropped[0]["detail"])

    def test_news_as_reoserv_sends_it(self):
        news = "  Hello there  \r\n x\r\n#tag\r\n\r\n  indented news  \r\nbroken\rline\r\n"
        with open(os.path.join(self.src, "data", "news.txt"), "wb") as handle:
            handle.write(news.encode("utf-8"))
        code, report, _ = self.reo()
        proposed = self.read("import/server.ini.proposed").decode("latin-1")
        self.assertIn("joinmessage=  Hello there  \r\n", proposed)  # the original's reader skips the leading spaces
        self.assertEqual(self.read("config/news.ini"), b" x\r\n #tag\r\n  \r\n  indented news  \r\nbroken line\r\n")
        with open(os.path.join(self.src, "data", "news.txt"), "wb") as handle:
            handle.write(b"   \r\nnews\r\n")
        shutil.rmtree(self.to)
        code, report, _ = self.reo()
        self.assertNotIn("joinmessage", self.read("import/server.ini.proposed").decode("latin-1"))
        self.assertTrue(any("welcome line is empty" in i["detail"] for i in self.issues(report, "defaulted")))

    def test_maps_news_and_config(self):
        code, report, _ = self.reo()
        self.assertEqual(sorted(os.listdir(os.path.join(self.to, "maps"))), ["00001.emf", "00002.emf", "00005.emf"])
        self.assertTrue(any("00003.emf" in i["detail"] for i in self.issues(report, "defaulted")))  # the base's map 3
        self.assertEqual(self.read("config/news.ini"), b"First news, caf\xe9\r\nSecond news\r\n")  # Windows-1252
        proposed = self.read("import/server.ini.proposed").decode("latin-1")
        for line in ("joinmessage=Welcome to Reo ?", "servername=Caf\xe9 Reo", "port=8077", "maxplayers=120",
                     "maxmaps=5", "startmap=2", "startx=6", "starty=7", "jailmap=2", "jaily=2"):
            self.assertIn(line + "\r\n", proposed)
        self.assertEqual(self.issues(report, "text_unmappable")[0]["file"], "data/news.txt")
        lost = {i["file"]: i["lost"] for i in self.issues(report, "config_not_carried")}
        self.assertEqual(lost["config"], ["config/Commands.ron", "config/GlobalDrops.ron", "config/lang/"])
        self.assertIn("combat.weapon_ranges", lost["config/Config.toml"])
        self.assertFalse(any(k.startswith("database.") for k in lost["config/Config.toml"]))
        self.assertEqual(len(self.issues(report, "arenas_not_carried")), 1)
        self.assertEqual(len(self.issues(report, "formulas_not_carried")), 1)
        self.assertNotIn("not-for-the-report", json.dumps(report))
        self.assertTrue(os.path.isfile(os.path.join(self.to, "quests-source", "00003.eqf")))
        self.assertEqual(self.read("quests/00007.txt"), golden_quest("00007.txt").replace(b"EOSERV", b"REOSERV"))

    def test_the_older_epf_files_come_first(self):
        n = world.encode
        shop = (n(4, 2) + world.text_field(b"Epf shop") + n(300, 2) + n(5, 2) + n(0, 1) + n(1, 2) + n(0, 1)
                + n(9, 2) + n(10, 3) + n(5, 3) + n(50, 1))
        inn = (n(3, 2) + world.text_field(b"Epf inn") + n(25, 3) + n(1, 2) + n(2, 1) + n(2, 1) + n(3, 2) + n(4, 1)
               + n(4, 1) + n(0, 2) + n(0, 2) + n(0, 1) + n(0, 1) + n(1, 1) + world.text_field(b"Q?")
               + world.text_field(b"A"))
        drop = n(8, 2) + n(1, 2) + n(5, 2) + n(1, 3) + n(2, 3) + n(5000, 2)
        for name, data in (("serv_shops.epf", epf(b"ESF", 1, shop)), ("serv_inns.epf", epf(b"EID", 1, inn)),
                           ("serv_drops.epf", epf(b"EDF", 1, drop))):
            with open(self.pub_path(name), "wb") as handle:
                handle.write(data)
        code, report, _ = self.reo()
        self.assertEqual(code, 0)
        shops = read_shops(self.read("pub/dts001.esf"))
        self.assertEqual((len(shops), shops[3].name, shops[3].min_level), (4, b"Epf shop", 252))
        inns = read_inns(self.read("pub/din001.eid"))
        self.assertEqual((inns[2].name, inns[2].spawn, inns[2].sleep), (b"Epf inn", (3, 4, 4), (1, 2, 2)))
        self.assertEqual(inns[2].questions[0], b"Q?")
        self.assertIn("Epf inn: 25", [x for i in self.issues(report, "config_not_carried") for x in i.get("lost", [])])
        drops = read_drops(self.read("pub/dtd001.edf"))
        self.assertEqual(drops[8][0].rate, 31999)  # 5000 in 10,000: REOSERV rate 32000, 32,000.5 of 64,000 rolls
        self.assertTrue(any(i["field"] == "min level" and i["value"] == 300
                            for i in self.issues(report, "value_clamped")))

    def test_inn_conflicts(self):
        with open(self.pub_path(world.INNS_FILE), "wb") as handle:
            handle.write(world.write_inns([world.Inn(0, b"Wanderer", (1, 3, 4), (1, 3, 4)),
                                           world.Inn(3, b"A", (2, 2, 2)), world.Inn(3, b"B", (3, 3, 3)),
                                           world.Inn(1, b"C", (4, 4, 4))]))
        code, report, _ = self.reo()
        self.assertEqual([i["key"] for i in self.issues(report, "inn_index_conflict")], ["B", "C"])
        homes = json.loads(self.read("import/world-map.json"))["homes"]
        self.assertEqual(homes, {"Wanderer": 0, "A": 2, "B": 3, "C": 4})

    def test_a_default_home_with_no_inn(self):
        with open(self.pub_path(world.INNS_FILE), "wb") as handle:
            handle.write(world.write_inns([world.Inn(3, b"Aeven", (2, 5, 6), (2, 7, 7))]))
        code, report, _ = self.reo()
        self.assertTrue(any(i.get("key") == "new_character.home" for i in self.issues(report, "defaulted")))
        inns = read_inns(self.read("pub/din001.eid"))
        self.assertEqual(inns[0].spawn, (2, 6, 7))  # new_character's spawn point

    def test_sources_it_cannot_read(self):
        os.remove(os.path.join(self.src, "config", "Config.toml"))
        self.assertEqual(self.reo()[0], 5)
        world.make_reoserv(self.src)
        os.remove(self.pub_path("dat001.eif"))
        code, report, _ = self.reo()
        self.assertEqual(code, 1)
        self.assertEqual(self.issues(report, "source_unreadable")[0]["file"], "data/pub/dat001.eif")
        self.assertFalse(os.path.exists(self.to))
        world.make_reoserv(self.src)
        with open(self.pub_path(world.SHOPS_FILE), "wb") as handle:
            handle.write(b"XYZ not a shop file")
        code, report, _ = self.reo()
        self.assertEqual(code, 1)
        self.assertEqual(self.issues(report, "source_unreadable")[0]["file"], "data/pub/dts001.esf")


class ReoservMutationTest(Folder):
    """The seeded corruption run (10.4) over REOSERV's files: Config.toml, the server pubs, the news, the maps."""

    def test_corrupted_sources(self):
        rng = random.Random(1302)
        self.src = os.path.join(self.tmp, "reoserv")
        world.make_reoserv(self.src)
        pristine = os.path.join(self.tmp, "pristine")
        shutil.copytree(self.src, pristine)
        targets = ["config/Config.toml", "data/pub/dts001.esf", "data/pub/dsm001.emf", "data/pub/din001.eid",
                   "data/pub/dtd001.edf", "data/pub/ttd001.etf", "data/pub/dtn001.enf", "data/news.txt",
                   "data/maps/5.emf", "data/quests/7.eqf"]
        for run in range(40):
            shutil.rmtree(self.src)
            shutil.copytree(pristine, self.src)
            rel = rng.choice(targets)
            how = corrupt(rng, os.path.join(self.src, rel))
            if os.path.exists(self.to):
                shutil.rmtree(self.to)
            code, report, err = self.run_import("--accept-loss", kind="reoserv")
            self.assertIn(code, (0, 1, 3, 5), f"run {run} ({how} {rel}): {err}")
            self.assertEqual(err.strip().splitlines()[-1], f"exit {code}", f"run {run} ({how} {rel})")
            if code != 0:
                self.assertFalse(os.path.exists(self.to), f"run {run} ({how} {rel}): exit {code}, then {err}")
            else:
                self.assertEqual(verify_problems(self.to), [], f"run {run} ({how} {rel})")


class Translated:
    """One quest's result, as an import gives it: its class, the reason it is not translated or the number of its
    differences and their text, the file written and world-map.json's entry."""

    def __init__(self, cls, reason="", differences=0, detail="", text=None, entry=None):
        self.cls, self.reason, self.differences, self.detail = cls, reason, differences, detail
        self.text, self.entry = text, entry or {}
        self.states, self.counters = self.entry.get("states"), self.entry.get("counters")
        self.source_states = self.entry.get("source_states")

    def back(self):
        """The written quest as the original's loader reads it."""
        return read_original(self.text.decode("latin-1"))


BEGIN = 'state begin { action AddNpcText(1, "Hi") rule TalkedToNpc(1) goto two }\n'
HEADER = 'main { questname "Q" version 1 }'


class QuestTest(Folder):
    """EOSERV's quests in the original's language (EOSERV_IMPORT.md 6): every fixture quest in its class, the golden
    translations the database import's quest test loads (D3), and each rule of the translation."""

    def translate(self, bodies, source="eoserv", header=HEADER, vendors=None, whole=()):
        """Each quest (its id -> its states, or a whole file when it starts with "main" or its id is in `whole`)
        translated by an import of the fixture world whose quests are just these, with a quest NPC for each id (or
        for `vendors`)."""
        if source == "reoserv":
            self.src = os.path.join(self.tmp, "reoserv")
            world.make_reoserv(self.src)
        else:
            self.source()
            npcs = [world.npc(name, t, v) for name, t, v in world.NPCS]
            have = {v for _, t, v in world.NPCS if t == world.NPC_QUEST}
            for quest_id in sorted(set(bodies if vendors is None else vendors) - have - {0}):
                npcs.append(world.npc(f"Quest {quest_id}".encode(), world.NPC_QUEST, quest_id))
            world.write_pub(os.path.join(self.src, "data", "pub"), "dtn001.enf", "enf", npcs, per_file=5)
        folder = os.path.join(self.src, "data", "quests")
        shutil.rmtree(folder)
        for quest_id, body in bodies.items():
            is_whole = re.match(r"\s*(//[^\n]*\n\s*)*main\b", body, re.IGNORECASE)  # its own main block
            text = body if is_whole or quest_id in whole else header + "\n" + body
            world.write_text(os.path.join(folder, f"{quest_id:05d}.eqf"), text)
        code, report, err = self.run_import("--accept-loss", kind=source)
        self.assertEqual(code, 0, err)
        quest_map = json.loads(self.read("import/world-map.json"))["quests"]
        out = {}
        for quest_id in bodies:
            rel = f"data/quests/{quest_id:05d}.eqf"
            dropped = [i for i in self.issues(report, "quest_not_carried") if i["file"] == rel]
            if dropped:
                out[quest_id] = Translated("untranslatable", reason=dropped[0]["detail"])
                continue
            approximate = [i for i in self.issues(report, "quest_approximate") if i["file"] == rel]
            detail = approximate[0]["detail"] if approximate else ""
            count = int(re.match(r"translated with ([0-9]+) difference", detail).group(1)) if detail else 0
            out[quest_id] = Translated("approximate" if approximate else "exact", differences=count, detail=detail,
                                       text=self.read(f"quests/{quest_id:05d}.txt"), entry=quest_map[str(quest_id)])
        return out

    def quest(self, body, header=HEADER, source="eoserv"):
        return self.translate({1: body}, source=source, header=header)[1]

    def test_every_fixture_quest_lands_in_its_class(self):
        self.source()
        code, report, _ = self.run_import("--accept-loss")
        self.assertEqual(code, 0)
        expected = expected_quests()
        written = sorted(os.listdir(os.path.join(self.to, "quests")))
        self.assertEqual(written, sorted(e["file"].split("/")[1] for e in expected.values() if "file" in e))
        for name in written:  # the base's 00001.txt is gone: the source's quest 1 takes its place
            self.assertEqual(self.read("quests/" + name), golden_quest(name), name)
        world_map = json.loads(self.read("import/world-map.json"))["quests"]
        for source, entry in expected.items():
            if entry["class"] == "untranslatable":
                self.assertNotIn(str(int(source[:5])), world_map)
                self.assertTrue(os.path.isfile(os.path.join(self.to, "quests-source", source)), source)
                found = [i for i in self.issues(report, "quest_not_carried") if i["file"] == f"data/quests/{source}"]
                self.assertEqual(len(found), 1, source)
                self.assertIn(entry["reason"], found[0]["detail"])
                continue
            mapped = dict(world_map[str(entry["id"])])
            source_states = mapped.pop("source_states")
            self.assertEqual(mapped, {k: entry[k] for k in ("id", "version", "states", "counters")})
            self.assertTrue(source_states and all(name in mapped["states"] for name in source_states), source)
            approximate = [i for i in self.issues(report, "quest_approximate") if i["file"] == f"data/quests/{source}"]
            self.assertEqual(len(approximate), 1 if entry["class"] == "approximate" else 0, source)
            self.assertEqual(os.path.isfile(os.path.join(self.to, "quests-source", source)),
                             entry["class"] == "approximate")
        proposed = self.read("import/server.ini.proposed").decode("latin-1")
        self.assertIn("maxquests=250\r\n", proposed)

    def test_the_golden_translations_read_as_the_original_reads_them(self):
        # What D3's import_quest_test loads in the original's engine: here, through its tokenizer and ParseToken.
        # verify checks each translated quest the way the original reads it (the C++ OriginalQuestProblems).
        self.source()
        self.assertEqual(self.run_import("--accept-loss")[0], 0)
        self.assertEqual(verify_problems(self.to), [])
        for source, entry in expected_quests().items():
            if "file" not in entry:
                continue
            data = golden_quest(entry["file"].split("/")[1])
            self.assertEqual(self.read("quests/" + entry["file"].split("/")[1]), data, source)
            self.assertNotIn(b"\n", data.replace(b"\r\n", b""))  # CR LF throughout
            loaded = read_original(data.decode("latin-1"))
            self.assertEqual({s.name: i for i, s in enumerate(loaded.states)}, entry["states"])
            names = {s.name for s in loaded.states}
            self.assertTrue(all(rule[2] in names for s in loaded.states for rule in s.rules), source)
            self.assertEqual(loaded.version, entry["version"])
            for state, slot in entry["counters"].items():
                rules = loaded.states[entry["states"][state]].rules
                self.assertEqual(rules[slot][0], "KilledNpcs")
                self.assertLess(slot, COUNTER_SLOTS)
        fetch = read_original(golden_quest("00001.txt").decode("latin-1"))
        self.assertEqual(fetch.name, "Fetch")
        self.assertEqual(fetch.states[0].actions[2], ["AddNpcInput", ["1", "1", "Yes, I will", ""]])
        self.assertEqual(fetch.states[0].rules[1], ["InputNpc", ["2", "", "", ""], "done"])
        self.assertEqual(fetch.states[4].actions, [["Reset", ["", "", "", ""]]])  # Reset() as a rule's action

    def test_skip_leaves_the_base_quests(self):
        self.source()
        code, report, _ = self.run_import("--accept-loss", "--quests", "skip")
        self.assertEqual(code, 0)
        self.assertEqual(self.read("quests/00001.txt")[:4], b"Main")  # the base's own
        self.assertEqual(len(os.listdir(os.path.join(self.to, "quests-source"))), 8)
        self.assertEqual(report["quests"], {"exact": 0, "approximate": 0, "untranslatable": 0, "skipped": 8})
        self.assertEqual(json.loads(self.read("import/world-map.json"))["quests"], {})
        self.assertNotIn("maxquests=", self.read("import/server.ini.proposed").decode("latin-1"))

    def test_file_names_eoserv_does_not_load(self):
        self.source()
        self.write("data/quests/7.eqf", "main { questname \"Seven\" version 1 }\n")
        self.write("data/quests/notes.txt", "not a quest")
        code, report, _ = self.run_import("--accept-loss")
        found = [i for i in self.issues(report, "quest_not_carried") if i["file"] == "data/quests/7.eqf"]
        self.assertIn("loads only quests named NNNNN.eqf", found[0]["detail"])
        self.assertTrue(os.path.isfile(os.path.join(self.to, "quests-source", "7.eqf")))
        self.assertFalse(os.path.isfile(os.path.join(self.to, "quests-source", "notes.txt")))

    def test_reoserv_names_and_a_second_file_for_one_quest(self):
        self.src = os.path.join(self.tmp, "reoserv")
        world.make_reoserv(self.src)
        folder = os.path.join(self.src, "data", "quests")
        shutil.copyfile(os.path.join(folder, "7.eqf"), os.path.join(folder, "007.eqf"))
        code, report, _ = self.run_import("--accept-loss", kind="reoserv")
        self.assertEqual(code, 0)
        found = [i for i in self.issues(report, "quest_not_carried") if i["file"] == "data/quests/007.eqf"]
        self.assertIn("a second file for quest 7; REOSERV uses 7.eqf", found[0]["detail"])
        self.assertIn("7", json.loads(self.read("import/world-map.json"))["quests"])

    def test_verify_reads_the_translated_quests_only(self):
        self.source()
        self.assertEqual(self.run_import("--accept-loss")[0], 0)
        world.write_text(os.path.join(self.to, "quests", "00009.txt"), "Main\n{\nquestname \"Hand made\"\n}\n")
        self.assertEqual(run_tool("verify", "--server", self.to)[0], 0)  # the operator's own: not the import's
        path = os.path.join(self.to, "quests", "00001.txt")
        with open(path, "rb") as handle:
            data = handle.read()
        with open(path, "wb") as handle:
            handle.write(data.replace(b"\r\n", b"\n"))  # saved with LF line ends
        code, out, _ = run_tool("verify", "--server", self.to)
        self.assertEqual(code, 1)
        self.assertIn("quests/00001.txt: a line ends without a carriage return", out)

    # -- the translation, rule by rule --

    def test_an_exact_quest_and_its_state_table(self):
        t = self.quest(BEGIN + 'state two { desc "Kill" rule GotItems(3) goto three\n'
                       'goal KilledNpcs(9) goto three }\nstate three { action GiveItem(4) action End() }')
        self.assertEqual((t.cls, t.differences), ("exact", 0))
        self.assertEqual(t.states, {"begin": 0, "two": 1, "three": 2})
        self.assertEqual(t.counters, {"two": 1})
        back = t.back()
        self.assertEqual(back.states[1].rules, [["GotItems", ["3", "1", "", ""], "three"],  # the default 1, written
                                                ["KilledNpcs", ["9", "1", "", ""], "three"]])
        self.assertEqual(back.states[2].actions, [["GiveItem", ["4", "1", "", ""]], ["End", ["", "", "", ""]]])

    def test_texts_the_original_would_read_as_something_else(self):
        t = self.quest('state begin { desc "DESC" action AddNpcText(1, ")") action AddNpcText(1, "99999999999")\n'
                       'action AddNpcText(1, "say \\"hi\\"") action AddNpcInput(1, 1, "a, b; (c) {d}")\n'
                       'rule InputNpc(1) goto state }\nstate state { action End() }',
                       header='main { questname "Version" version 3 }')
        self.assertEqual(t.cls, "approximate")
        back = t.back()
        self.assertEqual(back.name, "Version ")
        self.assertEqual(back.states[0].desc, "DESC ")
        self.assertEqual([a[1][1] for a in back.states[0].actions[:3]], [") ", "99999999999 ", "say 'hi'"])
        self.assertEqual(back.states[0].actions[3][1][2], "a, b; (c) {d}")  # kept whole inside its quotes
        # A state named like a keyword is renamed, and found by its source name as well.
        self.assertEqual(t.states, {"begin": 0, "state_state": 1, "state": 1})
        self.assertEqual(t.source_states, ["begin", "state"])
        self.assertEqual(t.differences, 6)

    def test_source_states_are_the_source_files_order(self):
        # REOSERV keeps a character's progress as the index of its state in the source file: source_states is that
        # order, before the translation moves begin first and adds its own states; each name maps through states.
        t = self.quest('state Two { desc "Two" action ShowHint("two") rule TalkedToNpc(1) goto Version }\n'
                       'state begin { desc "Begin" rule TalkedToNpc(1) goto two }\n'
                       'state version { desc "Last" action End() }')
        self.assertNotEqual(t.cls, "untranslatable", t.reason)
        self.assertEqual(t.source_states, ["two", "begin", "version"])
        self.assertEqual(t.states["begin"], 0)  # the original starts at its first state
        self.assertTrue(all(name in t.states for name in t.source_states))
        self.assertEqual(t.states["version"], t.states["version_state"])  # renamed, found by both names
        self.assertEqual(len(set(t.states.values())), len(t.states) - 1)  # only the renamed state has two names

    def test_what_cannot_be_expressed(self):
        # One import of quests 10 on, each with its quest NPC; the fixture world has 3 maps.
        cases = {
            "branch": (BEGIN + "state two { if IsClass(1) GiveExp(1) }", "a branch"),
            "cross-quest": (BEGIN + "state two { action ResetQuest(2) }", "ResetQuest (a cross-quest action)"),
            "stat rule": (BEGIN + "state two { rule StatIs(\"level\", 5) goto begin }", "StatIs (a stat rule)"),
            "player kills": (BEGIN + "state two { rule KilledPlayers(1) goto begin }", "KilledPlayers"),
            "rule action": (BEGIN + "state two { rule GotItems(1) GiveExp(5) }", "rules only go to a state"),
            "begin gives": ('state begin { action GiveItem(1) rule Always() goto begin }', "begin runs GiveItem"),
            "map 80": (BEGIN + "state two { action SetMap(80, 1, 1) }", "the original ignores a warp there"),
            "map 0": (BEGIN + "state two { action SetMap(0, 1, 1) }", "a map the world does not have"),
            "map 6": (BEGIN + "state two { action SetMap(6, 1, 1) }", "a map the world does not have"),
            "two moves": (BEGIN + "state two { action End() action Reset() }", "two actions that leave the state"),
            "unknown": (BEGIN + "state two { action Teleport(1) }", "EOSERV does not know the action teleport"),
            "arguments": (BEGIN + "state two { action GiveExp(1, 2) }", "EOSERV does not load the quest either"),
            "no state": (BEGIN + "state two { action SetState(\"nowhere\") }", "goto nowhere, which is not a state"),
            "no begin": ('state start { action End() }', "no begin state"),
            "end rules": (BEGIN + "state two { action End() }\nstate end { rule Always() goto begin }",
                          "state end has rules"),
            "counter 6": (BEGIN + "state two {" + " rule InputNpc(1) goto begin" * 5 +
                          " rule KilledNpcs(1, 2) goto begin }", "KilledNpcs is rule 6"),
            "a bool": (BEGIN + "state two { action GiveExp(true) }", "does not parse"),
            "disabled": ('main { questname "Q" disabled }\n' + BEGIN, "disabled"),
        }
        ids = {label: 10 + i for i, label in enumerate(cases)}
        bodies = {ids[label]: body for label, (body, _) in cases.items()}
        bodies.update({0: BEGIN, 5: BEGIN})  # quest 0, and quest 5, which no quest NPC starts
        results = self.translate(bodies, vendors=set(ids.values()))
        for label, (_, why) in cases.items():
            t = results[ids[label]]
            self.assertEqual(t.cls, "untranslatable", label)
            self.assertIn(why, t.reason, label)
        self.assertIn("quest 0", results[0].reason)
        self.assertIn("no quest NPC", results[5].reason)
        shutil.rmtree(self.to)
        reo = self.quest(BEGIN + "state two { rule EquippedItem(1) goto begin }", source="reoserv")
        self.assertIn("EquippedItem (an equipment rule) has no counterpart", reo.reason)

    def test_moves_and_endings(self):
        # A goto as an action is the state's only rule; End(), Reset() and ResetDaily() as a rule's action go through
        # a state that does just that; the source's end and done states run their actions, then end the quest.
        results = self.translate({
            1: BEGIN + 'state two { action GiveExp(1) action SetState("three") action GiveKarma(2) }\n'
               'state three { rule TalkedToNpc(1) End() rule InputNpc(1) Reset() rule InputNpc(2) ResetDaily()\n'
               'rule Always() goto two rule InputNpc(3) goto two }',
            2: BEGIN + 'state two { rule InputNpc(1) End() rule InputNpc(2) ResetDaily() }\n'
               'state end { action GiveExp(9) }\nstate done { action ShowHint("again") }'})
        t, own = results[1], results[2]
        back = t.back()
        names = [s.name for s in back.states]
        self.assertEqual(names, ["begin", "two", "three", "end", "done", "done_daily"])
        self.assertEqual(back.states[1].actions, [["GiveExp", ["1", "", "", ""]], ["GiveKarma", ["2", "", "", ""]]])
        self.assertEqual(back.states[1].rules, [["Always", ["", "", "", ""], "three"]])
        self.assertEqual([r[2] for r in back.states[2].rules], ["end", "done", "done_daily", "two"])  # none after
        self.assertEqual([s.actions[0][0] for s in back.states[3:]], ["End", "Reset", "ResetDaily"])
        self.assertIn("GiveKarma after SetState run before", t.detail)
        back = own.back()
        self.assertEqual([(s.name, [a[0] for a in s.actions]) for s in back.states],
                         [("begin", ["AddNpcText"]), ("two", []), ("end", ["GiveExp", "End"]),
                          ("done", ["ShowHint", "Reset"]), ("done_daily", ["ShowHint", "ResetDaily"])])
        self.assertEqual(own.cls, "exact")

    def test_begin_runs_no_actions_in_the_original(self):
        t = self.quest('state begin { action ShowHint("hi") action AddNpcChat(1, "psst") action AddNpcText(1, "Hi")\n'
                       'rule DoneDaily(2) goto two rule TalkedToNpc(1) goto two }\nstate two { action End() }')
        self.assertEqual(t.cls, "approximate")
        self.assertEqual(t.differences, 3)  # ShowHint and AddNpcChat left out, DoneDaily checked later
        self.assertEqual([a[0] for a in t.back().states[0].actions], ["AddNpcText"])

    def test_eqf_as_eoserv_reads_it(self):
        # EOSERV's reader (eoplus) through what the import makes of a quest: keywords in any case, a quoted text's
        # escapes, a number past INT_MAX cut to it, "goto X" as SetState; a quest EOSERV refuses is not translated.
        good = ('// a comment\nMAIN { QuestName "A \\"b\\"" Version 1 }\n'
                'State Begin { Action AddNpcText(1, "x"); ; Rule TalkedToNpc(99999999999) GOTO Next }\n'
                'state next { desc "multi\\\nline" action End() }')
        broken = ('main { questname "x }', "state begin { }", 'main { } main { }', 'main { version x }',
                  'main { } state a { } state A { }', 'main { hidden hidden_end }', 'main { } state a { é }')
        bodies = {1: good}
        bodies.update({10 + i: text for i, text in enumerate(broken)})
        results = self.translate(bodies, whole=set(bodies))  # each file as written: "state begin { }" has no main
        t = results[1]
        self.assertNotEqual(t.cls, "untranslatable", t.reason)
        self.assertEqual(t.source_states, ["begin", "next"])
        back = t.back()
        self.assertEqual(back.name, "A 'b'")
        self.assertEqual(back.states[0].rules, [["TalkedToNpc", [str(INT_MAX), "", "", ""], "next"]])
        for i, text in enumerate(broken):
            self.assertEqual(results[10 + i].cls, "untranslatable", text)
            self.assertIn("the source server does not load it either", results[10 + i].reason, text)

    def test_a_quest_from_reoserv_in_windows_1252(self):
        self.src = os.path.join(self.tmp, "reoserv")
        world.make_reoserv(self.src)
        with open(os.path.join(self.src, "data", "quests", "00004.eqf"), "wb") as handle:
            handle.write(('main { questname "Café ★" version 1 }\nstate begin { action AddNpcText(4, "Olá") '
                          'rule TalkedToNpc(4) End() }').encode("utf-8"))
        code, report, _ = self.run_import("--accept-loss", kind="reoserv")
        data = self.read("quests/00004.txt")
        self.assertIn('questname\t"Caf\xe9 ?"'.encode("latin-1"), data)
        self.assertIn('AddNpcText(4, "Ol\xe1")'.encode("latin-1"), data)
        self.assertTrue(any(i["file"] == "data/quests/00004.eqf" for i in self.issues(report, "text_unmappable")))


# The client pubs' fields (widths in order; 0 for a constant byte eo-protocol writes, which REOSERV's JSON pubs
# do not hold): eo-protocol's xml/pub/protocol.xml, as REOSERV writes its pubs from JSON.
FIELD_WIDTHS = {
    "eif": [2, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 3, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2,
            1, 1, 1, 0, 1],
    "enf": [2, 1, 2, 2, 2, 2, 3, 2, 2, 2, 2, 2, 2, 1, 2, 2, 2, 2, 1, 3],
    "esf": [2, 2, 2, 2, 1, 1, 0, 3, 1, 2, 1, 1, 1, 0, 2, 2, 2, 2, 2, 2, 1, 2, 2, 1, 2, 2, 2, 2, 2, 2],
    "ecf": [1, 1, 2, 2, 2, 2, 2, 2],
}


def cksum(data: bytes) -> int:
    """CRC-32/CKSUM (the crc crate's CRC_32_CKSUM): poly 0x04C11DB7, no reflection, init 0, out xor 0xFFFFFFFF."""
    crc = 0
    for byte in data:
        crc ^= byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x04C11DB7) & 0xFFFFFFFF if crc & 0x80000000 else (crc << 1) & 0xFFFFFFFF
    return crc ^ 0xFFFFFFFF


class JsonPubTest(Folder):
    """REOSERV's JSON pubs (generate_pub = true), built as REOSERV builds them at start-up."""

    def setUp(self):
        super().setUp()
        self.src = os.path.join(self.tmp, "reoserv")
        world.make_reoserv(self.src, json_pubs=True)

    def reo(self):
        return self.run_import("--accept-loss", kind="reoserv")

    def json_path(self, kind, number):
        return os.path.join(self.src, "data", "pub", kind, f"{number:05d}.json")

    def edit(self, kind, number, change):
        with open(self.json_path(kind, number), "rb") as handle:
            value = json.loads(handle.read().decode("utf-8"))
        change(value)
        with open(self.json_path(kind, number), "wb") as handle:
            handle.write(json.dumps(value, ensure_ascii=False).encode("utf-8"))

    def test_the_same_world_as_the_binary_pubs(self):
        code, report, _ = self.reo()
        self.assertEqual(code, 0)
        binary = os.path.join(self.tmp, "binary")
        world.make_reoserv(binary)
        to, self.to = self.to, os.path.join(self.tmp, "out-binary")
        src, self.src = self.src, binary
        self.assertEqual(self.reo()[0], 0)
        self.src, self.to = src, to
        for name in world.reoserv_server_pubs():
            with open(os.path.join(self.tmp, "out-binary", "pub", name), "rb") as handle:
                self.assertEqual(self.read("pub/" + name), handle.read(), name)
        with open(os.path.join(self.tmp, "out-binary", "import", "world-map.json"), "rb") as handle:
            self.assertEqual(self.read("import/world-map.json"), handle.read())
        for kind in KINDS:
            mine = Pub(kind, os.path.join(self.to, "pub"))
            theirs = Pub(kind, os.path.join(self.tmp, "out-binary", "pub"))
            self.assertEqual(mine.name_of(len(mine.records) - 1), b"eof")  # REOSERV's own end record, version 0
            self.assertEqual(mine.header[9:10], world.encode(0, 1))
            for a, b in zip(mine.records, theirs.records):
                self.assertEqual(self.fields(kind, a), self.fields(kind, b))
        self.assertEqual(verify_problems(self.to), [])

    @staticmethod
    def fields(kind, record):
        """A record's name (and shout) bytes, and its fields' numbers but the constant bytes."""
        fixed = record[len(record) - KINDS[kind][1]:]
        out, at = [], 0
        for width in FIELD_WIDTHS[kind]:
            if width:
                out.append(decode(fixed[at:at + width]))
            at += width or 1
        return record[:len(record) - KINDS[kind][1]], out

    def test_the_rid_is_reoservs_checksum(self):
        # The rid is the CRC-32/CKSUM of the file from its count on, as an i32 in 4 eolib bytes read back as two
        # shorts (the checksum's own check value, and eolib's numbers: WorldReoserv.JsonPubNumbersAndChecksum).
        self.assertEqual(cksum(b"123456789"), 0x765E7680)  # CRC-32/CKSUM's check value: the test's own is right
        self.assertEqual(self.reo()[0], 0)
        for name in ("dat001.ecf", "dsl001.esf", "dtn001.enf"):
            data = self.read("pub/" + name)
            value = cksum(data[7:])
            if value >= 2 ** 31:
                value = (2 ** 32 - value) + 2 ** 31 - 1
            self.assertEqual(data[3:7], world.encode(value % (253 * 253), 2) + world.encode(value // (253 * 253), 2),
                             name)

    def test_what_reoserv_reads_as_0_or_cannot_start_with(self):
        self.edit("items", 1, lambda v: v.update(graphic_id=-4, hp=2.5, weight="9"))
        self.edit("items", 2, lambda v: v.update(weight=253))
        self.edit("items", 3, lambda v: v.update(graphic_id=2 ** 32 + 5))  # as_u64, then cut to 32 bits: 5
        self.edit("spells", 1, lambda v: v.update(name="Fire ★", chant="é"))
        code, report, _ = self.reo()
        self.assertEqual(code, 0)
        items = Pub("eif", os.path.join(self.to, "pub"))
        self.assertEqual(items.records[0][-58:-56], world.encode(0, 2))  # graphic id -4: 0
        self.assertEqual(items.records[2][-58:-56], world.encode(5, 2))
        clamped = [i for i in self.issues(report, "value_clamped") if i.get("field") == "weight"]
        self.assertEqual((clamped[0]["value"], clamped[0]["used"]), (253, 0))
        spells = Pub("esf", os.path.join(self.to, "pub"))
        self.assertEqual(spells.records[0][:9], world.encode(6, 1) + world.encode(1, 1) + b"Fire ?\xe9")
        self.assertTrue(self.issues(report, "text_unmappable"))
        for kind, number, change, why in (
                ("npcs", 3, lambda v: v.pop("drops"), "npcs/00003.json: drops is not an array"),
                ("inns", 1, lambda v: v["questions"].pop(), "questions has 2 entries, REOSERV takes exactly 3"),
                ("shops", 1, lambda v: v["trades"][0].update(buy_price=253 ** 3 + 1), "buy_price: 16194278"),
                ("classes", 2, lambda v: v.update(str=70000), "classes/00002.json: str: 70000")):
            shutil.rmtree(self.src)
            world.make_reoserv(self.src, json_pubs=True)
            self.edit(kind, number, change)
            shutil.rmtree(self.to, ignore_errors=True)
            code, report, _ = self.reo()
            self.assertEqual(code, 1, why)
            found = self.issues(report, "source_unreadable")
            self.assertIn(why, found[0]["detail"])
            self.assertIn("REOSERV stops at start-up", found[0]["detail"])
            self.assertFalse(os.path.exists(self.to))
        with open(self.json_path("items", 5), "wb") as handle:
            handle.write(b"{ not json")
        shutil.rmtree(self.to, ignore_errors=True)
        code, report, _ = self.reo()
        self.assertIn("items/00005.json: not JSON", self.issues(report, "source_unreadable")[0]["detail"])

    def test_corrupted_json(self):
        rng = random.Random(1303)
        pristine = os.path.join(self.tmp, "pristine")
        shutil.copytree(self.src, pristine)
        targets = ["data/pub/items/00001.json", "data/pub/npcs/00001.json", "data/pub/npcs/00008.json",
                   "data/pub/spells/00002.json", "data/pub/classes/00001.json", "data/pub/shops/00002.json",
                   "data/pub/skill_masters/00001.json", "data/pub/inns/00001.json"]
        for run in range(30):
            shutil.rmtree(self.src)
            shutil.copytree(pristine, self.src)
            rel = rng.choice(targets)
            path = os.path.join(self.src, rel)
            with open(path, "rb") as handle:
                data = bytearray(handle.read())
            for _ in range(rng.randint(1, 4)):
                data[rng.randrange(len(data))] = rng.choice(b'0123456789-.,"{}[]: ')
            with open(path, "wb") as handle:
                handle.write(data)
            shutil.rmtree(self.to, ignore_errors=True)
            code, report, err = self.reo()  # a crash is an exit code outside these
            self.assertIn(code, (0, 1, 3, 5), f"run {run} ({rel}): {err}")
            if code == 0:
                self.assertEqual(verify_problems(self.to), [], f"run {run} ({rel})")


if __name__ == "__main__":
    unittest.main()
