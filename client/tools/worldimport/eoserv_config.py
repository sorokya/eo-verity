"""EOSERV's and etheos's INI files, read as their Config::Read reads them ([E] src/config.cpp), and their numbers as
util::to_int and util::to_float read them ([E] src/util.cpp tdparse, src/util/variant.cpp).

A line is trimmed; an empty line or one starting with # is skipped, and so is a line with no "="; the key is the text
before the first "=" (trimmed at its end), the value the text after it (trimmed at its start), with \\t, \\r, \\n
and \\\\ unescaped. REQUIRE and INCLUDE read another file (a path from the server's own folder, its working
folder); INCLUDE_NOWARN a file that may be missing. A later value of a key replaces an earlier one. Text stays the
bytes the file holds (latin-1 here, which keeps every byte): EOSERV stores and sends the client's code page.
"""

import os

MAX_LINE = 4096  # Config::MaxLineLength: fgets reads at most 4095 characters a time


class ConfigError(Exception):
    pass


class Config:
    def __init__(self, root: str):
        self.root = root  # the source server's folder: its paths are relative to it
        self.values = {}  # key -> value (str, latin-1), in the order keys first appear
        self.where = {}  # key -> the file (relative to the root) that set it last
        self.files = []  # every file read, relative to the root, in order

    def path(self, value: str) -> str:
        return os.path.normpath(os.path.join(self.root, value))

    def read(self, name: str, required: bool = True) -> bool:
        path = self.path(name)
        try:
            with open(path, "rb") as handle:
                raw = handle.read()
        except OSError:
            if required:
                raise ConfigError(f"{name}: cannot read it")
            return False
        self.files.append(os.path.relpath(path, self.root).replace(os.sep, "/"))
        for line in _lines(raw):
            line = line.strip(" \t\r\n\v\f")
            if not line or line.startswith("#"):
                continue
            eq = line.find("=")
            if eq < 0:
                continue
            key = line[:eq].rstrip(" \t\r\n\v\f")
            value = line[eq + 1:].lstrip(" \t\r\n\v\f")
            if key == "REQUIRE":
                if not self.read(value, True):
                    return False
            elif key in ("INCLUDE", "INCLUDE_NOWARN"):
                self.read(value, key == "INCLUDE")
            else:
                self.values[key] = _unescape(value)
                self.where[key] = self.files[-1]
        return True

    def get(self, key: str, default=None):
        return self.values.get(key, default)

    def int(self, key: str, default: int) -> int:
        return to_int(self.values[key]) if key in self.values else default

    def float(self, key: str, default: float) -> float:
        return to_float(self.values[key]) if key in self.values else default

    def bool(self, key: str, default: bool) -> bool:
        if key not in self.values:
            return default
        value = self.values[key]
        return value.lower() in ("yes", "true", "enabled") or _scanf_int(value) != 0


def read_file(root: str, name: str) -> Config:
    """One INI file on its own (a world file: shops.ini, drops.ini ...), its INCLUDE lines followed."""
    config = Config(root)
    config.read(name, True)
    return config


def _lines(raw: bytes):
    """fgets in text mode with a 4096-byte buffer: a longer line comes back in pieces, each read as a line."""
    text = raw.decode("latin-1").replace("\r\n", "\n")
    for line in text.split("\n"):
        while len(line) > MAX_LINE - 1:
            yield line[:MAX_LINE - 1]
            line = line[MAX_LINE - 1:]
        yield line


def _unescape(value: str) -> str:
    out = value
    loc = out.find("\\")
    while loc != -1 and loc != len(out):
        following = out[loc + 1] if loc + 1 < len(out) else ""
        if following == "t":
            out = out[:loc] + "\t" + out[loc + 2:]
        elif following == "r":
            out = out[:loc] + "\r" + out[loc + 2:]
        elif following == "n":
            out = out[:loc] + "\n" + out[loc + 2:]
        elif following == "\\":
            out = out[:loc] + "\\" + out[loc + 2:]
        loc = out.find("\\", loc + 1)
    return out


_PERIODS = {"s": 1.0, "m": 60.0, "%": 100.0, "k": 1000.0, "h": 3600.0, "d": 86400.0}


def tdparse(text: str) -> float:
    """util::tdparse: digits with a decimal point, each run ended by a unit (s, m, ms, %, k, h, d) or by the end;
    a "-" anywhere negates the whole; other characters are skipped."""
    ret = 0.0
    val = 0.0
    decimal = False
    multi = 0.1
    negate = False
    i = 0
    while i < len(text):
        c = text[i]
        if c == "-":
            negate = True
            i += 1
            continue
        if "A" <= c <= "Z":
            c = c.lower()
        if c in _PERIODS:
            if c == "m" and i < len(text) - 1 and text[i + 1] == "s":
                ret += val / 1000.0
                i += 1
            elif c == "%":
                ret += val / _PERIODS[c]
            else:
                ret += val * _PERIODS[c]
            val = 0.0
            decimal = False
            multi = 0.1
        elif "0" <= c <= "9":
            if not decimal:
                val = val * 10.0 + (ord(c) - 48)
            else:
                val += (ord(c) - 48) * multi
                multi /= 10.0
        elif c == ".":
            decimal = True
            multi = 0.1
        i += 1
    return (ret + val) * (-1.0 if negate else 1.0)


def to_float(text: str) -> float:
    return tdparse(text)


def to_int(text: str) -> int:
    """static_cast<int>(tdparse(text)): toward zero."""
    return int(tdparse(text))


def explode(delimiter: str, text: str) -> list:
    """util::explode: every piece, empty ones included."""
    return text.split(delimiter)


def _scanf_int(text: str) -> int:
    s = text.lstrip(" \t\r\n\v\f")
    sign = 1
    if s[:1] in ("+", "-"):
        sign = -1 if s[0] == "-" else 1
        s = s[1:]
    digits = ""
    for c in s:
        if not c.isdigit():
            break
        digits += c
    return sign * int(digits) if digits else 0
