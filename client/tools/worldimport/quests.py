"""EOSERV, etheos and REOSERV quests (.eqf) as the original's quests/NNNNN.txt (EOSERV_IMPORT.md 6; step W3).

Two engines, side by side ([E] = EOSERV's src/quest.cpp, eoplus/context.cpp, handlers/Quest.cpp; [code] = the
original's Questengine.cpp and Packets.cpp Player_EvaluateQuestRules / Player_ApplyQuestActions):

  start      both: talking to a quest NPC (type 15) starts the quest whose id is the NPC's vendor (behaviour) id. EOSERV
             enters `begin` and runs its actions; the original creates the quest at its first state and runs none of
             them, only serving its dialog. So a translated quest's first state is `begin`, and begin may hold only
             dialog (or what only shows: ShowHint, PlaySound, Quake, which are left out and reported).
  a state    both: entering it starts its counters over and runs its actions in order, then checks its rules. EOSERV's
             rule runs any action; the original's rule can only `goto` a state. So `rule C goto X` stays, `End()`,
             `Reset()` and `ResetDaily()` as a rule's action go through a state of their own that does just that, and
             an action `SetState("x")` (`goto x`) becomes the state's only rule, `Always() goto x` (EOSERV never checks
             the state's own rules once it has moved on).
  end, done  EOSERV's `End()` moves to state `end` (kept in the history), `Reset()` and `ResetDaily()` to `done`
             (hidden, and restarted at begin by the quest NPC); the original's End() and Reset() / ResetDaily() end the
             quest the same ways. A source state named end or done runs its actions, then ends the quest.
  counters   the original keeps 5 a quest, one per rule by its place among the state's rules: a KilledNpcs or GotItems
             rule past the 5th never counts there (or writes past them), so such a quest is not translated.
  text       the original's tokenizer splits on spaces, commas, ; and brackets outside quotes, ends every line at CR LF,
             reads a quoted string to the next " and takes ")" as the end of an action's arguments. The written file
             is read back with that tokenizer (read_original) and must give exactly the quest meant.

What cannot be expressed is left out, reported as quest_not_carried with the reason, and the source file is copied to
quests-source/: `if`/`elseif`/`else`, cross-quest actions, stat, class, race, spell and roll words, KilledPlayers (which
the original counts on every event), quest 0 (which EOSERV starts at login), a quest no quest NPC starts, and a quest
EOSERV itself refuses to load.
"""

from dataclasses import dataclass, field

from . import eqf

INT_MAX = 2 ** 31 - 1
MAX_QUEST = 64000  # the original loads quests 1 to maxquests, at most 64,000 [code: Questengine.cpp LoadQuests]
DEFAULT_MAX_QUESTS = 250  # server.ini maxquests [code: Settings.cpp]
NO_WARP_MAPS = (80, 81)  # the original's warp ignores these [code: Packets.cpp Player_Warp]
COUNTER_SLOTS = 5  # [code: Playerquest.h QUEST_COUNTER_SLOTS]
ARG_SLOTS = 4  # [code: Queststate.h QUEST_ACTION_ARGS]

# The original's words, in the order it registers them [code: Questengine.cpp:17-55].
ACTIONS = ("AddNpcText", "AddNpcInput", "AddNpcChat", "SetMap", "GiveItem", "RemoveItem", "End", "Reset", "SetClass",
           "PlayMusic", "PlaySound", "ShowHint", "GiveExp", "RemoveExp", "GiveKarma", "RemoveKarma", "Quake",
           "EffectOnPlayer", "EffectOnCoord", "ResetDaily")
RULES = ("TalkedToNpc", "InputNpc", "GotItems", "LostItems", "Die", "Disconnect", "TimeElapsed", "KilledNpcs",
         "KilledPlayers", "EnterCoord", "EnterMap", "LeaveMap", "Always", "DoneDaily")
TEXT_ARG = {"AddNpcText": 1, "AddNpcInput": 2, "AddNpcChat": 1, "ShowHint": 0}  # the one text argument of each

