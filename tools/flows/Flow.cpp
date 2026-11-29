#include "Flow.h"

#include "verity/tools/Process.h"
#include "verity/tools/Text.h"

#include <sqlite3.h>

#include <algorithm>
#include <memory>
#include <stdexcept>
#include <thread>

namespace verity::flows {

namespace fs = std::filesystem;

Arguments::Arguments(const std::vector<std::string>& args, const std::set<std::string>& values,
                     const std::set<std::string>& flags)
{
    for (std::size_t i = 0; i < args.size(); ++i) {
        const std::string& arg = args[i];
        if (arg == "--help" || arg == "-h") {
            help = true;
            continue;
        }
        const std::size_t eq = arg.find('=');
        const std::string name = arg.substr(0, eq);
        if (values.count(name) != 0) {
            if (eq != std::string::npos) {
                values_[name] = arg.substr(eq + 1);
            } else if (i + 1 < args.size()) {
                values_[name] = args[++i];
            } else {
                throw std::invalid_argument(name + " needs a value");
            }
        } else if (flags.count(arg) != 0) {
            flags_.insert(arg);
        } else {
            throw std::invalid_argument("unknown argument " + arg);
        }
    }
}

bool Arguments::Flag(const std::string& name) const
{
    return flags_.count(name) != 0;
}

std::optional<std::string> Arguments::Value(const std::string& name) const
{
    const auto it = values_.find(name);
    return it == values_.end() ? std::nullopt : std::optional<std::string>(it->second);
}

std::string Arguments::Value(const std::string& name, const std::string& fallback) const
{
    return Value(name).value_or(fallback);
}

std::string Arguments::Required(const std::string& name) const
{
    const auto value = Value(name);
    if (!value) {
        throw std::invalid_argument("the following argument is required: " + name);
    }
    return *value;
}

fs::path Arguments::RequiredPath(const std::string& name) const
{
    return PathOf(Required(name));
}

std::optional<fs::path> Arguments::Path(const std::string& name) const
{
    const auto value = Value(name);
    return value ? std::optional<fs::path>(PathOf(*value)) : std::nullopt;
}

std::string Utf8(const fs::path& path)
{
    const std::u8string text = path.u8string();
    return std::string(text.begin(), text.end());
}

fs::path PathOf(const std::string& utf8)
{
    return fs::path(std::u8string(utf8.begin(), utf8.end()));
}

void Sleep(Seconds seconds)
{
    std::this_thread::sleep_for(seconds);
}

std::string Latin1(std::string_view bytes)
{
    std::string out;
    for (const char c : bytes) {
        const auto b = static_cast<unsigned char>(c);
        if (b < 0x80) {
            out += c;
        } else {
            out += static_cast<char>(0xC0 | (b >> 6U));
            out += static_cast<char>(0x80 | (b & 0x3FU));
        }
    }
    return out;
}

std::string Hex(std::string_view bytes)
{
    constexpr std::string_view kDigits = "0123456789abcdef";
    std::string out;
    for (const char c : bytes) {
        const auto b = static_cast<unsigned char>(c);
        out += kDigits[b >> 4U];
        out += kDigits[b & 15U];
    }
    return out;
}

std::string ResultText(const Json& value)
{
    tools::JsonWriting writing;
    writing.indent = 2;
    writing.sortKeys = true;
    return tools::WriteJson(value, writing);
}

bool SameResult(const Json& a, const Json& b)
{
    return ResultText(a) == ResultText(b);
}

Json Object(std::vector<std::pair<std::string, Json>> members)
{
    Json object = Json::Object();
    for (auto& [name, value] : members) {
        object.set(name, std::move(value));
    }
    return object;
}

void Dbtool(const fs::path& dbtool, const std::vector<std::string>& args)
{
    std::vector<std::string> command{Utf8(dbtool)};
    command.insert(command.end(), args.begin(), args.end());
    const tools::ProcessOutput done = tools::CaptureProcess(command);
    if (done.code != 0) {
        throw FlowError("dbtool " + args.front() + ": " + done.output);
    }
}

namespace {

// MYSQL_CI: the two texts without their trailing spaces, compared without ASCII case.
int CompareCaseless(void*, int aSize, const void* aData, int bSize, const void* bData)
{
    auto trimmed = [](const void* data, int size) {
        std::string_view text(static_cast<const char*>(data), static_cast<std::size_t>(size));
        while (!text.empty() && text.back() == ' ') {
            text.remove_suffix(1);
        }
        return tools::Lower(std::string(text));
    };
    const std::string a = trimmed(aData, aSize);
    const std::string b = trimmed(bData, bSize);
    return a < b ? -1 : a > b ? 1 : 0;
}

struct Closer {
    void operator()(sqlite3* db) const { sqlite3_close(db); }
    void operator()(sqlite3_stmt* statement) const { sqlite3_finalize(statement); }
};

} // namespace

std::vector<Row> Query(const fs::path& db, const std::string& sql, const std::vector<std::string>& params)
{
    sqlite3* raw = nullptr;
    const std::string name = Utf8(db);
    if (sqlite3_open_v2(name.c_str(), &raw, SQLITE_OPEN_READONLY, nullptr) != SQLITE_OK) {
        const std::string why = raw ? sqlite3_errmsg(raw) : "out of memory";
        sqlite3_close(raw);
        throw FlowError("cannot open " + name + ": " + why);
    }
    const std::unique_ptr<sqlite3, Closer> handle(raw);
    sqlite3_create_collation(raw, "MYSQL_CI", SQLITE_UTF8, nullptr, CompareCaseless);
    sqlite3_stmt* prepared = nullptr;
    if (sqlite3_prepare_v2(raw, sql.c_str(), -1, &prepared, nullptr) != SQLITE_OK) {
        throw FlowError(name + ": " + sqlite3_errmsg(raw));
    }
    const std::unique_ptr<sqlite3_stmt, Closer> statement(prepared);
    for (std::size_t i = 0; i < params.size(); ++i) {
        sqlite3_bind_text(prepared, static_cast<int>(i + 1), params[i].data(), static_cast<int>(params[i].size()),
                          SQLITE_TRANSIENT);
    }
    std::vector<Row> rows;
    for (int step = sqlite3_step(prepared); step != SQLITE_DONE; step = sqlite3_step(prepared)) {
        if (step != SQLITE_ROW) {
            throw FlowError(name + ": " + sqlite3_errmsg(raw));
        }
        Row row;
        for (int c = 0; c < sqlite3_column_count(prepared); ++c) {
            Cell cell;
            switch (sqlite3_column_type(prepared, c)) {
            case SQLITE_INTEGER:
                cell.type = Cell::Type::Integer;
                cell.integer = sqlite3_column_int64(prepared, c);
                break;
            case SQLITE_FLOAT:
                cell.type = Cell::Type::Real;
                cell.real = sqlite3_column_double(prepared, c);
                break;
            case SQLITE_TEXT:
            case SQLITE_BLOB: {
                cell.type = sqlite3_column_type(prepared, c) == SQLITE_TEXT ? Cell::Type::Text : Cell::Type::Blob;
                const auto* data = static_cast<const char*>(sqlite3_column_blob(prepared, c));
                cell.bytes.assign(data ? data : "", static_cast<std::size_t>(sqlite3_column_bytes(prepared, c)));
                break;
            }
            default:
                break;
            }
            row[sqlite3_column_name(prepared, c)] = std::move(cell);
        }
        rows.push_back(std::move(row));
    }
    return rows;
}

} // namespace verity::flows
