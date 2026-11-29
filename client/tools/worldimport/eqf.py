"""EOSERV's quest language (.eqf), read as its eoplus lexer and parser read it ([E] src/eoplus/lex.cpp, parse.cpp;
etheos's and REOSERV's quests are the same language).

  main { questname "..." version N[.M] hidden hidden_end disabled }
  state Name { desc "..."  action F(args)  rule C(args) F(args)  goal C(args) F(args)
               if C(args) F(args)  elseif/elif C(args) F(args)  else F(args) }

Identifiers are lower-cased (keywords, function and state names alike); a string ends at its line's end, a backslash
taking the next character as it is (a line end too); numbers are decimal digits only, saturating at INT_MAX;
arguments are strings and numbers; `goto Name` is setstate("name"); comments are // to the end of the line; a stray
; is skipped. Line ends mean nothing else.
"""

from dataclasses import dataclass, field

INT_MAX = 2 ** 31 - 1
OPERATORS = set("()&|=!<>+-*/%")
SYMBOLS = set(";{}.,")
DIGITS = set("0123456789")  # the C locale's isdigit and isalpha: ASCII only
LETTERS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")


class EqfError(Exception):
    """A file EOSERV's parser would refuse (the quest does not load there either)."""


@dataclass
class Call:
    name: str  # lower case
    args: list  # str or int


@dataclass
class State:
    name: str  # lower case
    desc: str = None
    entries: list = field(default_factory=list)  # ("action", Call) | ("rule"/"goal"/"if"/"elseif", Call, Call)
    #                                               | ("else", Call)


@dataclass
class Quest:
    name: str = ""
    version: tuple = None  # (major, minor)
    hidden: bool = False
    hidden_end: bool = False
    disabled: bool = False
    states: list = field(default_factory=list)

    def state(self, name: str):
        return next((s for s in self.states if s.name == name), None)


def tokens(text: str) -> list:
    """(kind, value, line): ident (lower case), bool, number, string, sym."""
    out = []
    i, line, n = 0, 1, len(text)
    while i < n:
        ch = text[i]
        if ch == "\n":
            line += 1
            i += 1
        elif ch in " \t\r\v\f":
            i += 1
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
        elif ch == '"':
            i += 1
            value = []
            while True:
                if i >= n or text[i] == "\n":
                    raise EqfError(f"line {line}: a string runs past the end of its line")
                if text[i] == "\\" and i + 1 < n:  # any character, a line end too, as it is
                    line += text[i + 1] == "\n"
                    value.append(text[i + 1])
                    i += 2
                    continue
                if text[i] == '"':
                    i += 1
                    break
                value.append(text[i])
                i += 1
            out.append(("string", "".join(value), line))
        elif ch in DIGITS:
            start = i
            while i < n and text[i] in DIGITS:
                i += 1
            out.append(("number", min(int(text[start:i]), INT_MAX), line))
        elif ch in LETTERS or ch in "_$":
            start = i
            while i < n and (text[i] in LETTERS or text[i] in DIGITS or text[i] == "_"):
                i += 1
            word = text[start:i].lower()
            out.append(("bool", word == "true", line) if word in ("true", "false") else ("ident", word, line))
        elif ch in OPERATORS or ch in SYMBOLS:
            out.append(("sym", ch, line))
            i += 1
        else:
            raise EqfError(f"line {line}: unknown token {ch!r}")
    return out


class _Parser:
    def __init__(self, text: str):
        self.toks = tokens(text)
        self.at = 0

    def peek(self, offset: int = 0):
        index = self.at + offset
        return self.toks[index] if index < len(self.toks) else ("end", None, self.toks[-1][2] if self.toks else 1)

    def take(self, kind: str, value=None):
        tok = self.peek()
        if tok[0] != kind or (value is not None and tok[1] != value):
            want = value if value is not None else {"ident": "a word"}.get(kind, kind)
            found = "the end of the file" if tok[0] == "end" else repr(tok[1])
            raise EqfError(f"line {tok[2]}: expected {want}, found {found}")
        self.at += 1
        return tok[1]

    def is_sym(self, value: str) -> bool:
        tok = self.peek()
        return tok[0] == "sym" and tok[1] == value

    def expr(self) -> Call:
        name = self.take("ident")
        if name == "goto":
            return Call("setstate", [self.take("ident")])
        self.take("sym", "(")
        args = []
        if not self.is_sym(")"):
            while True:
                tok = self.peek()
                if tok[0] not in ("string", "number"):
                    raise EqfError(f"line {tok[2]}: an argument must be a string or a number, found {tok[1]!r}")
                args.append(tok[1])
                self.at += 1
                if self.is_sym(","):
                    self.at += 1
                    continue
                break
        self.take("sym", ")")
        return Call(name, args)

    def parse(self) -> Quest:
        quest = Quest()
        has_main = False
        while self.peek()[0] != "end":
            word = self.take("ident")
            if word == "main":
                if has_main:
                    raise EqfError("a second main block")
                has_main = True
                self.main(quest)
            elif word == "state":
                name = self.take("ident")
                if quest.state(name):
                    raise EqfError(f"state {name} is defined twice")
                quest.states.append(self.state(name))
            else:
                raise EqfError(f"expected main or state, found {word!r}")
        if not has_main:
            raise EqfError("no main block")
        return quest

    def main(self, quest: Quest) -> None:
        self.take("sym", "{")
        seen = set()
        while not self.is_sym("}"):
            if self.is_sym(";"):
                self.at += 1
                continue
            key = self.take("ident")
            if key in seen:
                raise EqfError(f"{key} is given twice")
            seen.add(key)
            if key == "questname":
                quest.name = self.take("string")
            elif key == "version":
                major, minor = self.take("number"), 0
                if self.is_sym("."):
                    self.at += 1
                    minor = self.take("number")
                quest.version = (major, minor)
            elif key in ("hidden", "hidden_end", "disabled"):
                setattr(quest, key, True)
            else:
                raise EqfError(f"unknown main key {key}")
        if quest.hidden and quest.hidden_end:
            raise EqfError("hidden and hidden_end together")
        self.take("sym", "}")

    def state(self, name: str) -> State:
        state = State(name)
        self.take("sym", "{")
        while not self.is_sym("}"):
            if self.is_sym(";"):
                self.at += 1
                continue
            word = self.take("ident")
            if word == "desc":
                if state.desc is not None:
                    raise EqfError(f"state {name}: desc is given twice")
                state.desc = self.take("string")
            elif word == "action":
                state.entries.append(("action", self.expr()))
            elif word in ("rule", "goal", "if", "elseif", "elif"):
                state.entries.append(("elseif" if word == "elif" else word, self.expr(), self.expr()))
            elif word == "else":
                state.entries.append(("else", self.expr()))
            else:
                raise EqfError(f"state {name}: unknown word {word!r}")
        self.take("sym", "}")
        return state


def parse(text: str) -> Quest:
    return _Parser(text).parse()