# EOSERV's own check of a quest at load ([E] quest.cpp validate_state): name -> (fewest, most) arguments. A quest
# that fails it does not load in EOSERV.
EOSERV_ACTIONS = {
    "setstate": (1, 1), "reset": (0, 0), "resetdaily": (0, 0), "end": (0, 0), "startquest": (1, 2),
    "resetquest": (1, 1), "setqueststate": (2, 2), "addnpctext": (2, 2), "addnpcinput": (3, 3),
    "addnpcchat": (2, 2), "showhint": (1, 1), "quake": (0, 1), "quakeworld": (0, 1), "setmap": (3, 3),
    "setcoord": (3, 3), "playsound": (1, 1), "giveexp": (1, 1), "giveitem": (1, 2), "removeitem": (1, 2),
    "setclass": (1, 1), "setrace": (1, 1), "removekarma": (1, 1), "givekarma": (1, 1), "settitle": (1, 1),
    "setfiance": (1, 1), "setpartner": (1, 1), "sethome": (1, 1), "setstat": (2, 2), "givestat": (2, 2),
    "removestat": (2, 2), "roll": (1, 1),
}
EOSERV_RULES = {
    "inputnpc": (1, 1), "talkedtonpc": (1, 1), "always": (0, 0), "donedaily": (1, 1), "entermap": (1, 1),
    "entercoord": (3, 3), "leavemap": (1, 1), "leavecoord": (3, 3), "killednpcs": (1, 2), "killedplayers": (1, 1),
    "gotitems": (1, 2), "lostitems": (1, 2), "useditem": (1, 2), "isgender": (1, 1), "isclass": (1, 1),
    "israce": (1, 1), "iswearing": (1, 1), "gotspell": (1, 2), "lostspell": (1, 1), "usedspell": (1, 2),
    "citizenof": (1, 1), "rolled": (1, 2), "statis": (2, 2), "statnot": (2, 2), "statgreater": (2, 2),
    "statless": (2, 2), "statbetween": (3, 3), "statrpn": (1, 1),
}
REOSERV_RULES = {"equippeditem", "unequippeditem"}  # REOSERV's own additions ([R] the eoplus crate's users)

# source action -> (the original's action, its arguments with the source's defaults for the ones left out)
SIMPLE_ACTIONS = {
    "addnpctext": ("AddNpcText", (None, None)), "addnpcinput": ("AddNpcInput", (None, None, None)),
    "showhint": ("ShowHint", (None,)), "playsound": ("PlaySound", (None,)), "giveexp": ("GiveExp", (None,)),
    "givekarma": ("GiveKarma", (None,)), "removekarma": ("RemoveKarma", (None,)), "setclass": ("SetClass", (None,)),
    "setmap": ("SetMap", (None, None, None)), "setcoord": ("SetMap", (None, None, None)),
    "giveitem": ("GiveItem", (None, 1)), "removeitem": ("RemoveItem", (None, 1)), "quake": ("Quake", (5,)),
}
SIMPLE_RULES = {
    "talkedtonpc": ("TalkedToNpc", (None,)), "inputnpc": ("InputNpc", (None,)), "always": ("Always", ()),
    "donedaily": ("DoneDaily", (None,)), "entermap": ("EnterMap", (None,)), "entercoord": ("EnterCoord", (None,) * 3),
    "leavemap": ("LeaveMap", (None,)), "gotitems": ("GotItems", (None, 1)), "lostitems": ("LostItems", (None, 1)),
    "killednpcs": ("KilledNpcs", (None, 1)),
}
FINISHERS = ("end", "reset", "resetdaily")
DIALOG = {"addnpctext", "addnpcinput"}
SHOWN_ONLY = {"showhint", "playsound", "quake"}  # begin's actions that only show something to the player
# Rules the original checks on any event; in begin EOSERV checks them as the quest starts, the original at the
# player's next event.
ANY_EVENT = {"Always", "GotItems", "LostItems", "EnterMap", "EnterCoord", "LeaveMap", "DoneDaily"}
COUNTING = {"GotItems", "KilledNpcs"}
NO_COUNTERPART = {
    "startquest": "a cross-quest action", "resetquest": "a cross-quest action", "setqueststate": "a cross-quest action",
    "quakeworld": "a quake on every map", "setrace": "a race change", "settitle": "a title change",
    "setfiance": "a fiance change", "setpartner": "a partner change", "sethome": "a home change",
    "setstat": "a stat change", "givestat": "a stat change", "removestat": "a stat change", "roll": "a random roll",
    "leavecoord": "a leave-tile rule", "useditem": "an item-use rule", "usedspell": "a spell-use rule",
    "gotspell": "a spell rule", "lostspell": "a spell rule", "isgender": "a gender rule", "isclass": "a class rule",
    "israce": "a race rule", "iswearing": "an equipment rule", "citizenof": "a home rule", "rolled": "a random roll",
    "statis": "a stat rule", "statnot": "a stat rule", "statgreater": "a stat rule", "statless": "a stat rule",
    "statbetween": "a stat rule", "statrpn": "a stat rule", "equippeditem": "an equipment rule",
    "unequippeditem": "an equipment rule",
    "killedplayers": "KilledPlayers, which the original counts on every event, not on player kills",
}
RESERVED_NAMES = {"questname", "version", "state"}  # tokens the original's parser takes as keywords anywhere
HEADER = "translated by verity-worldtool import"  # the first line of every quest the import writes


