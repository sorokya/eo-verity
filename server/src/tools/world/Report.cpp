#include "tools/world/Report.h"

#include "verity/tools/Issues.h"

#include <algorithm>

namespace verity::tools::world {

namespace {

const char* const kOrder[] = {"error", "loss", "warning", "info"};

const std::string& member(const JsonValue& issue, const char* name)
{
    return issue.find(name)->text;
}

std::string textOf(const JsonValue& object, const char* name)
{
    const JsonValue* value = object.find(name);
    return value != nullptr && value->kind == JsonValue::Kind::String ? value->text : "?";
}

std::string padded(std::string text, std::size_t width)
{
    if (text.size() < width) {
        text.resize(width, ' ');
    }
    return text;
}

} // namespace

JsonValue TextList(const std::vector<std::string>& items)
{
    JsonValue list = JsonValue::Array();
    for (const std::string& item : items) {
        list.push(JsonValue::String(item));
    }
    return list;
}

JsonWriting ReportLayout()
{
    JsonWriting layout;
    layout.indent = 2;
    layout.ensureAscii = false;
    return layout;
}

Report::Report(std::string tool, std::string version, std::string mode)
    : tool_(std::move(tool)), version_(std::move(version)), mode_(std::move(mode)),
      quests_{{"exact", 0}, {"approximate", 0}, {"untranslatable", 0}, {"skipped", 0}}
{
}

void Report::Add(const std::string& code, const std::string& detail, std::initializer_list<IssueField> fields)
{
    JsonValue issue = JsonValue::Object();
    issue.set("code", JsonValue::String(code));
    issue.set("severity", JsonValue::String(SeverityName(SeverityOf(code))));
    for (const auto& [name, value] : fields) {
        if (!value.IsNone()) {
            issue.set(name, value.Value());
        }
    }
    issue.set("detail", JsonValue::String(detail));
    issues_.push_back(std::move(issue));
}

void Report::Count(const std::string& kind, std::int64_t read, std::int64_t written, std::int64_t skipped)
{
    auto entry = std::find_if(counts_.begin(), counts_.end(), [&](const Counted& c) { return c.kind == kind; });
    if (entry == counts_.end()) {
        counts_.push_back(Counted{kind});
        entry = counts_.end() - 1;
    }
    entry->read += read;
    entry->written += written;
    entry->skipped += skipped;
}

void Report::Quest(const std::string& cls, std::int64_t add)
{
    for (auto& [name, count] : quests_) {
        if (name == cls) {
            count += add;
        }
    }
}

std::int64_t Report::Errors() const
{
    return std::count_if(issues_.begin(), issues_.end(),
                         [](const JsonValue& issue) { return member(issue, "severity") == "error"; });
}

int Report::ExitCode(bool acceptAll) const
{
    if (Errors() != 0) {
        const bool unknown = std::any_of(issues_.begin(), issues_.end(), [](const JsonValue& issue) {
            return member(issue, "code") == "schema_unknown";
        });
        return unknown ? kExitSource : kExitRuntime;
    }
    const bool loss = std::any_of(issues_.begin(), issues_.end(),
                                  [](const JsonValue& issue) { return member(issue, "severity") == "loss"; });
    return loss && !acceptAll ? kExitLoss : kExitOk;
}

std::string Report::Result(bool acceptAll) const
{
    if (Errors() != 0) {
        return "error";
    }
    const bool loss = std::any_of(issues_.begin(), issues_.end(),
                                  [](const JsonValue& issue) { return member(issue, "severity") == "loss"; });
    return !loss ? "ok" : acceptAll ? "accepted" : "loss";
}

JsonValue Report::Envelope(bool acceptAll, int exitCode) const
{
    JsonValue out = JsonValue::Object();
    out.set("tool", JsonValue::String(tool_));
    out.set("version", JsonValue::String(version_));
    out.set("mode", JsonValue::String(mode_));
    out.set("source", source);
    out.set("target", target);
    JsonValue& counts = out.set("counts", JsonValue::Object());
    for (const Counted& c : counts_) {
        JsonValue& entry = counts.set(c.kind, JsonValue::Object());
        entry.set("read", JsonValue::Integer(c.read));
        entry.set("written", JsonValue::Integer(c.written));
        entry.set("skipped", JsonValue::Integer(c.skipped));
    }
    JsonValue& quests = out.set("quests", JsonValue::Object());
    for (const auto& [cls, count] : quests_) {
        quests.set(cls, JsonValue::Integer(count));
    }
    JsonValue& issues = out.set("issues", JsonValue::Array());
    for (const JsonValue& issue : issues_) {
        JsonValue& shown = issues.push(issue);
        if (member(issue, "severity") == "loss" && acceptAll) {
            shown.set("accepted", JsonValue::Bool(true));
        }
    }
    JsonValue& summary = out.set("summary", JsonValue::Object());
    for (const char* severity : kOrder) {
        summary.set(severity, JsonValue::Integer(std::count_if(issues_.begin(), issues_.end(), [&](const JsonValue& i) {
                        return member(i, "severity") == severity;
                    })));
    }
    out.set("result", JsonValue::String(Result(acceptAll)));
    out.set("exit_code", JsonValue::Integer(exitCode));
    return out;
}

std::string Report::Human(bool acceptAll, int exitCode) const
{
    std::vector<std::string> lines;
    lines.push_back("source   " + textOf(source, "kind") + " (" + textOf(source, "schema") + ") from " +
                    textOf(source, "path"));
    if (!target.members.empty()) {
        lines.push_back("target   " + textOf(target, "path"));
    }
    for (const Counted& c : counts_) {
        lines.push_back(padded(c.kind, 8) + " read " + std::to_string(c.read) + ", written " +
                        std::to_string(c.written) + ", skipped " + std::to_string(c.skipped));
    }
    for (const char* severity : kOrder) {
        std::vector<std::pair<std::string, int>> byCode;
        int found = 0;
        for (const JsonValue& issue : issues_) {
            if (member(issue, "severity") != severity) {
                continue;
            }
            ++found;
            const std::string& code = member(issue, "code");
            auto at = std::find_if(byCode.begin(), byCode.end(), [&](const auto& e) { return e.first == code; });
            if (at == byCode.end()) {
                byCode.emplace_back(code, 1);
            } else {
                ++at->second;
            }
        }
        if (found == 0) {
            continue;
        }
        std::string line = padded(severity, 8) + " " + std::to_string(found) + "  ";
        for (std::size_t i = 0; i < byCode.size(); ++i) {
            line += (i == 0 ? "" : ", ") + byCode[i].first + " " + std::to_string(byCode[i].second);
        }
        lines.push_back(line);
    }
    lines.insert(lines.end(), notes.begin(), notes.end());
    if (mode_ != "import") {
        lines.push_back("nothing written (" + mode_ + ")");
    }
    if (exitCode == kExitLoss && !acceptAll) {
        lines.push_back(mode_ == "dry-run" ? "losses found: a real run needs --accept-loss, or an --accept-loss-file "
                                             "that lists every one; read the report first"
                                           : "losses found: read the report, then add --accept-loss to go ahead with "
                                             "them");
    }
    lines.push_back("exit " + std::to_string(exitCode));
    std::string out;
    for (std::size_t i = 0; i < lines.size(); ++i) {
        out += (i == 0 ? "" : "\n") + lines[i];
    }
    return out;
}

} // namespace verity::tools::world
