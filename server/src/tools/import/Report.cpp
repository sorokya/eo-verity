#include "tools/import/Report.h"

#include "tools/import/Json.h"

#include <set>
#include <sstream>
#include <stdexcept>

namespace verity::import {

Severity SeverityOf(const std::string& code)
{
    static const std::set<std::string> errors = {"schema_unknown", "duplicate_name", "source_unreadable"};
    static const std::set<std::string> losses = {
        "blob_overflow",           "text_truncated",        "text_unmappable",
        "field_dropped",           "level_clamped",         "guild_missing",
        "quest_progress_dropped",  "quest_counter_reset",   "drop_odds_changed",
        "inn_index_conflict",      "value_clamped",         "quest_not_carried",
        "arenas_not_carried",      "formulas_not_carried",  "race_spawns_not_carried",
        "level_tiers_not_carried", "ban_timed_not_carried", "speech_frequency_not_carried",
        "config_not_carried",      "table_not_carried",     "character_orphaned",
        "ban_hdid_not_carried",    "source_missing",        "board_post_dropped"};
    static const std::set<std::string> warnings = {
        "over_slot_limit", "name_too_long_for_client", "home_unknown",
        "item_unknown",    "password_reset_required",  "part_too_large_to_send"};
    static const std::set<std::string> infos = {"ban_expired_skipped", "quest_approximate",    "defaulted",
                                                "vendor_id_assigned",  "base_stats_estimated", "drop_odds_kept"};
    if (errors.count(code) != 0) {
        return Severity::Error;
    }
    if (losses.count(code) != 0) {
        return Severity::Loss;
    }
    if (warnings.count(code) != 0) {
        return Severity::Warning;
    }
    if (infos.count(code) != 0) {
        return Severity::Info;
    }
    throw std::logic_error("an issue code EOSERV_IMPORT.md does not list: " + code);
}

bool AcceptedLoss::covers(const Issue& issue) const
{
    // the import's issues name no file (the world tool's do): an entry naming one covers none of them
    return issue.code == code && (!file || file->empty()) && (!table || *table == issue.table) &&
           (!key || *key == issue.key) && (!field || *field == issue.field);
}

std::vector<AcceptedLoss> ReadAcceptedLosses(const std::string& text, const std::string& tool)
{
    JsonValue file;
    try {
        file = ParseJson(text);
    } catch (const JsonError& e) {
        throw std::invalid_argument(std::string("not JSON: ") + e.what());
    }
    if (file.kind != JsonValue::Kind::Object) {
        throw std::invalid_argument("not a JSON object");
    }
    for (const auto& [name, value] : file.members) {
        if (name != "format" && name != "tool" && name != "accept") {
            throw std::invalid_argument("unknown member \"" + name + "\"");
        }
    }
    const JsonValue* format = file.find("format");
    if (format == nullptr || format->kind != JsonValue::Kind::Number || format->number != 1) {
        throw std::invalid_argument("\"format\" must be 1");
    }
    if (const JsonValue* named = file.find("tool"); named != nullptr) {
        if (named->kind != JsonValue::Kind::String || named->text != tool) {
            throw std::invalid_argument("it is for another tool (\"tool\" is not \"" + tool + "\")");
        }
    }
    const JsonValue* accept = file.find("accept");
    if (accept == nullptr || accept->kind != JsonValue::Kind::Array) {
        throw std::invalid_argument("\"accept\" must be a list");
    }
    std::vector<AcceptedLoss> out;
    for (const JsonValue& entry : accept->items) {
        if (entry.kind != JsonValue::Kind::Object) {
            throw std::invalid_argument("each \"accept\" entry must be an object");
        }
        AcceptedLoss loss;
        for (const auto& [name, value] : entry.members) {
            if (value.kind != JsonValue::Kind::String && value.kind != JsonValue::Kind::Number) {
                throw std::invalid_argument("\"" + name + "\" must be text or a number");
            }
            const std::string given = value.kind == JsonValue::Kind::Number ? std::to_string(value.number) : value.text;
            if (name == "code") {
                loss.code = given;
            } else if (name == "file") {
                loss.file = given;
            } else if (name == "table") {
                loss.table = given;
            } else if (name == "key") {
                loss.key = given;
            } else if (name == "field") {
                loss.field = given;
            } else {
                throw std::invalid_argument("unknown member \"" + name + "\" in an \"accept\" entry");
            }
        }
        if (loss.code.empty()) {
            throw std::invalid_argument("an \"accept\" entry has no \"code\"");
        }
        bool isLoss = false;
        try {
            isLoss = SeverityOf(loss.code) == Severity::Loss;
        } catch (const std::logic_error&) {
            throw std::invalid_argument("\"" + loss.code + "\" is not an issue code");
        }
        if (!isLoss) {
            throw std::invalid_argument("\"" + loss.code + "\" is not a loss: only losses are accepted");
        }
        out.push_back(std::move(loss));
    }
    return out;
}

const char* SeverityName(Severity severity)
{
    switch (severity) {
    case Severity::Error:
        return "error";
    case Severity::Loss:
        return "loss";
    case Severity::Warning:
        return "warning";
    case Severity::Info:
        return "info";
    }
    return "info";
}

std::size_t Report::countOf(Severity severity) const
{
    std::size_t n = 0;
    for (const auto& issue : issues) {
        if (SeverityOf(issue.code) == severity) {
            ++n;
        }
    }
    return n;
}

std::string Report::result() const
{
    switch (exitCode) {
    case kExitDone:
        return countOf(Severity::Loss) > 0 ? "accepted" : "ok";
    case kExitLoss:
        return "loss";
    case kExitTargetNotReady:
        return "not-ready";
    case kExitSourceUnknown:
        return countOf(Severity::Error) > 0 ? "error" : "unknown-source";
    case kExitUsage:
        return "usage";
    case kExitResume:
        return "resume";
    default:
        return countOf(Severity::Error) > 0 ? "error" : "failed";
    }
}

std::string Report::json() const
{
    std::ostringstream o;
    o << "{\n";
    o << "  \"tool\": " << JsonString(tool) << ",\n";
    o << "  \"version\": " << JsonString(version) << ",\n";
    o << "  \"mode\": " << JsonString(mode) << ",\n";
    o << "  \"source\": { \"kind\": " << JsonString(sourceKind) << ", \"schema\": " << JsonString(sourceSchema)
      << ", \"engine\": " << JsonString(sourceEngine) << ", \"fingerprint\": " << JsonString(fingerprint) << " },\n";
    o << "  \"target\": { \"backend\": " << JsonString(targetBackend) << ", \"path\": " << JsonString(targetPath)
      << ", \"backup\": " << JsonString(targetBackup) << ", \"password_hash\": " << JsonString(targetPasswordHash)
      << " },\n";
    o << "  \"counts\": {";
    bool first = true;
    for (const auto& [table, c] : counts) {
        o << (first ? "\n" : ",\n") << "    " << JsonString(table) << ": { \"read\": " << c.read
          << ", \"written\": " << c.written << ", \"skipped\": " << c.skipped << " }";
        first = false;
    }
    o << (first ? "},\n" : "\n  },\n");
    o << "  \"passwords\": {";
    first = true;
    for (const auto& [scheme, n] : passwords) {
        o << (first ? " " : ", ") << JsonString(scheme) << ": " << n;
        first = false;
    }
    o << (first ? "},\n" : " },\n");
    o << "  \"issues\": [";
    first = true;
    for (const auto& issue : issues) {
        o << (first ? "\n" : ",\n") << "    { \"code\": " << JsonString(issue.code)
          << ", \"severity\": " << JsonString(SeverityName(SeverityOf(issue.code)))
          << ", \"table\": " << JsonString(issue.table) << ", \"key\": " << JsonString(issue.key)
          << ", \"field\": " << JsonString(issue.field) << ", \"detail\": " << JsonString(issue.detail)
          << ", \"lost\": [";
        for (std::size_t i = 0; i < issue.lost.size(); ++i) {
            o << (i > 0 ? ", " : "") << "[" << issue.lost[i].first << ", " << issue.lost[i].second << "]";
        }
        o << "]";
        if (issue.accepted) {
            o << ", \"accepted\": true";
        }
        if (issue.acceptedEntry) {
            o << ", \"accepted_entry\": " << *issue.acceptedEntry;
        }
        o << " }";
        first = false;
    }
    o << (first ? "],\n" : "\n  ],\n");
    o << "  \"summary\": { \"error\": " << countOf(Severity::Error) << ", \"loss\": " << countOf(Severity::Loss)
      << ", \"warning\": " << countOf(Severity::Warning) << ", \"info\": " << countOf(Severity::Info) << " },\n";
    if (!acceptedBy.empty()) {
        o << "  \"accepted_by\": " << JsonString(acceptedBy) << ",\n";
    }
    if (!uncovered.empty()) {
        o << "  \"uncovered\": [";
        for (std::size_t i = 0; i < uncovered.size(); ++i) {
            const Issue& u = uncovered[i];
            o << (i > 0 ? ",\n" : "\n") << "    { \"code\": " << JsonString(u.code)
              << ", \"table\": " << JsonString(u.table) << ", \"key\": " << JsonString(u.key)
              << ", \"field\": " << JsonString(u.field) << " }";
        }
        o << "\n  ],\n";
    }
    o << "  \"note\": " << JsonString(note) << ",\n";
    o << "  \"result\": " << JsonString(result()) << ",\n";
    o << "  \"exit_code\": " << exitCode << "\n";
    o << "}\n";
    return o.str();
}

std::string Report::summary() const
{
    std::ostringstream o;
    o << "source   " << sourceKind << (sourceSchema.empty() ? "" : " " + sourceSchema) << " (" << sourceEngine << ")";
    for (const char* table : {"accounts", "characters", "guilds", "bans"}) {
        const auto it = counts.find(table);
        if (it != counts.end()) {
            o << ", " << it->second.read << " " << table;
        }
    }
    o << "\n";
    if (!targetPath.empty()) {
        o << "target   " << targetPath << " (password_hash " << targetPasswordHash << ")\n";
    }
    if (mode != "check") {
        o << (mode == "import" ? "wrote   " : mode == "verify" ? "the import wrote" : "would write");
        for (const char* table : {"accounts", "characters", "guilds", "bans"}) {
            const auto it = counts.find(table);
            if (it != counts.end()) {
                o << " " << table << " " << it->second.written;
            }
        }
        o << "\n";
    }
    if (!passwords.empty()) {
        o << "passwords";
        for (const auto& [scheme, n] : passwords) {
            o << " " << scheme << " " << n;
        }
        o << "\n";
    }
    for (const Severity s : {Severity::Error, Severity::Loss, Severity::Warning, Severity::Info}) {
        std::map<std::string, std::size_t> byCode;
        for (const auto& issue : issues) {
            if (SeverityOf(issue.code) == s) {
                ++byCode[issue.code];
            }
        }
        if (byCode.empty()) {
            continue;
        }
        o << SeverityName(s);
        for (const auto& [code, n] : byCode) {
            o << " " << code << " " << n;
        }
        o << "\n";
    }
    for (const Issue& u : uncovered) {
        o << "not accepted " << u.code << " " << u.table << " " << u.key << (u.field.empty() ? "" : " " + u.field)
          << "\n";
    }
    if (!acceptedBy.empty()) {
        o << "accepted by " << acceptedBy << "\n";
    }
    if (!targetBackup.empty()) {
        o << "backup   " << targetBackup << "\n";
    }
    if (!note.empty()) {
        o << note << "\n";
    }
    // verity-dbtool's main ends the output with "exit N", as it does for every command
    return o.str();
}

} // namespace verity::import
