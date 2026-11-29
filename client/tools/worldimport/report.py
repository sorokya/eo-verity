"""The import report (EOSERV_IMPORT.md 8.5) and the exit codes (8.6), as verity-worldtool writes them.

The envelope is the database import's (docs/server/import-report.schema.json, lane A's), with `counts` per file kind
and `quests` per class. The issue codes are the design's (8.5 and 13); this module refuses any other, so a new one
goes through the design first. The report never holds a password, a hash, a salt or an e-mail address.
"""

import json
import os

EXIT_OK = 0
EXIT_RUNTIME = 1
EXIT_ARGUMENTS = 2
EXIT_LOSS = 3
EXIT_TARGET = 4
EXIT_SOURCE = 5

SEVERITY = {}
for _code in ("schema_unknown", "duplicate_name", "source_unreadable"):
    SEVERITY[_code] = "error"
for _code in ("blob_overflow", "text_truncated", "text_unmappable", "field_dropped", "level_clamped", "guild_missing",
              "quest_progress_dropped", "quest_counter_reset", "drop_odds_changed", "inn_index_conflict",
              "value_clamped", "quest_not_carried", "arenas_not_carried", "formulas_not_carried",
              "race_spawns_not_carried", "level_tiers_not_carried", "ban_timed_not_carried",
              "speech_frequency_not_carried", "config_not_carried", "table_not_carried", "character_orphaned",
              "ban_hdid_not_carried", "source_missing"):
    SEVERITY[_code] = "loss"
for _code in ("over_slot_limit", "name_too_long_for_client", "home_unknown", "item_unknown", "password_reset_required",
              "part_too_large_to_send"):
    SEVERITY[_code] = "warning"
for _code in ("ban_expired_skipped", "quest_approximate", "defaulted", "vendor_id_assigned", "drop_odds_kept"):
    SEVERITY[_code] = "info"

ORDER = ("error", "loss", "warning", "info")


class Report:
    def __init__(self, tool: str, version: str, mode: str):
        self.tool = tool
        self.version = version
        self.mode = mode
        self.source = {}
        self.target = {}
        self.counts = {}
        self.quests = {"exact": 0, "approximate": 0, "untranslatable": 0, "skipped": 0}
        self.issues = []
        self.notes = []  # extra lines for the human summary (paths written, the proposed server.ini)

    def add(self, code: str, detail: str, **fields) -> None:
        if code not in SEVERITY:
            raise KeyError(f"issue code {code} is not in the design (EOSERV_IMPORT.md 8.5, 13)")
        issue = {"code": code, "severity": SEVERITY[code]}
        issue.update({k: v for k, v in fields.items() if v is not None})
        issue["detail"] = detail
        self.issues.append(issue)

    def count(self, kind: str, read: int = 0, written: int = 0, skipped: int = 0) -> None:
        entry = self.counts.setdefault(kind, {"read": 0, "written": 0, "skipped": 0})
        entry["read"] += read
        entry["written"] += written
        entry["skipped"] += skipped

    def summary(self) -> dict:
        totals = {severity: 0 for severity in ORDER}
        for issue in self.issues:
            totals[issue["severity"]] += 1
        return totals

    def uncovered(self, accept) -> list:
        """The losses `accept` does not cover: True covers every loss (--accept-loss), False none, an Acceptance
        those its file lists."""
        found = [i for i in self.issues if i["severity"] == "loss"]
        if accept is True:
            return []
        if not accept:
            return found
        return [i for i in found if not accept.covers(i)]

    def exit_code(self, accept) -> int:
        totals = self.summary()
        if totals["error"]:
            return EXIT_SOURCE if any(i["code"] == "schema_unknown" for i in self.issues) else EXIT_RUNTIME
        if self.uncovered(accept):
            return EXIT_LOSS
        return EXIT_OK

    def result(self, accept) -> str:
        """ok: no loss; accepted: losses, every one accepted; loss: a loss not accepted; error."""
        totals = self.summary()
        if totals["error"]:
            return "error"
        if totals["loss"]:
            return "loss" if self.uncovered(accept) else "accepted"
        return "ok"

    def marked(self, accept) -> list:
        """The issues as the report shows them: each accepted loss carries "accepted": true, and with a file the
        index of the first entry of its accept list that covers it ("accepted_entry", from 0)."""
        out = []
        for issue in self.issues:
            issue = dict(issue)
            if issue["severity"] == "loss":
                if accept is True:
                    issue["accepted"] = True
                elif isinstance(accept, Acceptance):
                    entry = accept.entry(issue)
                    if entry is not None:
                        issue["accepted"] = True
                        issue["accepted_entry"] = entry
            out.append(issue)
        return out

    def envelope(self, accept, exit_code: int = None) -> dict:
        out = {
            "tool": self.tool,
            "version": self.version,
            "mode": self.mode,
            "source": self.source,
            "target": self.target,
            "counts": self.counts,
            "quests": self.quests,
            "issues": self.marked(accept),
            "summary": self.summary(),
            "result": self.result(accept),
            "exit_code": self.exit_code(accept) if exit_code is None else exit_code,
        }
        if isinstance(accept, Acceptance):
            out["accepted_by"] = accept.path  # each loss it covers is marked in issues
            left = self.uncovered(accept)
            if left:  # what the file leaves out, so a reader of the JSON sees what is still to accept
                out["uncovered"] = [{k: i[k] for k in ("code", "file", "table", "key", "field") if k in i}
                                    for i in left]
        return out

    def human(self, accept, exit_code: int) -> str:
        lines = [f"source   {self.source.get('kind', '?')} ({self.source.get('schema', '?')}) "
                 f"from {self.source.get('path', '?')}"]
        if self.target:
            lines.append(f"target   {self.target.get('path', '?')}")
        for kind, c in self.counts.items():
            lines.append(f"{kind:<8} read {c['read']}, written {c['written']}, skipped {c['skipped']}")
        for severity in ORDER:
            found = [i for i in self.issues if i["severity"] == severity]
            if not found:
                continue
            by_code = {}
            for issue in found:
                by_code[issue["code"]] = by_code.get(issue["code"], 0) + 1
            lines.append(f"{severity:<8} {len(found)}  " + ", ".join(f"{c} {n}" for c, n in by_code.items()))
        lines += self.notes
        if self.mode != "import":
            lines.append(f"nothing written ({self.mode})")
        if exit_code == EXIT_LOSS:
            if isinstance(accept, Acceptance):
                left = self.uncovered(accept)
                lines.append(f"not accepted: {len(left)} loss(es) {accept.path} does not list:")
                where = ("file", "table", "key", "field")
                lines += [f"  {i['code']}" + "".join(f" {k}={i[k]}" for k in where if k in i) + f": {i['detail']}"
                          for i in left]
            elif self.mode == "dry-run":
                lines.append("losses found: a real run needs --accept-loss, or an --accept-loss-file that lists "
                             "every one; read the report first")
            else:
                lines.append("losses found: read the report, then add --accept-loss to go ahead with them")
        lines.append(f"exit {exit_code}")
        return "\n".join(lines)