def is_translated(data: bytes) -> bool:
    """A quest file the import wrote (verify checks those; the base's own quests are the operator's)."""
    return HEADER.encode() in data.split(b"\n", 1)[0]


WORDS = {name.lower(): name for name in (
    "SetState", "Reset", "ResetDaily", "End", "StartQuest", "ResetQuest", "SetQuestState", "AddNpcText", "AddNpcInput",
    "AddNpcChat", "ShowHint", "Quake", "QuakeWorld", "SetMap", "SetCoord", "PlaySound", "GiveExp", "GiveItem",
    "RemoveItem", "SetClass", "SetRace", "RemoveKarma", "GiveKarma", "SetTitle", "SetFiance", "SetPartner", "SetHome",
    "SetStat", "GiveStat", "RemoveStat", "Roll", "InputNpc", "TalkedToNpc", "Always", "DoneDaily", "EnterMap",
    "EnterCoord", "LeaveMap", "LeaveCoord", "KilledNpcs", "KilledPlayers", "GotItems", "LostItems", "UsedItem",
    "IsGender", "IsClass", "IsRace", "IsWearing", "GotSpell", "LostSpell", "UsedSpell", "CitizenOf", "Rolled",
    "StatIs", "StatNot", "StatGreater", "StatLess", "StatBetween", "StatRpn", "EquippedItem", "UnequippedItem")}


def word(name: str) -> str:
    """A source function's name as quest files write it (the parser keeps it lower case)."""
    return WORDS.get(name, name)


class NotTranslated(Exception):
    """The reason a quest cannot be expressed in the original's engine."""


# -- the original's reader --------------------------------------------------------------------------------------

class OriginalError(Exception):
    """The original's loader fails on the file: the quest does not load."""


@dataclass
class OriginalState:
    name: str
    desc: str = ""
    actions: list = field(default_factory=list)  # [name, [4 strings]]
    rules: list = field(default_factory=list)  # [name, [4 strings], goto name]


@dataclass
class OriginalQuest:
    name: str = None
    version: int = None
    states: list = field(default_factory=list)


def original_tokens(text: str) -> list:
    """The tokens of a quest file as Questengine.cpp LoadQuest cuts them: at a space, tab, comma, ; or line end
    (which also drops the character before the \\n, the \\r of CR LF), with ( ) { } on their own, "a text" as one
    token (none when empty) and // to the end of the line skipped."""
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


