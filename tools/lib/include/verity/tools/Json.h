// The little JSON verity-dbtool and verity-worldtool need (docs/server/EOSERV_IMPORT.md, 8.5 and 14.1): string
// escaping for the reports they write, and a reader for world-map.json and --accept-loss-file. Not a general
// library: numbers are integers, and the reader takes UTF-8 text with no comments.
#pragma once

#include <cstdint>
#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

namespace verity::tools {

// A JSON string literal for `text` (its bytes as they are, quotes, backslashes and control characters escaped).
// The text as a JSON string. A report is UTF-8 (docs/server/EOSERV_IMPORT.md 8.5): text that is not is read as
// Windows-1252 (AsUtf8), so the document is always valid; the tools give it UTF-8.
std::string JsonString(const std::string& text);

struct JsonValue {
    enum class Kind { Null, Bool, Number, String, Array, Object };
    Kind kind = Kind::Null;
    bool boolean = false;
    std::int64_t number = 0;
    std::string text;
    std::vector<JsonValue> items;
    std::map<std::string, JsonValue> members;

    // The member `key` of an object, or nullptr (also when this is no object).
    const JsonValue* find(const std::string& key) const;
};

class JsonError : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

// Parses one JSON document. Throws JsonError with the byte offset of the problem.
JsonValue ParseJson(const std::string& text);

} // namespace verity::tools
