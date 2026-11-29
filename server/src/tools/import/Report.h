// The import report (docs/server/EOSERV_IMPORT.md 8.5, docs/server/import-report.schema.json): what was read, what
// would be or was written, and every issue by its stable code. It never holds a password, a hash, a salt or an
// e-mail address.
#pragma once

#include <cstddef>
#include <map>
#include <optional>
#include <string>
#include <utility>
#include <vector>

namespace verity::import {

enum class Severity { Error, Loss, Warning, Info };

// The severity of a code of 8.5 and 13; throws std::logic_error for a code the document does not list.
Severity SeverityOf(const std::string& code);
const char* SeverityName(Severity severity);

struct Issue {
    Issue() = default;
    Issue(std::string code_, std::string table_, std::string key_, std::string field_, std::string detail_,
          std::vector<std::pair<long long, long long>> lost_ = {})
        : code(std::move(code_)), table(std::move(table_)), key(std::move(key_)), field(std::move(field_)),
          detail(std::move(detail_)), lost(std::move(lost_))
    {
    }

    std::string code;
    std::string table;  // "accounts", "characters", "guilds", "bans", or "" for the whole source
    std::string key;    // "name=alice", "tag=abc", ...
    std::string field;  // the source field, or ""
    std::string detail; // plain words for the operator
    std::vector<std::pair<long long, long long>> lost; // list entries not carried: (id, amount or level)
    // A loss the run accepts (--accept-loss, or an entry of --accept-loss-file), and with a file the index of the
    // first entry of its list that covers it (8.5: accepted, accepted_entry).
    bool accepted = false;
    std::optional<std::size_t> acceptedEntry;
};

struct Count {
    std::size_t read = 0;
    std::size_t written = 0;
    std::size_t skipped = 0;
};

// The exit codes of 8.6.
enum ExitCode : int {
    kExitDone = 0,
    kExitRuntime = 1,
    kExitUsage = 2,
    kExitLoss = 3,
    kExitTargetNotReady = 4,
    kExitSourceUnknown = 5,
    kExitResume = 6,
};

// An --accept-loss-file (docs/server/accept-loss.schema.json, shared with the world tool): the losses the operator
// accepts, each a code and, optionally, the file, table, key and field of one instance.
struct AcceptedLoss {
    std::string code;
    std::optional<std::string> file; // the world tool's issues name a file; the import's never do
    std::optional<std::string> table;
    std::optional<std::string> key;
    std::optional<std::string> field;

    bool covers(const Issue& issue) const;
};
// Reads and checks the file; throws std::invalid_argument naming what is wrong (a usage error, exit 2).
std::vector<AcceptedLoss> ReadAcceptedLosses(const std::string& text, const std::string& tool);

struct Report {
    std::string tool = "verity-dbtool import-eoserv";
    std::string version;
    std::string mode; // "check", "dry-run" or "import"
    std::string sourceKind;
    std::string sourceSchema;
    std::string sourceEngine; // "sqlite" or "dump"
    std::string fingerprint;  // "sha256:<hex>"
    std::string targetBackend = "sqlite";
    std::string targetPath;
    std::string targetBackup;
    std::string targetPasswordHash; // "argon2id", "legacy" or "unknown"
    std::map<std::string, Count> counts;
    std::map<std::string, std::size_t> passwords; // scheme -> accounts; "reset_required"
    std::vector<Issue> issues;
    std::string acceptedBy;       // --accept-loss-file: the file whose list covered every loss
    std::vector<Issue> uncovered; // --accept-loss-file: the losses its list did not cover
    std::string note;             // one line for the operator: why the run stopped, or what it did
    int exitCode = kExitDone;

    void add(Issue issue) { issues.push_back(std::move(issue)); }
    std::size_t countOf(Severity severity) const;
    // "ok", "accepted" (exit 0 with losses, every one accepted), "loss", "error", "not-ready", "unknown-source",
    // "usage", "resume" or "failed", from exitCode.
    std::string result() const;
    // The whole report as one JSON object (8.5), with a newline.
    std::string json() const;
    // The few lines an operator reads (8.7).
    std::string summary() const;
};

} // namespace verity::import
