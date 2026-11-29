// verity-worldtool's report (docs/server/EOSERV_IMPORT.md 8.5) and exit codes (8.6). The envelope is the database
// import's (docs/server/import-report.schema.json), with `counts` per file kind and `quests` per class. Every issue
// code is one of the design's (verity_toollib's SeverityOf refuses any other). The report never holds a password, a
// hash, a salt or an e-mail address. It is written as Python's json.dumps(indent=2, ensure_ascii=False) writes it
// (verity_toollib's WriteJson).
#pragma once

#include "verity/tools/Json.h"

#include <cstddef>
#include <cstdint>
#include <initializer_list>
#include <string>
#include <utility>
#include <vector>

namespace verity::tools::world {

inline constexpr int kExitOk = 0;
inline constexpr int kExitRuntime = 1;
inline constexpr int kExitArguments = 2;
inline constexpr int kExitLoss = 3;
inline constexpr int kExitTarget = 4;
inline constexpr int kExitSource = 5;

// The value of one field of an issue: text (UTF-8), a whole number, any JSON value, or none (the field is left out).
class IssueValue {
public:
    IssueValue() = default;
    IssueValue(const char* text) : value_(JsonValue::String(text)) {}
    IssueValue(std::string text) : value_(JsonValue::String(std::move(text))) {}
    IssueValue(int number) : value_(JsonValue::Integer(number)) {}
    IssueValue(std::int64_t number) : value_(JsonValue::Integer(number)) {}
    IssueValue(std::size_t number) : value_(JsonValue::Integer(static_cast<std::int64_t>(number))) {}
    IssueValue(JsonValue value) : value_(std::move(value)) {}

    bool IsNone() const { return value_.kind == JsonValue::Kind::Null; }
    const JsonValue& Value() const { return value_; }

private:
    JsonValue value_;
};

// One field of an issue, in the order the issue shows them.
using IssueField = std::pair<const char*, IssueValue>;

// A JSON array of UTF-8 texts.
JsonValue TextList(const std::vector<std::string>& items);

// The report's layout: two spaces a level, UTF-8 as it is (json.dumps(indent=2, ensure_ascii=False)).
JsonWriting ReportLayout();

class Report {
public:
    Report(std::string tool, std::string version, std::string mode);

    // An issue: its code and severity, then `fields` in order (one of none left out), then `detail`. Text is UTF-8.
    void Add(const std::string& code, const std::string& detail, std::initializer_list<IssueField> fields = {});
    void Count(const std::string& kind, std::int64_t read = 0, std::int64_t written = 0, std::int64_t skipped = 0);
    void Quest(const std::string& cls, std::int64_t add = 1); // exact, approximate, untranslatable, skipped

    const std::vector<JsonValue>& Issues() const { return issues_; }
    std::int64_t Errors() const;
    // The exit code with every loss accepted (`acceptAll`) or none.
    int ExitCode(bool acceptAll) const;
    std::string Result(bool acceptAll) const;

    // The report as JSON, its issues marked as --accept-loss marks them when `acceptAll`.
    JsonValue Envelope(bool acceptAll, int exitCode) const;
    // The summary for a person: the source and target, the counts, the issues by severity and code, the notes, and
    // last "exit N". No line break at the end.
    std::string Human(bool acceptAll, int exitCode) const;

    const std::string& Tool() const { return tool_; }
    const std::string& Version() const { return version_; }
    const std::string& Mode() const { return mode_; }

    JsonValue source = JsonValue::Object(); // kind, schema, engine, path, fingerprint
    JsonValue target = JsonValue::Object(); // path
    std::vector<std::string> notes;         // extra lines for the human summary

private:
    struct Counted {
        std::string kind;
        std::int64_t read = 0;
        std::int64_t written = 0;
        std::int64_t skipped = 0;
    };

    std::string tool_;
    std::string version_;
    std::string mode_;
    std::vector<Counted> counts_; // in the order first counted
    std::vector<std::pair<std::string, std::int64_t>> quests_;
    std::vector<JsonValue> issues_;
};

} // namespace verity::tools::world
