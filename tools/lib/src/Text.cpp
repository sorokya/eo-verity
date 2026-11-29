#include "verity/tools/Text.h"

#include <cctype>
#include <cstddef>
#include <fstream>
#include <sstream>
#include <stdexcept>
#include <utility>

namespace verity::tools {

std::string ReadFile(const std::string& path)
{
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        throw std::runtime_error("cannot read " + path);
    }
    std::ostringstream s;
    s << in.rdbuf();
    return s.str();
}

std::string Lower(std::string s)
{
    for (char& c : s) {
        c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    }
    return s;
}

std::string Trim(const std::string& s)
{
    const std::size_t a = s.find_first_not_of(" \t\r\n");
    if (a == std::string::npos) {
        return "";
    }
    return s.substr(a, s.find_last_not_of(" \t\r\n") - a + 1);
}

bool ReadsAsUtf8(const std::string& bytes)
{
    bool wide = false;
    for (std::size_t i = 0; i < bytes.size();) {
        const auto b = static_cast<unsigned char>(bytes[i]);
        const std::size_t len = b < 0x80               ? 1
                                : (b & 0xE0U) == 0xC0U ? 2
                                : (b & 0xF0U) == 0xE0U ? 3
                                : (b & 0xF8U) == 0xF0U ? 4
                                                       : 0;
        if (len == 0 || (len == 2 && b < 0xC2) || i + len > bytes.size()) {
            return false;
        }
        for (std::size_t k = 1; k < len; ++k) {
            if ((static_cast<unsigned char>(bytes[i + k]) & 0xC0U) != 0x80U) {
                return false;
            }
        }
        wide = wide || len > 1;
        i += len;
    }
    return wide;
}

int Cp1252Of(unsigned code)
{
    if (code < 0x80 || (code >= 0xA0 && code <= 0xFF)) {
        return static_cast<int>(code);
    }
    static const std::pair<unsigned, int> specials[] = {
        {0x20AC, 0x80}, {0x201A, 0x82}, {0x0192, 0x83}, {0x201E, 0x84}, {0x2026, 0x85}, {0x2020, 0x86}, {0x2021, 0x87},
        {0x02C6, 0x88}, {0x2030, 0x89}, {0x0160, 0x8A}, {0x2039, 0x8B}, {0x0152, 0x8C}, {0x017D, 0x8E}, {0x2018, 0x91},
        {0x2019, 0x92}, {0x201C, 0x93}, {0x201D, 0x94}, {0x2022, 0x95}, {0x2013, 0x96}, {0x2014, 0x97}, {0x02DC, 0x98},
        {0x2122, 0x99}, {0x0161, 0x9A}, {0x203A, 0x9B}, {0x0153, 0x9C}, {0x017E, 0x9E}, {0x0178, 0x9F}};
    for (const auto& [u, b] : specials) {
        if (u == code) {
            return b;
        }
    }
    return -1;
}

std::string Utf8ToCp1252(const std::string& s, bool& unmappable)
{
    std::string out;
    std::size_t i = 0;
    while (i < s.size()) {
        const auto b = static_cast<unsigned char>(s[i]);
        unsigned code = 0;
        std::size_t len = 0;
        if (b < 0x80) {
            code = b;
            len = 1;
        } else if ((b & 0xE0U) == 0xC0U) {
            code = b & 0x1FU;
            len = 2;
        } else if ((b & 0xF0U) == 0xE0U) {
            code = b & 0x0FU;
            len = 3;
        } else if ((b & 0xF8U) == 0xF0U) {
            code = b & 0x07U;
            len = 4;
        }
        bool ok = len > 0 && i + len <= s.size();
        for (std::size_t k = 1; ok && k < len; ++k) {
            const auto c = static_cast<unsigned char>(s[i + k]);
            ok = (c & 0xC0U) == 0x80U;
            code = (code << 6U) | (c & 0x3FU);
        }
        const int mapped = ok ? Cp1252Of(code) : -1;
        if (mapped < 0) {
            out += '?';
            unmappable = true;
            i += ok ? len : 1;
            continue;
        }
        out += static_cast<char>(mapped);
        i += len;
    }
    return out;
}

} // namespace verity::tools
