#include "verity/tools/Json.h"

#include "verity/tools/Text.h"

#include <cctype>
#include <limits>

namespace verity::tools {

std::string JsonString(const std::string& given)
{
    static const char* const hex = "0123456789abcdef";
    const std::string text = AsUtf8(given);
    std::string out = "\"";
    for (const char ch : text) {
        const auto u = static_cast<unsigned char>(ch);
        switch (ch) {
        case '"':
            out += "\\\"";
            break;
        case '\\':
            out += "\\\\";
            break;
        case '\n':
            out += "\\n";
            break;
        case '\r':
            out += "\\r";
            break;
        case '\t':
            out += "\\t";
            break;
        default:
            if (u < 0x20) {
                out += "\\u00";
                out += hex[u >> 4U];
                out += hex[u & 0x0FU];
            } else {
                out += ch;
            }
        }
    }
    out += '"';
    return out;
}

const JsonValue* JsonValue::find(const std::string& key) const
{
    if (kind != Kind::Object) {
        return nullptr;
    }
    const auto it = members.find(key);
    return it == members.end() ? nullptr : &it->second;
}

namespace {

class Parser {
public:
    explicit Parser(const std::string& text) : s_(text) {}

    JsonValue document()
    {
        JsonValue v = value(0);
        space();
        if (i_ != s_.size()) {
            fail("text after the value");
        }
        return v;
    }

private:
    [[noreturn]] void fail(const std::string& what) const
    {
        throw JsonError("JSON at byte " + std::to_string(i_) + ": " + what);
    }

    void space()
    {
        while (i_ < s_.size() && (s_[i_] == ' ' || s_[i_] == '\t' || s_[i_] == '\r' || s_[i_] == '\n')) {
            ++i_;
        }
    }

    bool word(const char* w)
    {
        std::size_t n = 0;
        while (w[n] != '\0') {
            if (i_ + n >= s_.size() || s_[i_ + n] != w[n]) {
                return false;
            }
            ++n;
        }
        i_ += n;
        return true;
    }

    JsonValue value(int depth)
    {
        if (depth > 32) {
            fail("nested too deeply");
        }
        space();
        if (i_ >= s_.size()) {
            fail("a value is missing");
        }
        JsonValue v;
        const char c = s_[i_];
        if (c == '{') {
            ++i_;
            v.kind = JsonValue::Kind::Object;
            space();
            if (i_ < s_.size() && s_[i_] == '}') {
                ++i_;
                return v;
            }
            for (;;) {
                space();
                if (i_ >= s_.size() || s_[i_] != '"') {
                    fail("a member name is missing");
                }
                std::string key = string();
                space();
                if (i_ >= s_.size() || s_[i_] != ':') {
                    fail("':' is missing");
                }
                ++i_;
                if (v.members.count(key) != 0) {
                    fail("the member " + key + " is there twice");
                }
                v.members.emplace(std::move(key), value(depth + 1));
                space();
                if (i_ < s_.size() && s_[i_] == ',') {
                    ++i_;
                    continue;
                }
                if (i_ < s_.size() && s_[i_] == '}') {
                    ++i_;
                    return v;
                }
                fail("',' or '}' is missing");
            }
        }
        if (c == '[') {
            ++i_;
            v.kind = JsonValue::Kind::Array;
            space();
            if (i_ < s_.size() && s_[i_] == ']') {
                ++i_;
                return v;
            }
            for (;;) {
                v.items.push_back(value(depth + 1));
                space();
                if (i_ < s_.size() && s_[i_] == ',') {
                    ++i_;
                    continue;
                }
                if (i_ < s_.size() && s_[i_] == ']') {
                    ++i_;
                    return v;
                }
                fail("',' or ']' is missing");
            }
        }
        if (c == '"') {
            v.kind = JsonValue::Kind::String;
            v.text = string();
            return v;
        }
        if (word("true")) {
            v.kind = JsonValue::Kind::Bool;
            v.boolean = true;
            return v;
        }
        if (word("false")) {
            v.kind = JsonValue::Kind::Bool;
            return v;
        }
        if (word("null")) {
            return v;
        }
        if (c == '-' || std::isdigit(static_cast<unsigned char>(c)) != 0) {
            v.kind = JsonValue::Kind::Number;
            v.number = integer();
            return v;
        }
        fail("an unknown value");
    }

    std::int64_t integer()
    {
        const bool negative = s_[i_] == '-';
        if (negative) {
            ++i_;
        }
        if (i_ >= s_.size() || std::isdigit(static_cast<unsigned char>(s_[i_])) == 0) {
            fail("a number has no digits");
        }
        std::int64_t n = 0;
        while (i_ < s_.size() && std::isdigit(static_cast<unsigned char>(s_[i_])) != 0) {
            const int digit = s_[i_] - '0';
            if (n > (std::numeric_limits<std::int64_t>::max() - digit) / 10) {
                fail("a number too large");
            }
            n = n * 10 + digit;
            ++i_;
        }
        if (i_ < s_.size() && (s_[i_] == '.' || s_[i_] == 'e' || s_[i_] == 'E')) {
            fail("only whole numbers are read");
        }
        return negative ? -n : n;
    }

    std::string string()
    {
        ++i_; // the opening quote
        std::string out;
        while (i_ < s_.size()) {
            const char c = s_[i_++];
            if (c == '"') {
                return out;
            }
            if (static_cast<unsigned char>(c) < 0x20) {
                fail("a control character in a string");
            }
            if (c != '\\') {
                out += c;
                continue;
            }
            if (i_ >= s_.size()) {
                break;
            }
            const char e = s_[i_++];
            switch (e) {
            case '"':
            case '\\':
            case '/':
                out += e;
                break;
            case 'b':
                out += '\b';
                break;
            case 'f':
                out += '\f';
                break;
            case 'n':
                out += '\n';
                break;
            case 'r':
                out += '\r';
                break;
            case 't':
                out += '\t';
                break;
            case 'u': {
                if (i_ + 4 > s_.size()) {
                    fail("a short \\u escape");
                }
                unsigned code = 0;
                for (int k = 0; k < 4; ++k) {
                    const char h = s_[i_++];
                    code <<= 4U;
                    if (h >= '0' && h <= '9') {
                        code |= static_cast<unsigned>(h - '0');
                    } else if (h >= 'a' && h <= 'f') {
                        code |= static_cast<unsigned>(h - 'a' + 10);
                    } else if (h >= 'A' && h <= 'F') {
                        code |= static_cast<unsigned>(h - 'A' + 10);
                    } else {
                        fail("a bad \\u escape");
                    }
                }
                if (code >= 0xD800 && code <= 0xDFFF) {
                    fail("a surrogate \\u escape");
                }
                // UTF-8
                if (code < 0x80) {
                    out += static_cast<char>(code);
                } else if (code < 0x800) {
                    out += static_cast<char>(0xC0U | (code >> 6U));
                    out += static_cast<char>(0x80U | (code & 0x3FU));
                } else {
                    out += static_cast<char>(0xE0U | (code >> 12U));
                    out += static_cast<char>(0x80U | ((code >> 6U) & 0x3FU));
                    out += static_cast<char>(0x80U | (code & 0x3FU));
                }
                break;
            }
            default:
                fail("an unknown escape");
            }
        }
        fail("a string is not closed");
    }

    const std::string& s_;
    std::size_t i_ = 0;
};

} // namespace

JsonValue ParseJson(const std::string& text)
{
    return Parser(text).document();
}

} // namespace verity::tools