def _parse_int(token: str) -> int:
    """ParseInt: 0 unless every character is a digit; StrToInt throws past INT_MAX, and the quest fails to load."""
    if not token.isascii() or not token.isdigit():
        return 0
    value = int(token)
    if value > INT_MAX:
        raise OriginalError(f"the number {token} is too large: the original's loader stops, and the quest does not "
                            "load")
    return value


def read_original(text: str) -> OriginalQuest:
    """A quest file as the original's ParseToken builds it [code: Questengine.cpp:270-460]."""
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
                if st["in_action_args"]:
                    data = current["action"][1]
                    if "" in data:
                        data[data.index("")] = token
                        _parse_int(token)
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
                if st["in_rule_args"]:
                    data = current["rule"][1]
                    if "" in data:
                        data[data.index("")] = token
                        _parse_int(token)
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


def original_problems(data: bytes) -> list:
    """What would go wrong with a quest file in the original: a line that ends without CR (its last character is
    lost), a number too large (the quest does not load), no state, a goto to no state."""
    problems = []
    if any(b == 10 and (i == 0 or data[i - 1] != 13) for i, b in enumerate(data)):
        problems.append("a line ends without a carriage return: the original drops the character before the line end")
    try:
        quest = read_original(data.decode("latin-1"))
    except OriginalError as error:
        return problems + [str(error)]
    if not quest.states:
        problems.append("no state: the quest does nothing")
    names = {s.name for s in quest.states}
    for state in quest.states:
        for rule in state.rules:
            if rule[2] not in names:
                problems.append(f"state {state.name}: {rule[0]} goes to {rule[2] or 'no state'!r}, which is not a "
                                "state of the quest")
    return problems


# -- the translation ---------------------------------------------------------------------------------------------

@dataclass
class Translated:
    """One source quest's result. cls is exact, approximate or untranslatable."""
    cls: str
    reason: str = ""
    differences: list = field(default_factory=list)
    text: bytes = b""
    version: int = 0
    states: dict = field(default_factory=dict)  # state name -> index
    counters: dict = field(default_factory=dict)  # state name -> counter slot of its one KilledNpcs rule
    source_states: list = field(default_factory=list)  # the source's state names, lower case, in its file's order


@dataclass
class _State:
    name: str
    desc: str = ""
    actions: list = field(default_factory=list)  # (name, [args])
    rules: list = field(default_factory=list)  # (name, [args], goto)


