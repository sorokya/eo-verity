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
        "ban_hdid_not_carried"};
    static const std::set<std::string> warnings = {
        "over_slot_limit", "name_too_long_for_client", "home_unknown",
        "item_unknown",    "password_reset_required",  "part_too_large_to_send"};
    static const std::set<std::string> infos = {"ban_expired_skipped", "quest_approximate", "defaulted",
                                                "vendor_id_assigned"};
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
        return "ok";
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
        o << "] }";
        first = false;
    }
    o << (first ? "],\n" : "\n  ],\n");
    o << "  \"summary\": { \"error\": " << countOf(Severity::Error) << ", \"loss\": " << countOf(Severity::Loss)
      << ", \"warning\": " << countOf(Severity::Warning) << ", \"info\": " << countOf(Severity::Info) << " },\n";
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
        o << (mode == "import" ? "wrote   " : "would write");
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
    if (!targetBackup.empty()) {
        o << "backup   " << targetBackup << "\n";
    }
    if (!note.empty()) {
        o << note << "\n";
    }
    o << "exit " << exitCode << "\n";
    return o.str();
}

} // namespace verity::import
