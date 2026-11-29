#include "tools/world/Python.h"

#include <algorithm>
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <memory>
#include <system_error>

#ifndef _WIN32
#include <sys/stat.h>
#endif

namespace verity::tools::world::py {

bool IsPrintableOver7F(char32_t code); // PythonTables.cpp

namespace {

#ifdef _WIN32
constexpr bool kWindows = true;
#else
constexpr bool kWindows = false;
#endif

bool isSep(char c)
{
    return c == '/' || (kWindows && c == '\\');
}

struct Root {
    std::string drive;
    std::string root;
    std::string tail;
};

// ntpath.splitroot (Python 3.12): the drive ("C:", "\\server\share", "\\?\UNC\server\share"), the root (one
// separator or none) and the rest. posixpath's: the root is one separator, or none.
Root splitRoot(std::string_view whole)
{
    const std::string p(whole);
    if (!kWindows) {
        if (!p.empty() && p.front() == '/') {
            return {"", "/", p.substr(1)};
        }
        return {"", "", p};
    }
    std::string norm(p);
    std::replace(norm.begin(), norm.end(), '/', '\\');
    if (norm.compare(0, 1, "\\") == 0) {
        if (norm.compare(1, 1, "\\") == 0) {
            std::string prefix = norm.substr(0, 8);
            for (char& c : prefix) {
                if (c >= 'a' && c <= 'z') {
                    c = static_cast<char>(c - 'a' + 'A');
                }
            }
            const std::size_t start = prefix == "\\\\?\\UNC\\" ? 8 : 2;
            const std::size_t index = norm.find('\\', start);
            if (index == std::string::npos) {
                return {p, "", ""};
            }
            const std::size_t index2 = norm.find('\\', index + 1);
            if (index2 == std::string::npos) {
                return {p, "", ""};
            }
            return {p.substr(0, index2), p.substr(index2, 1), p.substr(index2 + 1)};
        }
        return {"", p.substr(0, 1), p.substr(1)};
    }
    if (norm.size() > 1 && norm[1] == ':') {
        if (norm.compare(2, 1, "\\") == 0) {
            return {p.substr(0, 2), p.substr(2, 1), p.substr(3)};
        }
        return {p.substr(0, 2), "", p.substr(2)};
    }
    return {"", "", p};
}

std::string lower(std::string text)
{
    for (char& c : text) {
        if (c >= 'A' && c <= 'Z') {
            c = static_cast<char>(c - 'A' + 'a');
        }
    }
    return text;
}

std::string errorText(int number)
{
#ifdef _WIN32
    char text[256] = {};
    strerror_s(text, sizeof text, number);
    return text;
#else
    return std::strerror(number);
#endif
}

[[noreturn]] void raise(int number, std::string_view path)
{
    throw OsError(number, "[Errno " + std::to_string(number) + "] " + errorText(number) + ": " + Repr(path));
}

struct FileCloser {
    void operator()(std::FILE* file) const noexcept { std::fclose(file); }
};
using File = std::unique_ptr<std::FILE, FileCloser>;

// The C runtime's open, as CPython's open() calls it: its errno is the OSError's.
File openFile(std::string_view path, bool write)
{
    std::FILE* file = nullptr;
#ifdef _WIN32
    const errno_t failed = _wfopen_s(&file, FsPath(path).c_str(), write ? L"wb" : L"rb");
    if (failed != 0 || file == nullptr) {
        raise(failed != 0 ? failed : EINVAL, path);
    }
    return File(file);
#else
    errno = 0;
    file = std::fopen(FsPath(path).c_str(), write ? "wb" : "rb");
    if (file == nullptr) {
        raise(errno != 0 ? errno : EINVAL, path);
    }
    File opened(file);
    struct stat status {};
    if (fstat(fileno(file), &status) == 0 && S_ISDIR(status.st_mode)) {
        raise(EISDIR, path); // a folder opens on POSIX; CPython's open() refuses it after fstat, as here
    }
    return opened;
#endif
}

void appendUtf8(std::string& out, char32_t code)
{
    if (code < 0x80) {
        out += static_cast<char>(code);
    } else if (code < 0x800) {
        out += static_cast<char>(0xC0 | (code >> 6));
        out += static_cast<char>(0x80 | (code & 0x3F));
    } else if (code < 0x10000) {
        out += static_cast<char>(0xE0 | (code >> 12));
        out += static_cast<char>(0x80 | ((code >> 6) & 0x3F));
        out += static_cast<char>(0x80 | (code & 0x3F));
    } else {
        out += static_cast<char>(0xF0 | (code >> 18));
        out += static_cast<char>(0x80 | ((code >> 12) & 0x3F));
        out += static_cast<char>(0x80 | ((code >> 6) & 0x3F));
        out += static_cast<char>(0x80 | (code & 0x3F));
    }
}

std::string hexEscape(char32_t code)
{
    char text[16] = {};
    if (code < 0x100) {
        std::snprintf(text, sizeof text, "\\x%02x", static_cast<unsigned>(code));
    } else if (code < 0x10000) {
        std::snprintf(text, sizeof text, "\\u%04x", static_cast<unsigned>(code));
    } else {
        std::snprintf(text, sizeof text, "\\U%08x", static_cast<unsigned>(code));
    }
    return text;
}

} // namespace

OsError::OsError(int number, const std::string& text) : std::runtime_error(text), number_(number) {}

std::string_view Sep()
{
    return kWindows ? "\\" : "/";
}

std::string Join(std::string_view folder, std::string_view name)
{
    if (!kWindows) {
        // posixpath.join
        std::string out(folder);
        if (!name.empty() && name.front() == '/') {
            out = name;
        } else if (out.empty() || out.back() == '/') {
            out += name;
        } else {
            out += '/';
            out += name;
        }
        return out;
    }
    // ntpath.join (Python 3.12), two parts
    Root result = splitRoot(folder);
    const Root part = splitRoot(name);
    if (!part.root.empty()) {
        if (!part.drive.empty() || result.drive.empty()) {
            result.drive = part.drive;
        }
        result.root = part.root;
        result.tail = part.tail;
    } else if (!part.drive.empty() && part.drive != result.drive && lower(part.drive) != lower(result.drive)) {
        result = part;
    } else {
        if (!part.drive.empty()) {
            result.drive = part.drive;
        }
        if (!result.tail.empty() && !isSep(result.tail.back())) {
            result.tail += '\\';
        }
        result.tail += part.tail;
    }
    if (!result.tail.empty() && result.root.empty() && !result.drive.empty() && result.drive.back() != ':' &&
        !isSep(result.drive.back())) {
        return result.drive + "\\" + result.tail;
    }
    return result.drive + result.root + result.tail;
}

std::pair<std::string, std::string> Split(std::string_view whole)
{
    if (!kWindows) {
        // posixpath.split
        const std::string p(whole);
        const std::size_t cut = p.rfind('/') == std::string::npos ? 0 : p.rfind('/') + 1;
        std::string head = p.substr(0, cut);
        if (!head.empty() && head.find_first_not_of('/') != std::string::npos) {
            head.erase(head.find_last_not_of('/') + 1);
        }
        return {head, p.substr(cut)};
    }
    // ntpath.split (Python 3.12)
    const Root parts = splitRoot(whole);
    std::size_t i = parts.tail.size();
    while (i > 0 && !isSep(parts.tail[i - 1])) {
        --i;
    }
    std::string head = parts.tail.substr(0, i);
    while (!head.empty() && isSep(head.back())) {
        head.pop_back();
    }
    return {parts.drive + parts.root + head, parts.tail.substr(i)};
}

std::filesystem::path FsPath(std::string_view utf8)
{
    return std::filesystem::path(std::u8string(utf8.begin(), utf8.end()));
}

std::string Utf8(const std::filesystem::path& path)
{
    const std::u8string text = path.u8string();
    return std::string(text.begin(), text.end());
}

bool IsFile(std::string_view path)
{
    std::error_code error;
    return std::filesystem::is_regular_file(FsPath(path), error);
}

bool IsDir(std::string_view path)
{
    std::error_code error;
    return std::filesystem::is_directory(FsPath(path), error);
}

std::vector<std::string> ListDirSorted(std::string_view folder)
{
    std::error_code error;
    std::vector<std::string> names;
    for (std::filesystem::directory_iterator it(FsPath(folder), error), end; !error && it != end; it.increment(error)) {
        names.push_back(Utf8(it->path().filename()));
    }
    if (error) {
        raise(error.value(), folder);
    }
    std::sort(names.begin(), names.end());
    return names;
}

std::string ReadFile(std::string_view path)
{
    const File file = openFile(path, false);
    std::string data;
    char buffer[65536];
    std::size_t got = 0;
    while ((got = std::fread(buffer, 1, sizeof buffer, file.get())) > 0) {
        data.append(buffer, got);
    }
    if (std::ferror(file.get()) != 0) {
        raise(EIO, path);
    }
    return data;
}

void WriteFile(std::string_view path, std::string_view bytes)
{
    File file = openFile(path, true);
    if (std::fwrite(bytes.data(), 1, bytes.size(), file.get()) != bytes.size() || std::fclose(file.release()) != 0) {
        raise(EIO, path);
    }
}

void RemoveFile(std::string_view path)
{
    std::error_code error;
    if (!std::filesystem::remove(FsPath(path), error) || error) {
        raise(error ? error.value() : ENOENT, path);
    }
}

std::u32string CodePoints(std::string_view utf8)
{
    std::u32string out;
    std::size_t i = 0;
    while (i < utf8.size()) {
        const auto lead = static_cast<unsigned char>(utf8[i]);
        std::size_t length = 0;
        char32_t code = 0;
        char32_t least = 0;
        if (lead < 0x80) {
            length = 1;
            code = lead;
        } else if (lead >= 0xC2 && lead <= 0xDF) {
            length = 2;
            code = lead & 0x1Fu;
            least = 0x80;
        } else if (lead >= 0xE0 && lead <= 0xEF) {
            length = 3;
            code = lead & 0x0Fu;
            least = 0x800;
        } else if (lead >= 0xF0 && lead <= 0xF4) {
            length = 4;
            code = lead & 0x07u;
            least = 0x10000;
        }
        bool valid = length > 0 && i + length <= utf8.size();
        for (std::size_t k = 1; valid && k < length; ++k) {
            const auto next = static_cast<unsigned char>(utf8[i + k]);
            valid = (next & 0xC0) == 0x80;
            code = (code << 6) | (next & 0x3Fu);
        }
        if (valid && (code < least || code > 0x10FFFF || (code >= 0xD800 && code <= 0xDFFF))) {
            valid = false;
        }
        if (!valid) {
            out += static_cast<char32_t>(0xDC00 + lead);
            ++i;
            continue;
        }
        out += code;
        i += length;
    }
    return out;
}

std::string Repr(std::string_view utf8)
{
    const std::u32string codes = CodePoints(utf8);
    const bool single = std::find(codes.begin(), codes.end(), U'\'') != codes.end();
    const bool dbl = std::find(codes.begin(), codes.end(), U'"') != codes.end();
    const char quote = single && !dbl ? '"' : '\'';
    std::string out(1, quote);
    for (const char32_t code : codes) {
        if (code == static_cast<char32_t>(quote) || code == U'\\') {
            out += '\\';
            out += static_cast<char>(code);
        } else if (code == U'\t') {
            out += "\\t";
        } else if (code == U'\n') {
            out += "\\n";
        } else if (code == U'\r') {
            out += "\\r";
        } else if (code < 0x20 || code == 0x7F) {
            out += hexEscape(code);
        } else if (code < 0x7F || IsPrintableOver7F(code)) {
            appendUtf8(out, code);
        } else {
            out += hexEscape(code);
        }
    }
    out += quote;
    return out;
}

} // namespace verity::tools::world::py