class _Translation:
    def __init__(self, quest: eqf.Quest, quest_id: int, source: str, quest_vendors: set, map_count: int):
        self.quest = quest
        self.quest_id = quest_id
        self.source = source  # eoserv, etheos or reoserv
        self.quest_vendors = quest_vendors
        self.map_count = map_count
        self.notes = []
        self.names = {}  # source state name -> written name
        self.extra = []  # states of the translation's own (end, done ...)
        self.uses_daily = False

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    # -- names and values --

    def server(self) -> str:
        return {"eoserv": "EOSERV", "etheos": "etheos", "reoserv": "REOSERV"}[self.source]

    def state_name(self, name: str) -> str:
        if name not in self.names:
            new = name
            if new in RESERVED_NAMES:
                new = self.free_name(name + "_state")
                self.note(f"state {name} is written as {new}: the original's reader takes {name!r} as a keyword")
            self.names[name] = new
        return self.names[name]

    def free_name(self, wanted: str) -> str:
        taken = set(self.names.values()) | {s.name for s in self.quest.states} | {s.name for s in self.extra}
        name, n = wanted, 2
        while name in taken:
            name, n = f"{wanted}{n}", n + 1
        return name

    def number(self, value, what: str) -> int:
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isascii() and value.isdigit():
            return min(int(value), INT_MAX)
        raise NotTranslated(f"{what}: the text {value!r} where a number goes")

    def text(self, value, what: str, in_args: bool = True) -> str:
        """A text as the original's reader keeps it whole: a " (which would end it) becomes ', a CR a space, and a
        text the reader would take as something else gets a trailing space."""
        if isinstance(value, bool):
            value = "true" if value else "false"
        value = str(value)
        if '"' in value:
            value = value.replace('"', "'")
            self.note(f"{what}: a double quote becomes ' (the original's texts cannot hold one)")
        if "\r" in value or "\n" in value:
            value = value.replace("\r", " ").replace("\n", " ")
            self.note(f"{what}: a carriage return becomes a space")
        if in_args and (value == ")" or (value.isascii() and value.isdigit() and int(value) > INT_MAX)):
            value += " "
            self.note(f"{what}: {value.strip()!r} gets a trailing space, or the original's reader would take it as "
                      "the end of the arguments or a number too large")
        return value

    def args(self, call: eqf.Call, name: str, defaults: tuple, where: str) -> list:
        if len(call.args) > len(defaults):
            raise NotTranslated(f"{where}: {word(call.name)} with {len(call.args)} arguments")
        out = []
        text_at = TEXT_ARG.get(name)
        for i, default in enumerate(defaults):
            if i < len(call.args):
                value = call.args[i]
            elif default is not None:
                value = default
            else:
                raise NotTranslated(f"{where}: {word(call.name)} needs {sum(d is None for d in defaults)} argument(s)")
            out.append(self.text(value, f"{where}: {word(call.name)}") if i == text_at else
                       self.number(value, f"{where}: {word(call.name)}"))
        return out

    # -- checks --

    def check_loads(self) -> None:
        """EOSERV's own load check (validate_state): a quest that fails it never ran there."""
        if self.source == "reoserv":
            return
        known = {**EOSERV_ACTIONS}
        for state in self.quest.states:
            for entry in state.entries:
                calls = [("action", entry[1])] if entry[0] in ("action", "else") else \
                    [("rule", entry[1]), ("action", entry[2])]
                for kind, call in calls:
                    table = known if kind == "action" else EOSERV_RULES
                    if call.name not in table:
                        raise NotTranslated(f"state {state.name}: {self.server()} does not know the {kind} "
                                            f"{word(call.name)}, and does not load the quest either")
                    low, high = table[call.name]
                    if not low <= len(call.args) <= high:
                        raise NotTranslated(f"state {state.name}: {word(call.name)} with {len(call.args)} argument(s); "
                                            f"{self.server()} does not load the quest either")
                    if call.name == "setstate" and not self.quest.state(str(call.args[0]).lower()):
                        raise NotTranslated(f"state {state.name}: goto {call.args[0]}, which is not a state; "
                                            f"{self.server()} does not load the quest either")

    def check_function(self, call: eqf.Call, where: str, kind: str) -> None:
        if call.name in NO_COUNTERPART:
            raise NotTranslated(f"{where}: {word(call.name)} ({NO_COUNTERPART[call.name]}) has no counterpart in the "
                                "original")
        table = SIMPLE_ACTIONS if kind == "action" else SIMPLE_RULES
        if call.name not in table and not (kind == "action" and call.name in ("setstate", "addnpcchat") + FINISHERS):
            raise NotTranslated(f"{where}: the original has no {kind} {word(call.name)}")

    # -- building --

    def translate(self) -> Translated:
        q = self.quest
        if q.disabled:
            raise NotTranslated(f"disabled in the source ({self.server()} never runs it)")
        if self.quest_id == 0:
            raise NotTranslated(f"quest 0, which {self.server()} starts by itself at login; the original starts a "
                                "quest only from its quest NPC")
        if self.quest_id > MAX_QUEST:
            raise NotTranslated(f"quest {self.quest_id}: the original loads quests 1 to {MAX_QUEST}")
        if self.quest_id not in self.quest_vendors:
            raise NotTranslated(f"no quest NPC (ENF type 15) has vendor id {self.quest_id}, so nothing starts it")
        if not q.state("begin"):
            raise NotTranslated(f"no begin state: {self.server()} starts a quest at begin")
        self.check_loads()
        for state in q.states:
            for entry in state.entries:
                if entry[0] in ("if", "elseif", "else"):
                    raise NotTranslated(f"state {state.name}: `{entry[0]}` (a branch); the original's states have "
                                        "no branches")
        self.uses_daily = any(call.name in ("donedaily", "resetdaily") for s in q.states for e in s.entries
                              for call in e[1:])
        for name in ("end", "done"):
            state = q.state(name)
            if state and any(e[0] != "action" for e in state.entries):
                raise NotTranslated(f"state {name} has rules, which {self.server()} keeps checking after the quest "
                                    f"has {'ended' if name == 'end' else 'been reset'}; the original's ended quest "
                                    "has no state")
        if q.hidden:
            self.note(f"hidden: {self.server()} keeps it out of the quest list; the original lists every quest")
        if q.hidden_end:
            self.note(f"hidden_end: {self.server()} drops it from the list once ended; the original keeps it in the "
                      "history")
        for state in q.states:
            self.state_name(state.name)
        order = [q.state("begin")] + [s for s in q.states if s.name != "begin"]
        built = [self.build_state(state, i == 0) for i, state in enumerate(order)]
        built += self.extra
        for state in built:
            for i, (name, _, _) in enumerate(state.rules):
                if name in COUNTING and i >= COUNTER_SLOTS:
                    raise NotTranslated(f"state {state.name}: {name} is rule {i + 1}; the original keeps counters "
                                        f"for the first {COUNTER_SLOTS} rules only")
        version = 0
        if q.version:  # the major version as it is, and EOSERV's own number for a major.minor one
            major, minor = q.version
            version = min(major if not minor else (major << 16) | minor, INT_MAX)
        text = self.render(built, version)
        self.read_back(text, built, version)
        counters = {}
        for state in built:
            kills = [i for i, rule in enumerate(state.rules) if rule[0] == "KilledNpcs"]
            if len(kills) == 1:
                counters[state.name] = kills[0]
        states = {s.name: i for i, s in enumerate(built)}
        # The database import looks a character's progress up by the source's state names (EOSERV keeps the name,
        # REOSERV its index in source_states): a state written under another name (a keyword of the original's) is
        # found by its source name as well. No written name is a source name, so none is taken twice.
        for source, written in self.names.items():
            if source != written:
                states[source] = states[written]
                if written in counters:
                    counters[source] = counters[written]
        return Translated("approximate" if self.notes else "exact", differences=list(self.notes),
                          text=text.encode("latin-1"), version=version, states=states, counters=counters,
                          source_states=[s.name for s in q.states])

    def finisher_state(self, finisher: str) -> str:
        """The state a rule moves to for End(), Reset() or ResetDaily(): the source's end or done when it has one
        (its actions, then the end), else one of the translation's own that only ends the quest."""
        q = self.quest
        if finisher == "end" and q.state("end"):
            return self.state_name("end")
        if finisher == "reset" and q.state("done") and self.uses_daily:
            return self.state_name("done")
        if finisher == "resetdaily" and q.state("done"):
            return self.extra_state("done_daily", self.done_actions() + [("ResetDaily", [])])
        ending = {"end": "End", "reset": "Reset", "resetdaily": "ResetDaily"}[finisher]
        return self.extra_state({"end": "end", "reset": "done", "resetdaily": "done_daily"}[finisher], [(ending, [])])

    def extra_state(self, wanted: str, actions: list) -> str:
        for state in self.extra:
            if state.actions == actions:
                return state.name
        state = _State(self.free_name(wanted), actions=actions)
        self.extra.append(state)
        return state.name

    def done_actions(self) -> list:
        done = self.quest.state("done")
        out = []
        for entry in done.entries:
            call = entry[1]
            if call.name in FINISHERS or call.name == "setstate":
                raise NotTranslated("state done moves on by itself; the original's ended quest has no state")
            action = self.action(call, "state done")
            if action:
                out.append(action)
        return out

    def action(self, call: eqf.Call, where: str):
        self.check_function(call, where, "action")
        if call.name == "addnpcchat":
            self.note(f"{where}: AddNpcChat is left out ({self.server()} does nothing with it; the original would "
                      "have the NPC say it)")
            return None
        name, defaults = SIMPLE_ACTIONS[call.name]
        args = self.args(call, name, defaults, where)
        if name == "SetMap":
            if args[0] < 1 or args[0] > self.map_count or args[0] in NO_WARP_MAPS:
                why = "the original ignores a warp there" if args[0] in NO_WARP_MAPS else \
                    "a map the world does not have, where the original's warp fails"
                raise NotTranslated(f"{where}: SetMap to map {args[0]}, {why}")
        if name == "Quake":
            args[0] = max(1, min(8, args[0]))  # EOSERV keeps the strength within 1 and 8
        return name, args

    def build_state(self, source: eqf.State, first: bool) -> _State:
        name = self.state_name(source.name)
        where = f"state {source.name}"
        state = _State(name, desc=self.desc(source.desc, where))
        move = None  # (kind, target): the action that leaves the state
        moved_past = []
        for entry in (e for e in source.entries if e[0] == "action"):
            call = entry[1]
            self.check_function(call, where, "action")
            if first and call.name not in DIALOG and call.name != "addnpcchat":
                if call.name in SHOWN_ONLY:
                    self.note(f"{where}: {word(call.name)} is left out: {self.server()} runs begin's actions as the "
                              "quest starts, the original none of its first state's")
                    continue
                raise NotTranslated(f"begin runs {word(call.name)}: {self.server()} runs begin's actions as the "
                                    "quest starts, the original none of its first state's (only its dialog)")
            if call.name == "setstate" or call.name in FINISHERS:
                if move:
                    raise NotTranslated(f"{where}: two actions that leave the state ({word(move[0])} and "
                                        f"{word(call.name)})")
                move = self.leave(call, where)
                continue
            action = self.action(call, where)
            if action:
                if move:
                    moved_past.append(call.name)
                state.actions.append(action)
        if moved_past:
            self.note(f"{where}: {', '.join(word(m) for m in moved_past)} after {word(move[0])} run before the "
                      f"state is left ({self.server()} runs them after)")
        if source.name in ("end", "done") and not move:
            state.actions.append(("End" if source.name == "end" else "Reset", []))
            return state
        if move:
            kind, target = move
            if kind == "setstate":
                target_name = self.state_name(target)
                self.note(f"{where}: goto {target} as an action becomes the rule Always() goto {target_name}")
                state.rules = [("Always", [], target_name)]
                return state
            if kind == "end" and not self.quest.state("end") or kind == "reset" and not (
                    self.quest.state("done") and self.uses_daily) or kind == "resetdaily" and not self.quest.state(
                    "done"):
                state.actions.append(({"end": "End", "reset": "Reset", "resetdaily": "ResetDaily"}[kind], []))
                return state
            target_name = self.finisher_state(kind)
            self.note(f"{where}: {word(kind)}() as an action becomes the rule Always() goto {target_name}")
            state.rules = [("Always", [], target_name)]
            return state
        for entry in (e for e in source.entries if e[0] in ("rule", "goal")):
            cond, act = entry[1], entry[2]
            self.check_function(cond, where, "rule")
            rule, defaults = SIMPLE_RULES[cond.name]
            args = self.args(cond, rule, defaults, where)
            if act.name == "setstate" or act.name in FINISHERS:
                kind, target = self.leave(act, where)
                target = self.state_name(target) if kind == "setstate" else self.finisher_state(kind)
            else:
                raise NotTranslated(f"{where}: the rule {word(cond.name)} runs {word(act.name)}; the original's "
                                    "rules only go to a state")
            if first and rule in ANY_EVENT:
                self.note(f"{where}: {rule} is checked as {self.server()} starts the quest; the original checks it "
                          "at the player's next event")
            if rule == "LeaveMap":
                self.note(f"{where}: LeaveMap({args[0]}) holds in {self.server()} whenever the player is off that "
                          "map; in the original once the player leaves it")
            state.rules.append((rule, args, target))
            if rule == "Always":
                break  # the rules after it are never reached in either engine
        return state

    def leave(self, call: eqf.Call, where: str) -> tuple:
        """(kind, target) for an action that leaves the state: setstate and the state, or a finisher. A goto end or
        done the quest does not define ends it as End() or Reset() would (EOSERV's SetState, eoplus/context.cpp)."""
        if call.name != "setstate":
            return call.name, None
        if not call.args:
            raise NotTranslated(f"{where}: SetState with no state")
        target = str(call.args[0]).lower()
        if self.quest.state(target):
            return "setstate", target
        if target in ("end", "done"):
            return ("end" if target == "end" else "reset"), None
        raise NotTranslated(f"{where}: goto {target}, which is not a state of the quest")

    def desc(self, value, where: str) -> str:
        if value is None or value == "":
            return ""
        value = self.text(value, f"{where}: desc", in_args=False)
        if value.lower() == "desc":
            value += " "
            self.note(f"{where}: the desc {value.strip()!r} gets a trailing space, or the original's reader takes it "
                      "as the word desc")
        return value

    def render(self, states: list, version: int) -> str:
        name = self.text(self.quest.name, "questname", in_args=False)
        if name.lower() in RESERVED_NAMES or name in ("{", "}"):
            name += " "
            self.note(f"questname {name.strip()!r} gets a trailing space, or the original's reader takes it as a "
                      "keyword")
        if name == "":
            name = " "
        lines = [f"// Quest {self.quest_id} from {self.server()}, {HEADER}", "",
                 "Main", "{", f'\tquestname\t"{name}"', f"\tversion\t\t{version}", "}"]
        for state in states:
            lines += ["", f"state {state.name}", "{"]
            if state.desc:
                lines.append(f'\tdesc\t\t"{state.desc}"')
            for action, args in state.actions:
                lines.append(f"\taction\t\t{action}({self.arg_text(action, args)});")
            for rule, args, target in state.rules:
                lines.append(f"\trule\t\t{rule}({self.arg_text(rule, args)}) goto {target}")
            lines.append("}")
        return "\r\n".join(lines) + "\r\n"

    @staticmethod
    def arg_text(name: str, args: list) -> str:
        return ", ".join(f'"{a}"' if i == TEXT_ARG.get(name) else str(a) for i, a in enumerate(args))

    def read_back(self, text: str, states: list, version: int) -> None:
        """The written file, read as the original reads it, must be the quest meant: else it is not translated (the
        tool never writes a quest the original would read differently)."""
        try:
            back = read_original(text)
        except OriginalError as error:
            raise NotTranslated(f"the translation does not load in the original: {error}")
        want = []
        for state in states:
            want.append((state.name, state.desc,
                         [(a, [str(x) for x in args] + [""] * (ARG_SLOTS - len(args))) for a, args in state.actions],
                         [(r, [str(x) for x in args] + [""] * (ARG_SLOTS - len(args)), g)
                          for r, args, g in state.rules]))
        got = [(s.name, s.desc, [(a, list(d)) for a, d in s.actions], [(r, list(d), g) for r, d, g in s.rules])
               for s in back.states]
        if got != want or back.version != version or back.name is None:
            raise NotTranslated("the translation does not read back as the quest meant in the original's reader")


def translate(text: str, quest_id: int, source: str, quest_vendors: set, map_count: int) -> Translated:
    """A source quest's text (one character a byte, as the original's file will hold it) as the original's."""
    try:
        quest = eqf.parse(text)
    except eqf.EqfError as error:
        return Translated("untranslatable", reason=f"does not parse ({error}); the source server does not load it "
                                                   "either")
    try:
        return _Translation(quest, quest_id, source, quest_vendors, map_count).translate()
    except NotTranslated as why:
        return Translated("untranslatable", reason=str(why))
