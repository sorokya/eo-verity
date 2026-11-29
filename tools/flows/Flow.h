// What the flows share: their command lines, their JSON results, the server folder's scratch databases (made with
// verity-dbtool), and the stored rows they read back (SQLite, with the server's MYSQL_CI collation).
#pragma once

#include "Net.h"

#include "verity/tools/Json.h"

#include <filesystem>
#include <functional>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <string_view>
#include <vector>

namespace verity::flows {

// A flow's options: `--name VALUE` (or `--name=VALUE`) for each of `values`, `--name` for each of `flags`. Throws
// std::invalid_argument for one it does not take, a value missing, or a required one left out (Required).
class Arguments {
public:
    Arguments(const std::vector<std::string>& args, const std::set<std::string>& values,
              const std::set<std::string>& flags);

    bool Flag(const std::string& name) const;
    std::optional<std::string> Value(const std::string& name) const;
    std::string Value(const std::string& name, const std::string& fallback) const;
    std::string Required(const std::string& name) const;
    std::filesystem::path RequiredPath(const std::string& name) const;
    std::optional<std::filesystem::path> Path(const std::string& name) const;
    bool help = false;

private:
    std::map<std::string, std::string> values_;
    std::set<std::string> flags_;
};

// A flow failed in a way its result cannot hold (a server that did not start, a tool that failed): the message, and
// exit code 1.
class FlowError : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

std::string Utf8(const std::filesystem::path& path);
std::filesystem::path PathOf(const std::string& utf8);
void Sleep(Seconds seconds);

// Bytes read as Latin-1 (each byte its own code point), as UTF-8 for a JSON string.
std::string Latin1(std::string_view bytes);
// Bytes as lowercase hex digits.
std::string Hex(std::string_view bytes);

using Json = tools::JsonValue;
// json.dumps(value, indent=2, sort_keys=True): the result as the flows print and record it.
std::string ResultText(const Json& value);
// Two results with the same members and values, in any order.
bool SameResult(const Json& a, const Json& b);
// A JSON object from members, in order: Object({{"code", Json::Integer(3)}}).
Json Object(std::vector<std::pair<std::string, Json>> members);

// A verity-dbtool command's success, or FlowError("dbtool <command>: <its output>").
void Dbtool(const std::filesystem::path& dbtool, const std::vector<std::string>& args);

// One value of a stored row: SQLite's NULL, an integer, a real, or text and blobs as their bytes.
struct Cell {
    enum class Type { Null, Integer, Real, Text, Blob } type = Type::Null;
    long long integer = 0;
    double real = 0;
    std::string bytes;
};
using Row = std::map<std::string, Cell>;

// The rows `sql` selects from the SQLite file `db`, each by column name, with `params` bound as text in order. The
// file is opened read-only, with the MYSQL_CI collation the schema's CHAR columns name (case-insensitive ASCII,
// trailing spaces ignored, as the server registers it). Throws FlowError.
std::vector<Row> Query(const std::filesystem::path& db, const std::string& sql,
                       const std::vector<std::string>& params = {});

// A flow: its name, what it does in one line, and what runs it (its options, the output for its lines).
struct FlowCommand {
    std::string name;
    std::string summary;
    std::function<int(const std::vector<std::string>&)> run;
};

} // namespace verity::flows
