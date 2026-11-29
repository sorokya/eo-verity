#include "verity/tools/TextLines.h"

#include "verity/tools/Text.h"

#include <cstddef>

namespace verity::tools {

std::string UnixNewlines(std::string_view text)
{
    std::string out;
    out.reserve(text.size());
    for (std::size_t i = 0; i < text.size(); ++i) {
        if (text[i] == '\r') {
            out += '\n';
            if (i + 1 < text.size() && text[i + 1] == '\n') {
                ++i;
            }
        } else {
            out += text[i];
        }
    }
    return out;
}

std::string ReadTextFile(const std::filesystem::path& path)
{
    return UnixNewlines(ReadFile(path));
}

bool IsLatin1Space(unsigned char c)
{
    return (c >= 0x09 && c <= 0x0D) || (c >= 0x1C && c <= 0x20) || c == 0x85 || c == 0xA0;
}

bool IsDigit(unsigned char c)
{
    return c >= '0' && c <= '9';
}

bool IsLatin1Word(unsigned char c)
{
    if (c == '_' || IsDigit(c) || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z')) {
        return true;
    }
    switch (c) {
    case 0xAA: // feminine ordinal
    case 0xB2: // superscript two
    case 0xB3: // superscript three
    case 0xB5: // micro sign
    case 0xB9: // superscript one
    case 0xBA: // masculine ordinal
    case 0xBC: // one quarter
    case 0xBD: // one half
    case 0xBE: // three quarters
        return true;
    default:
        return c >= 0xC0 && c != 0xD7 && c != 0xF7; // the accented letters, not the multiplication and division signs
    }
}

std::string StripLatin1(std::string_view text)
{
    std::size_t begin = 0;
    std::size_t end = text.size();
    while (begin < end && IsLatin1Space(static_cast<unsigned char>(text[begin]))) {
        ++begin;
    }
    while (end > begin && IsLatin1Space(static_cast<unsigned char>(text[end - 1]))) {
        --end;
    }
    return std::string(text.substr(begin, end - begin));
}

std::string CollapseLatin1Blanks(std::string_view text)
{
    std::string out;
    out.reserve(text.size());
    bool inBlanks = false;
    for (const char c : text) {
        if (IsLatin1Space(static_cast<unsigned char>(c))) {
            if (!inBlanks) {
                out += ' ';
            }
            inBlanks = true;
        } else {
            out += c;
            inBlanks = false;
        }
    }
    return out;
}

namespace {

// The length of the line break at `text[i]`, or 0 when there is none there.
std::size_t BreakAt(std::string_view text, std::size_t i, bool utf8)
{
    const auto c = static_cast<unsigned char>(text[i]);
    if (c == '\r') {
        return i + 1 < text.size() && text[i + 1] == '\n' ? 2 : 1;
    }
    if (c == '\n' || c == 0x0B || c == 0x0C || c == 0x1C || c == 0x1D || c == 0x1E) {
        return 1;
    }
    if (!utf8) {
        return c == 0x85 ? 1 : 0;
    }
    if (c == 0xC2 && i + 1 < text.size() && static_cast<unsigned char>(text[i + 1]) == 0x85) {
        return 2;
    }
    if (c == 0xE2 && i + 2 < text.size() && static_cast<unsigned char>(text[i + 1]) == 0x80 &&
        (static_cast<unsigned char>(text[i + 2]) == 0xA8 || static_cast<unsigned char>(text[i + 2]) == 0xA9)) {
        return 3;
    }
    return 0;
}

std::vector<std::string> SplitLines(std::string_view text, bool utf8)
{
    std::vector<std::string> lines;
    std::size_t start = 0;
    std::size_t i = 0;
    while (i < text.size()) {
        const std::size_t length = BreakAt(text, i, utf8);
        if (length == 0) {
            ++i;
            continue;
        }
        lines.emplace_back(text.substr(start, i - start));
        i += length;
        start = i;
    }
    if (start < text.size()) {
        lines.emplace_back(text.substr(start));
    }
    return lines;
}

} // namespace

std::vector<std::string> SplitLinesLatin1(std::string_view text)
{
    return SplitLines(text, false);
}

std::vector<std::string> SplitLinesUtf8(std::string_view text)
{
    return SplitLines(text, true);
}

} // namespace verity::tools