class AcceptanceError(Exception):
    pass


class Acceptance:
    """The operator's --accept-loss-file, the same for both tools (EOSERV_IMPORT.md 8.5, "Accepting losses"):

      {"format": 1, "tool": "verity-worldtool import", "accept": [{"code": "quest_not_carried"},
                                                                  {"code": "value_clamped", "key": "MaxShopBuy"}]}

    format is required and is 1; tool is optional, and when given must be the report's tool. Each entry names a loss
    code and may name the issue's file, table, key and field: it covers every loss whose fields equal all of its own.
    Any other member, at either level, is refused."""

    TOP = {"format", "tool", "accept"}
    FIELDS = {"code", "file", "table", "key", "field"}

    def __init__(self, path: str, tool: str):
        self.path = path
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as error:
            raise AcceptanceError(f"{path}: {error}")
        if not isinstance(data, dict) or data.get("format") != 1 or not isinstance(data.get("accept"), list):
            raise AcceptanceError(f'{path}: not an acceptance file ({{"format": 1, "accept": [...]}})')
        extra = sorted(set(data) - self.TOP)
        if extra:
            raise AcceptanceError(f"{path}: unknown member(s) {', '.join(extra)}")
        if "tool" in data and data["tool"] != tool:
            raise AcceptanceError(f"{path}: written for {data['tool']!r}, not {tool!r}")
        for entry in data["accept"]:
            if not isinstance(entry, dict) or SEVERITY.get(entry.get("code")) != "loss":
                raise AcceptanceError(f"{path}: {entry!r} does not name a loss code (EOSERV_IMPORT.md 8.5, 13)")
            extra = sorted(set(entry) - self.FIELDS)
            if extra:
                raise AcceptanceError(f"{path}: {entry!r}: unknown member(s) {', '.join(extra)}")
            if any(not isinstance(v, (str, int)) or isinstance(v, bool) for v in entry.values()):
                raise AcceptanceError(f"{path}: {entry!r}: a field's value must be text or a number")
        self.entries = data["accept"]

    def entry(self, issue: dict):
        """The index of the first entry that covers `issue`, or None."""
        for index, entry in enumerate(self.entries):
            if all(k in issue and str(issue[k]) == str(v) for k, v in entry.items()):
                return index
        return None

    def covers(self, issue: dict) -> bool:
        return self.entry(issue) is not None


def write_private(path: str, text: str) -> None:
    """Writes `text` readable by its owner only (the report names accounts and characters)."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def dumps(envelope: dict) -> str:
    return json.dumps(envelope, indent=2, ensure_ascii=False) + "\n"
